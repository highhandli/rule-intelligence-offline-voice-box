#!/usr/bin/env python3
# tts_daemon.py — background neural TTS synthesis service for T113
#
# Architecture: slow-but-good synthesis hidden behind a cache.
#   - jobs arrive as text files in /opt/tts/queue/  (name: <sha1>.txt, content: text)
#   - daemon synthesizes them one at a time (memory protection: never parallel)
#   - output lands in /opt/tts/cache/<sha1>.wav  (16kHz, 0.3s silence head padding)
#   - clients either play the cached wav (instant) or fall back to clip composition
#
# The cache key is the sha1 of the exact text, so repeated content is free.

import os, sys, time, hashlib, subprocess, wave, struct, shutil

BASE = '/opt/tts'
QUEUE = os.path.join(BASE, 'queue')
CACHE = os.path.join(BASE, 'cache')
DONE_LOG = os.path.join(BASE, 'synth-log.jsonl')
LOADER = os.path.join(BASE, 'hflib/ld-linux-armhf.so.3')
LIBPATH = os.path.join(BASE, 'hflib')
BIN = os.path.join(BASE, 'sherpa-onnx-offline-tts')
M = os.path.join(BASE, 'm3')
SID = int(os.environ.get('TTS_SID', '0'))
POLL = 2.0

def key_of(text):
    return hashlib.sha1(text.encode('utf-8')).hexdigest()

def synth_cli(text, out_wav):
    inner = [
        BIN,
        '--vits-model=%s/model.onnx' % M,
        '--vits-lexicon=%s/lexicon.txt' % M,
        '--vits-tokens=%s/tokens.txt' % M,
        '--tts-rule-fsts=%s/date.fst,%s/number.fst' % (M, M),
        '--vits-dict-dir=%s/dict' % M,
        '--output-filename=%s' % out_wav,
        '--num-threads=2',
        '--sid=%d' % SID,
        text,
    ]
    return subprocess.run([LOADER, '--library-path', LIBPATH] + inner,
                          capture_output=True, timeout=600)

def pad_silence(path, head_ms=300, tail_ms=150):
    # prepend/append silence so ALSA stream-open latency can't eat the first syllable
    try:
        w = wave.open(path, 'rb')
        sr, sw, ch, n = w.getframerate(), w.getsampwidth(), w.getnchannels(), w.getnframes()
        frames = w.readframes(n)
        w.close()
        if sw != 2 or ch != 1:
            return  # unexpected format, skip padding rather than corrupt
        head = b'\x00\x00' * int(sr * head_ms / 1000)
        tail = b'\x00\x00' * int(sr * tail_ms / 1000)
        w = wave.open(path, 'wb')
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(head + frames + tail)
        w.close()
    except Exception:
        pass

def log_line(obj):
    import json
    with open(DONE_LOG, 'a') as f:
        f.write(json.dumps(obj, ensure_ascii=False) + '\n')

def main():
    for d in (QUEUE, CACHE):
        if not os.path.isdir(d):
            os.makedirs(d)
    print('tts-daemon up, sid=%d' % SID, flush=True)
    while True:
        jobs = sorted(f for f in os.listdir(QUEUE) if f.endswith('.txt'))
        if not jobs:
            time.sleep(POLL)
            continue
        job = jobs[0]
        jpath = os.path.join(QUEUE, job)
        try:
            with open(jpath, 'rb') as f:
                text = f.read().decode('utf-8').strip()
        except Exception:
            os.remove(jpath)
            continue
        k = key_of(text)
        out = os.path.join(CACHE, k + '.wav')
        tmp = '/tmp/tts-synth-%d.wav' % int(time.time())
        t0 = time.time()
        if os.path.exists(out):
            os.remove(jpath)
            continue
        try:
            r = synth_cli(text, tmp)
            dt = time.time() - t0
            if r.returncode == 0 and os.path.exists(tmp):
                pad_silence(tmp)
                shutil.move(tmp, out)
                log_line({'key': k, 'text': text[:40], 'synth_s': round(dt, 1),
                          'status': 'ok', 'ts': int(time.time())})
                print('synth ok (%.0fs): %s' % (dt, text[:30]), flush=True)
            else:
                log_line({'key': k, 'text': text[:40], 'status': 'fail',
                          'err': (r.stderr or b'')[-160:].decode('utf-8', 'replace'),
                          'ts': int(time.time())})
                print('synth FAIL: %s' % text[:30], flush=True)
        except Exception as e:
            log_line({'key': k, 'status': 'error', 'err': str(e)[:160], 'ts': int(time.time())})
        finally:
            try:
                os.remove(jpath)
            except OSError:
                pass
            if os.path.exists(tmp):
                os.remove(tmp)

if __name__ == '__main__':
    main()
