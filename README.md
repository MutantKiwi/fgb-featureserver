# fgb-featureserver

GeoServices (FeatureServer) REST facade over the nz-imagery / nz-elevation /
nz-coastal FlatGeobuf tile indexes, so ArcGIS Pro and Experience Builder can
query them natively — no AGOL hosting, the FGBs stay the single source of
truth.

## Layers

| id | dataset   | file              |
|----|-----------|-------------------|
| 0  | imagery   | all_imagery.fgb   |
| 1  | elevation | all_elevation.fgb |
| 2  | coastal   | all_coastal.fgb   |

## Run locally

```
uv sync
FGB_DIR=path/to/fgbs uv run fgb-featureserver
```

Service root: http://localhost:8080/rest/services/nz/FeatureServer

Smoke test (point query, Web Mercator in, NZTM out):

```
curl "http://localhost:8080/rest/services/nz/FeatureServer/0/query?geometry=19457984,-5451551&geometryType=esriGeometryPoint&inSR=3857&outFields=title,asset_id,year&returnGeometry=false&f=json"
```

## Supported query params

geometry (point / envelope / polygon, JSON or simple syntax), geometryType,
inSR, outSR, spatialRel=esriSpatialRelIntersects, outFields, returnGeometry,
returnCountOnly, resultOffset, resultRecordCount, f=json|geojson.
`where` is accepted only as `1=1` — this is a spatial index, filter spatially.

## Add to ArcGIS Pro

Insert → Connections → Server → New ArcGIS Server:
`https://<host>/rest/services` — the three layers appear under `nz`.

## Deploy (Fly.io)

One-time setup — create the persistent data volume, then deploy:

```
fly volumes create fgb_data --region syd --size 2
fly launch --copy-config --no-deploy   # first time only
fly scale count 1                      # one machine (volumes are per-machine)
fly deploy
```

The FGBs live on the volume mounted at /data: `start.sh` downloads them
only if missing, so machine wakes take seconds, not a 530 MB download.
Machines auto-stop when idle.

## Refreshing the data (after a harvest)

The FGBs update ONLY when you run:

```
fly ssh console -C "python3 /app/refresh.py"
fly apps restart nz-fgb-featureserver
```

refresh.py downloads fresh copies atomically; the restart reopens the
files so the server serves the new data.
