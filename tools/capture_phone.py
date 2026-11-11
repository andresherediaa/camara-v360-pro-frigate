#!/usr/bin/env python3
"""Capture V360 Pro logs and a screenshot in a private diagnostic directory."""

import argparse
import datetime
import json
import os
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=int, default=120)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 600:
        parser.error('--seconds must be between 1 and 600')
    os.umask(0o077)
    root = Path(__file__).resolve().parent.parent
    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    directory = root / 'diagnostics' / timestamp
    directory.mkdir(parents=True, mode=0o700)
    pid = subprocess.check_output(
        ['adb', 'shell', 'pidof', 'com.dayunlinks.cloudbirds'], text=True
    ).strip().split()[0]
    metadata = {'package': 'com.dayunlinks.cloudbirds', 'pid': pid,
                'started_utc': timestamp, 'duration_seconds': args.seconds}
    (directory / 'metadata.json').write_text(json.dumps(metadata, indent=2) + '\n')
    with (directory / 'phone.png').open('wb') as image:
        subprocess.run(['adb', 'exec-out', 'screencap', '-p'], stdout=image, check=True)
    with (directory / 'v360-logcat.txt').open('wb') as output:
        process = subprocess.Popen(
            ['adb', 'logcat', '-v', 'threadtime', '-T', '1', '--pid=' + pid],
            stdout=output, stderr=subprocess.STDOUT,
        )
        try:
            process.wait(timeout=args.seconds)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    metadata['finished_utc'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    metadata['log_bytes'] = (directory / 'v360-logcat.txt').stat().st_size
    (directory / 'metadata.json').write_text(json.dumps(metadata, indent=2) + '\n')
    print(directory)


if __name__ == '__main__':
    main()
