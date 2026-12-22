# -*- coding: utf-8 -*-
"""Generate voice-feedback wavs with edge-tts (one-time, on PC), deploy as static files."""
import asyncio, io, os, sys
import edge_tts
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

VOICE = 'zh-CN-XiaoxiaoNeural'
OUT = r'H:\myc\voicefb'
os.makedirs(OUT, exist_ok=True)

# phrase id -> spoken text. device/action lines are generated per device below.
GENERIC = {
    'unclear': u'没听清，请再说一遍',
    'conflict': u'你想控制哪个设备',
    'exec_failed': u'操作没有成功，请稍后再试',
    'not_applicable': u'这个我还不会',
    'cancelled': u'好的，已取消',
}

DEVICES = {
    'living_room_fan': u'客厅风扇',
    'living_room_light': u'客厅灯',
    'bedroom_light': u'卧室灯',
    'front_door': u'入户门',
    'bedroom_window': u'卧室窗',
}

async def synth(text, path):
    comm = edge_tts.Communicate(text, VOICE, rate='+0%')
    with open(path, 'wb') as f:
        async for chunk in comm.stream():
            if chunk['type'] == 'audio':
                                f.write(chunk['data'])

async def main():
    jobs = []
    for pid, text in GENERIC.items():
        jobs.append((pid, text, os.path.join(OUT, pid + '.mp3')))
    for did, dname in DEVICES.items():
        jobs.append((did + '_on', dname + u'已打开', os.path.join(OUT, did + '_on.mp3')))
        jobs.append((did + '_off', dname + u'已关闭', os.path.join(OUT, did + '_off.mp3')))
        jobs.append((did + '_already', dname + u'已经在这个状态了', os.path.join(OUT, did + '_already.mp3')))
        jobs.append((did + '_confirm', u'你是想说' + dname + u'吗', os.path.join(OUT, did + '_confirm.mp3')))
    ok, fail = 0, 0
    for pid, text, path in jobs:
        for attempt in range(3):
            try:
                await synth(text, path)
                ok += 1
                print('ok', pid, text)
                break
            except Exception as e:
                if attempt == 2:
                    fail += 1
                    print('FAIL', pid, e)
                else:
                    await asyncio.sleep(2)
    print('done ok=%d fail=%d' % (ok, fail))

asyncio.run(main())
