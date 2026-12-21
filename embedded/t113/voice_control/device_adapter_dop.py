#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Small DOP/HTTP device adapter for the T113 voice box.

The adapter is intentionally stdlib-only because the current board image still
uses an old Python runtime.  It maps semantic voice actions such as turn_on to
structured device commands and validates the three response layers:

- protocol_status: transport/protocol result
- business_status: whether the request is valid for this device
- execution_status: whether the physical/virtual device executed it
"""
from __future__ import print_function

import json
import os
import time
import uuid

try:
    from urllib.error import HTTPError, URLError
    from urllib.parse import quote, urlencode
    from urllib.request import Request, urlopen
except ImportError:  # pragma: no cover - Python 2 is not supported
    raise

DEFAULT_REGISTRY_PATH = os.environ.get('DEVICE_REGISTRY', '/opt/device_registry.json')
DEFAULT_TIMEOUT_MS = 1500

SEMANTIC_ACTIONS = {
    'turn_on': ('set_state', 'on'),
    'turn_off': ('set_state', 'off'),
    'set_state': ('set_state', None),
    'query_status': ('query_status', None),
}

OPEN_CLOSE_TYPES = ('door', 'window', 'curtain', 'gate', 'valve')

EXECUTING_STATES = set(['done', 'executing'])


def load_json_file(path, default):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


class DopHttpDeviceAdapter(object):
    def __init__(self, registry_path=DEFAULT_REGISTRY_PATH, timeout_ms=DEFAULT_TIMEOUT_MS):
        self.registry_path = registry_path
        self.timeout_ms = timeout_ms
        self.registry = load_json_file(registry_path, {'controllers': {}, 'devices': {}})

    def reload(self):
        self.registry = load_json_file(self.registry_path, {'controllers': {}, 'devices': {}})

    def controllers(self):
        return self.registry.get('controllers') or {}

    def devices(self):
        return self.registry.get('devices') or {}

    def device_binding(self, device_id):
        device = self.devices().get(device_id)
        if not device:
            return None, None, 'unknown_device'
        controller_id = device.get('controller_id')
        controller = self.controllers().get(controller_id)
        if not controller:
            return device, None, 'unknown_controller'
        base_url = controller.get('base_url')
        if not base_url:
            return device, controller, 'missing_base_url'
        merged = dict(device)
        merged['controller_id'] = controller_id
        merged['controller'] = controller
        merged['base_url'] = base_url.rstrip('/')
        return merged, controller, None

    def _url(self, binding, path, query=None):
        url = binding['base_url'] + path
        if query:
            url += '?' + urlencode(query)
        return url

    def _request_json(self, method, url, payload=None, timeout_ms=None):
        timeout = float(timeout_ms or self.timeout_ms) / 1000.0
        body = None
        headers = {'Accept': 'application/json'}
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        req = Request(url, data=body, headers=headers, method=method)
        started = time.time()
        try:
            with urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode('utf-8', 'replace')
                return json.loads(raw), None
        except HTTPError as exc:
            try:
                raw = exc.read().decode('utf-8', 'replace')
                data = json.loads(raw)
            except Exception:
                data = {'error': 'http_error', 'status': exc.code}
            return data, {'protocol_status': 'http_error', 'error_code': exc.code, 'detail': str(exc)}
        except URLError as exc:
            reason = getattr(exc, 'reason', exc)
            return None, {'protocol_status': 'unreachable', 'error_code': 1000, 'detail': str(reason)}
        except Exception as exc:
            return None, {'protocol_status': 'error', 'error_code': 1001, 'detail': str(exc)}
        finally:
            _ = started

    def get_controller(self, controller_id):
        controller = self.controllers().get(controller_id)
        if not controller or not controller.get('base_url'):
            return {'error': 'unknown_controller', 'controller_id': controller_id}
        url = controller['base_url'].rstrip('/') + '/dop/v1/controller'
        data, err = self._request_json('GET', url)
        if err:
            return err
        return data or {'error': 'empty_response'}

    def descriptor(self, device_id):
        binding, controller, err = self.device_binding(device_id)
        if err:
            return {'error': err, 'device_id': device_id}
        del controller
        path = '/dop/v1/devices/%s/descriptor' % quote(device_id)
        data, req_err = self._request_json('GET', self._url(binding, path))
        if req_err:
            return req_err
        return data or {'error': 'empty_response'}

    def state(self, device_id):
        binding, controller, err = self.device_binding(device_id)
        if err:
            return {'error': err, 'device_id': device_id}
        del controller
        path = '/dop/v1/devices/%s/state' % quote(device_id)
        data, req_err = self._request_json('GET', self._url(binding, path))
        if req_err:
            return req_err
        return data or {'error': 'empty_response'}

    def events(self, controller_id, since_seq=0):
        controller = self.controllers().get(controller_id)
        if not controller or not controller.get('base_url'):
            return {'error': 'unknown_controller', 'controller_id': controller_id}
        url = controller['base_url'].rstrip('/') + '/dop/v1/events?' + urlencode({'since_seq': since_seq})
        data, err = self._request_json('GET', url)
        if err:
            return err
        return data or {'events': []}

    @staticmethod
    def map_semantic_action(action, value=None, device_type=None):
        if action not in SEMANTIC_ACTIONS:
            return None, None, 'unsupported_action'
        mapped, fixed_target = SEMANTIC_ACTIONS[action]
        if fixed_target is not None:
            if device_type in OPEN_CLOSE_TYPES:
                if fixed_target == 'on':
                    fixed_target = 'open'
                elif fixed_target == 'off':
                    fixed_target = 'closed'
            return mapped, fixed_target, None
        if action == 'set_state':
            if value in (True, '1', 1, 'on', 'true'):
                return mapped, 'on', None
            if value in (False, '0', 0, 'off', 'false'):
                return mapped, 'off', None
            return None, None, 'invalid_target_state'
        return mapped, None, None

    def command(self, device_id, action, value=None, params=None, source='rule_engine'):
        binding, controller, err = self.device_binding(device_id)
        if err:
            return self._local_failure(device_id, action, 'business_status', err, err)
        mapped_action, target_state, map_err = self.map_semantic_action(action, value, device_type=binding.get('device_type') or binding.get('type'))
        if map_err:
            return self._local_failure(device_id, action, 'business_status', map_err, map_err)

        payload = {
            'trace_id': 'cmd_%s' % uuid.uuid4().hex[:16],
            'ts': int(time.time()),
            'controller_id': binding.get('controller_id'),
            'device_id': device_id,
            'device_type': binding.get('device_type') or binding.get('type') or 'unknown',
            'action': mapped_action,
            'target_state': target_state,
            'params': params or {},
            'timeout_ms': self.timeout_ms,
            'source': source,
        }
        del controller
        data, req_err = self._request_json('POST', self._url(binding, '/dop/v1/command'), payload)
        if req_err:
            out = self._local_failure(device_id, mapped_action, 'protocol_status', req_err.get('protocol_status'), req_err.get('detail'))
            out['trace_id'] = payload['trace_id']
            return out
        return self.normalize_receipt(data or {}, payload['trace_id'], device_id, mapped_action)

    def execute_semantic(self, device_id, action, value=None, source='rule_engine'):
        return self.command(device_id, action, value=value, source=source)

    def _local_failure(self, device_id, action, layer, status, detail):
        out = {
            'device_id': device_id,
            'action': action,
            'protocol_status': 'ok',
            'business_status': 'accepted',
            'execution_status': 'not_executed',
            'accepted': False,
            'success': False,
            'detail': detail or status,
        }
        if layer == 'protocol_status':
            out['protocol_status'] = status
            out['business_status'] = 'not_evaluated'
        elif layer == 'business_status':
            out['business_status'] = status
        return out

    @staticmethod
    def normalize_receipt(data, trace_id, device_id, action):
        protocol = data.get('protocol_status') or 'missing'
        business = data.get('business_status') or 'missing'
        execution = data.get('execution_status') or 'missing'
        accepted = protocol == 'ok' and business == 'accepted' and execution in EXECUTING_STATES
        out = dict(data)
        out.update({
            'trace_id': data.get('trace_id') or trace_id,
            'device_id': data.get('device_id') or device_id,
            'action': data.get('action') or action,
            'protocol_status': protocol,
            'business_status': business,
            'execution_status': execution,
            'accepted': accepted,
            'success': accepted,
        })
        return out


def main(argv):
    if len(argv) < 3:
        print('usage: device_adapter_dop.py DEVICE ACTION [VALUE]')
        return 2
    adapter = DopHttpDeviceAdapter()
    result = adapter.execute_semantic(argv[1], argv[2], argv[3] if len(argv) > 3 else None, source='cli')
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result.get('success') else 1


if __name__ == '__main__':
    import sys
    raise SystemExit(main(sys.argv))
