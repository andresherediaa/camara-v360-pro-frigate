#!/usr/bin/env python3
"""Run inside Frigate to verify its PTZ API and WebSocket command path.

Temporarily enables lens 1 without recording and restores the previous switches.
"""

import asyncio
import json
import sys

import aiohttp


async def main():
    camera = 'puerta_lente_1'
    base = 'http://127.0.0.1:5000/api'
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
        async with session.get(base + '/config') as response:
            response.raise_for_status()
            config = (await response.json())['cameras'][camera]
        old_enabled = config['enabled']
        old_recording = config['record']['enabled']

        async def switch(feature, value):
            async with session.put(base + f'/camera/{camera}/set/{feature}',
                                   json={'value': 'ON' if value else 'OFF'}) as response:
                response.raise_for_status()

        try:
            await switch('recordings', False)
            await switch('enabled', True)
            await asyncio.sleep(3)
            async with session.get(base + f'/{camera}/ptz/info') as response:
                response.raise_for_status()
                info = await response.json()
            print(json.dumps({'ptz_info': info}), flush=True)
            if 'pt' not in info.get('features', []):
                raise RuntimeError('Frigate did not detect pan/tilt support')
            if '--move' in sys.argv:
                async with session.ws_connect('http://127.0.0.1:5000/ws') as ws:
                    for direction in ['LEFT', 'RIGHT', 'UP', 'DOWN']:
                        try:
                            await ws.send_json({'topic': camera + '/ptz', 'payload': 'MOVE_' + direction})
                            await asyncio.sleep(0.4)
                        finally:
                            await ws.send_json({'topic': camera + '/ptz', 'payload': 'STOP'})
                            await asyncio.sleep(0.4)
                        print(json.dumps({'frigate_websocket_command': direction, 'stop_sent': True}), flush=True)
            print(json.dumps({'success': True}), flush=True)
        finally:
            await switch('enabled', old_enabled)
            await switch('recordings', old_recording)


if __name__ == '__main__':
    asyncio.run(main())
