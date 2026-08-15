# -*- coding: utf-8 -*-
"""
refresh.py — manually refresh the FGB files on the Fly volume.

Downloads fresh copies from the bucket to a temp name, then atomically
renames into place. The running server keeps serving the OLD files from
its open handles until the app restarts, so a restart is part of the
procedure (and gives a clean reopen):

    fly ssh console -C "python3 /app/refresh.py"
    fly apps restart nz-fgb-featureserver

Run this after each harvest upload instead of redeploying.
"""

import os
import sys
import urllib.request

BASE = os.environ.get('FGB_SOURCE', 'https://imagery.mutant.kiwi')
DATA = os.environ.get('FGB_DIR', '/data')
FILES = ['all_imagery.fgb', 'all_elevation.fgb', 'all_coastal.fgb']


def fetch(name: str) -> bool:
    url = f'{BASE}/{name}'
    tmp = os.path.join(DATA, name + '.tmp')
    dest = os.path.join(DATA, name)
    print(f'Fetching {url} ...', flush=True)
    try:
        with urllib.request.urlopen(url, timeout=300) as r, open(tmp, 'wb') as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
        size = os.path.getsize(tmp)
        if size < 1024:
            raise RuntimeError(f'suspiciously small download ({size} bytes)')
        os.replace(tmp, dest)          # atomic on same filesystem
        print(f'{name}: {size / 1e6:.0f} MB', flush=True)
        return True
    except Exception as exc:
        print(f'FAILED {name}: {exc}', flush=True)
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def main() -> None:
    ok = all([fetch(n) for n in FILES])
    if ok:
        print('All files refreshed. Restart the app to serve the new data:')
        print('  fly apps restart nz-fgb-featureserver')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
