#!/usr/bin/env python3
"""Save the bridge log and non-secret health metadata for offline diagnosis."""

import datetime
import json
import os
from pathlib import Path
import subprocess


def main():
    os.umask(0o077)
    root = Path(__file__).resolve().parent.parent
    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    target = root / 'diagnostics' / timestamp
    target.mkdir(parents=True, mode=0o700)
    with (target / 'ptz-bridge.log').open('wb') as output:
        subprocess.run(['sudo', '-n', 'docker', 'logs', '--timestamps', 'camaras360-ptz'],
                       stdout=output, stderr=subprocess.STDOUT, check=True)
    result = subprocess.run(['sudo', '-n', 'docker', 'exec', 'camaras360-ptz', 'python', '-c',
                             'import urllib.request; print(urllib.request.urlopen("http://127.0.0.1:8000/health").read().decode())'],
                            capture_output=True, text=True, check=True)
    (target / 'health.json').write_text(json.dumps(json.loads(result.stdout), indent=2) + '\n')
    print('Bridge evidence saved:', target)


if __name__ == '__main__':
    main()
