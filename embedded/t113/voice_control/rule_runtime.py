#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Rule runtime phase 1: evaluation loop + edge detection + honest execution.

Design contract (docs/rule-runtime-design-2026-12-19.md):
- edge triggering, never level: a rule fires once when its condition crosses
  from false to true; merely staying dark never re-fires;
- restart-safe: per-rule last evaluation persists; on restart the first cycle
  initializes the baseline without firing, so a condition already true at boot
  does not produce a spurious fire;
- execution reuses HomeVoiceRuleEngine._execute_command - the same planner /
  executor / verification path as voice commands, so honesty is shared;
- audit is append-only JSONL; a fire is recorded with its execution outcome,
  never silently dropped.
"""
from __future__ import print_function

import glob
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

RULES_PATH = os.environ.get('HOME_VOICE_RULES', '/opt/home-rules-saved.json')
AUDIT_PATH = os.environ.get('RULE_FIRES_PATH', '/tmp/rule-fires.jsonl')
EVAL_STATE_PATH = os.environ.get('RULE_EVAL_STATE', '/tmp/rule-eval-state.json')
INTERVAL = float(os.environ.get('RULE_RUNTIME_INTERVAL', '15'))

# trigger id -> sensor binding. 黑暗/天亮 bind to the device-side derived
# boolean, which already carries hysteresis (DOP 7.5.1); host-side raw-lux
# thresholds remain a valid later addition.
DEFAULT_TRIGGERS = {
    'dark': {'device': 'light_sensor_01', 'property': 'dark', 'equals': True},
    'bright': {'device': 'light_sensor_01', 'property': 'dark', 'equals': False},
}


VOICE_FB_DIR = os.environ.get('VOICE_FB_DIR', '/opt/voicefb')
PLAYBACK_USBID = os.environ.get('ASR_PLAYBACK_USBID', '1b3f:2008').lower()


def find_usb_audio_card(target_usbid):
    target_usbid = target_usbid.lower()
    for usbid_path in sorted(glob.glob('/proc/asound/card[0-9]*/usbid')):
        try:
            with open(usbid_path, 'r') as fh:
                if fh.read().strip().lower() == target_usbid:
                    return usbid_path.split('card')[1].split('/')[0]
        except Exception:
            continue
    return None


def playback_device():
    # the board's default ALSA route is broken ("Unknown field slave"), the
    # playback card must be addressed explicitly - and by USB id, because card
    # numbers float when USB devices re-enumerate
    card = find_usb_audio_card(PLAYBACK_USBID)
    return 'plughw:%s,0' % (card or '1')


def play_fire_feedback(record):
    """Audible confirmation of an automatic fire. The clips carry no wake word,
    so even when the mic hears them no command can form; without this the whole
    fire is invisible to the user standing in the room."""
    status = record.get('status')
    device = record.get('device')
    action = record.get('action')
    name = None
    if status == 'executed' and device and action in ('turn_on', 'turn_off'):
        name = '%s_%s' % (device, 'on' if action == 'turn_on' else 'off')
    elif status == 'execution_failed':
        name = 'exec_failed'
    if not name:
        return
    path = os.path.join(VOICE_FB_DIR, name + '.wav')
    if not os.path.isfile(path):
        return
    try:
        subprocess.Popen(['aplay', '-q', '-D', playback_device(), path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def load_json(path, default):
    try:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    except Exception:
        return default


def append_jsonl(path, row):
    try:
        with open(path, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n')
    except Exception:
        pass


class RuleRuntime(object):
    def __init__(self, engine, adapter, rules_path=RULES_PATH, audit_path=AUDIT_PATH,
                 eval_state_path=EVAL_STATE_PATH, triggers=None):
        self.engine = engine
        self.adapter = adapter
        self.rules_path = rules_path
        self.audit_path = audit_path
        self.eval_state_path = eval_state_path
        self.triggers = triggers or dict(DEFAULT_TRIGGERS)
        self.eval_state = load_json(eval_state_path, {})

    def save_eval_state(self):
        try:
            with open(self.eval_state_path, 'w', encoding='utf-8') as fh:
                fh.write(json.dumps(self.eval_state, ensure_ascii=False))
        except Exception:
            pass

    def poll_condition(self, trigger_id):
        """Current truth value of a trigger condition, or None when the sensor
        evidence is unavailable (offline/unknown device/error)."""
        cfg = self.triggers.get(trigger_id)
        if not cfg:
            return None
        data = self.adapter.state(cfg['device'])
        if not isinstance(data, dict) or data.get('error'):
            return None
        props = data.get('properties') or {}
        value = props.get(cfg['property'])
        if value is None:
            return None
        return bool(value) == bool(cfg['equals'])

    def cycle(self):
        """One evaluation pass. Returns list of fire records (possibly empty)."""
        rules = load_json(self.rules_path, []) or []
        fires = []
        dirty = False
        for index, rule in enumerate(rules):
            trigger_id = ((rule.get('when') or {}).get('id')) or rule.get('trigger')
            if not trigger_id:
                continue
            key = '%d:%s' % (index, trigger_id)
            current = self.poll_condition(trigger_id)
            previous = self.eval_state.get(key)
            if current is not None:
                self.eval_state[key] = current
                dirty = True
            if current is None or previous is None:
                # sensor offline or first sight of this rule: establish the
                # baseline silently, never fire on uncertainty
                continue
            if current and not previous:
                fires.append(self.fire(rule, trigger_id))
        if dirty:
            self.save_eval_state()
        return fires

    def fire(self, rule, trigger_id):
        device = (rule.get('then') or {}).get('device') or rule.get('device')
        action = (rule.get('then') or {}).get('action') or rule.get('action')
        record = {
            'ts': time.time(),
            'trigger': trigger_id,
            'device': device,
            'action': action,
            'rule': {k: rule.get(k) for k in ('trigger_name', 'device_name', 'action_name') if rule.get(k)},
        }
        if not device or not action:
            record['status'] = 'rule_incomplete'
            append_jsonl(self.audit_path, record)
            return record
        try:
            result = self.engine._execute_command(device, action,
                                                  'rule:%s' % trigger_id, 'rule:%s' % trigger_id)
            record['status'] = result.get('status')
            record['executed'] = bool(result.get('executed'))
        except Exception as exc:
            record['status'] = 'runtime_error'
            record['detail'] = str(exc)
        append_jsonl(self.audit_path, record)
        play_fire_feedback(record)
        return record

    def run_forever(self, interval=INTERVAL):
        print('rule-runtime started interval=%.1fs rules=%s' % (interval, self.rules_path), flush=True)
        while True:
            try:
                fires = self.cycle()
                for fire in fires:
                    print('fire %s -> %s %s: %s' % (fire.get('trigger'), fire.get('device'),
                                                    fire.get('action'), fire.get('status')), flush=True)
            except Exception as exc:
                print('cycle-error: %s' % exc, file=sys.stderr, flush=True)
            time.sleep(interval)


def main(argv):
    from home_voice_rules import HomeVoiceRuleEngine
    from device_adapter_dop import DopHttpDeviceAdapter
    engine = HomeVoiceRuleEngine()
    adapter = DopHttpDeviceAdapter()
    runtime = RuleRuntime(engine, adapter)
    runtime.run_forever()
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
