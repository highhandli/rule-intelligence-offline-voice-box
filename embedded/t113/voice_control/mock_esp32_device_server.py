#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Local mock of an ESP32-S3 DOP/HTTP downstream controller.

This server is for development before the real 86-panel firmware is ready.  It
implements the public, neutral capability/state/event interface used by the
T113 adapter; it does not reproduce any proprietary MCU wire protocol.
"""
from __future__ import print_function

import json
import threading
import time

try:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import parse_qs, unquote, urlparse
except ImportError:  # pragma: no cover
    raise


def now_ts():
    return int(time.time())


def make_default_devices():
    return {
        'living_room_light': {
            'device_id': 'living_room_light',
            'device_type': 'light',
            'zone_id': 'living_room',
            'controller_id': 'esp32s3_sim_01',
            'controller_type': 'esp32s3',
            'channel': 'sim_gpio_2',
            'device_name': '客厅灯',
            'display_name': '客厅灯',
            'transport': 'wifi',
            'protocol': 'dop_http_json_v1',
            'risk_level': 'low',
            'functions': ['set_state', 'query_status'],
            'properties': ['state', 'online', 'fault'],
            'events': ['state_changed', 'fault_raised', 'online_changed'],
            'state': {'state': 'off', 'online': True, 'fault': 0},
        },
        'bedroom_light': {
            'device_id': 'bedroom_light',
            'device_type': 'light',
            'zone_id': 'bedroom',
            'controller_id': 'esp32s3_sim_01',
            'controller_type': 'esp32s3',
            'channel': 'sim_gpio_4',
            'device_name': '卧室灯',
            'display_name': '卧室灯',
            'transport': 'wifi',
            'protocol': 'dop_http_json_v1',
            'risk_level': 'low',
            'functions': ['set_state', 'query_status'],
            'properties': ['state', 'online', 'fault'],
            'events': ['state_changed', 'fault_raised', 'online_changed'],
            'state': {'state': 'off', 'online': True, 'fault': 0},
        },
        'light_sensor_01': {
            'device_id': 'light_sensor_01',
            'device_type': 'sensor',
            'zone_id': 'living_room',
            'controller_id': 'esp32s3_sim_01',
            'controller_type': 'esp32s3',
            'channel': 'sim_adc_1',
            'device_name': '光照传感器',
            'display_name': '光照传感器',
            'transport': 'wifi',
            'protocol': 'dop_http_json_v1',
            'risk_level': 'low',
            'functions': ['query_status'],
            'properties': ['illuminance', 'dark', 'online', 'fault'],
            'events': ['sensor_updated', 'fault_raised', 'online_changed'],
            'state': {'illuminance': 500, 'dark': False, 'online': True, 'fault': 0},
        },
    }


class MockDeviceController(object):
    def __init__(self):
        self.controller_id = 'esp32s3_sim_01'
        self.devices = make_default_devices()
        self.events = []
        self.next_seq = 1
        self.lock = threading.Lock()

    def descriptor(self, device_id):
        device = self.devices.get(device_id)
        if not device:
            return None
        return {
            'device_id': device['device_id'],
            'device_type': device['device_type'],
            'zone_id': device['zone_id'],
            'controller_id': device['controller_id'],
            'controller_type': device['controller_type'],
            'channel': device['channel'],
            'device_name': device['device_name'],
            'display_name': device['display_name'],
            'transport': device['transport'],
            'protocol': device['protocol'],
            'risk_level': device['risk_level'],
            'functions': list(device['functions']),
            'properties': list(device['properties']),
            'events': list(device['events']),
        }

    def state(self, device_id):
        device = self.devices.get(device_id)
        if not device:
            return None
        return {
            'device_id': device_id,
            'controller_id': self.controller_id,
            'status': 'ONLINE' if device['state'].get('online') else 'OFFLINE',
            'properties': dict(device['state']),
            'updated_at': now_ts(),
        }

    def append_event(self, device_id, event, data):
        item = {
            'seq': self.next_seq,
            'ts': now_ts(),
            'device_id': device_id,
            'event': event,
            'data': data,
        }
        self.next_seq += 1
        self.events.append(item)
        if len(self.events) > 200:
            self.events = self.events[-200:]
        return item

    def command(self, payload):
        started = time.time()
        device_id = payload.get('device_id') or ''
        action = payload.get('action') or ''
        trace_id = payload.get('trace_id') or ''
        with self.lock:
            device = self.devices.get(device_id)
            base = {
                'trace_id': trace_id,
                'ts': now_ts(),
                'controller_id': self.controller_id,
                'device_id': device_id,
                'device_type': payload.get('device_type') or (device or {}).get('device_type') or 'unknown',
                'action': action,
                'requested_value': payload.get('target_state'),
                'protocol_status': 'ok',
                'business_status': 'accepted',
                'execution_status': 'not_executed',
                'reason': '',
                'reason_detail': '',
                'error_code': 0,
                'controller_error_code': 0,
            }
            if not device:
                base.update({
                    'business_status': 'unknown_device',
                    'reason': 'unknown_device',
                    'reason_detail': 'device is not present on this controller',
                    'error_code': 404,
                })
                return base
            if action not in device['functions']:
                base.update({
                    'business_status': 'unsupported_action',
                    'reason': 'unsupported_action',
                    'reason_detail': 'device does not support %s' % action,
                    'actual_state': device['state'].get('state'),
                    'error_code': 400,
                })
                return base
            if action == 'query_status':
                base.update({
                    'execution_status': 'done',
                    'actual_state': device['state'].get('state'),
                    'actual_value': dict(device['state']),
                    'latency_ms': int((time.time() - started) * 1000),
                })
                return base
            if action == 'set_state':
                target = payload.get('target_state')
                if target not in ('on', 'off'):
                    base.update({
                        'business_status': 'out_of_range',
                        'reason': 'out_of_range',
                        'reason_detail': 'target_state must be on or off',
                        'legal_range': {'enum': ['on', 'off']},
                        'actual_state': device['state'].get('state'),
                        'error_code': 422,
                    })
                    return base
                old = device['state'].get('state', 'off')
                device['state']['state'] = target
                if old != target:
                    self.append_event(device_id, 'state_changed', {
                        'from': old,
                        'to': target,
                        'source': payload.get('source') or 'unknown',
                    })
                base.update({
                    'execution_status': 'done',
                    'actual_state': target,
                    'actual_value': target,
                    'latency_ms': int((time.time() - started) * 1000),
                })
                return base
            base.update({
                'business_status': 'unsupported_action',
                'reason': 'unsupported_action',
                'actual_state': device['state'].get('state'),
                'error_code': 400,
            })
            return base

    def events_since(self, since_seq):
        with self.lock:
            return {'events': [dict(item) for item in self.events if item['seq'] > since_seq]}


class MockEsp32Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, server_address, controller=None):
        self.controller = controller or MockDeviceController()
        ThreadingHTTPServer.__init__(self, server_address, MockRequestHandler)


class MockRequestHandler(BaseHTTPRequestHandler):
    server_version = 'MockEsp32Dop/0.1'

    def log_message(self, fmt, *args):
        return

    def _send_json(self, status, obj):
        body = json.dumps(obj, ensure_ascii=False, sort_keys=True).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        try:
            length = int(self.headers.get('Content-Length') or '0')
        except ValueError:
            length = 0
        raw = self.rfile.read(length) if length else b'{}'
        try:
            return json.loads(raw.decode('utf-8'))
        except Exception:
            return None

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        controller = self.server.controller
        if path == '/dop/v1/controller':
            self._send_json(200, {
                'controller_id': controller.controller_id,
                'controller_type': 'esp32s3',
                'fw_version': '0.1.0-mock',
                'protocol': 'dop_http_json_v1',
                'devices': sorted(controller.devices.keys()),
            })
            return
        if path == '/dop/v1/events':
            query = parse_qs(parsed.query)
            try:
                since_seq = int((query.get('since_seq') or ['0'])[0])
            except ValueError:
                since_seq = 0
            self._send_json(200, controller.events_since(since_seq))
            return
        parts = path.strip('/').split('/')
        if len(parts) == 4 and parts[0] == 'dop' and parts[1] == 'v1' and parts[2] == 'devices':
            self._send_json(404, {'error': 'missing_device_id'})
            return
        if len(parts) == 5 and parts[0] == 'dop' and parts[1] == 'v1' and parts[2] == 'devices':
            device_id = unquote(parts[3])
            resource = parts[4]
            if resource == 'descriptor':
                data = controller.descriptor(device_id)
                self._send_json(200 if data else 404, data or {'error': 'unknown_device'})
                return
            if resource == 'state':
                data = controller.state(device_id)
                self._send_json(200 if data else 404, data or {'error': 'unknown_device'})
                return
        self._send_json(404, {'error': 'not_found', 'path': path})

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != '/dop/v1/command':
            self._send_json(404, {'error': 'not_found', 'path': parsed.path})
            return
        payload = self._read_json()
        if payload is None:
            self._send_json(400, {
                'protocol_status': 'bad_json',
                'business_status': 'invalid_format',
                'execution_status': 'not_executed',
                'error_code': 400,
            })
            return
        self._send_json(200, self.server.controller.command(payload))


def start_mock_server(host='127.0.0.1', port=18080):
    server = MockEsp32Server((host, port))
    thread = threading.Thread(target=server.serve_forever)
    thread.daemon = True
    thread.start()
    return server, thread


def main(argv):
    host = '0.0.0.0'
    port = 18080
    if len(argv) > 1:
        port = int(argv[1])
    if len(argv) > 2:
        host = argv[2]
    server, thread = start_mock_server(host=host, port=port)
    print('mock esp32-s3 dop server listening on %s:%d' % (host, server.server_address[1]))
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
    return 0


if __name__ == '__main__':
    import sys
    raise SystemExit(main(sys.argv))
