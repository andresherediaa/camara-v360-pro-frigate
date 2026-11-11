"""Minimal LAN-only PPCS transport for the V360 Pro command channel."""

import logging
import queue
import socket
import struct
import threading
import time

LOG = logging.getLogger(__name__)
MAGIC = 0x76768888
DIRECTIONS = {'stop': 0, 'up': 1, 'down': 2, 'left': 3,
              'up-left': 4, 'down-left': 5, 'right': 6,
              'up-right': 7, 'down-right': 8}


def frame(command, payload):
    return struct.pack('<6I', MAGIC, len(payload), command, 0, 0, 0) + payload


def packet(kind, payload=b''):
    return struct.pack('>BBH', 0xf1, kind, len(payload)) + payload


def login_result(payload):
    if len(payload) < 12:
        raise ValueError('Truncated login response')
    return struct.unpack('<i', payload[:4])[0]


class PPCSClient:
    def __init__(self, host, password, user_id=0, discovery_port=32108, local_port=0):
        self.host = host
        self.password = password
        self.user_id = user_id
        self.discovery_port = discovery_port
        self.local_port = local_port
        self.sock = None
        self.thread = None
        self.closed = threading.Event()
        self.lock = threading.RLock()
        self.sequence = 0
        self.acks = {}
        self.responses = queue.Queue()
        self.buffer = bytearray()
        self.pending = {}
        self.expected = 0
        self.authenticated = False

    def connect(self):
        with self.lock:
            if self.authenticated and not self.closed.is_set():
                return
            self.close()
            self.closed.clear()
            self.sequence = self.expected = 0
            self.pending.clear()
            self.buffer.clear()
            self.acks.clear()
            self.responses = queue.Queue()
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.sock.bind(('0.0.0.0', self.local_port))
            self.sock.settimeout(0.5)
            try:
                # Discovery returns the complete raw device ID and session port.
                found = None
                for _ in range(3):
                    self.sock.sendto(packet(0x30), (self.host, self.discovery_port))
                    deadline = time.monotonic() + 1
                    while time.monotonic() < deadline:
                        try:
                            data, address = self.sock.recvfrom(65535)
                        except socket.timeout:
                            continue
                        if address[0] == self.host and data[:2] == b'\xf1\x41' and len(data) >= 24:
                            found = data[4:24], address
                            break
                    if found:
                        break
                if not found:
                    raise TimeoutError('No PPCS LAN discovery response')
                identifier, address = found
                self.sock.connect(address)
                self.sock.send(packet(0x41, identifier))
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    try:
                        data = self.sock.recv(65535)
                    except socket.timeout:
                        continue
                    if data[:2] == b'\xf1\x43':
                        self.sock.send(packet(0x42, data[4:24]))
                    elif data[:2] == b'\xf1\x42':
                        self.sock.send(data)
                        break
                else:
                    raise TimeoutError('PPCS session handshake timed out')
                self.thread = threading.Thread(target=self._receive, daemon=True)
                self.thread.start()
                secret = self.password.encode()
                if len(secret) > 64:
                    raise ValueError('Device password is too long')
                payload = secret.ljust(64, b'\0') + struct.pack('<II', 0, self.user_id)
                reply = self.command(0x10, payload, response=0x10)
                code = login_result(reply)
                if code != 0:
                    raise PermissionError(f'Device login rejected with code {code}')
                self.authenticated = True
                LOG.info('PPCS local authentication accepted')
            except Exception:
                self.close()
                raise

    def _receive(self):
        last_alive = time.monotonic()
        try:
            while not self.closed.is_set():
                try:
                    data = self.sock.recv(65535)
                except socket.timeout:
                    if time.monotonic() - last_alive > 4:
                        self.sock.send(packet(0xe0))
                        last_alive = time.monotonic()
                    continue
                if len(data) < 4 or data[0] != 0xf1:
                    continue
                kind = data[1]
                if kind == 0xe0:
                    self.sock.send(packet(0xe1))
                elif kind == 0xf0:
                    raise ConnectionError('Camera closed the PPCS session')
                elif kind == 0xd1 and len(data) >= 10:
                    count = struct.unpack('>H', data[6:8])[0]
                    for offset in range(8, min(len(data), 8 + count * 2), 2):
                        sequence = struct.unpack('>H', data[offset:offset + 2])[0]
                        event = self.acks.get(sequence)
                        if event:
                            event.set()
                elif kind == 0xd0 and len(data) >= 8:
                    channel, sequence = struct.unpack('>xBH', data[4:8])
                    self.sock.send(packet(0xd1, struct.pack('>BBHH', 0xd1, channel, 1, sequence)))
                    if channel != 0:
                        continue
                    # ACK duplicates, but only consume each stream fragment once.
                    distance = (sequence - self.expected) & 0xffff
                    if distance > 128:
                        continue
                    self.pending.setdefault(sequence, data[8:])
                    while self.expected in self.pending:
                        self.buffer.extend(self.pending.pop(self.expected))
                        self.expected = (self.expected + 1) & 0xffff
                    while len(self.buffer) >= 24:
                        magic, size, cmd, _, _, _ = struct.unpack('<6I', self.buffer[:24])
                        if magic != MAGIC or size > 65536:
                            raise ValueError('Invalid V360 command frame')
                        if len(self.buffer) < size + 24:
                            break
                        body = bytes(self.buffer[24:24 + size])
                        del self.buffer[:24 + size]
                        LOG.info('PPCS response command=0x%04x bytes=%d', cmd, size)
                        self.responses.put((cmd, body))
        except (OSError, ValueError) as exc:
            if not self.closed.is_set():
                LOG.warning('PPCS connection ended: %s', exc)
        finally:
            self.authenticated = False
            self.closed.set()

    def command(self, command, payload, response=None):
        with self.lock:
            if not self.sock or self.closed.is_set():
                raise ConnectionError('PPCS is not connected')
            sequence = self.sequence
            self.sequence = (sequence + 1) & 0xffff
            event = threading.Event()
            self.acks[sequence] = event
            data = packet(0xd0, struct.pack('>BBH', 0xd1, 0, sequence) + frame(command, payload))
            LOG.info('PPCS send command=0x%04x bytes=%d sequence=%d', command, len(payload), sequence)
            try:
                for _ in range(3):
                    self.sock.send(data)
                    if event.wait(0.5):
                        break
                else:
                    raise TimeoutError(f'No acknowledgement for command 0x{command:04x}')
            finally:
                self.acks.pop(sequence, None)
            if response is None:
                return None
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                try:
                    cmd, body = self.responses.get(timeout=max(0.01, deadline - time.monotonic()))
                except queue.Empty:
                    break
                if cmd == response:
                    return body
            raise TimeoutError(f'No response to command 0x{command:04x}')

    def move(self, direction, channel=0):
        self.connect()
        payload = bytes((DIRECTIONS[direction], 8, 0, 0, 0, 0, channel, 0))
        self.command(0x1001, payload)
        LOG.info('PTZ direction=%s channel=%d acknowledged', direction, channel)

    def close(self):
        self.closed.set()
        if self.sock:
            try:
                self.sock.send(packet(0xf0))
            except OSError:
                pass
            if self.thread and self.thread is not threading.current_thread():
                self.thread.join(timeout=1)
            self.sock.close()
            self.sock = None
        self.thread = None
        self.authenticated = False
