# -*- coding: utf-8 -*-
"""FlatGeobuf access layer.

One persistent fiona collection per dataset (opened lazily, reused across
requests — the FGB spatial index makes bbox queries cheap). Geometry
filtering beyond bbox is done with Shapely.

All FGBs are EPSG:2193; input geometries arriving in other spatial
references are reprojected here.
"""

from __future__ import annotations

import threading
from pathlib import Path

import fiona
from pyproj import Transformer
from shapely.geometry import shape, box, Point

from .config import DATASETS, FGB_DIR, NATIVE_WKID

# Per-THREAD fiona handles: GDAL dataset objects are not safe for
# simultaneous iteration from multiple threads, and query work runs in
# the server threadpool. Opens against a local file are cheap (~ms), so
# each worker thread simply keeps its own handle per layer.
_tls = threading.local()

# Common client SRs → transformer to NZTM (built lazily, cached)
_transformers: dict[int, Transformer] = {}


def _to_nztm(wkid: int):
    if wkid in (NATIVE_WKID, 0, None):
        return None
    t = _transformers.get(wkid)
    if t is None:
        t = Transformer.from_crs(f'EPSG:{wkid}', f'EPSG:{NATIVE_WKID}',
                                 always_xy=True)
        _transformers[wkid] = t
    return t


def _from_nztm(wkid: int):
    key = -wkid
    t = _transformers.get(key)
    if t is None:
        t = Transformer.from_crs(f'EPSG:{NATIVE_WKID}', f'EPSG:{wkid}',
                                 always_xy=True)
        _transformers[key] = t
    return t


def layer_path(layer_id: int) -> Path:
    return FGB_DIR / DATASETS[layer_id]['file']


def get_collection(layer_id: int) -> fiona.Collection:
    """Thread-local persistent fiona collection for a layer."""
    cols = getattr(_tls, 'collections', None)
    if cols is None:
        cols = _tls.collections = {}
    col = cols.get(layer_id)
    if col is None or col.closed:
        col = fiona.open(str(layer_path(layer_id)), 'r')
        cols[layer_id] = col
    return col


def normalise_geometry(esri_geom: dict, geom_type: str, in_wkid: int):
    """Esri JSON geometry → Shapely geometry in NZTM."""
    tr = _to_nztm(in_wkid)

    def tx(x, y):
        return tr.transform(x, y) if tr else (x, y)

    if geom_type == 'esriGeometryPoint':
        x, y = tx(esri_geom['x'], esri_geom['y'])
        return Point(x, y)
    if geom_type == 'esriGeometryEnvelope':
        x1, y1 = tx(esri_geom['xmin'], esri_geom['ymin'])
        x2, y2 = tx(esri_geom['xmax'], esri_geom['ymax'])
        return box(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
    if geom_type == 'esriGeometryPolygon':
        # rings → shapely via GeoJSON-ish construction (outer ring only
        # is fine for a search geometry)
        rings = esri_geom.get('rings') or []
        if not rings:
            raise ValueError('polygon geometry has no rings')
        coords = [tx(x, y) for x, y in rings[0]]
        from shapely.geometry import Polygon
        return Polygon(coords)
    raise ValueError(f'Unsupported geometryType: {geom_type}')


def _iter_matches(col, search_geom):
    """Yield (oid, fiona feature, shapely geom) for spatial matches."""
    if search_geom is not None:
        iterator = col.filter(bbox=search_geom.bounds)
    else:
        iterator = iter(col)
    seq = 0
    for f in iterator:
        geom = shape(f['geometry'])
        if search_geom is not None and not geom.intersects(search_geom):
            continue
        seq += 1
        oid = int(f.id) if str(f.id).isdigit() else seq
        yield oid, f, geom


def _feature_out(oid, f, geom, want_geometry, tr_out):
    attrs = {'OBJECTID': oid, **dict(f['properties'])}
    out = {'attributes': attrs}
    if want_geometry:
        g = geom
        if tr_out:
            from shapely.ops import transform as _sh_tx
            g = _sh_tx(tr_out.transform, g)
        out['geometry'] = _shapely_to_esri(g)
    return out


def _parse_order(order_by: str | None):
    """'field ASC|DESC' → (field, reverse) or None for natural order."""
    if not order_by:
        return None
    part = order_by.split(',')[0].strip()      # first sort field only
    tokens = part.split()
    field = tokens[0]
    reverse = len(tokens) > 1 and tokens[1].upper() == 'DESC'
    if field == 'OBJECTID' and not reverse:
        return None                             # natural order — free
    return (field, reverse)


def query(
    layer_id: int,
    search_geom=None,          # shapely geometry in NZTM, or None = all
    offset: int = 0,
    count: int = 2000,
    want_geometry: bool = True,
    out_wkid: int = NATIVE_WKID,
    count_only: bool = False,
    ids_only: bool = False,
    object_ids: set | None = None,
    order_by: str | None = None,
    extent_only: bool = False,
):
    """Run the spatial query.

    Returns:
      count_only  → int
      ids_only    → sorted list of OBJECTIDs
      extent_only → (count, (xmin, ymin, xmax, ymax) | None)
      otherwise   → (features, exceeded_limit)
    """
    col = get_collection(layer_id)
    tr_out = None if out_wkid == NATIVE_WKID else _from_nztm(out_wkid)
    order = _parse_order(order_by)

    if count_only:
        return sum(1 for _ in _iter_matches(col, search_geom))

    if extent_only:
        n = 0
        bounds = None
        for _, _, geom in _iter_matches(col, search_geom):
            n += 1
            b = geom.bounds
            bounds = b if bounds is None else (
                min(bounds[0], b[0]), min(bounds[1], b[1]),
                max(bounds[2], b[2]), max(bounds[3], b[3]))
        return n, bounds

    if ids_only:
        if order:
            field, reverse = order
            pairs = [(oid, dict(f['properties']).get(field))
                     for oid, f, _ in _iter_matches(col, search_geom)]
            pairs.sort(key=lambda p: (p[1] is None, p[1]), reverse=reverse)
            return [p[0] for p in pairs]
        return sorted(oid for oid, _, _ in _iter_matches(col, search_geom))

    if object_ids is not None:
        # Fetch specific rows (Pro's table pages this way). Single pass;
        # results ordered by OBJECTID.
        hits = []
        for oid, f, geom in _iter_matches(col, search_geom):
            if oid in object_ids:
                hits.append((oid, f, geom))
                if len(hits) == len(object_ids):
                    break
        hits.sort(key=lambda h: h[0])
        feats = [_feature_out(o, f, g, want_geometry, tr_out)
                 for o, f, g in hits]
        return feats, False

    if order:
        # Attribute-ordered page: materialise (oid, key), sort, slice,
        # then fetch that page's rows.
        field, reverse = order
        pairs = [(oid, dict(f['properties']).get(field))
                 for oid, f, _ in _iter_matches(col, search_geom)]
        pairs.sort(key=lambda p: (p[1] is None, p[1]), reverse=reverse)
        page = [p[0] for p in pairs[offset:offset + count]]
        exceeded = offset + count < len(pairs)
        feats, _ = query(layer_id, search_geom,
                         want_geometry=want_geometry, out_wkid=out_wkid,
                         object_ids=set(page))
        pos = {oid: i for i, oid in enumerate(page)}
        feats.sort(key=lambda f: pos.get(f['attributes']['OBJECTID'], 0))
        return feats, exceeded

    # Natural order with offset/count
    feats = []
    matched = 0
    exceeded = False
    for oid, f, geom in _iter_matches(col, search_geom):
        matched += 1
        if matched <= offset:
            continue
        if len(feats) >= count:
            exceeded = True
            break
        feats.append(_feature_out(oid, f, geom, want_geometry, tr_out))
    return feats, exceeded


def _shapely_to_esri(geom) -> dict:
    """MultiPolygon/Polygon → Esri JSON rings."""
    if geom.geom_type == 'Polygon':
        polys = [geom]
    else:
        polys = list(geom.geoms)
    rings = []
    for p in polys:
        rings.append([list(c) for c in p.exterior.coords])
        for interior in p.interiors:
            rings.append([list(c) for c in interior.coords])
    return {'rings': rings}
