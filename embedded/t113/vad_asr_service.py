#!/usr/bin/env python3
import audioop
import collections
import glob
import json
import math
import os
import queue
import re
import signal
import struct
import subprocess
import sys
import threading
import time
import wave

RATE = 16000
CAPTURE_RATE = 48000
WIDTH = 2
CHANNELS = 1
FRAME_MS = 100
FRAME_BYTES = int(RATE * WIDTH * FRAME_MS / 1000)
CAPTURE_FRAME_BYTES = int(CAPTURE_RATE * WIDTH * FRAME_MS / 1000)
PRE_ROLL_FRAMES = 15
START_FRAMES = 3
END_SILENCE_FRAMES = 7
MIN_SEGMENT_FRAMES = 6
MAX_SEGMENT_FRAMES = 60
RESULTS_FILE = '/tmp/asr-results.jsonl'
STATUS_LOG = '/tmp/vad-asr-status.log'
HOOK = '/opt/asr-hook.sh'
ASR_SCRIPT = os.environ.get('ASR_SCRIPT', '/opt/run-emformer-file.sh')
DEBUG_WAV = os.environ.get('VAD_DEBUG_WAV', '')
RULE_ENGINE_ENABLED = os.environ.get('RULE_ENGINE', '1') != '0'
CAPTURE_DEVICE_OVERRIDE = os.environ.get('ASR_CAPTURE_DEVICE', '')
CAPTURE_USBID = os.environ.get('ASR_CAPTURE_USBID', '08bb:2902').lower()
CAPTURE_GAIN = int(os.environ.get('ASR_CAPTURE_GAIN', '12'))
PLAYBACK_DEVICE_OVERRIDE = os.environ.get('ASR_PLAYBACK_DEVICE', '')
PLAYBACK_USBID = os.environ.get('ASR_PLAYBACK_USBID', '1b3f:2008').lower()
FEEDBACK_AUDIO_ENABLED = os.environ.get('FEEDBACK_AUDIO', '1') != '0'
FEEDBACK_RATE = 16000
FEEDBACK_DIR = '/tmp'

work_queue = queue.Queue(maxsize=3)
running = True
rule_engine = None
playback_lock = threading.Lock()
playback_muted_until = 0.0


def init_rule_engine():
    if not RULE_ENGINE_ENABLED:
        return None
    try:
        import home_voice_rules
        return home_voice_rules.HomeVoiceRuleEngine()
    except Exception as e:
        print('rule-engine-init-error: %s' % e, file=sys.stderr, flush=True)
        return None


def stop_service(signum, frame):
    global running
    running = False


def log_event(message):
    line = '%.3f %s' % (time.time(), message)
    print(line, flush=True)
    try:
        with open(STATUS_LOG, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass


def write_wav(path, frames):
    with wave.open(path, 'wb') as w:
        w.setnchannels(CHANNELS)
        w.setsampwidth(WIDTH)
        w.setframerate(RATE)
        w.writeframes(b''.join(frames))


def extract_text(output):
    text = ''
    elapsed = ''
    rtf = ''
    for line in output.splitlines():
        if line.startswith('text:'):
            text = line[5:].strip()
        elif line.startswith('Elapsed seconds:'):
            elapsed = line.split(':', 1)[1].strip()
        elif line.startswith('Real time factor'):
            rtf = line.split('=', 1)[-1].strip()
    return text, elapsed, rtf


def recognition_worker():
    while True:
        item = work_queue.get()
        if item is None:
            work_queue.task_done()
            return
        path, duration, created, debug_path = item
        try:
            started = time.time()
            cp = subprocess.run(
                [ASR_SCRIPT, path, '2'],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=40)
            output = cp.stdout.decode('utf-8', 'replace')
            text, asr_elapsed, rtf = extract_text(output)
            rec = {
                'ts': created,
                'text': text,
                'duration': round(duration, 2),
                'asr_elapsed': asr_elapsed,
                'rtf': rtf,
                'total_latency': round(time.time() - created, 2),
                'asr_script': ASR_SCRIPT,
                'debug_wav': debug_path,
            }
            if text:
                if rule_engine is not None:
                    try:
                        rec['rule_result'] = rule_engine.process(text)
                        play_rule_feedback(rec['rule_result'])
                    except Exception as e:
                        rec['rule_error'] = str(e)
                        play_feedback('error')
                line = json.dumps(rec, ensure_ascii=False)
                print(line, flush=True)
                try:
                    with open(RESULTS_FILE, 'a', encoding='utf-8') as f:
                        f.write(line + '\n')
                except Exception as e:
                    print('result-write-error: %s' % e, file=sys.stderr, flush=True)
                if rule_engine is None and os.path.isfile(HOOK) and os.access(HOOK, os.X_OK):
                    try:
                        subprocess.Popen([HOOK, text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    except Exception as e:
                        print('hook-error: %s' % e, file=sys.stderr, flush=True)
            else:
                print('asr-empty duration=%.2f' % duration, flush=True)
                log_event('asr-empty duration=%.2f latency=%.2f' % (duration, time.time() - created))
        except Exception as e:
            print('asr-error: %s' % e, file=sys.stderr, flush=True)
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
            work_queue.task_done()


def find_usb_audio_card(target_usbid):
    target_usbid = target_usbid.lower()
    for usbid_path in sorted(glob.glob('/proc/asound/card[0-9]*/usbid')):
        try:
            with open(usbid_path, 'r') as f:
                usbid = f.read().strip().lower()
        except Exception:
            continue
        if usbid == target_usbid:
            match = re.search(r'/card([0-9]+)/', usbid_path)
            if match:
                return match.group(1)
    return ''


def find_capture_device():
    if CAPTURE_DEVICE_OVERRIDE:
        return CAPTURE_DEVICE_OVERRIDE

    card = find_usb_audio_card(CAPTURE_USBID)
    if card:
        return 'hw:%s,0' % card

    try:
        output = subprocess.check_output(['arecord', '-l'], stderr=subprocess.DEVNULL).decode('utf-8', 'replace')
        for line in output.splitlines():
            if 'USB PnP Sound Device' in line:
                match = re.match(r'card ([0-9]+):', line)
                if match:
                    return 'hw:%s,0' % match.group(1)
    except Exception:
        pass

    return 'hw:1,0'


def find_playback_device():
    if PLAYBACK_DEVICE_OVERRIDE:
        return PLAYBACK_DEVICE_OVERRIDE
    card = find_usb_audio_card(PLAYBACK_USBID)
    if card:
        return 'plughw:%s,0' % card
    return 'plughw:1,0'


def append_tone(frames, frequency, duration_ms):
    total = int(FEEDBACK_RATE * duration_ms / 1000)
    fade = max(1, int(FEEDBACK_RATE * 0.008))
    amplitude = int(32767 * 0.24)
    for index in range(total):
        if frequency <= 0:
            value = 0
        else:
            envelope = min(1.0, float(index) / fade, float(total - index) / fade)
            value = int(amplitude * envelope * math.sin(2.0 * math.pi * frequency * index / FEEDBACK_RATE))
        frames.extend(struct.pack('<h', value))


def ensure_feedback_tones():
    specs = {
        'ack': [(880, 90)],
        'ok': [(660, 70), (0, 35), (990, 90)],
        'error': [(220, 170)],
    }
    paths = {}
    for kind, parts in specs.items():
        path = os.path.join(FEEDBACK_DIR, 'vad-feedback-%s.wav' % kind)
        paths[kind] = path
        if os.path.exists(path):
            continue
        frames = bytearray()
        for frequency, duration_ms in parts:
            append_tone(frames, frequency, duration_ms)
        try:
            with wave.open(path, 'wb') as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(FEEDBACK_RATE)
                wav.writeframes(bytes(frames))
        except Exception as e:
            print('feedback-tone-error: %s' % e, file=sys.stderr, flush=True)
    return paths


def wav_duration(path):
    try:
        with wave.open(path, 'rb') as wav:
            rate = wav.getframerate()
            if rate <= 0:
                return 0.0
            return float(wav.getnframes()) / rate
    except Exception:
        return 0.0


def mark_playback_muted(duration):
    global playback_muted_until
    if duration <= 0:
        return
    deadline = time.time() + duration + 0.45
    with playback_lock:
        if deadline > playback_muted_until:
            playback_muted_until = deadline


def playback_is_muted():
    with playback_lock:
        return time.time() < playback_muted_until


def play_feedback(kind):
    if not FEEDBACK_AUDIO_ENABLED:
        return
    try:
        path = ensure_feedback_tones().get(kind)
        if not path or not os.path.exists(path):
            return
        device = find_playback_device()
        proc = subprocess.Popen(
            ['aplay', '-q', '-D', device, path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        if proc is not None:
            mark_playback_muted(wav_duration(path))
    except Exception as e:
        print('feedback-error: %s' % e, file=sys.stderr, flush=True)


VOICE_FB_DIR = os.environ.get('VOICE_FB_DIR', '/opt/voicefb')


def play_voice_clip(name):
    if not FEEDBACK_AUDIO_ENABLED:
        return False
    path = os.path.join(VOICE_FB_DIR, name + '.wav')
    if not os.path.exists(path):
        return False
    try:
        device = find_playback_device()
        proc = subprocess.Popen(
            ['aplay', '-q', '-D', device, path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        if proc is not None:
            mark_playback_muted(wav_duration(path))
        return True
    except Exception as e:
        print('voiceclip-error: %s' % e, file=sys.stderr, flush=True)
        return False


def play_rule_feedback(result):
    if not isinstance(result, dict):
        return
    status = result.get('status')
    device = result.get('device')
    action = result.get('action')
    clip = None
    tone = None
    if status == 'executed':
        if device and action in ('turn_on', 'turn_off'):
            clip = '%s_%s' % (device, 'on' if action == 'turn_on' else 'off')
        tone = 'ok'
    elif status == 'already_in_state':
        if device:
            clip = device + '_already'
        tone = 'ok'
    elif status == 'execution_failed':
        clip = 'exec_failed'
        tone = 'error'
    elif status == 'device_confirm_required':
        # the question is "did you mean X?" — a yes/no answer is expected,
        # which differs from the conflict question in both semantics and reply
        if device:
            clip = device + '_confirm'
        if not clip:
            clip = 'conflict'
        tone = 'error'
    elif status == 'device_conflict':
        clip = 'conflict'
        tone = 'error'
    elif status == 'rule_candidate':
        clip = 'rule_ask'
        tone = 'error'
    elif status == 'incomplete_rule':
        # missing device is exactly the "which device?" question
        clip = 'conflict' if 'device' in (result.get('missing') or []) else 'unclear'
        tone = 'error'
    elif status == 'rule_saved':
        clip = 'rule_saved'
        tone = 'ok'
    elif status == 'clarification_rejected':
        clip = 'cancelled'
        tone = 'ok'
    elif status == 'clarification_unclear':
        clip = 'unclear'
        tone = 'error'
    elif status in ('unclear_command_prefix', 'incomplete_command', 'unclear_query'):
        clip = 'unclear'
        tone = 'error'
    # ruleintel_not_applicable and anything else stay silent: the box must not
    # comment on conversation it merely overhears
    if clip and play_voice_clip(clip):
        return
    if tone:
        play_feedback(tone)


def set_capture_gain(device):
    match = re.search(r'hw:(\d+)', device)
    if not match:
        return
    card = match.group(1)
    try:
        subprocess.call(['amixer', '-c', card, 'sset', 'Mic', str(CAPTURE_GAIN)],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log_event('capture-gain card=%s gain=%s' % (card, CAPTURE_GAIN))
    except Exception:
        pass


def open_capture():
    device = find_capture_device()
    set_capture_gain(device)
    log_event('capture-open device=%s usbid=%s' % (device, CAPTURE_USBID))
    cmd = ['arecord', '-D', device, '-f', 'S16_LE', '-r', str(CAPTURE_RATE), '-c', str(CHANNELS), '-t', 'raw']
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def read_exact(stream, size):
    data = b''
    while len(data) < size:
        part = stream.read(size - len(data))
        if not part:
            return None
        data += part
    return data


def main():
    global running, rule_engine
    signal.signal(signal.SIGTERM, stop_service)
    signal.signal(signal.SIGINT, stop_service)

    rule_engine = init_rule_engine()
    worker = threading.Thread(target=recognition_worker)
    worker.daemon = True
    worker.start()

    noise_floor = 80.0
    ratecv_state = None
    cap = None
    log_event('vad-asr-service started asr=%s rule_engine=%s' % (ASR_SCRIPT, 'on' if rule_engine is not None else 'off'))

    try:
        while running:
            if cap is None or cap.poll() is not None:
                if cap is not None:
                    print('capture restarted rc=%s' % cap.poll(), file=sys.stderr, flush=True)
                cap = open_capture()
                ratecv_state = None
                time.sleep(0.1)

            raw = read_exact(cap.stdout, CAPTURE_FRAME_BYTES)
            if raw is None:
                time.sleep(0.2)
                continue

            data, ratecv_state = audioop.ratecv(raw, WIDTH, CHANNELS, CAPTURE_RATE, RATE, ratecv_state)
            if len(data) != FRAME_BYTES:
                continue

            rms = audioop.rms(data, WIDTH)
            threshold = max(500.0, noise_floor * 4.0)
            low_threshold = threshold * 0.45

            if 'prebuf' not in locals():
                prebuf = collections.deque(maxlen=PRE_ROLL_FRAMES)
                in_speech = False
                hot_frames = 0
                silence_frames = 0
                segment = []

            if playback_is_muted():
                prebuf.clear()
                in_speech = False
                hot_frames = 0
                silence_frames = 0
                segment = []
                continue

            if not in_speech:
                prebuf.append(data)
                if rms < threshold:
                    noise_floor = noise_floor * 0.97 + rms * 0.03
                    hot_frames = 0
                else:
                    hot_frames += 1

                if hot_frames >= START_FRAMES:
                    in_speech = True
                    segment = list(prebuf)
                    silence_frames = 0
                    hot_frames = 0
                    prebuf.clear()
                    log_event('speech-start rms=%d noise=%.1f threshold=%.1f' % (rms, noise_floor, threshold))
            else:
                segment.append(data)
                if rms < low_threshold:
                    silence_frames += 1
                else:
                    silence_frames = 0

                if silence_frames >= END_SILENCE_FRAMES or len(segment) >= MAX_SEGMENT_FRAMES:
                    duration = len(segment) * FRAME_MS / 1000.0
                    in_speech = False
                    log_event('speech-end duration=%.2f queue=%d' % (duration, work_queue.qsize()))
                    if len(segment) >= MIN_SEGMENT_FRAMES:
                        path = '/tmp/asr-segment-%d.wav' % int(time.time() * 1000)
                        try:
                            write_wav(path, segment)
                            debug_path = ''
                            if DEBUG_WAV:
                                debug_path = path.replace('/tmp/asr-segment-', DEBUG_WAV + '-')
                                try:
                                    with open(path, 'rb') as src, open(debug_path, 'wb') as dst:
                                        dst.write(src.read())
                                except Exception as e:
                                    log_event('debug-wav-error: %s' % e)
                            work_queue.put_nowait((path, duration, time.time(), debug_path))
                            play_feedback('ack')
                        except queue.Full:
                            print('asr-queue-full drop segment', file=sys.stderr, flush=True)
                            try:
                                os.unlink(path)
                            except OSError:
                                pass
                        except Exception as e:
                            print('wav-error: %s' % e, file=sys.stderr, flush=True)
                    segment = []
                    silence_frames = 0

            if not running:
                break
    finally:
        if cap is not None and cap.poll() is None:
            cap.kill()
            cap.wait()
        try:
            work_queue.put_nowait(None)
        except queue.Full:
            pass
        log_event('vad-asr-service stopped')


if __name__ == '__main__':
    main()
