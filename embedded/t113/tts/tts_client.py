# tts_client.py — client helper for the TTS cache service (import or run)
#
# usage as library:
#   from tts_client import enqueue, cached_path, key_of
# cli:
#   python3 tts_client.py enqueue "你有两条规则"
#   python3 tts_client.py path "你有两条规则"   -> prints cache path or nothing
import os, sys, hashlib

BASE = '/opt/tts'
QUEUE = os.path.join(BASE, 'queue')
CACHE = os.path.join(BASE, 'cache')

def key_of(text):
    return hashlib.sha1(text.encode('utf-8')).hexdigest()

def cached_path(text):
    p = os.path.join(CACHE, key_of(text) + '.wav')
    return p if os.path.exists(p) else None

def enqueue(text):
    k = key_of(text)
    if os.path.exists(os.path.join(CACHE, k + '.wav')):
        return k  # already synthesized
    tmp = os.path.join(QUEUE, k + '.tmp')
    with open(tmp, 'wb') as f:
        f.write(text.encode('utf-8'))
    os.rename(tmp, os.path.join(QUEUE, k + '.txt'))  # atomic publish
    return k

if __name__ == '__main__':
    if len(sys.argv) >= 3 and sys.argv[1] == 'enqueue':
        enqueue(sys.argv[2].decode('utf-8') if sys.version_info[0] == 2 else sys.argv[2])
        print('enqueued')
    elif len(sys.argv) >= 3 and sys.argv[1] == 'path':
        p = cached_path(sys.argv[2])
        print(p if p else 'NOT-CACHED')
