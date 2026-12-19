#!/usr/bin/env python3
import audioop
import collections
import glob
import json
import os
import queue
import re
import signal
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
PRE_ROLL_FRAMES = 5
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

work_queue = queue.Queue(maxsize=3)
running = True
rule_engine = None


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
                    except Exception as e:
                        rec['rule_error'] = str(e)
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
        except Exception as e:
            print('asr-error: %s' % e, file=sys.stderr, flush=True)
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
            work_queue.task_done()


def find_capture_device():
    if CAPTURE_DEVICE_OVERRIDE:
        return CAPTURE_DEVICE_OVERRIDE

    for usbid_path in sorted(glob.glob('/proc/asound/card[0-9]*/usbid')):
        try:
            with open(usbid_path, 'r') as f:
                usbid = f.read().strip().lower()
        except Exception:
            continue
        if usbid == CAPTURE_USBID:
            match = re.search(r'/card([0-9]+)/', usbid_path)
            if match:
                return 'hw:%s,0' % match.group(1)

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


def open_capture():
    device = find_capture_device()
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
