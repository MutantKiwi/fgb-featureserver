# -*- coding: utf-8 -*-
"""Dataset registry and field schema shared by all endpoints."""

import os
from pathlib import Path

# Directory containing the FGB files. Override with FGB_DIR env var.
# On Fly.io mount a volume here, or point at a directory synced from
# s3://gbf.nz.imagery/.
FGB_DIR = Path(os.environ.get('FGB_DIR', '.'))

# One FeatureServer "layer" per dataset, in this fixed order.
# Layer ids are the list index (imagery=0, elevation=1, coastal=2) —
# stable, documented, and matching the QGIS plugin / web viewer ordering.
# min_scale: layer draws only when zoomed in past this (0 = always).
# imagery has 704k footprints — drawing it nationally is meaningless and
# forces Pro through hundreds of 2000-row pages before giving up.
DATASETS = [
    {'name': 'imagery',   'file': 'all_imagery.fgb',
     'description': 'LINZ NZ aerial imagery tile index',
     'min_scale': 150000},
    {'name': 'elevation', 'file': 'all_elevation.fgb',
     'description': 'LINZ NZ elevation (DEM/DSM) tile index',
     'min_scale': 750000},
    {'name': 'coastal',   'file': 'all_coastal.fgb',
     'description': 'LINZ NZ coastal elevation tile index',
     'min_scale': 0},
]

# Native CRS of every FGB (NZTM2000).
NATIVE_WKID = 2193

# Esri field metadata — mirrors the harvester's FGB schema exactly.
FIELDS = [
    {'name': 'OBJECTID', 'type': 'esriFieldTypeOID', 'alias': 'OBJECTID'},
    {'name': 'region',            'type': 'esriFieldTypeString', 'alias': 'Region',            'length': 256},
    {'name': 'title',             'type': 'esriFieldTypeString', 'alias': 'Title',             'length': 512},
    {'name': 'title_unicode',     'type': 'esriFieldTypeString', 'alias': 'Title (slug)',      'length': 512},
    {'name': 'year',              'type': 'esriFieldTypeString', 'alias': 'Year',              'length': 32},
    {'name': 'asset_id',          'type': 'esriFieldTypeString', 'alias': 'Tile ID',           'length': 128},
    {'name': 'asset_url_image',   'type': 'esriFieldTypeString', 'alias': 'COG URL',           'length': 1024},
    {'name': 'collection_url',    'type': 'esriFieldTypeString', 'alias': 'Collection URL',    'length': 1024},
    {'name': 'collection_created','type': 'esriFieldTypeString', 'alias': 'Collection Created','length': 64},
    {'name': 'collection_updated','type': 'esriFieldTypeString', 'alias': 'Collection Updated','length': 64},
    {'name': 'description',       'type': 'esriFieldTypeString', 'alias': 'Description',       'length': 2048},
]

ATTR_NAMES = [f['name'] for f in FIELDS if f['name'] != 'OBJECTID']

# Full-NZ extent in NZTM (matches the harvester's sanity range)
FULL_EXTENT = {
    'xmin': 1000000, 'ymin': 4700000,
    'xmax': 2200000, 'ymax': 6300000,
    'spatialReference': {'wkid': NATIVE_WKID, 'latestWkid': NATIVE_WKID},
}

MAX_RECORD_COUNT = 2000
