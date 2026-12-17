#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Voice-command adapter for the ruleintel action layer.

The adapter is deliberately conservative: exact action aliases control actuation,
while device names may use bounded one-edit fuzzy matching for common ASR errors.
Unmatched input is passed to RuleIntelligenceSystem so the clean-room rule system
still sees open dialogue input instead of being bypassed.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time

RULEINTEL_PATH = os.environ.get('RULEINTEL_PATH', '/opt/ruleintel')
if RULEINTEL_PATH not in sys.path:
    sys.path.insert(0, RULEINTEL_PATH)

from ruleintel.action import Condition, Effect, Executor, Planner, StepRule, Verification  # noqa: E402

try:
    from ruleintel.system import RuleIntelligenceSystem  # noqa: E402
except Exception:
    RuleIntelligenceSystem = None

DEFAULT_CONFIG = {
    'devices': {
        'living_room_light': {
            'name': '客厅灯',
            'type': 'light',
            'aliases': ['客厅灯', '客厅的灯', '客厅灯光', '客厅电灯', '客厅丁'],
        },
        'bedroom_light': {
            'name': '卧室灯',
            'type': 'light',
            'aliases': ['卧室灯', '卧室的灯', '房间灯', '卧室灯光'],
        },
        'kitchen_light': {
            'name': '厨房灯',
            'type': 'light',
            'aliases': ['厨房灯', '厨房的灯', '厨房灯光'],
        },
        'bathroom_light': {
            'name': '卫生间灯',
            'type': 'light',
            'aliases': ['卫生间灯', '卫生间的灯', '厕所灯', '洗手间灯'],
        },
    },
    'actions': {
        'turn_on': {
            'name': '打开',
            'value': True,
            'aliases': ['打开', '开启', '开灯', '开一下', '他开', '大开', '开'],
        },
        'turn_off': {
            'name': '关闭',
            'value': False,
            'aliases': ['关闭', '关掉', '关上', '关灯', '关壁', '管壁', '管闭', '关'],
        },
    },
}

PUNCT_RE = re.compile(r'[\s\u3000，。！？；：、,.!?;:"“”‘’\'\[\]（）()<>《》]+')
CONFIG_PATH = os.environ.get('HOME_VOICE_CONFIG', '/opt/home_voice_rules.json')
STATE_PATH = os.environ.get('HOME_VOICE_STATE', '/tmp/home-device-state.json')
EVENTS_PATH = os.environ.get('HOME_VOICE_EVENTS', '/tmp/home-actions.jsonl')
DEVICE_HOOK = os.environ.get('DEVICE_ACTION_HOOK', '/opt/device-action.sh')


def collapse_repeats(text):
    # ASR sometimes duplicates a syllable: 客客客厅灯 -> 客厅灯.
    return re.sub(r'(.)\1{2,}', r'\1', text)


def normalize_text(text):
    compact = PUNCT_RE.sub('', text.strip())
    return collapse_repeats(compact)


def edit_distance(a, b, maximum=1):
    if abs(len(a) - len(b)) > maximum:
        return maximum + 1
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        row_min = i
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            value = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            current.append(value)
            row_min = min(row_min, value)
        if row_min > maximum:
            return maximum + 1
        previous = current
    return previous[-1]


def best_exact_alias(text, aliases):
    matches = []
    for alias in aliases:
        pos = text.find(alias)
        if pos >= 0:
            matches.append((pos, len(alias), alias))
    if not matches:
        return None
    matches.sort(key=lambda item: (-item[1], item[0], item[2]))
    pos, length, alias = matches[0]
    return {'pos': pos, 'len': length, 'alias': alias, 'distance': 0, 'fuzzy': False}


def best_fuzzy_alias(text, aliases):
    best = None
    for alias in aliases:
        if len(alias) < 3:
            continue
        sizes = sorted(set((len(alias) - 1, len(alias), len(alias) + 1)))
        for size in sizes:
            if size <= 1 or len(text) < size:
                continue
            for pos in range(0, len(text) - size + 1):
                piece = text[pos:pos + size]
                distance = edit_distance(piece, alias, 1)
                if distance > 1:
                    continue
                item = {'pos': pos, 'len': size, 'alias': alias, 'distance': distance, 'fuzzy': distance > 0}
                if best is None or (distance, pos, -size) < (best['distance'], best['pos'], -best['len']):
                    best = item
    return best


def best_device_match(text, devices):
    matches = []
    for device_id, cfg in devices.items():
        aliases = list(cfg.get('aliases') or [])
        if cfg.get('name') and cfg['name'] not in aliases:
            aliases.append(cfg['name'])
        match = best_exact_alias(text, aliases) or best_fuzzy_alias(text, aliases)
        if match:
            item = dict(match)
            item['device'] = device_id
            matches.append(item)
    if not matches:
        return None, []
    exact = [m for m in matches if m['distance'] == 0]
    candidates = exact if exact else matches
    candidates.sort(key=lambda m: (m['pos'], m['distance'], -m['len'], m['device']))
    best = candidates[0]
    same_span = [m for m in candidates if m['pos'] == best['pos'] and m['len'] == best['len']]
    other_devices = sorted(set(m['device'] for m in same_span))
    if len(other_devices) > 1:
        return {'conflict': True, 'candidates': other_devices}, matches
    # A second clearly different device elsewhere in the sentence is ambiguous.
    remaining = [m for m in candidates if m['device'] != best['device']]
    if remaining:
        return {'conflict': True, 'candidates': sorted(set([best['device']] + [m['device'] for m in remaining]))}, matches
    return best, matches


def best_action_match(text, actions):
    matches = []
    for action_id, cfg in actions.items():
        aliases = list(cfg.get('aliases') or [])
        if cfg.get('name') and cfg['name'] not in aliases:
            aliases.append(cfg['name'])
        match = best_exact_alias(text, aliases)
        if match:
            item = dict(match)
            item['action'] = action_id
            matches.append(item)
    if not matches:
        return None, []
    matches.sort(key=lambda m: (m['pos'], -m['len'], m['action']))
    best = matches[0]
    others = [m for m in matches if m['action'] != best['action']]
    if others:
        return {'conflict': True, 'candidates': sorted(set([best['action']] + [m['action'] for m in others]))}, matches
    return best, matches


def load_config(path):
    config = json.loads(json.dumps(DEFAULT_CONFIG, ensure_ascii=False))
    try:
        with open(path, 'r', encoding='utf-8') as f:
            user_config = json.load(f)
        for section in ('devices', 'actions'):
            for key, value in (user_config.get(section) or {}).items():
                base = config[section].get(key, {})
                base.update(value)
                config[section][key] = base
    except FileNotFoundError:
        pass
    except Exception as exc:
        print('config-error: %s' % exc, file=sys.stderr)
    return config


def read_json_file(path, default):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def atomic_write_json(path, value):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(value, f, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, path)


class HomeVoiceRuleEngine(object):
    def __init__(self, config_path=CONFIG_PATH, state_path=STATE_PATH, events_path=EVENTS_PATH, device_hook=DEVICE_HOOK):
        self.config_path = config_path
        self.state_path = state_path
        self.events_path = events_path
        self.device_hook = device_hook
        self.config = load_config(config_path)
        self.state = read_json_file(state_path, {})
        self.current_text = ''
        self.current_normalized = ''
        self.rules = self._build_rules()
        self.planner = Planner(self.rules)
        self.executor = Executor(self.planner)
        self.system = RuleIntelligenceSystem() if RuleIntelligenceSystem is not None else None

    @staticmethod
    def state_key(device_id):
        return 'home.%s.on' % device_id

    def _build_rules(self):
        rules = []
        for device_id, device in self.config['devices'].items():
            key = self.state_key(device_id)
            for action_id, action in self.config['actions'].items():
                value = bool(action.get('value'))
                rules.append(StepRule(
                    'home.%s.%s.v1' % (device_id, action_id),
                    preconditions=[],
                    effects=[Effect(key, value)],
                    verifications=[Verification(key, value)],
                    contraindications=[Condition('system.lockout', 'eq', True)],
                    specialist=True,
                    action=self._make_action(device_id, action_id, value),
                ))
        return rules

    def _make_action(self, device_id, action_id, value):
        key = self.state_key(device_id)

        def perform(state, effects):
            hook_ok, hook_mode, hook_detail = self._invoke_device_hook(device_id, action_id, value)
            if hook_ok:
                for effect in effects:
                    state[effect.key] = effect.value
            self._append_event({
                'ts': time.time(),
                'kind': 'device_action',
                'device': device_id,
                'action': action_id,
                'value': value,
                'hook_mode': hook_mode,
                'hook_ok': hook_ok,
                'hook_detail': hook_detail,
                'raw_text': self.current_text,
                'normalized_text': self.current_normalized,
            })

        return perform

    def _invoke_device_hook(self, device_id, action_id, value):
        hook = self.device_hook
        if not (hook and os.path.isfile(hook) and os.access(hook, os.X_OK)):
            return True, 'simulated', 'device hook not installed; state transition logged only'
        try:
            cp = subprocess.run(
                [hook, action_id, device_id, '1' if value else '0', self.current_text],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=10,
            )
            detail = (cp.stdout + cp.stderr).decode('utf-8', 'replace').strip()[-300:]
            if cp.returncode == 0:
                return True, 'external', detail or 'exit 0'
            return False, 'external', 'exit %s %s' % (cp.returncode, detail)
        except Exception as exc:
            return False, 'external', str(exc)

    def _append_event(self, event):
        try:
            with open(self.events_path, 'a', encoding='utf-8') as f:
                f.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + '\n')
        except Exception as exc:
            print('event-write-error: %s' % exc, file=sys.stderr)

    def _save_state(self):
        try:
            atomic_write_json(self.state_path, self.state)
        except Exception as exc:
            print('state-write-error: %s' % exc, file=sys.stderr)

    def _execute_command(self, device_id, action_id, raw, normalized):
        action = self.config['actions'][action_id]
        key = self.state_key(device_id)
        desired = bool(action.get('value'))
        goal = Condition(key, 'eq', desired)
        plan = self.planner.plan(self.state, [goal])
        base = {
            'ts': time.time(),
            'raw_text': raw,
            'normalized_text': normalized,
            'device': device_id,
            'device_name': self.config['devices'][device_id].get('name', device_id),
            'action': action_id,
            'action_name': action.get('name', action_id),
            'desired_value': desired,
        }
        if plan is None:
            base.update({'status': 'no_plan', 'executed': False})
            return base
        if not plan:
            base.update({'status': 'already_in_state', 'executed': False, 'plan': []})
            return base

        self.current_text = raw
        self.current_normalized = normalized
        try:
            result = self.executor.execute_plan(self.state, plan)
        finally:
            self.current_text = ''
            self.current_normalized = ''
        if result.ok:
            self._save_state()
        base.update({
            'status': 'executed' if result.ok else 'execution_failed',
            'executed': result.ok,
            'plan': [step.rule_id for step in plan],
            'executed_rules': result.executed,
            'failures': [
                {'step': failure.step_id, 'stage': failure.stage, 'conditions': failure.failed_conditions}
                for failure in result.failures
            ],
        })
        return base

    def process(self, text):
        raw = (text or '').strip()
        normalized = normalize_text(raw)
        result = {
            'ts': time.time(),
            'raw_text': raw,
            'normalized_text': normalized,
            'engine': 'ruleintel-action-layer',
        }
        if not normalized:
            result.update({'status': 'empty', 'executed': False})
            return result

        device, device_matches = best_device_match(normalized, self.config['devices'])
        action, action_matches = best_action_match(normalized, self.config['actions'])
        if device and device.get('conflict'):
            result.update({'status': 'device_conflict', 'candidates': device['candidates'], 'executed': False})
            return result
        if action and action.get('conflict'):
            result.update({'status': 'action_conflict', 'candidates': action['candidates'], 'executed': False})
            return result

        if device and action:
            command = self._execute_command(device['device'], action['action'], raw, normalized)
            command['engine'] = 'ruleintel-action-layer'
            command['device_match'] = device
            command['action_match'] = action
            return command

        missing = []
        if device and not action:
            missing.append('action')
        if action and not device:
            missing.append('device')
        if missing:
            result.update({'status': 'incomplete_command', 'missing': missing, 'executed': False})
            if device:
                result['device'] = device['device']
            if action:
                result['action'] = action['action']
            return result

        if self.system is None:
            result.update({'status': 'unmatched', 'executed': False})
            return result
        try:
            response = self.system.ask(raw)
            result.update({
                'status': 'ruleintel_' + response.status.value,
                'executed': False,
                'response_text': response.render(),
                'response_reason': response.reason,
            })
        except Exception as exc:
            result.update({'status': 'ruleintel_error', 'error': str(exc), 'executed': False})
        return result


def main(argv):
    engine = HomeVoiceRuleEngine()
    inputs = argv[1:]
    if not inputs:
        inputs = [line.strip() for line in sys.stdin if line.strip()]
    for text in inputs:
        print(json.dumps(engine.process(text), ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
