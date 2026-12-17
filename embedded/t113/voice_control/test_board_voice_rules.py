#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import json
import os
import sys

sys.path.insert(0, '/opt')
from home_voice_rules import HomeVoiceRuleEngine

TESTS = [
    ('他开客厅灯', 'turn_on', 'living_room_light'),
    ('打开客客客厅灯', 'turn_on', 'living_room_light'),
    ('管壁客厅灯', 'turn_off', 'living_room_light'),
    ('关壁客厅灯', 'turn_off', 'living_room_light'),
    ('关闭客厅灯', 'turn_off', 'living_room_light'),
]

failures = []
for index, (text, expected_action, expected_device) in enumerate(TESTS):
    state_path = '/tmp/test-home-state-%d.json' % index
    events_path = '/tmp/test-home-events.jsonl'
    for path in (state_path, events_path):
        try:
            os.unlink(path)
        except OSError:
            pass
    engine = HomeVoiceRuleEngine(state_path=state_path, events_path=events_path, device_hook='/opt/device-action-missing.sh')
    result = engine.process(text)
    row = {
        'input': text,
        'status': result.get('status'),
        'device': result.get('device'),
        'action': result.get('action'),
        'executed': result.get('executed'),
        'plan': result.get('plan'),
        'normalized': result.get('normalized_text'),
    }
    print(json.dumps(row, ensure_ascii=False, sort_keys=True))
    if result.get('action') != expected_action or result.get('device') != expected_device or not result.get('executed'):
        failures.append(row)

fallback = HomeVoiceRuleEngine(state_path='/tmp/test-home-state-open.json', events_path='/tmp/test-home-events.jsonl', device_hook='/opt/device-action-missing.sh')
open_result = fallback.process('你好今天天气怎么样')
print(json.dumps({
    'input': '你好今天天气怎么样',
    'status': open_result.get('status'),
    'executed': open_result.get('executed'),
    'response': open_result.get('response_text', '')[:80],
}, ensure_ascii=False, sort_keys=True))

print('voice-rule-test-failures=%d' % len(failures))
raise SystemExit(1 if failures else 0)
