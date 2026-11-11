#!/usr/bin/env python3
"""Check the camera's local control session and optionally make a short movement."""

import argparse
import json
import logging
import os
from pathlib import Path
import struct
import sys
import time
import subprocess
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ptz_bridge.client import PPCSClient


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--credentials', default=str(ROOT / 'config/ptz.json'))
    parser.add_argument('--move', choices=['left', 'right', 'up', 'down'])
    parser.add_argument('--channel', type=int, default=0)
    parser.add_argument('--seconds', type=float, default=0.25)
    parser.add_argument('--snapshots', action='store_true')
    args = parser.parse_args()
    if not 0 < args.seconds <= 1 or not 0 <= args.channel <= 255:
        parser.error('Use 0 < seconds <= 1 and 0 <= channel <= 255')
    os.umask(0o077)
    (ROOT / 'diagnostics').mkdir(exist_ok=True, mode=0o700)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s', handlers=[
        logging.StreamHandler(), logging.FileHandler(ROOT / 'diagnostics/ptz-client.log')])
    config = json.loads(Path(args.credentials).read_text())
    client = PPCSClient(config['host'], config['password'], config.get('user_id', 0))
    def capture(label):
        env = dict(line.split('=', 1) for line in (ROOT / '.env').read_text().splitlines() if '=' in line)
        for lens, profile in [(1, 'profile1'), (2, 'profile101')]:
            url = ('rtsp://' + quote(env['FRIGATE_CAMERA_USER'], safe='') + ':'
                   + quote(env['FRIGATE_CAMERA_PASSWORD'], safe='') + '@'
                   + env['FRIGATE_CAMERA_HOST'] + ':8554/' + profile)
            output = ROOT / f'diagnostics/lens{lens}-{label}.png'
            result = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-rtsp_transport', 'tcp',
                            '-timeout', '5000000', '-i', url, '-frames:v', '1',
                            '-an', '-threads', '1', str(output)],
                           capture_output=True, timeout=12)
            if result.returncode:
                raise RuntimeError(result.stderr.decode(errors='replace').replace(url, '[RTSP]'))
        logging.info('RTSP snapshots saved: %s', label)
    try:
        client.connect()
        try:
            info = client.command(0x1010, bytes(16), response=0x1011)
        except TimeoutError:
            logging.warning('Firmware did not return PTZ capabilities; using the selected channel')
            info = bytes(4)
        count = struct.unpack('<I', info[:4])[0]
        channels = []
        if count > 32 or len(info) < 4 + count * 12:
            raise ValueError('Invalid PTZ capabilities response')
        for index in range(count):
            offset = 4 + index * 12
            video_channel = struct.unpack('<I', info[offset:offset + 4])[0]
            motors = list(info[offset + 4:offset + 12])
            channels.append({'video_channel': video_channel, 'motor_channels': motors})
        logging.info('PTZ capabilities: %s', json.dumps(channels))
        if args.move:
            if args.snapshots:
                capture('before')
            try:
                client.move(args.move, args.channel)
                time.sleep(args.seconds)
            finally:
                client.move('stop', args.channel)
            logging.info('Movement and stop acknowledged')
            if args.snapshots:
                time.sleep(1)
                capture('after')
    finally:
        client.close()


if __name__ == '__main__':
    main()
