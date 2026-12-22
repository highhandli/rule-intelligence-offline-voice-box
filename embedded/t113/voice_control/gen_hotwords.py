#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate a sherpa-ncnn hotwords file from home_voice_rules.json.

cjkchar format: one hotword per line, characters separated by spaces.
Only canonical names / wake words / action verbs become hotwords.
ASR-misrecognition aliases are deliberately excluded — hotwords should bias
the decoder toward correct text; the alias table remains as a safety net
for errors that survive biasing.

Usage:
    python3 gen_hotwords.py [home_voice_rules.json] [output hotwords.txt]
"""
import io
import json
import sys


def split_chars(text):
    """Space-separate CJK characters; keep latin words intact as units."""
    out = []
    latin = ''
    for ch in text:
        if ch.isascii() and (ch.isalnum() or ch in "'_"):
            latin += ch
        else:
            if latin:
                out.append(latin)
                latin = ''
            if not ch.isspace():
                out.append(ch)
    if latin:
        out.append(latin)
    return ' '.join(out)


def load_config(path):
    with io.open(path, encoding='utf-8') as f:
        return json.load(f)


def collect_words(cfg):
    words = []
    seen = set()

    def add(w):
        w = w.strip()
        if w and w not in seen and any(ord(c) > 127 for c in w):
            seen.add(w)
            words.append(w)

    assistant = cfg.get('assistant', {})
    for w in assistant.get('wake_words', []):
        add(w)

    devices = cfg.get('devices', {})
    if isinstance(devices, dict):
        it = devices.values()
    else:
        it = devices
    for dev in it:
        if not isinstance(dev, dict):
            continue
        # use only the canonical correct name; aliases in this config mix
        # true synonyms with ASR misrecognitions, which must NOT be boosted
        name = dev.get('name') or ''
        if name:
            add(name)

    for action_group in cfg.get('actions', {}).values():
        if isinstance(action_group, dict):
            canonical = action_group.get('name') or ''
            if canonical:
                add(canonical)
    # core command verbs and device-type words always present;
    # type words let bare mentions ("打开风扇" without a room) still get boosted
    # note: single characters are deliberately excluded — they complete too
    # easily in the context graph and boost noise (hallucination risk)
    for w in (u'打开', u'关闭', u'关掉', u'开启', u'调到',
              u'风扇', u'窗帘', u'入户门',
              u'客厅', u'卧室', u'厨房', u'卫生间'):
        add(w)

    return words


def main():
    cfg_path = sys.argv[1] if len(sys.argv) > 1 else '/opt/home_voice_rules.json'
    out_path = sys.argv[2] if len(sys.argv) > 2 else '/opt/hotwords.txt'
    cfg = load_config(cfg_path)
    words = collect_words(cfg)
    lines = [split_chars(w) for w in words]
    with io.open(out_path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(lines) + '\n')
    sys.stderr.write('wrote %d hotwords to %s\n' % (len(lines), out_path))
    for l in lines:
        sys.stderr.write('  %s\n' % l)


if __name__ == '__main__':
    main()
