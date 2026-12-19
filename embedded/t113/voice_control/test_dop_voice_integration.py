#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Board-side integration test: voice rule engine -> hook -> DOP/HTTP mock device."""
from __future__ import print_function

import json
import os
import sys

sys.path.insert(0, '/opt')

from device_adapter_dop import DopHttpDeviceAdapter  # noqa: E402
from home_voice_rules import HomeVoiceRuleEngine  # noqa: E402

STATE_PATH = '/tmp/test-dop-voice-home-state.json'
EVENTS_PATH = '/tmp/test-dop-voice-home-events.jsonl'
REGISTRY_PATH = os.environ.get('DEVICE_REGISTRY', '/opt/device_registry.json')
HOOK_PATH = os.environ.get('DEVICE_ACTION_HOOK', '/opt/device-action.sh')


def expect(condition, message, failures):
    print(('PASS' if condition else 'FAIL') + ' ' + message)
    if not condition:
        failures.append(message)


def main():
    failures = []
    for path in (STATE_PATH, EVENTS_PATH):
        try:
            os.unlink(path)
        except OSError:
            pass

    adapter = DopHttpDeviceAdapter(registry_path=REGISTRY_PATH)
    reset = adapter.execute_semantic('living_room_light', 'turn_off', value=False, source='test_setup')
    expect(reset.get('success') is True, 'test setup can reset mock light through DOP/HTTP', failures)

    engine = HomeVoiceRuleEngine(state_path=STATE_PATH, events_path=EVENTS_PATH, device_hook=HOOK_PATH)

    on_result = engine.process('打开客厅灯')
    print(json.dumps({'input': '打开客厅灯', 'status': on_result.get('status'), 'executed': on_result.get('executed')}, ensure_ascii=False, sort_keys=True))
    expect(on_result.get('status') == 'executed', 'voice rule engine executes turn_on', failures)
    expect(on_result.get('executed') is True, 'turn_on result is executed=true', failures)
    dop_state = adapter.state('living_room_light')
    expect((dop_state.get('properties') or {}).get('state') == 'on', 'mock device state is on after voice command', failures)

    off_result = engine.process('关闭客厅灯')
    print(json.dumps({'input': '关闭客厅灯', 'status': off_result.get('status'), 'executed': off_result.get('executed')}, ensure_ascii=False, sort_keys=True))
    expect(off_result.get('status') == 'executed', 'voice rule engine executes turn_off', failures)
    expect(off_result.get('executed') is True, 'turn_off result is executed=true', failures)
    dop_state = adapter.state('living_room_light')
    expect((dop_state.get('properties') or {}).get('state') == 'off', 'mock device state is off after voice command', failures)

    query_result = engine.process('客厅灯开着吗')
    print(json.dumps({'input': '客厅灯开着吗', 'status': query_result.get('status'), 'power_on': query_result.get('power_on')}, ensure_ascii=False, sort_keys=True))
    expect(query_result.get('status') == 'query_result', 'power query returns query_result', failures)
    expect(query_result.get('power_on') is False, 'power query reports off state', failures)
    expect(query_result.get('executed') is False, 'power query does not execute a device action', failures)
    dop_state = adapter.state('living_room_light')
    expect((dop_state.get('properties') or {}).get('state') == 'off', 'power query does not accidentally turn light on', failures)

    # Simulate stale local memory: local says on, while the downstream device is really off.
    adapter.execute_semantic('living_room_light', 'turn_off', value=False, source='test_setup')
    with open(STATE_PATH, 'w', encoding='utf-8') as f:
        json.dump({'home.living_room_light.on': True}, f, ensure_ascii=False)
    stale_engine = HomeVoiceRuleEngine(state_path=STATE_PATH, events_path=EVENTS_PATH, device_hook=HOOK_PATH)
    stale_result = stale_engine.process('打开客厅灯')
    print(json.dumps({'input': 'stale-state 打开客厅灯', 'status': stale_result.get('status'), 'corrected': stale_result.get('state_corrected_before_execute')}, ensure_ascii=False, sort_keys=True))
    expect(stale_result.get('status') == 'executed', 'stale local state is corrected and turn_on still executes', failures)
    expect(stale_result.get('state_corrected_before_execute') is True, 'stale-state correction is recorded before execution', failures)
    dop_state = adapter.state('living_room_light')
    expect((dop_state.get('properties') or {}).get('state') == 'on', 'mock device is on after stale-state correction', failures)
    adapter.execute_semantic('living_room_light', 'turn_off', value=False, source='test_cleanup')

    events = adapter.events('esp32s3_sim_01', 0).get('events') or []
    voice_events = [e for e in events if e.get('data', {}).get('source') == 'voice_command']
    expect(len(voice_events) >= 2, 'mock device events preserve voice_command source', failures)

    try:
        with open(EVENTS_PATH, 'r', encoding='utf-8') as f:
            rows = [json.loads(line) for line in f if line.strip()]
    except Exception:
        rows = []
    expect(len(rows) >= 2, 'voice execution audit events are written', failures)
    if rows:
        detail = rows[-1].get('hook_detail') or ''
        expect('protocol_status' in detail and 'business_status' in detail and 'execution_status' in detail, 'audit detail contains three receipt layers', failures)

    print('dop-voice-integration-failures=%d' % len(failures))
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
