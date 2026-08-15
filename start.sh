#!/bin/sh
# Sync FGBs from the public bucket on boot (simple + stateless).
# python:3.12-slim has no wget/curl — use Python's urllib instead.
python3 - << 'PYEOF'
import os
import urllib.request

BASE = 'https://imagery.mutant.kiwi'
FILES = ['all_imagery.fgb', 'all_elevation.fgb', 'all_coastal.fgb']

os.makedirs('/data', exist_ok=True)
for name in FILES:
    dest = f'/data/{name}'
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        print(f'{name}: already present ({os.path.getsize(dest)/1e6:.0f} MB)')
        continue
    url = f'{BASE}/{name}'
    print(f'Fetching {url} ...')
    try:
        with urllib.request.urlopen(url, timeout=120) as r, open(dest, 'wb') as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
        print(f'{name}: {os.path.getsize(dest)/1e6:.0f} MB')
    except Exception as exc:
        print(f'WARN: {name} not fetched: {exc}')
PYEOF
exec fgb-featureserver
