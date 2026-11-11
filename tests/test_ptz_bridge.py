import socket
import struct
import threading
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

from ptz_bridge.client import PPCSClient, frame, login_result, packet
from ptz_bridge.server import Controller, PTZ, TT, direction_for, dispatch


class ProtocolTests(unittest.TestCase):
    def test_watchdog_stops_without_a_browser_stop_message(self):
        stopped = threading.Event()
        fake = Mock()
        fake.move.side_effect = lambda direction, channel: stopped.set() if direction == 'stop' else None
        with patch('ptz_bridge.server.PPCSClient', return_value=fake):
            controller = Controller({'host': '127.0.0.1', 'password': 'test'})
        try:
            controller.move('right', timeout=0.1)
            self.assertTrue(stopped.wait(1), 'The movement watchdog did not issue stop')
            self.assertEqual(fake.move.call_args_list[0].args, ('right', 0))
            self.assertEqual(fake.move.call_args_list[1].args, ('stop', 0))
        finally:
            controller.close()

    def test_apk_reference_ptz_frame(self):
        expected = bytes.fromhex(
            '88887676 08000000 01100000 00000000 00000000 00000000 '
            '0608000000000000')
        self.assertEqual(frame(0x1001, bytes.fromhex('0608000000000000')), expected)

    def test_login_status_is_first_integer_not_token(self):
        self.assertEqual(login_result(bytes.fromhex('00000000000000004f000006')), 0)
        self.assertEqual(login_result(bytes.fromhex('01000000000000004f000006')), 1)
        with self.assertRaises(ValueError):
            login_result(bytes(4))

    def test_invalid_velocity_never_reaches_camera(self):
        controller = Mock()
        request = ET.fromstring(
            f'<p:ContinuousMove xmlns:p="{PTZ}" xmlns:t="{TT}">'
            '<p:ProfileToken>puerta_ptz</p:ProfileToken><p:Velocity>'
            '<t:PanTilt x="nan" y="0"/></p:Velocity></p:ContinuousMove>')
        with self.assertRaises(ValueError):
            dispatch(request, 'http://bridge', controller)
        controller.move.assert_not_called()
        self.assertEqual(direction_for(-1, 1), 'up-left')

    def test_continuous_move_translation_and_profile_validation(self):
        controller = Mock()
        request = ET.fromstring(
            f'<p:ContinuousMove xmlns:p="{PTZ}" xmlns:t="{TT}">'
            '<p:ProfileToken>puerta_ptz</p:ProfileToken><p:Velocity>'
            '<t:PanTilt x="1" y="0"/></p:Velocity>'
            '<p:Timeout>PT0.3S</p:Timeout></p:ContinuousMove>')
        dispatch(request, 'http://bridge', controller)
        controller.move.assert_called_once_with('right', 0.3)
        request.find('{' + PTZ + '}ProfileToken').text = 'invalid'
        with self.assertRaises(ValueError):
            dispatch(request, 'http://bridge', controller)

    def test_fragmented_reordered_login_response_and_ptz(self):
        fake = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        fake.bind(('127.0.0.1', 0))
        fake.settimeout(0.2)
        done = threading.Event()
        movements = []
        identifier = b'TEST' + bytes(16)
        error = []

        def serve():
            try:
                while not done.is_set():
                    try:
                        data, address = fake.recvfrom(65535)
                    except socket.timeout:
                        continue
                    if data[1] == 0x30:
                        fake.sendto(packet(0x41, identifier), address)
                    elif data[1] == 0x41:
                        fake.sendto(packet(0x43, identifier + bytes(24)), address)
                    elif data[1] == 0x42:
                        fake.sendto(packet(0x42, identifier), address)
                    elif data[1] == 0xd0:
                        sequence = struct.unpack('>H', data[6:8])[0]
                        command = struct.unpack('<I', data[16:20])[0]
                        fake.sendto(packet(0xd1, struct.pack('>BBHH', 0xd1, 0, 1, sequence)), address)
                        if command == 16:
                            reply = frame(16, bytes.fromhex('00000000000000004f000006'))
                            # Network reordering and a duplicate fragment must not
                            # duplicate bytes or corrupt the application frame.
                            for seq, chunk in [(1, reply[18:]), (1, reply[18:]), (0, reply[:18])]:
                                fake.sendto(packet(0xd0, struct.pack('>BBH', 0xd1, 0, seq) + chunk), address)
                        elif command == 0x1001:
                            movements.append(data[32])
            except Exception as exc:
                error.append(exc)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        client = PPCSClient('127.0.0.1', 'local-test', discovery_port=fake.getsockname()[1])
        try:
            client.connect()
            self.assertTrue(client.authenticated)
            client.move('left')
            client.move('stop')
            self.assertEqual(movements, [3, 0])
        finally:
            client.close()
            done.set()
            thread.join(timeout=1)
            fake.close()
        self.assertEqual(error, [])


if __name__ == '__main__':
    unittest.main()
