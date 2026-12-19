#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import print_function

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from device_adapter_dop import DopHttpDeviceAdapter  # noqa: E402
from mock_esp32_device_server import start_mock_server  # noqa: E402


def write_registry(path, port):
    data = {
        'version': 1,
        'controllers': {
            'esp32s3_sim_01': {
                'controller_type': 'esp32s3',
                'transport': 'wifi',
                'protocol': 'dop_http_json_v1',
                'base_url': 'http://127.0.0.1:%d' % port,
            },
        },
        'devices': {
            'living_room_light': {
                'controller_id': 'esp32s3_sim_01',
                'device_type': 'light',
                'zone_id': 'living_room',
                'display_name': '客厅灯',
                'risk_level': 'low',
            },
            'bedroom_light': {
                'controller_id': 'esp32s3_sim_01',
                'device_type': 'light',
                'zone_id': 'bedroom',
                'display_name': '卧室灯',
                'risk_level': 'low',
            },
            'light_sensor_01': {
                'controller_id': 'esp32s3_sim_01',
                'device_type': 'sensor',
                'zone_id': 'living_room',
                'display_name': '光照传感器',
                'risk_level': 'low',
            },
        },
    }
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)


def expect(condition, message, failures):
    if not condition:
        failures.append(message)
    print(('PASS' if condition else 'FAIL') + ' ' + message)


def main():
    failures = []
    server, thread = start_mock_server(port=0)
    port = server.server_address[1]
    try:
        with tempfile.TemporaryDirectory() as td:
            registry_path = os.path.join(td, 'device_registry.json')
            write_registry(registry_path, port)
            adapter = DopHttpDeviceAdapter(registry_path=registry_path)

            controller = adapter.get_controller('esp32s3_sim_01')
            expect(controller.get('controller_id') == 'esp32s3_sim_01', 'controller endpoint returns controller_id', failures)
            expect('living_room_light' in (controller.get('devices') or []), 'controller exposes simulated devices', failures)

            descriptor = adapter.descriptor('living_room_light')
            expect(descriptor.get('display_name') == '客厅灯', 'descriptor has display_name', failures)
            expect('set_state' in (descriptor.get('functions') or []), 'descriptor declares set_state capability', failures)
            expect(isinstance(descriptor.get('properties'), list), 'descriptor properties are capability names', failures)

            state = adapter.state('living_room_light')
            expect((state.get('properties') or {}).get('state') == 'off', 'state endpoint returns real current value', failures)
            expect('updated_at' in state, 'state endpoint includes updated_at', failures)

            result = adapter.execute_semantic('living_room_light', 'turn_on', value=True, source='voice_command')
            expect(result.get('protocol_status') == 'ok', 'turn_on protocol_status ok', failures)
            expect(result.get('business_status') == 'accepted', 'turn_on business_status accepted', failures)
            expect(result.get('execution_status') == 'done', 'turn_on execution_status done', failures)
            expect(result.get('success') is True, 'turn_on accepted through all three layers', failures)

            state = adapter.state('living_room_light')
            expect((state.get('properties') or {}).get('state') == 'on', 'state changes to on after command', failures)

            events = adapter.events('esp32s3_sim_01', since_seq=0).get('events') or []
            expect(len(events) == 1, 'one state_changed event is emitted', failures)
            if events:
                expect(events[0].get('data', {}).get('source') == 'voice_command', 'state_changed event keeps command source', failures)

            hook = os.path.join(HERE, 'device-action-dop.py')
            env = dict(os.environ)
            env['DEVICE_REGISTRY'] = registry_path
            cp = subprocess.run(
                [sys.executable, hook, 'turn_off', 'living_room_light', '0', '关闭客厅灯'],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                timeout=10,
            )
            expect(cp.returncode == 0, 'device-action-dop hook exits zero for successful turn_off', failures)
            try:
                hook_result = json.loads(cp.stdout.decode('utf-8'))
            except Exception:
                hook_result = {}
            expect(hook_result.get('success') is True, 'hook returns normalized successful receipt', failures)
            state = adapter.state('living_room_light')
            expect((state.get('properties') or {}).get('state') == 'off', 'hook command changes state to off', failures)

            unknown = adapter.execute_semantic('missing_light', 'turn_on', value=True)
            expect(unknown.get('success') is False, 'unknown device is not executed', failures)
            expect(unknown.get('business_status') == 'unknown_device', 'unknown device returns business rejection', failures)

            invalid = adapter.execute_semantic('living_room_light', 'set_state', value='bad-value')
            expect(invalid.get('success') is False, 'invalid target state is not executed', failures)
            expect(invalid.get('business_status') in ('invalid_target_state', 'out_of_range'), 'invalid target state is rejected before/by device', failures)

            unsupported = adapter.execute_semantic('light_sensor_01', 'turn_on', value=True)
            expect(unsupported.get('success') is False, 'sensor does not accept turn_on', failures)
            expect(unsupported.get('business_status') == 'unsupported_action', 'unsupported action is rejected by business layer', failures)

    finally:
        server.shutdown()
        server.server_close()

    print('dop-adapter-test-failures=%d' % len(failures))
    for item in failures:
        print('failure: ' + item)
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
