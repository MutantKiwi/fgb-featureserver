# -*- coding: utf-8 -*-
"""GeoServices (FeatureServer) REST endpoints.

Implements the subset ArcGIS Pro, the ArcGIS JS API, and Experience
Builder actually send:

  GET /rest/info
  GET /rest/services/nz/FeatureServer
  GET /rest/services/nz/FeatureServer/{layer}
  GET/POST /rest/services/nz/FeatureServer/{layer}/query
      geometry, geometryType, inSR, outSR, spatialRel, outFields,
      returnGeometry, returnCountOnly, resultOffset, resultRecordCount,
      objectIds, where (=1=1 only), f=json|pjson|geojson

Anything unsupported returns a GeoServices-style error object rather
than an HTTP error, which is what Esri clients expect.
"""

from __future__ import annotations

import json

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import __version__
from .config import (
    DATASETS, FIELDS, ATTR_NAMES, FULL_EXTENT, MAX_RECORD_COUNT, NATIVE_WKID,
)
from . import data

app = FastAPI(title='fgb-featureserver', version=__version__)

app.add_middleware(
    CORSMiddleware,
    allow_origins=['*'],       # public read-only index — CORS open by design
    allow_methods=['GET', 'POST'],
    allow_headers=['*'],
)


def _sr(wkid: int) -> dict:
    return {'wkid': wkid, 'latestWkid': wkid}


def _esri_error(code: int, message: str) -> JSONResponse:
    return JSONResponse({'error': {
        'code': code, 'message': message, 'details': []}})


# ── Service metadata ─────────────────────────────────────────────────────────
# ArcGIS clients probe multiple URL patterns (/rest/services, bare /services)
# and use form-POST as often as GET, so every metadata endpoint is registered
# under both prefixes and both methods.

def _register(path: str, func):
    for p in (f'/rest{path}', path):
        app.add_api_route(p, func, methods=['GET', 'POST'])


def rest_info():
    return {'currentVersion': 11.2, 'fullVersion': '11.2',
            'authInfo': {'isTokenBasedSecurity': False}}


def services_catalog():
    """Services catalog — Pro probes this to discover services."""
    return {
        'currentVersion': 11.2,
        'folders': [],
        'services': [{'name': 'nz', 'type': 'FeatureServer'}],
    }


def service_root(f: str = 'json'):
    return {
        'currentVersion': 11.2,
        'serviceDescription': 'LINZ NZ imagery / elevation / coastal tile '
                              'indexes served from FlatGeobuf',
        'hasVersionedData': False,
        'supportsDisconnectedEditing': False,
        'maxRecordCount': MAX_RECORD_COUNT,
        'supportedQueryFormats': 'JSON,geoJSON',
        'capabilities': 'Query',
        'spatialReference': _sr(NATIVE_WKID),
        'fullExtent': FULL_EXTENT,
        'initialExtent': FULL_EXTENT,
        'layers': [
            {'id': i, 'name': ds['name'], 'type': 'Feature Layer',
             'geometryType': 'esriGeometryPolygon',
             'minScale': ds.get('min_scale', 0), 'maxScale': 0}
            for i, ds in enumerate(DATASETS)
        ],
        'tables': [],
    }


def layer_info(layer_id: int, f: str = 'json'):
    if not 0 <= layer_id < len(DATASETS):
        return _esri_error(400, f'Invalid layer id: {layer_id}')
    ds = DATASETS[layer_id]
    return {
        'currentVersion': 11.2,
        'id': layer_id,
        'name': ds['name'],
        'type': 'Feature Layer',
        'description': ds['description'],
        'geometryType': 'esriGeometryPolygon',
        'minScale': ds.get('min_scale', 0),
        'maxScale': 0,
        'sourceSpatialReference': _sr(NATIVE_WKID),
        'extent': FULL_EXTENT,
        'objectIdField': 'OBJECTID',
        'displayField': 'title',
        'fields': FIELDS,
        'maxRecordCount': MAX_RECORD_COUNT,
        'supportedQueryFormats': 'JSON,geoJSON',
        'supportsAdvancedQueries': True,
        'supportsStatistics': False,
        'supportsPagination': True,
        'useStandardizedQueries': True,
        'advancedQueryCapabilities': {
            'supportsPagination': True,
            'supportsOrderBy': True,
            'supportsDistinct': False,
            'supportsCountDistinct': False,
            'supportsReturningQueryExtent': True,
            'supportsQueryWithDistance': False,
            'supportsSqlExpression': False,
            'supportsStatistics': False,
            'supportsHavingClause': False,
            'supportsTrueCurve': False,
            'supportsReturningGeometryCentroid': False,
        },
        'capabilities': 'Query',
        'drawingInfo': {'renderer': {
            'type': 'simple',
            'symbol': {'type': 'esriSFS', 'style': 'esriSFSNull',
                       'outline': {'type': 'esriSLS', 'style': 'esriSLSSolid',
                                   'color': [76, 129, 205, 200], 'width': 1}},
        }},
    }


# ── Query ────────────────────────────────────────────────────────────────────

async def query_endpoint(layer_id: int, request: Request):
    params = dict(request.query_params)
    if request.method == 'POST':
        try:
            form = await request.form()
            params.update({k: str(v) for k, v in form.items()})
        except Exception:
            # Fallback: parse urlencoded bodies with the stdlib so a
            # missing python-multipart can never silently drop filters.
            try:
                from urllib.parse import parse_qsl
                body = (await request.body()).decode('utf-8', 'replace')
                params.update(dict(parse_qsl(body)))
            except Exception:  # nosec B110 — empty/invalid body
                pass
    # The spatial query is blocking fiona/shapely work — run it in the
    # threadpool so concurrent requests execute in parallel instead of
    # serialising on the event loop.
    return await run_in_threadpool(_query, layer_id, params)


# ── Route registration (both prefixes, both methods) ─────────────────────────
_register('/info', rest_info)
_register('/services', services_catalog)
_register('/services/nz/FeatureServer', service_root)
_register('/services/nz/FeatureServer/{layer_id}', layer_info)
_register('/services/nz/FeatureServer/{layer_id}/query', query_endpoint)


def _query(layer_id: int, p: dict):
    if not 0 <= layer_id < len(DATASETS):
        return _esri_error(400, f'Invalid layer id: {layer_id}')

    fmt = (p.get('f') or 'json').lower()
    if fmt not in ('json', 'pjson', 'geojson'):
        return _esri_error(400, f'Unsupported format: {fmt}')

    where = (p.get('where') or '').replace(' ', '')
    if where and where not in ('1=1', ''):
        return _esri_error(400,
                           'Attribute queries are not supported by this '
                           'service (where=1=1 only). Use a spatial filter.')

    spatial_rel = p.get('spatialRel', 'esriSpatialRelIntersects')
    if spatial_rel != 'esriSpatialRelIntersects':
        return _esri_error(400, f'Unsupported spatialRel: {spatial_rel}')

    # Geometry (optional — absent means full-table page)
    search_geom = None
    raw_geom = p.get('geometry')
    if raw_geom:
        gtype = p.get('geometryType', 'esriGeometryEnvelope')
        in_sr = _parse_sr(p.get('inSR'), default=NATIVE_WKID)
        try:
            gdict = _parse_geometry(raw_geom, gtype)
            search_geom = data.normalise_geometry(gdict, gtype, in_sr)
        except Exception as exc:
            return _esri_error(400, f'Bad geometry: {exc}')

    out_sr = _parse_sr(p.get('outSR'), default=NATIVE_WKID)
    want_geometry = (p.get('returnGeometry', 'true').lower() != 'false')
    count_only = (p.get('returnCountOnly', 'false').lower() == 'true')
    ids_only = (p.get('returnIdsOnly', 'false').lower() == 'true')
    extent_only = (p.get('returnExtentOnly', 'false').lower() == 'true')
    order_by = p.get('orderByFields') or None
    offset = int(p.get('resultOffset') or 0)
    count = min(int(p.get('resultRecordCount') or MAX_RECORD_COUNT),
                MAX_RECORD_COUNT)

    object_ids = None
    raw_oids = p.get('objectIds')
    if raw_oids:
        try:
            object_ids = {int(x) for x in raw_oids.split(',') if x.strip()}
        except ValueError:
            return _esri_error(400, 'Bad objectIds list')

    if count_only:
        n = data.query(layer_id, search_geom, count_only=True)
        return {'count': n}

    if extent_only:
        n, bounds = data.query(layer_id, search_geom, extent_only=True)
        extent = None
        if bounds:
            extent = {'xmin': bounds[0], 'ymin': bounds[1],
                      'xmax': bounds[2], 'ymax': bounds[3],
                      'spatialReference': _sr(NATIVE_WKID)}
        return {'count': n, 'extent': extent}

    if ids_only:
        ids = data.query(layer_id, search_geom, ids_only=True,
                         order_by=order_by)
        return {'objectIdFieldName': 'OBJECTID', 'objectIds': ids}

    feats, exceeded = data.query(
        layer_id, search_geom,
        offset=offset, count=count,
        want_geometry=want_geometry, out_wkid=out_sr,
        object_ids=object_ids, order_by=order_by,
    )

    out_fields = p.get('outFields', '*')
    if out_fields and out_fields != '*':
        keep = {f.strip() for f in out_fields.split(',')} | {'OBJECTID'}
        for f in feats:
            f['attributes'] = {k: v for k, v in f['attributes'].items()
                               if k in keep}

    if fmt == 'geojson':
        return _to_geojson(feats)

    resp = {
        'objectIdFieldName': 'OBJECTID',
        'globalIdFieldName': '',
        'geometryType': 'esriGeometryPolygon',
        'spatialReference': _sr(out_sr),
        'fields': [f for f in FIELDS
                   if out_fields == '*' or f['name'] in
                   ({x.strip() for x in out_fields.split(',')} | {'OBJECTID'})],
        'features': feats,
        'exceededTransferLimit': exceeded,
    }
    return resp


def _parse_sr(val, default: int) -> int:
    if not val:
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        pass
    try:
        obj = json.loads(val)
        return int(obj.get('wkid') or obj.get('latestWkid') or default)
    except Exception:
        return default


def _parse_geometry(raw: str, gtype: str) -> dict:
    """Esri sends either JSON or the 'simple syntax' (comma-separated)."""
    raw = raw.strip()
    if raw.startswith('{'):
        return json.loads(raw)
    parts = [float(x) for x in raw.split(',')]
    if gtype == 'esriGeometryPoint' and len(parts) == 2:
        return {'x': parts[0], 'y': parts[1]}
    if gtype == 'esriGeometryEnvelope' and len(parts) == 4:
        return {'xmin': parts[0], 'ymin': parts[1],
                'xmax': parts[2], 'ymax': parts[3]}
    raise ValueError('geometry simple-syntax did not match geometryType')


def _to_geojson(feats: list[dict]) -> dict:
    out = []
    for f in feats:
        rings = (f.get('geometry') or {}).get('rings') or []
        out.append({
            'type': 'Feature',
            'properties': f['attributes'],
            'geometry': {'type': 'Polygon', 'coordinates': rings}
            if rings else None,
        })
    return {'type': 'FeatureCollection', 'features': out}


def run():
    """Console entry point: `uv run fgb-featureserver`."""
    import uvicorn
    import os
    uvicorn.run('fgb_featureserver.main:app',
                host='0.0.0.0',  # nosec B104 — container deployment
                port=int(os.environ.get('PORT', 8080)),
                workers=int(os.environ.get('WEB_CONCURRENCY', 2)))
