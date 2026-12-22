#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import json
import os
import sys
import tempfile

# isolate the clarification-dialogue state file: one test deliberately triggers
# device_confirm_required, which would otherwise intercept later inputs as replies
os.environ.setdefault('HOME_VOICE_CLARIFY', os.path.join(tempfile.mkdtemp(), 'test-clarify.json'))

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
    for path in (state_path, events_path, os.environ['HOME_VOICE_CLARIFY']):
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
_fallback_process = fallback.process
def _fresh_process(text, _p=_fallback_process):
    try:
        os.unlink(os.environ['HOME_VOICE_CLARIFY'])
    except OSError:
        pass
    return _p(text)
fallback.process = _fresh_process

wake_result = fallback.process('小律小律打开客厅灯')
print(json.dumps({
    'input': '小律小律打开客厅灯',
    'status': wake_result.get('status'),
    'action': wake_result.get('action'),
    'device': wake_result.get('device'),
    'wake_word': wake_result.get('wake_word'),
    'executed': wake_result.get('executed'),
}, ensure_ascii=False, sort_keys=True))
if wake_result.get('action') != 'turn_on' or wake_result.get('device') != 'living_room_light' or not wake_result.get('wake_word'):
    failures.append({'input': '小律小律打开客厅灯', 'status': wake_result.get('status')})

english_wake_result = fallback.process('Hey Ruley 打开客厅灯')
print(json.dumps({
    'input': 'Hey Ruley 打开客厅灯',
    'status': english_wake_result.get('status'),
    'action': english_wake_result.get('action'),
    'device': english_wake_result.get('device'),
    'wake_word': english_wake_result.get('wake_word'),
}, ensure_ascii=False, sort_keys=True))
if english_wake_result.get('action') != 'turn_on' or english_wake_result.get('device') != 'living_room_light' or not (english_wake_result.get('wake_word') or {}).get('canonical'):
    failures.append({'input': 'Hey Ruley 打开客厅灯', 'status': english_wake_result.get('status')})

english_alias_result = fallback.process('hey truly 打开客厅灯')
print(json.dumps({
    'input': 'hey truly 打开客厅灯',
    'status': english_alias_result.get('status'),
    'action': english_alias_result.get('action'),
    'device': english_alias_result.get('device'),
    'wake_word': english_alias_result.get('wake_word'),
}, ensure_ascii=False, sort_keys=True))
if english_alias_result.get('action') != 'turn_on' or english_alias_result.get('device') != 'living_room_light' or (english_alias_result.get('wake_word') or {}).get('canonical') is not False:
    failures.append({'input': 'hey truly 打开客厅灯', 'status': english_alias_result.get('status')})

for state_path in ('/tmp/test-home-state-rule.json',):
    try:
        os.unlink(state_path)
    except OSError:
        pass
rule_engine = HomeVoiceRuleEngine(state_path='/tmp/test-home-state-rule.json', events_path='/tmp/test-home-events.jsonl', device_hook='/opt/device-action-missing.sh')
rule_result = rule_engine.process('小律小律天黑打开客厅灯')
candidate = rule_result.get('rule_candidate') or {}
print(json.dumps({
    'input': '小律小律天黑打开客厅灯',
    'status': rule_result.get('status'),
    'trigger': candidate.get('trigger'),
    'action': candidate.get('action'),
    'device': candidate.get('device'),
    'executed': rule_result.get('executed'),
    'response': rule_result.get('response_text', '')[:100],
}, ensure_ascii=False, sort_keys=True))
if rule_result.get('status') != 'rule_candidate' or candidate.get('trigger') != 'dark' or candidate.get('action') != 'turn_on' or candidate.get('device') != 'living_room_light' or rule_result.get('executed'):
    failures.append({'input': '小律小律天黑打开客厅灯', 'status': rule_result.get('status')})

asr_error_rule_result = rule_engine.process('小丽小丽天来打开客厅灯')
asr_error_candidate = asr_error_rule_result.get('rule_candidate') or {}
print(json.dumps({
    'input': '小丽小丽天来打开客厅灯',
    'status': asr_error_rule_result.get('status'),
    'trigger': asr_error_candidate.get('trigger'),
    'action': asr_error_candidate.get('action'),
    'device': asr_error_candidate.get('device'),
    'wake_word': asr_error_rule_result.get('wake_word'),
    'executed': asr_error_rule_result.get('executed'),
}, ensure_ascii=False, sort_keys=True))
if asr_error_rule_result.get('status') != 'rule_candidate' or asr_error_candidate.get('trigger') != 'dark' or asr_error_candidate.get('action') != 'turn_on' or asr_error_candidate.get('device') != 'living_room_light' or asr_error_rule_result.get('executed'):
    failures.append({'input': '小丽小丽天来打开客厅灯', 'status': asr_error_rule_result.get('status')})

tiantai_rule_result = rule_engine.process('小丽小丽天台打开客厅灯')
tiantai_candidate = tiantai_rule_result.get('rule_candidate') or {}
print(json.dumps({
    'input': '小丽小丽天台打开客厅灯',
    'status': tiantai_rule_result.get('status'),
    'trigger': tiantai_candidate.get('trigger'),
    'action': tiantai_candidate.get('action'),
    'device': tiantai_candidate.get('device'),
    'wake_word': tiantai_rule_result.get('wake_word'),
    'executed': tiantai_rule_result.get('executed'),
}, ensure_ascii=False, sort_keys=True))
if tiantai_rule_result.get('status') != 'rule_candidate' or tiantai_candidate.get('trigger') != 'dark' or tiantai_candidate.get('action') != 'turn_on' or tiantai_candidate.get('device') != 'living_room_light' or tiantai_rule_result.get('executed'):
    failures.append({'input': '小丽小丽天台打开客厅灯', 'status': tiantai_rule_result.get('status')})

query_error_result = fallback.process('客厅等开展吗')
print(json.dumps({
    'input': '客厅等开展吗',
    'status': query_error_result.get('status'),
    'device': query_error_result.get('device'),
    'query': query_error_result.get('query'),
    'executed': query_error_result.get('executed'),
}, ensure_ascii=False, sort_keys=True))
if query_error_result.get('status') != 'query_result' or query_error_result.get('device') != 'living_room_light' or query_error_result.get('executed'):
    failures.append({'input': '客厅等开展吗', 'status': query_error_result.get('status')})

unclear_query_result = fallback.process('客厅灯开什么')
print(json.dumps({
    'input': '客厅灯开什么',
    'status': unclear_query_result.get('status'),
    'executed': unclear_query_result.get('executed'),
}, ensure_ascii=False, sort_keys=True))
if unclear_query_result.get('status') != 'unclear_query' or unclear_query_result.get('executed'):
    failures.append({'input': '客厅灯开什么', 'status': unclear_query_result.get('status')})

unknown_prefix_result = fallback.process('天没打开客厅')
print(json.dumps({
    'input': '天没打开客厅',
    'status': unknown_prefix_result.get('status'),
    'unknown_prefix': unknown_prefix_result.get('unknown_prefix'),
    'executed': unknown_prefix_result.get('executed'),
}, ensure_ascii=False, sort_keys=True))
if unknown_prefix_result.get('status') != 'unclear_command_prefix' or unknown_prefix_result.get('executed'):
    failures.append({'input': '天没打开客厅', 'status': unknown_prefix_result.get('status')})

device_first_result = fallback.process('客厅灯关闭')
print(json.dumps({
    'input': '客厅灯关闭',
    'status': device_first_result.get('status'),
    'action': device_first_result.get('action'),
    'executed': device_first_result.get('executed'),
}, ensure_ascii=False, sort_keys=True))
if device_first_result.get('action') != 'turn_off' or device_first_result.get('status') == 'unclear_command_prefix':
    failures.append({'input': '客厅灯关闭', 'status': device_first_result.get('status')})

for vocab_input, vocab_device in (
    ('打开客厅风扇', 'living_room_fan'),
    ('关闭风扇', 'living_room_fan'),
    ('打开入户门', 'front_door'),
    ('打开卧室窗', 'bedroom_window'),
):
    vocab_result = fallback.process(vocab_input)
    print(json.dumps({
        'input': vocab_input,
        'status': vocab_result.get('status'),
        'device': vocab_result.get('device'),
        'executed': vocab_result.get('executed'),
    }, ensure_ascii=False, sort_keys=True))
    if vocab_result.get('device') != vocab_device or vocab_result.get('status') in ('device_confirm_required', 'incomplete_command'):
        failures.append({'input': vocab_input, 'status': vocab_result.get('status')})

# phonetic-aware expectations: 铃 (ling) is far from 灯 (deng) in pinyin space,
# so it stays fuzzy and must hit the confirmation gate; 登 is a toneless-exact
# homophone of 灯 — the user certainly *said* 灯 and ASR misspelled it, so the
# pinyin-normalized layer treats it as an exact match and executes directly.
for fuzzy_input, expected_status, expected_executed in (
        ('打开客厅铃', 'device_confirm_required', False),
        ('打开客厅登', 'executed', True)):
    fuzzy_result = fallback.process(fuzzy_input)
    print(json.dumps({
        'input': fuzzy_input,
        'status': fuzzy_result.get('status'),
        'executed': fuzzy_result.get('executed'),
    }, ensure_ascii=False, sort_keys=True))
    if fuzzy_result.get('status') != expected_status or fuzzy_result.get('executed') != expected_executed:
        failures.append({'input': fuzzy_input, 'status': fuzzy_result.get('status')})

open_result = fallback.process('你好今天天气怎么样')
print(json.dumps({
    'input': '你好今天天气怎么样',
    'status': open_result.get('status'),
    'executed': open_result.get('executed'),
    'response': open_result.get('response_text', '')[:80],
}, ensure_ascii=False, sort_keys=True))

print('voice-rule-test-failures=%d' % len(failures))
raise SystemExit(1 if failures else 0)
