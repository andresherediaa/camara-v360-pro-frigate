#!/usr/bin/env python3
"""Import a locally decoded V360 share QR into the bridge's private config."""

import argparse
import json
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--host', required=True)
    args = parser.parse_args()
    os.umask(0o077)
    source = json.loads(args.source.read_text())
    if not isinstance(source.get('pwd'), str) or not 1 <= len(source['pwd'].encode()) <= 64:
        parser.error('The source does not contain a valid device password')
    root = Path(__file__).resolve().parent.parent
    target = root / 'config/ptz.json'
    data = {'host': args.host, 'password': source['pwd'], 'user_id': 0,
            'channels': [0], 'max_move_seconds': 2.0}
    with target.open('x') as output:
        json.dump(data, output, indent=2)
        output.write('\n')
    print('Private PTZ configuration created:', target)


if __name__ == '__main__':
    main()
