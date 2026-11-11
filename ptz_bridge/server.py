"""ONVIF pan/tilt subset used by Frigate, backed by a local PPCS session."""

import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import math
import os
from pathlib import Path
import signal
import threading
import time
import xml.etree.ElementTree as ET

from .client import PPCSClient

LOG = logging.getLogger(__name__)
SOAP = 'http://www.w3.org/2003/05/soap-envelope'
TT = 'http://www.onvif.org/ver10/schema'
DEV = 'http://www.onvif.org/ver10/device/wsdl'
MEDIA = 'http://www.onvif.org/ver10/media/wsdl'
PTZ = 'http://www.onvif.org/ver20/ptz/wsdl'
VELOCITY = 'http://www.onvif.org/ver10/tptz/PanTiltSpaces/VelocityGenericSpace'
for prefix, uri in [('s', SOAP), ('tt', TT), ('tds', DEV), ('trt', MEDIA), ('tptz', PTZ)]:
    ET.register_namespace(prefix, uri)


def add(parent, namespace, name, text=None, **attrs):
    item = ET.SubElement(parent, '{' + namespace + '}' + name, attrs)
    if text is not None:
        item.text = str(text)
    return item


def direction_for(x, y):
    if not math.isfinite(x) or not math.isfinite(y) or abs(x) > 1 or abs(y) > 1:
        raise ValueError('Velocity must be finite and between -1 and 1')
    vertical = 'up' if y > 0 else 'down' if y < 0 else ''
    horizontal = 'right' if x > 0 else 'left' if x < 0 else ''
    return '-'.join(part for part in (vertical, horizontal) if part) or 'stop'


def spaces(parent):
    root = add(parent, TT, 'Spaces')
    space = add(root, TT, 'ContinuousPanTiltVelocitySpace')
    add(space, TT, 'URI', VELOCITY)
    for axis in ['XRange', 'YRange']:
        limits = add(space, TT, axis)
        add(limits, TT, 'Min', -1)
        add(limits, TT, 'Max', 1)


class Controller:
    def __init__(self, config):
        self.client = PPCSClient(config['host'], config['password'], config.get('user_id', 0),
                                 local_port=33210)
        self.channel = config.get('channels', [0])[0]
        self.maximum = float(config.get('max_move_seconds', 2))
        if not 0.1 <= self.maximum <= 5 or not 0 <= self.channel <= 255:
            raise ValueError('Invalid PTZ channel or movement timeout')
        self.lock = threading.RLock()
        self.deadline = 0
        self.stop_event = threading.Event()
        self.watchdog = threading.Thread(target=self._watch, daemon=True)
        self.watchdog.start()

    def move(self, direction, timeout=None):
        with self.lock:
            if direction == 'stop':
                self.stop()
                return
            duration = self.maximum if timeout is None else min(max(timeout, 0.1), self.maximum)
            self.client.connect()
            # Arm before sending, so a delayed ACK never leaves an unbounded move.
            self.deadline = time.monotonic() + duration
            try:
                self.client.move(direction, self.channel)
            except Exception:
                try:
                    self.client.move('stop', self.channel)
                except Exception:
                    LOG.exception('Failed to stop after a movement error')
                raise

    def stop(self):
        with self.lock:
            self.client.move('stop', self.channel)
            self.deadline = 0

    def _watch(self):
        while not self.stop_event.wait(0.05):
            with self.lock:
                if self.deadline and time.monotonic() >= self.deadline:
                    try:
                        self.stop()
                        LOG.info('Movement timeout: stop acknowledged')
                    except Exception:
                        LOG.exception('Timed stop failed; will retry')

    def close(self):
        self.stop_event.set()
        self.watchdog.join(timeout=1)
        with self.lock:
            try:
                if self.deadline:
                    self.stop()
            finally:
                self.client.close()


def dispatch(request, base, controller):
    operation = request.tag.split('}')[-1]
    if operation in ('GetCapabilities', 'GetServices', 'GetSystemDateAndTime', 'GetDeviceInformation'):
        namespace = DEV
    elif operation in ('GetProfiles', 'GetVideoSources', 'GetStreamUri'):
        namespace = MEDIA
    else:
        namespace = PTZ
    response = ET.Element('{' + namespace + '}' + operation + 'Response')
    if operation == 'GetCapabilities':
        caps = add(response, DEV, 'Capabilities')
        for name, path in [('Device', 'device_service'), ('Media', 'media_service'), ('PTZ', 'ptz_service')]:
            item = add(caps, TT, name)
            add(item, TT, 'XAddr', base + '/onvif/' + path)
    elif operation == 'GetServices':
        for uri, path in [(DEV, 'device_service'), (MEDIA, 'media_service'), (PTZ, 'ptz_service')]:
            service = add(response, DEV, 'Service')
            add(service, DEV, 'Namespace', uri)
            add(service, DEV, 'XAddr', base + '/onvif/' + path)
            version = add(service, DEV, 'Version')
            add(version, TT, 'Major', 2)
            add(version, TT, 'Minor', 0)
    elif operation == 'GetDeviceInformation':
        for name, value in [('Manufacturer', 'Camaras360'), ('Model', 'V360 LAN PTZ bridge'),
                            ('FirmwareVersion', '0.1'), ('SerialNumber', 'local'), ('HardwareId', 'ppcs-lan')]:
            add(response, DEV, name, value)
    elif operation == 'GetSystemDateAndTime':
        root = add(response, DEV, 'SystemDateAndTime')
        add(root, TT, 'DateTimeType', 'Manual')
        add(root, TT, 'DaylightSavings', 'false')
        utc = add(root, TT, 'UTCDateTime')
        now = datetime.datetime.now(datetime.timezone.utc)
        clock = add(utc, TT, 'Time')
        for name, value in [('Hour', now.hour), ('Minute', now.minute), ('Second', now.second)]:
            add(clock, TT, name, value)
        date = add(utc, TT, 'Date')
        for name, value in [('Year', now.year), ('Month', now.month), ('Day', now.day)]:
            add(date, TT, name, value)
    elif operation == 'GetProfiles':
        profile = add(response, MEDIA, 'Profiles', token='puerta_ptz', fixed='true')
        add(profile, TT, 'Name', 'Puerta PTZ')
        source = add(profile, TT, 'VideoSourceConfiguration', token='source_config')
        add(source, TT, 'Name', 'Puerta')
        add(source, TT, 'UseCount', 1)
        add(source, TT, 'SourceToken', 'source_0')
        add(source, TT, 'Bounds', x='0', y='0', width='1920', height='1080')
        encoder = add(profile, TT, 'VideoEncoderConfiguration', token='encoder_0')
        add(encoder, TT, 'Name', 'H264')
        add(encoder, TT, 'UseCount', 1)
        add(encoder, TT, 'Encoding', 'H264')
        resolution = add(encoder, TT, 'Resolution')
        add(resolution, TT, 'Width', 1920)
        add(resolution, TT, 'Height', 1080)
        add(encoder, TT, 'Quality', 1)
        multicast = add(encoder, TT, 'Multicast')
        address = add(multicast, TT, 'Address')
        add(address, TT, 'Type', 'IPv4')
        add(address, TT, 'IPv4Address', '0.0.0.0')
        add(multicast, TT, 'Port', 0)
        add(multicast, TT, 'TTL', 1)
        add(multicast, TT, 'AutoStart', 'false')
        add(encoder, TT, 'SessionTimeout', 'PT60S')
        ptz = add(profile, TT, 'PTZConfiguration', token='ptz_config')
        add(ptz, TT, 'Name', 'Local pan tilt')
        add(ptz, TT, 'UseCount', 1)
        add(ptz, TT, 'NodeToken', 'ptz_node')
        add(ptz, TT, 'DefaultContinuousPanTiltVelocitySpace', VELOCITY)
        add(ptz, TT, 'DefaultPTZTimeout', 'PT2S')
    elif operation == 'GetVideoSources':
        source = add(response, MEDIA, 'VideoSources', token='source_0')
        add(source, TT, 'Framerate', '12.5')
        resolution = add(source, TT, 'Resolution')
        add(resolution, TT, 'Width', 1920)
        add(resolution, TT, 'Height', 1080)
    elif operation == 'GetConfigurationOptions':
        options = add(response, PTZ, 'PTZConfigurationOptions')
        spaces(options)
        limits = add(options, TT, 'PTZTimeout')
        add(limits, TT, 'Min', 'PT0.1S')
        add(limits, TT, 'Max', 'PT2S')
    elif operation == 'GetServiceCapabilities':
        add(response, PTZ, 'Capabilities', EFlip='false', Reverse='false',
            GetCompatibleConfigurations='false', MoveStatus='true', StatusPosition='false')
    elif operation in ('GetNode', 'GetNodes'):
        node = add(response, PTZ, 'PTZNode' if operation == 'GetNode' else 'PTZNode', token='ptz_node')
        add(node, TT, 'Name', 'Local pan tilt')
        # Node uses SupportedPTZSpaces rather than Spaces.
        spaces(node)
        node[-1].tag = '{' + TT + '}SupportedPTZSpaces'
        add(node, TT, 'MaximumNumberOfPresets', 0)
        add(node, TT, 'HomeSupported', 'false')
    elif operation == 'GetPresets':
        pass
    elif operation == 'GetStatus':
        status = add(response, PTZ, 'PTZStatus')
        state = add(status, TT, 'MoveStatus')
        add(state, TT, 'PanTilt', 'MOVING' if controller.deadline else 'IDLE')
        add(status, TT, 'UtcTime', datetime.datetime.now(datetime.timezone.utc).isoformat())
    elif operation == 'ContinuousMove':
        token = request.findtext('.//{' + PTZ + '}ProfileToken')
        if token != 'puerta_ptz':
            raise ValueError('Unknown profile token')
        vector = request.find('.//{' + TT + '}PanTilt')
        if vector is None:
            raise ValueError('PanTilt velocity is required')
        direction = direction_for(float(vector.get('x', '0')), float(vector.get('y', '0')))
        duration = request.findtext('.//{' + PTZ + '}Timeout')
        timeout = None
        if duration:
            if not duration.startswith('PT') or not duration.endswith('S'):
                raise ValueError('Only second-based movement timeouts are supported')
            timeout = float(duration[2:-1])
            if not math.isfinite(timeout) or timeout <= 0:
                raise ValueError('Invalid movement timeout')
        controller.move(direction, timeout)
    elif operation == 'Stop':
        if request.findtext('.//{' + PTZ + '}ProfileToken') != 'puerta_ptz':
            raise ValueError('Unknown profile token')
        controller.stop()
    else:
        raise ValueError('Unsupported ONVIF operation: ' + operation)
    return response


class Handler(BaseHTTPRequestHandler):
    server_version = 'Camaras360PTZ/0.1'

    def log_message(self, message, *args):
        LOG.debug(message, *args)

    def _client_allowed(self):
        allowed = self.server.allowed_clients
        return not allowed or self.client_address[0] in allowed

    def do_GET(self):
        if not self._client_allowed():
            self.send_error(403)
            return
        if self.path != '/health':
            self.send_error(404)
            return
        payload = json.dumps({'status': 'ok', 'transport': 'ppcs-lan',
                              'authenticated': self.server.controller.client.authenticated}).encode()
        self._reply(200, payload, 'application/json')

    def do_POST(self):
        if not self._client_allowed():
            self.send_error(403)
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 32768:
                raise ValueError('Invalid SOAP message size')
            data = self.rfile.read(length)
            if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
                raise ValueError('XML declarations are not supported')
            root = ET.fromstring(data)
            body = root.find('{' + SOAP + '}Body')
            if body is None or len(body) != 1:
                raise ValueError('Expected one SOAP operation')
            operation = body[0].tag.split('}')[-1]
            LOG.info('ONVIF operation=%s', operation)
            result = dispatch(body[0], self.server.base, self.server.controller)
            status = 200
        except (ValueError, OSError, ET.ParseError) as exc:
            LOG.warning('ONVIF request failed: %s', exc)
            result = ET.Element('{' + SOAP + '}Fault')
            code = add(result, SOAP, 'Code')
            add(code, SOAP, 'Value', 's:Receiver')
            reason = add(result, SOAP, 'Reason')
            text = add(reason, SOAP, 'Text', str(exc))
            text.set('{http://www.w3.org/XML/1998/namespace}lang', 'en')
            status = 500
        envelope = ET.Element('{' + SOAP + '}Envelope')
        add(envelope, SOAP, 'Body').append(result)
        self._reply(status, ET.tostring(envelope, encoding='utf-8', xml_declaration=True),
                    'application/soap+xml; charset=utf-8')

    def _reply(self, status, payload, content_type):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    config = json.loads(Path(os.environ.get('PTZ_CONFIG', '/run/ptz.json')).read_text())
    controller = Controller(config)
    server = ThreadingHTTPServer(('0.0.0.0', 8000), Handler)
    server.controller = controller
    server.base = os.environ.get('PTZ_BASE_URL', 'http://ptz-bridge:8000')
    server.allowed_clients = {
        address.strip() for address in os.environ.get('PTZ_ALLOWED_CLIENTS', '').split(',')
        if address.strip()
    }
    def shutdown(signum, frame):
        threading.Thread(target=server.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    LOG.info('ONVIF bridge ready on port 8000')
    try:
        server.serve_forever()
    finally:
        server.server_close()
        controller.close()


if __name__ == '__main__':
    main()
