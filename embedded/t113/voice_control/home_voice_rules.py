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
    'assistant': {
        'name': '小律',
        'wake_required': False,
        'wake_words': ['小律小律', '小律同学', 'Hey Ruley'],
        'wake_aliases': ['小丽小丽', '小丽同学', '小绿小绿', '小绿同学', '小路小路', '小吕小吕', '小理小理', 'hey really', 'hey truly', 'hey ruly', 'hey rouly', 'hey ruler', 'hey rulie', 'hey ruli', 'hey rulee', '小弟兄弟', '小月贤弟', '小弟小第', '小第小弟'],
        'allow_custom_wake_word': False,
        'presets': [
            {'name': '小律', 'wake_words': ['小律小律', '小律同学']},
            {'name': 'Ruley', 'wake_words': ['Hey Ruley']},
            {'name': '知微', 'wake_words': ['知微知微', '知微同学']},
            {'name': '小序', 'wake_words': ['小序小序', '小序同学']},
        ],
    },
    'rule_triggers': {
        'dark': {
            'name': '天黑',
            'type': 'event',
            'aliases': ['当天黑时', '天黑以后', '天黑之后', '天黑时', '天黑后', '当天黑', '天黑', '当天来时', '天来以后', '天来之后', '天来时', '天来后', '当天来', '天来', '当天台时', '天台以后', '天台之后', '天台时', '天台后', '当天台', '天台'],
        },
    },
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
        'living_room_fan': {
            'name': '客厅风扇',
            'type': 'fan',
            'aliases': ['客厅风扇', '客厅的风扇', '风扇', '电扇', '客厅电扇', '封丧', '封杀', '封山', '封扇', '客厅封丧', '客厅封杀', '客厅封山', '丰山', '风山', '风沙', '风杀', '风丧', '风善', '丰沙', '丰杀'],
        },
        'front_door': {
            'name': '入户门',
            'type': 'door',
            'aliases': ['入户门', '前门', '大门'],
        },
        'bedroom_window': {
            'name': '卧室窗',
            'type': 'window',
            'aliases': ['卧室窗', '卧室窗户', '卧室的窗户', '卧室窗子', '窗户'],
        },
    },
    'actions': {
        'turn_on': {
            'name': '打开',
            'value': True,
            'aliases': ['打开', '开启', '开灯', '开一下', '他开', '大开', '开门', '开窗', '开'],
        },
        'turn_off': {
            'name': '关闭',
            'value': False,
            'aliases': ['关闭', '关掉', '关上', '关灯', '关壁', '管壁', '管闭', '关门', '关窗', '关'],
        },
    },
    'queries': {
        'query_power': {
            'name': '电源状态查询',
            'aliases': ['开着吗', '开没开', '是不是开着', '是否开着', '关着吗', '关了没', '什么状态', '状态怎么样', '状态'],
        },
    },
}

PUNCT_RE = re.compile(r'[\s\u3000，。！？；：、,.!?;:"“”‘’\'\[\]（）()<>《》]+')
CONFIG_PATH = os.environ.get('HOME_VOICE_CONFIG', '/opt/home_voice_rules.json')
STATE_PATH = os.environ.get('HOME_VOICE_STATE', '/tmp/home-device-state.json')
EVENTS_PATH = os.environ.get('HOME_VOICE_EVENTS', '/tmp/home-actions.jsonl')
DEVICE_HOOK = os.environ.get('DEVICE_ACTION_HOOK', '/opt/device-action.sh')
CLARIFY_PATH = os.environ.get('HOME_VOICE_CLARIFY', '/tmp/home-clarify-state.json')
CLARIFY_TTL = float(os.environ.get('HOME_VOICE_CLARIFY_TTL', '20'))
RULES_PATH = os.environ.get('HOME_VOICE_RULES', '/opt/home-rules-saved.json')


def append_rule(rule, path=RULES_PATH):
    rules = []
    try:
        with open(path, encoding='utf-8') as fh:
            rules = json.load(fh)
    except Exception:
        pass
    rules.append(rule)
    try:
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(json.dumps(rules, ensure_ascii=False, indent=1))
        return True
    except Exception:
        return False


def compact_rule_candidate(candidate):
    """Strip bulky match diagnostics, keep the semantically meaningful rule."""
    keep = {}
    for key in ('trigger', 'trigger_name', 'trigger_type', 'when', 'device', 'device_name',
                'action', 'action_name', 'desired_value', 'then'):
        if key in candidate:
            keep[key] = candidate[key]
    return keep

CLARIFY_YES = ('是', '对', '嗯', '好', '确认', '没错', '是的', '对的', '好的', '要', '保存', '行', '可以')
CLARIFY_NO = ('不', '别', '否', '错', '取消', '算了')


def load_clarify(path=CLARIFY_PATH):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if time.time() - float(data.get('ts') or 0) > CLARIFY_TTL:
            return None
        return data
    except Exception:
        return None


def save_clarify(data, path=CLARIFY_PATH):
    try:
        data = dict(data)
        data['ts'] = time.time()
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, ensure_ascii=False))
    except Exception:
        pass


def clear_clarify(path=CLARIFY_PATH):
    try:
        os.unlink(path)
    except Exception:
        pass


def match_reply_device(reply, candidates, devices_cfg):
    """Resolve a clarification reply to one of the conflict candidates.
    Containment matching in both character and toneless-pinyin space, either
    direction: bare type words (风扇) land inside device names, and misspelled
    replies (风山) land inside pinyin names. Returns device_id or None."""
    if not reply or len(reply) > 12:
        return None
    rpy = pytext(reply)
    scored = []
    for dev in candidates:
        cfg = devices_cfg.get(dev) or {}
        aliases = list(cfg.get('aliases') or [])
        if cfg.get('name') and cfg['name'] not in aliases:
            aliases.append(cfg['name'])
        best = 0
        for alias in aliases:
            if len(alias) < 2:
                continue
            if reply in alias or (len(reply) >= 2 and alias in reply):
                best = max(best, 100 + min(len(reply), len(alias)))
                continue
            apy = pytext(alias)
            if rpy and (rpy in apy or (len(rpy) >= 4 and apy in rpy)):
                best = max(best, 50 + min(len(rpy), len(apy)))
        if best:
            scored.append((best, dev))
    if not scored:
        return None
    scored.sort(reverse=True)
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        return None
    return scored[0][1]


def reply_is_yes(reply):
    # check NO first: 不对/不是 contain affirmative chars as substrings
    for word in CLARIFY_NO:
        if word in reply:
            return False
    for word in CLARIFY_YES:
        if word in reply:
            return True
    return None


def collapse_repeats(text):
    # ASR sometimes duplicates a syllable: 客客客厅灯 -> 客厅灯.
    return re.sub(r'(.)\1{2,}', r'\1', text)


def normalize_text(text):
    compact = PUNCT_RE.sub('', text.strip()).lower()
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


_PY_READY = [None]
_SYL_CACHE = {}


def _py_init():
    if _PY_READY[0] is None:
        try:
            for extra in ('/opt/pypinyin-pkg',):
                if extra not in sys.path and os.path.isdir(extra):
                    sys.path.insert(0, extra)
            from pypinyin import pinyin, Style  # noqa: F401
            _PY_READY[0] = True
        except Exception:
            _PY_READY[0] = False
    return _PY_READY[0]


def syllables(text):
    """Per-character toneless pinyin syllables, non-CJK chars map to themselves.
    Cached; falls back to the chars themselves when pypinyin is unavailable."""
    cached = _SYL_CACHE.get(text)
    if cached is not None:
        return cached
    if not _py_init():
        _SYL_CACHE[text] = list(text)
        return _SYL_CACHE[text]
    from pypinyin import pinyin, Style
    out = []
    for ch, group in zip(text, pinyin(text, style=Style.NORMAL, errors=lambda x: list(x))):
        out.append(group[0] if group and group[0] else ch)
    _SYL_CACHE[text] = out
    return out


def pytext(text):
    """Joined toneless-pinyin form: phonetic comparison space where ASR
    homophone errors collapse (赏/扇 shang/shan stay close, 灯 deng stays far)."""
    return ''.join(syllables(text))


def best_fuzzy_alias(text, aliases):
    best = None
    for alias in aliases:
        if len(alias) < 3:
            continue
        apy = pytext(alias)
        # allowance scales with alias length: each wrong syllable costs
        # roughly one pinyin letter in near-homophone misrecognitions
        pmax = max(1, len(alias) - 1)
        sizes = sorted(set((len(alias) - 1, len(alias), len(alias) + 1)))
        for size in sizes:
            if size <= 1 or len(text) < size:
                continue
            for pos in range(0, len(text) - size + 1):
                piece = text[pos:pos + size]
                distance = edit_distance(piece, alias, 1)
                pdist = edit_distance(pytext(piece), apy, pmax)
                if distance > 1 and pdist > pmax:
                    continue
                # ranking: phonetic closeness is the truth of ASR errors,
                # exact-homophone (pdist 0) beats character-level luck
                rank = pdist if pdist <= pmax else distance + 2
                item = {'pos': pos, 'len': size, 'alias': alias, 'distance': min(distance, rank),
                        'char_distance': distance, 'pdistance': pdist, 'fuzzy': True}
                if best is None or (item['distance'], pos, -size) < (best['distance'], best['pos'], -best['len']):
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


def is_cjk(text):
    return all(u'一' <= ch <= u'鿿' for ch in text)


def strip_wake_word(text, assistant):
    entries = []
    canonical_forms = [normalize_text(p) for p in assistant.get('wake_words') or []]
    for key in ('wake_words', 'wake_aliases'):
        for phrase in assistant.get(key) or []:
            compact = normalize_text(phrase)
            if compact and compact not in [e[0] for e in entries]:
                entries.append((compact, compact in canonical_forms))
    entries.sort(key=lambda e: len(e[0]), reverse=True)
    # exact prefix match first
    for phrase, canonical in entries:
        if text.startswith(phrase):
            return text[len(phrase):], {'phrase': phrase, 'canonical': canonical, 'fuzzy': False, 'distance': 0}
    # fuzzy prefix match: ASR mangles the wake word in ever-new variations
    # (小律小律 -> 小弟小弟/小叶小林/小绿小律...), so exact aliases are whack-a-mole.
    # CJK phrases only, same-length window, first character must match,
    # distance allowance scales with phrase length.
    fuzzy_max = int(assistant.get('wake_fuzzy_distance') or 2)
    best = None
    for phrase, canonical in entries:
        # fuzz only against canonical wake words: aliases are themselves error
        # variants, and fuzzing around them compounds the error surface (a loose
        # alias match can outrank the correct longer canonical alignment and
        # leave a garbage remainder)
        if not canonical:
            continue
        size = len(phrase)
        if size < 4 or len(text) < size or not is_cjk(phrase):
            continue
        allowance = fuzzy_max if size >= 4 else 1
        # try same-length and +1 windows: ASR sometimes inserts an extra
        # syllable into the wake word (小律小律 -> 小丽是小利)
        for wlen in (size, size + 1):
            if len(text) < wlen:
                continue
            window = text[:wlen]
            if not window or window[0] != phrase[0]:
                continue
            # the wider window absorbs the insertion, so it may carry one
            # more unit of distance budget
            wallow = allowance + (wlen - size)
            dist = edit_distance(window, phrase, maximum=wallow)
            if dist <= wallow and (best is None or dist < best[0] or (dist == best[0] and wlen < best[3])):
                best = (dist, phrase, canonical, wlen)
    if best:
        dist, phrase, canonical, wlen = best
        return text[wlen:], {'phrase': phrase, 'canonical': canonical, 'fuzzy': True, 'distance': dist}
    return text, None


def best_trigger_match(text, triggers):
    matches = []
    for trigger_id, cfg in triggers.items():
        aliases = list(cfg.get('aliases') or [])
        if cfg.get('name') and cfg['name'] not in aliases:
            aliases.append(cfg['name'])
        match = best_exact_alias(text, aliases)
        if match:
            item = dict(match)
            item['trigger'] = trigger_id
            item['trigger_name'] = cfg.get('name', trigger_id)
            item['trigger_type'] = cfg.get('type', 'event')
            matches.append(item)
    if not matches:
        return None, []
    matches.sort(key=lambda m: (m['pos'], -m['len'], m['trigger']))
    return matches[0], matches


def best_query_match(text, queries):
    matches = []
    for query_id, cfg in queries.items():
        aliases = list(cfg.get('aliases') or [])
        if cfg.get('name') and cfg['name'] not in aliases:
            aliases.append(cfg['name'])
        match = best_exact_alias(text, aliases)
        if match:
            item = dict(match)
            item['query'] = query_id
            item['query_name'] = cfg.get('name', query_id)
            matches.append(item)
    if not matches:
        return None, []
    matches.sort(key=lambda m: (m['pos'], -m['len'], m['query']))
    return matches[0], matches


def merge_config(base, override):
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge_config(base[key], value)
        else:
            base[key] = value


def load_config(path):
    config = json.loads(json.dumps(DEFAULT_CONFIG, ensure_ascii=False))
    try:
        with open(path, 'r', encoding='utf-8') as f:
            user_config = json.load(f)
        merge_config(config, user_config)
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
            detail = (cp.stdout + cp.stderr).decode('utf-8', 'replace').strip()[-1200:]
            if cp.returncode == 0:
                return True, 'external', detail or 'exit 0'
            return False, 'external', 'exit %s %s' % (cp.returncode, detail)
        except Exception as exc:
            return False, 'external', str(exc)

    @staticmethod
    def _parse_hook_receipt(output):
        for line in reversed((output or '').splitlines()):
            line = line.strip()
            if not line.startswith('{'):
                continue
            try:
                return json.loads(line)
            except Exception:
                continue
        return {}

    @staticmethod
    def _receipt_power_state(receipt):
        value = receipt.get('actual_state')
        if value is None and isinstance(receipt.get('actual_value'), dict):
            value = receipt['actual_value'].get('state')
        if value is None and isinstance(receipt.get('properties'), dict):
            value = receipt['properties'].get('state')
        if value in ('on', 'open', 'true', '1', 1, True):
            return True
        if value in ('off', 'closed', 'false', '0', 0, False):
            return False
        return None

    def _query_device_power(self, device_id, raw_text):
        key = self.state_key(device_id)
        hook = self.device_hook
        if not (hook and os.path.isfile(hook) and os.access(hook, os.X_OK)):
            known = bool(self.state.get(key))
            return True, 'simulated', known, {}, 'device hook not installed; local state used'
        try:
            cp = subprocess.run(
                [hook, 'query_status', device_id, '', raw_text],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=10,
            )
            output = (cp.stdout + cp.stderr).decode('utf-8', 'replace').strip()
            receipt = self._parse_hook_receipt(cp.stdout.decode('utf-8', 'replace'))
            known = self._receipt_power_state(receipt)
            return cp.returncode == 0, 'external', known, receipt, output[-1200:]
        except Exception as exc:
            return False, 'external', None, {}, str(exc)

    def _execute_query(self, device_id, query_id, raw, normalized):
        device_name = self.config['devices'][device_id].get('name', device_id)
        key = self.state_key(device_id)
        ok, mode, power_on, receipt, detail = self._query_device_power(device_id, raw)
        result = {
            'ts': time.time(),
            'raw_text': raw,
            'normalized_text': normalized,
            'command_text': normalized,
            'device': device_id,
            'device_name': device_name,
            'query': query_id,
            'query_name': (self.config.get('queries') or {}).get(query_id, {}).get('name', query_id),
            'hook_mode': mode,
            'hook_ok': ok,
            'executed': False,
        }
        if ok and power_on is not None:
            self.state[key] = bool(power_on)
            self._save_state()
            state_text = '开着' if power_on else '关着'
            result.update({
                'status': 'query_result',
                'power_on': bool(power_on),
                'response_text': '%s现在是%s的' % (device_name, state_text),
                'receipt': receipt,
            })
        elif ok:
            result.update({
                'status': 'query_unknown',
                'response_text': '已经查询%s，但暂时无法判断开关状态' % device_name,
                'receipt': receipt,
            })
        else:
            result.update({
                'status': 'query_failed',
                'response_text': '暂时无法查询%s状态' % device_name,
            })
        self._append_event({
            'ts': time.time(),
            'kind': 'device_query',
            'device': device_id,
            'query': query_id,
            'hook_mode': mode,
            'hook_ok': ok,
            'power_on': power_on,
            'hook_detail': detail,
            'raw_text': raw,
            'normalized_text': normalized,
        })
        return result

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
            query_ok, query_mode, power_on, receipt, query_detail = self._query_device_power(device_id, raw)
            verification = {
                'hook_mode': query_mode,
                'hook_ok': query_ok,
                'power_on': power_on,
                'detail': query_detail,
            }
            if query_ok and power_on is not None and bool(power_on) != desired:
                self.state[key] = bool(power_on)
                self._save_state()
                self._append_event({
                    'ts': time.time(),
                    'kind': 'device_state_correction',
                    'device': device_id,
                    'expected_local_state': desired,
                    'actual_state': bool(power_on),
                    'raw_text': raw,
                    'normalized_text': normalized,
                })
                plan = self.planner.plan(self.state, [goal])
                base['state_corrected_before_execute'] = True
                base['state_verification'] = verification
            else:
                base.update({
                    'status': 'already_in_state' if query_ok else 'already_in_state_unverified',
                    'executed': False,
                    'plan': [],
                    'state_verification': verification,
                })
                return base
        if not plan:
            base.update({'status': 'no_plan', 'executed': False})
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

    def _resolve_clarification(self, pending, reply, has_wake, raw, normalized):
        """Attempt to continue a pending clarification dialogue with the user's
        reply. Returns a finished result dict, or None when the reply looks like
        a brand-new command (wake word present) rather than an answer."""
        kind = pending.get('kind')
        device_id = pending.get('device')
        action_id = pending.get('action')
        reply = (reply or '').strip()
        base = {
            'ts': time.time(),
            'raw_text': raw,
            'normalized_text': normalized,
            'engine': 'ruleintel-action-layer',
            'clarification_kind': kind,
        }
        if kind not in ('rule_confirm', 'rule_incomplete') and (not device_id or not action_id or device_id not in self.config['devices'] or action_id not in self.config['actions']):
            clear_clarify()
            if has_wake:
                return None
            base.update({'status': 'clarification_expired', 'executed': False,
                         'response_text': '刚才的问题已经失效，请重新下达完整指令'})
            return base

        if kind in ('rule_confirm', 'rule_incomplete'):
            rule = pending.get('rule') or {}
            if kind == 'rule_confirm':
                verdict = reply_is_yes(reply)
                if verdict is True:
                    append_rule(rule)
                    clear_clarify()
                    base.update({'status': 'rule_saved', 'executed': False, 'rule': rule,
                                 'response_text': '好的，规则已保存'})
                    return base
                if verdict is False:
                    clear_clarify()
                    base.update({'status': 'clarification_rejected', 'executed': False,
                                 'response_text': '好的，已取消'})
                    return base
            else:
                # rule_incomplete: the missing piece is the device; a bare type
                # word or device name completes AND confirms the rule in one step
                dev = match_reply_device(reply, list(self.config['devices'].keys()), self.config['devices'])
                if dev:
                    rule['device'] = dev
                    rule['device_name'] = self.config['devices'][dev].get('name', dev)
                    rule['then'] = {'device': dev, 'action': rule.get('action'), 'value': rule.get('desired_value')}
                    append_rule(rule)
                    clear_clarify()
                    base.update({'status': 'rule_saved', 'executed': False, 'rule': rule,
                                 'response_text': '好的，规则已保存：%s以后%s%s' % (
                                     rule.get('trigger_name', ''), rule.get('action_name', ''), rule.get('device_name', ''))})
                    return base
            if has_wake:
                return None
            base.update({'status': 'clarification_unclear', 'executed': False,
                         'response_text': '没听清你的回答，请再说一次'})
            return base

        resolved = None
        if kind == 'device_confirm':
            verdict = reply_is_yes(reply)
            if verdict is True:
                resolved = device_id
            elif verdict is False:
                clear_clarify()
                base.update({'status': 'clarification_rejected', 'executed': False,
                             'device': device_id, 'action': action_id,
                             'response_text': '好的，已取消'})
                return base
        elif kind == 'device_conflict':
            resolved = match_reply_device(reply, pending.get('candidates') or [], self.config['devices'])

        if resolved:
            clear_clarify()
            command = self._execute_command(resolved, action_id, raw, normalized)
            command['clarification_resolved'] = True
            command['clarification_reply'] = reply
            return command
        if has_wake:
            return None
        base.update({'status': 'clarification_unclear', 'executed': False,
                     'device': device_id, 'action': action_id,
                     'response_text': '没听清你的回答，请再说一次'})
        return base

    def process(self, text):
        raw = (text or '').strip()
        normalized = normalize_text(raw)
        assistant = self.config.get('assistant') or {}
        command_text, wake_match = strip_wake_word(normalized, assistant)
        result = {
            'ts': time.time(),
            'raw_text': raw,
            'normalized_text': normalized,
            'command_text': command_text,
            'assistant_name': assistant.get('name', '小律'),
            'engine': 'ruleintel-action-layer',
        }
        if wake_match:
            result['wake_word'] = wake_match
        if not normalized:
            result.update({'status': 'empty', 'executed': False})
            return result
        pending = load_clarify()
        if pending:
            resolution = self._resolve_clarification(pending, command_text, bool(wake_match), raw, normalized)
            if resolution is not None:
                return resolution
            # resolution None means the user abandoned the dialogue and issued
            # a fresh command with the wake word: drop the pending state
            clear_clarify()
        if assistant.get('wake_required') and not wake_match:
            result.update({
                'status': 'wake_word_missing',
                'executed': False,
                'response_text': '请先使用唤醒词',
            })
            return result
        if not command_text:
            result.update({'status': 'wake_word_only', 'executed': False})
            return result

        trigger, trigger_matches = best_trigger_match(command_text, self.config.get('rule_triggers') or {})
        device, device_matches = best_device_match(command_text, self.config['devices'])
        action, action_matches = best_action_match(command_text, self.config['actions'])
        query, query_matches = best_query_match(command_text, self.config.get('queries') or {})
        if device and device.get('conflict'):
            result.update({'status': 'device_conflict', 'candidates': device['candidates'], 'executed': False})
            if action and not action.get('conflict') and action.get('action'):
                save_clarify({'kind': 'device_conflict', 'candidates': device['candidates'],
                              'device': device['candidates'][0], 'action': action['action']})
            return result
        if action and action.get('conflict'):
            result.update({'status': 'action_conflict', 'candidates': action['candidates'], 'executed': False})
            return result

        trigger_leads_command = False
        if trigger:
            for item in (action, device):
                if item and not item.get('conflict') and trigger['pos'] < item['pos']:
                    trigger_leads_command = True
                    break

        if trigger and trigger_leads_command and (device or action):
            missing = []
            if not device:
                missing.append('device')
            if not action:
                missing.append('action')
            candidate = {
                'trigger': trigger['trigger'],
                'trigger_name': trigger['trigger_name'],
                'trigger_type': trigger['trigger_type'],
                'trigger_match': trigger,
                'confirmation_required': True,
                'persisted': False,
                'when': {'type': trigger['trigger_type'], 'id': trigger['trigger']},
            }
            if device:
                candidate['device'] = device['device']
                candidate['device_name'] = self.config['devices'][device['device']].get('name', device['device'])
                candidate['device_match'] = device
            if action:
                candidate['action'] = action['action']
                candidate['action_name'] = self.config['actions'][action['action']].get('name', action['action'])
                candidate['desired_value'] = bool(self.config['actions'][action['action']].get('value'))
                candidate['action_match'] = action
            if not missing:
                candidate['then'] = {
                    'device': candidate['device'],
                    'action': candidate['action'],
                    'value': candidate['desired_value'],
                }
                response_text = '我理解为，%s以后自动%s%s。要保存这条规则吗？' % (
                    trigger['trigger_name'], candidate['action_name'], candidate['device_name'])
            else:
                response_text = '这条规则还缺少%s' % ('、'.join(missing))
            result.update({
                'status': 'incomplete_rule' if missing else 'rule_candidate',
                'missing': missing,
                'executed': False,
                'rule_candidate': candidate,
                'response_text': response_text,
            })
            compact = compact_rule_candidate(candidate)
            if not missing:
                save_clarify({'kind': 'rule_confirm', 'rule': compact,
                              'device': compact.get('device'), 'action': compact.get('action')})
            elif missing == ['device'] and candidate.get('action'):
                # only the device is missing: a one-word reply completes the rule
                save_clarify({'kind': 'rule_incomplete', 'rule': compact,
                              'action': compact.get('action'), 'missing': missing})
            return result

        if device and query:
            command = self._execute_query(device['device'], query['query'], raw, command_text)
            command['engine'] = 'ruleintel-action-layer'
            command['device_match'] = device
            command['query_match'] = query
            command['command_text'] = command_text
            if wake_match:
                command['wake_word'] = wake_match
            return command

        question_like = any(token in command_text for token in ('吗', '嘛', '么', '是否', '是不是', '什么'))
        if device and action and question_like:
            result.update({
                'status': 'unclear_query',
                'executed': False,
                'device': device['device'],
                'action_candidate': action['action'],
                'device_match': device,
                'action_match': action,
                'response_text': '我没有确认这是查询还是控制命令，暂不执行',
            })
            return result

        if device and action:
            prefix = command_text[:action['pos']]
            if device['pos'] < action['pos']:
                device_end = device['pos'] + device.get('len', 0)
                if device_end <= len(prefix):
                    prefix = prefix[:device['pos']] + prefix[device_end:]
            prefix = prefix.strip('，。,.、 ')
            immediate_prefixes = ('', '现在', '马上', '立刻', '立即', '请', '帮我', '给我', '麻烦', '麻烦你', '请你')
            if prefix not in immediate_prefixes:
                result.update({
                    'status': 'unclear_command_prefix',
                    'executed': False,
                    'device': device['device'],
                    'action_candidate': action['action'],
                    'unknown_prefix': prefix,
                    'device_match': device,
                    'action_match': action,
                    'response_text': '这句话可能包含触发条件或不确定前缀，我不会当作立即命令执行',
                })
                return result

            if (device.get('distance') or 0) > 0:
                device_name = self.config['devices'][device['device']].get('name', device['device'])
                result.update({
                    'status': 'device_confirm_required',
                    'executed': False,
                    'device': device['device'],
                    'action_candidate': action['action'],
                    'device_match': device,
                    'action_match': action,
                    'response_text': '设备名称不完全匹配，你是想说%s吗？为安全起见不直接执行' % device_name,
                })
                save_clarify({'kind': 'device_confirm', 'device': device['device'],
                              'action': action['action']})
                return result

            command = self._execute_command(device['device'], action['action'], raw, command_text)
            command['engine'] = 'ruleintel-action-layer'
            command['device_match'] = device
            command['action_match'] = action
            command['command_text'] = command_text
            if wake_match:
                command['wake_word'] = wake_match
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
