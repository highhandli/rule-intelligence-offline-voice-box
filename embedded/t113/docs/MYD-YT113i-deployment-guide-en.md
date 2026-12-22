# MYD-YT113i Voice Recognition Deployment Log

> This is the complete English translation of the authoritative Chinese record
> `MYD-YT113i-语音识别部署记录-2026-12-16.md`. Both versions are maintained in sync.

Date: 2026-12-16
Compiled: 2026-12-17 (continuously updated)

## 1. Hardware and System Environment

- Board: MYIR MYD-YT113i / MYC-YT113i
- Processor: Allwinner T113-i, dual-core Cortex-A7, ARMv7
- Kernel: `5.4.61+`
- Memory: ~485 MB usable (`MemTotal: 496876 kB`). **Note: the board carries 512 MB DRAM — memory is not the binding constraint; compute is.**
- Debug/control channels:
  - J4 serial: COM8, 115200 8N1, console on `ttyAS5`
  - USB-C OTG: adb
  - Wi-Fi adb: `192.168.x.x:5555` (depends on network state)
- Current conclusion: the J4 debug cable can be unplugged; keep the jumper at 1-2 and reconnect only when troubleshooting.

## 2. Wi-Fi Configuration

Connected Wi-Fi:

- SSID: `<redacted-ssid>`
- IP: `192.168.x.x`
- Gateway: `192.168.x.1`
- State: `wpa_state=COMPLETED`
- External connectivity: `ping www.baidu.com` works
- SSH: port 22 listening

Boot-time auto-connect script:

- On board: `/etc/init.d/S45wifi`
- Local backup: `H:\myc\S45wifi`

## 3. USB Microphone / USB Audio Driver

### 3.1 Device Situation

USB device in use:

- C-Media `USB PnP Sound Device`
- VID:PID: `08bb:2902`
- Detected by the system as capture-only, no playback device
- ALSA capture device: `hw:1,0`

This device is most likely a USB microphone in itself; no external microphone needs to be plugged in.

### 3.2 Kernel Driver Issue

The stock kernel did not enable `CONFIG_SND_USB_AUDIO`. Plugging in a USB sound card only exposed the HID part; ALSA created no capture device.

The following modules were rebuilt and installed:

- `snd-hwdep.ko`
- `snd-rawmidi.ko`
- `snd-usbmidi-lib.ko`
- `snd-usb-audio.ko`

Install location:

```text
/lib/modules/5.4.61+/extra/
```

Boot-time auto-load script:

- On board: `/etc/init.d/S46usbaudio`
- Local backup: `H:\myc\S46usbaudio`
- Module backup: `H:\myc\usbaudio-build\`

### 3.3 Kernel Module Build Notes

The on-board kernel is an Android/vendor-modified kernel, not a fully standard mainline 5.4.61. Using plain kernel headers directly causes module load failures or USB descriptor misalignment.

Key points:

- You must use the locally repaired `H:\myc\linux-5.4.61-src`
- `struct device` needs the extra `ANDROID_KABI_RESERVE(9)` padding
- Otherwise the USB ID is misread as `0x112:0x110`; the correct value is `08bb:2902`
- Built with the `arm-none-eabi-` cross toolchain and a local make wrapper

Detailed build record: `H:\myc\AGENTS.md`

### 3.4 USB Microphone Usage Notes

The device natively supports only 44100/48000 Hz sampling, not direct hardware capture at 16000 Hz.

In the early days, with only the USB microphone attached, it was usually `hw:1,0`. After attaching the USB speaker, the current topology became:

```text
card 1: USB Audio Device      USB ID 1b3f:2008  playback+capture, USB speaker
card 2: USB PnP Sound Device  USB ID 08bb:2902  capture-only, original USB microphone
```

Because USB sound card numbering changes with enumeration order, `/opt/vad_asr_service.py` now auto-selects the original microphone by USB ID `08bb:2902` instead of hardcoding `hw:1,0`. The service startup log writes lines like:

```text
capture-open device=hw:2,0 usbid=08bb:2902
```

Manual offline recording example under the current topology:

```sh
arecord -D hw:2,0 -f S16_LE -r 48000 -c 1 /tmp/voice48.wav
```

Then downsample to 16 kHz before recognition.

After re-plugging the USB microphone, the capture volume may reset to 0. Under the current topology, set before use:

```sh
amixer -c 2 sset Mic 12
```

Notes:

- `12` is about 75%, a safe value
- `16`/100% once caused severe clipping
- `alsactl store` has been executed
- On board, `/etc/init.d/S47audio` restores mixer state at boot and sets microphone/speaker volumes by USB ID
- If the USB wiring changes, first confirm the actual card numbering with `cat /proc/asound/card*/usbid` and `arecord -l`

## 4. sherpa-onnx Deployment and Performance Conclusion

sherpa-onnx ARM hard-float binaries are deployed at:

```text
/opt/sherpa/bin/
```

Runtime libraries at:

```text
/opt/sherpa/lib/
```

Important invocation notes:

- You cannot run hard-float binaries with `LD_LIBRARY_PATH` alone
- You must go through `/opt/sherpa/lib/ld-linux-armhf.so.3` or otherwise ensure correct interpreter and library paths
- Do NOT apply `LD_LIBRARY_PATH=/opt/sherpa/lib` to system busybox/soft-float tools — it breaks system tools

Tested models and results:

| Model | Result |
|---|---|
| sherpa-onnx-streaming-zipformer-zh-14M | Recognizes, but RTF ~1.9, too slow |
| mobile variant | RTF ~1.8, still too slow |
| small CTC int8 | RTF ~1.3, accuracy acceptable but still not stably real-time |

Conclusion: onnxruntime int8 is insufficiently optimized for 32-bit ARMv7/Cortex-A7; sherpa-onnx is not suitable for real-time recognition on this board.

## 5. sherpa-ncnn Deployment (Current Working Solution)

### 5.1 File Locations

On-board binaries:

```text
/opt/ncnn/sherpa-ncnn
/opt/ncnn/sherpa-ncnn-alsa
```

Model directory:

```text
/opt/model-ncnn/
```

Model: `sherpa-ncnn-streaming-zipformer-zh-14M-2023-02-23`

Key files:

```text
tokens.txt
encoder_jit_trace-pnnx.ncnn.param/bin
decoder_jit_trace-pnnx.ncnn.param/bin
joiner_jit_trace-pnnx.ncnn.param/bin
```

Local backups:

- `H:\myc\ncnn-bin\`
- `H:\myc\run-ncnn-mic.sh`
- `H:\myc\run-ncnn-file.sh`
- `H:\myc\S48asr`

### 5.2 Real-time Recognition

On-board command:

```sh
/opt/run-ncnn-mic.sh
```

Core script arguments:

```sh
export LD_LIBRARY_PATH=/opt/sherpa/lib
exec /opt/ncnn/sherpa-ncnn-alsa \
  /opt/model-ncnn/tokens.txt \
  /opt/model-ncnn/encoder_jit_trace-pnnx.ncnn.param \
  /opt/model-ncnn/encoder_jit_trace-pnnx.ncnn.bin \
  /opt/model-ncnn/decoder_jit_trace-pnnx.ncnn.param \
  /opt/model-ncnn/decoder_jit_trace-pnnx.ncnn.bin \
  /opt/model-ncnn/joiner_jit_trace-pnnx.ncnn.param \
  /opt/model-ncnn/joiner_jit_trace-pnnx.ncnn.bin \
  plughw:1,0 \
  2 greedy_search
```

### 5.3 Boot-time Auto-start

2026-12-17 update: `/etc/init.d/S48asr` no longer starts continuous real-time recognition with `sherpa-ncnn-alsa`; it now starts the VAD segmented recognition service — see section 13. The original continuous scheme is kept below for reference only.

Original continuous scheme behavior:

- Waits up to 15 seconds for the USB capture device to appear
- Automatically runs `amixer -c 1 sset Mic 12`
- Starts `sherpa-ncnn-alsa` in the background
- Runs feature extraction and decoding continuously even without speech input; CPU stays near full load long-term

Therefore continuous real-time recognition is unsuitable as the default startup mode for a low-power voice command product; the current default is "continuous low-cost sampling + VAD trigger + segmented offline recognition".

### 5.4 Offline File Recognition

On-board command:

```sh
/opt/run-ncnn-file.sh /path/to/input.wav
```

Thread count can be specified:

```sh
/opt/run-ncnn-file.sh /path/to/input.wav 2
```

### 5.5 Performance and Recognition Verification

Measured results:

- Offline RTF: about `0.83–0.86`
- Basically meets real-time recognition requirements
- Test sentence: `你好，今天天气怎么样` (Hello, how is the weather today)
- Offline recognition once correctly output: `你好今天天气怎么样`
- Real-time recognition once output the core sentence: `今天天气怎么样`

Error notes: leading words are occasionally misrecognized/dropped, mainly due to:

- Mediocre USB microphone quality
- Unstable input volume
- greedy search in use
- Speech timing and recording boundaries affecting recognition

## 6. Voice Recognition Resource Usage Measurements (2026-12-17)

### 6.1 sherpa-ncnn Real-time Recognition

Test target: `/opt/ncnn/sherpa-ncnn-alsa`, real-time microphone mode, 2 threads.

#### 6.1.1 Recognition Process Footprint

Process status:

```text
VmSize:   74976 kB
VmRSS:    64636 kB
VmData:   67612 kB
Threads:  2
```

Conclusions:

- Actual resident memory RSS: about **64 MB**
- Virtual address space: about **73 MB**
- Threads: 2

### 6.2 System Memory Changes

When recognition is not running:

```text
MemTotal: 496876 kB
free shows used: ~46 MB
used after subtracting buffers/cache: ~28–29 MB
```

While real-time recognition runs:

```text
free shows used: ~137 MB
cached: ~44 MB
used after subtracting buffers/cache: ~90 MB
MemAvailable: ~401 MB
```

After stopping recognition:

```text
used after subtracting buffers/cache: ~29 MB
```

Interpretation:

- The recognition process itself occupies ~64 MB RSS
- Net system memory increase ~61 MB
- The `cached` increase is mainly model files cached by the system, not process-exclusive memory
- With 485 MB total memory, headroom is still ample

### 6.3 CPU Usage

One `top` sample during real-time recognition:

```text
CPU: 86% usr, 13% sys, 0% idle
sherpa-ncnn-alsa: ~91% CPU
Load average: ~0.85–1.04
```

After stopping recognition:

```text
CPU ~95% idle
```

Conclusions:

- Memory pressure is low
- The real bottleneck is CPU
- Real-time recognition nearly saturates the dual-core Cortex-A7
- Running UI, network services, TTS, or audio playback concurrently requires further optimization or smaller threads/models

### 6.4 sherpa-onnx Real-time Comparison

Test target: `/opt/sherpa/bin/sherpa-onnx-alsa`, model `model-zh14m-mobile` int8, real-time microphone mode, `--num-threads=2`.

Process status:

```text
VmSize:   86128 kB
VmRSS:    54156 kB
VmData:   63016 kB
Threads:  4
```

One `top` sample during run:

```text
sherpa-onnx-alsa: ~86–95% CPU
system overall: ~90% usr, 9% sys, near 0% idle
```

Conclusions:

- sherpa-onnx RSS in this test is ~**54 MB** — not hundreds of MB either
- But sherpa-onnx's main problem is **slow computation on ARMv7**, not memory shortage
- Previously measured sherpa-onnx RTF ~1.3–1.9, not stably real-time; sherpa-ncnn RTF ~0.83–0.86, so sherpa-ncnn remains the recommendation

## 7. On-board Audio Output J3 Status

Confirmed:

- J3 is a 4pin XH `AUDIO_OUT` connector
- The board itself has no speaker
- J20 is not a speaker port; it is the `WIFI_LED` indicator connector
- Connecting a passive speaker directly to J3 produced no audible test tone

Current assessment:

- J3 is most likely not a power-amplified output capable of driving a passive speaker, or at least cannot reliably drive a common 4/8Ω speaker
- Exact pinout and output form not yet confirmed against the schematic
- Do not assume any J3 pin is GND, and do not connect one end of the speaker to board GND

Mixer controls configured on board:

```text
LINEOUT Switch: on
LINEOUT volume: 28/31
DAC volume: 200/255
Headphone Switch: on
HpSpeaker Switch: on
```

Playback test command:

```sh
aplay -D hw:0,0 /opt/tone1k-30s.wav
```

At the software level `aplay` executes without error; the problem is in the external output hardware/amplifier/wiring.

Recommended: buy a **true USB sound-card speaker** with these requirements:

- Audio transferred over USB, not USB for power only
- Supports USB Audio Class / driverless / Linux
- Once plugged into a computer it is detected as a USB Audio Device or USB speaker

Do NOT buy ordinary analog speakers that use "USB for power + 3.5mm for audio".

### 7.1 USB Speaker Playback Verification

On 2026-12-19 a true USB sound-card speaker was connected and verified. Current detection:

```text
card 1: Device [USB Audio Device]
USB ID: 1b3f:2008
playback 1 : capture 1
```

Working playback commands:

```sh
amixer -c 1 set Speaker 80%
aplay -D plughw:1,0 /opt/testtone.wav
```

Note you must use `plughw:1,0`, not `hw:1,0`, to play the current mono test WAV. This USB speaker fixedly requires stereo playback; `plughw` lets ALSA automatically perform mono-to-stereo and sample format conversion.

Measured result: when looping a 1 kHz test tone, the user hears a clear tone. An end-to-end voice command verification followed: the user said "打开客厅灯" (turn on the living room light), VAD segmented correctly, ASR output `大开客厅等`, and the rule engine mapped it through misrecognition tolerance to `turn_on living_room_light`, executed successfully in simulation. Both the audio input and output chains are now connected:

```text
USB microphone 08bb:2902 → VAD/ASR/rule engine
rule engine/system tones → USB speaker 1b3f:2008
```

## 8. adb / Windows Git Bash Path Pitfalls

When running adb from Windows Git Bash, `/opt/...` may be auto-converted by MSYS into a Windows path, causing files to be pushed to wrong locations or remote commands to fail to find files.

Recommended first step:

```sh
export MSYS2_ARG_CONV_EXCL='*'
```

Or use forms like `sh //opt/run-ncnn-mic.sh` inside adb shell to avoid the conversion.

## 9. Current Feature Checklist

Verified working:

- Wi-Fi auto-connect
- adb over USB / adb over Wi-Fi
- USB microphone recognition
- 48 kHz recording
- sherpa-ncnn offline Chinese recognition
- sherpa-ncnn real-time Chinese recognition
- Boot-time auto-load of USB Audio drivers
- Boot-time restore of audio mixer state
- CPU locked to 1.2 GHz at boot
- Boot-time auto-start of the VAD segmented recognition service
- ruleintel rule engine runs on the board's Python 3.7 and is wired to VAD output for fixed-command tolerance mapping
- USB sound-card speaker playback verified; playback device currently `plughw:1,0`
- VAD service auto-selects the original microphone by USB ID, avoiding grabbing the wrong `hw:1,0` after the USB speaker is attached
- End-to-end voice command verification passed: `大开客厅等` tolerantly maps to `turn_on living_room_light`

Not yet completed / to be confirmed:

- Exact J3 pinout
- Whether J3 needs an external amplifier
- Actual sound verification of the on-board analog audio
- A real wake-word/KWS frontend
- ARMv7 build of the newer sherpa-ncnn with hotword support

## 10. Command Cheat Sheet

Real-time recognition auto-start control:

```sh
sh /etc/init.d/S48asr start
sh /etc/init.d/S48asr stop
sh /etc/init.d/S48asr restart
```

Manual real-time recognition:

```sh
sh //opt/run-ncnn-mic.sh
```

Offline recognition:

```sh
sh //opt/run-ncnn-file.sh /tmp/input.wav
```

Record 10 seconds:

```sh
arecord -D hw:1,0 -f S16_LE -r 48000 -c 1 -d 10 /tmp/voice48.wav
```

Set USB microphone volume:

```sh
amixer -c 1 sset Mic 12
```

List sound cards:

```sh
cat /proc/asound/cards
```

Inspect recognition processes:

```sh
ps w | grep sherpa | grep -v grep
```

Check memory:

```sh
free -k
```

Check CPU:

```sh
top -n 1
```

## 11. CPU Frequency Locked to 1.2 GHz (2026-12-17)

The T113-i's nominal maximum frequency is 1.2 GHz, but the system runs at only ~1.008 GHz by default.

Measured sherpa-ncnn continuous real-time recognition CPU usage:

| CPU frequency | sherpa-ncnn-alsa CPU usage |
|---|---:|
| 1.008 GHz | ~87.6% |
| 1.2 GHz | ~77.4% |

Boot script installed:

- On board: `/etc/init.d/S41cpufreq`
- Local backup: `H:\myc\S41cpufreq`

Verified after reboot:

```text
/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq = 1200000
/sys/devices/system/cpu/cpu1/cpufreq/scaling_cur_freq = 1200000
```

Chip temperature during testing ~39°C. Locking the high frequency does not reduce total computation, but improves real-time headroom; the cost is higher power consumption and heat.

## 12. Chinese conv-emformer int8 Small Model (2026-12-17)

Downloaded and deployed:

```text
csukuangfj/sherpa-ncnn-conv-emformer-transducer-2022-12-08
```

On-board model directory:

```text
/opt/model-emformer-zh-int8/
```

Key files:

```text
encoder_jit_trace-pnnx.ncnn.int8.param/bin
decoder_jit_trace-pnnx.ncnn.param/bin
joiner_jit_trace-pnnx.ncnn.int8.param/bin
tokens.txt
```

On-board scripts:

```sh
/opt/run-emformer-mic.sh
/opt/run-emformer-file.sh /path/to/input.wav [num_threads]
```

Local backups:

- `H:\myc\emformer-zh-model\`
- `H:\myc\run-emformer-mic.sh`
- `H:\myc\run-emformer-file.sh`

### 12.1 Comparison with Zipformer 14M

Offline test on the same real human voice recorded through the USB microphone, approximate results:

| Metric | Zipformer 14M | conv-emformer int8 |
|---|---:|---:|
| RTF | ~0.73 | ~0.49 |
| wall time | ~5.8 s | ~3.6 s |
| user CPU time | ~9.9 s | ~6.4 s |
| real-time process RSS | ~64 MB | ~40 MB |
| real-time process CPU | ~77–91% | ~52% |

On the models' own clean Chinese test audio, both are close in accuracy; on the current low-cost USB microphone recordings, conv-emformer is slightly worse on some colloquial characters, but clearly better in speed, memory, and CPU usage.

Conclusions:

- For open-domain recognition accuracy, Zipformer 14M is slightly better;
- For low power, low latency, and fixed-command recognition, conv-emformer int8 is more suitable;
- The current VAD segmented recognition service uses conv-emformer int8 by default.

## 13. VAD Segmented Recognition Service (Current Default)

### 13.1 Design Goals

The original continuous real-time recognition kept running the neural network even in silence, with CPU near full load long-term. The target scenario is "execute commands after waking", where most of the time there is no valid speech, so the design changed to:

```text
USB microphone native 48 kHz continuous sampling
→ high-quality downsampling to 16 kHz via Python/audioop
→ 100 ms frame RMS energy VAD
→ ~300 ms continuous threshold excess counts as speech start
→ keep ~500 ms of pre-roll audio
→ end segment after ~700 ms of silence
→ run sherpa-ncnn only on speech segments
→ delete temporary WAV
→ output JSON and call optional hook
```

This way the ASR neural network does not run when quiet, and average CPU drops dramatically.

### 13.2 File Locations

On-board service:

```text
/opt/vad_asr_service.py
```

Local backup:

```text
H:\myc\vad_asr_service.py
```

Boot script:

- On board: `/etc/init.d/S48asr`
- Local backup: `H:\myc\S48asr`

Default recognition script:

```text
/opt/run-emformer-file.sh
```

Results file:

```text
/tmp/asr-results.jsonl
```

Runtime status log:

```text
/tmp/vad-asr-status.log
```

Optional hook:

```text
/opt/asr-hook.sh
```

If `/opt/asr-hook.sh` exists and is executable, the service invokes it with the recognized text as the first argument:

```sh
/opt/asr-hook.sh "recognized text"
```

### 13.3 Start, Stop, and Boot Verification

Control commands:

```sh
sh /etc/init.d/S48asr start
sh /etc/init.d/S48asr stop
sh /etc/init.d/S48asr restart
```

Verified on reboot 2026-12-17:

```text
python3 /opt/vad_asr_service.py
arecord -D hw:1,0 -f S16_LE -r 48000 -c 1 -t raw
```

After boot the CPU is still at 1.2 GHz, the VAD service runs automatically, `MemAvailable` ~458 MB.

### 13.4 Quiet-state Resource Usage

Measured quiet state:

```text
python3 RSS: ~6 MB
arecord RSS: ~2 MB
Python + arecord combined CPU: ~0.5–0.7%
```

Compared with the original continuous real-time recognition:

- Zipformer continuous recognition: ~77–91% CPU
- conv-emformer continuous recognition: ~52% CPU
- VAD quiet state: ~0.5–0.7% CPU

So the goal of "lowering average CPU in quiet environments" is established.

### 13.5 Segmentation and Recognition Measurements

Test sentences:

1. `你好，今天天气怎么样` (Hello, how is the weather today)
2. `打开客厅灯` (turn on the living room light)
3. `关闭客厅灯` (turn off the living room light)

VAD correctly cut 3 segments, segment lengths approximately:

```text
2.9 s
2.0 s
2.2 s
```

conv-emformer int8 greedy recognition results:

```text
你要倾天天气什么样
他开客厅灯
管壁客厅灯
```

Typical end-to-end latency:

```text
打开客厅灯: ~1.5 s
关闭客厅灯: ~1.7 s
weather long sentence: ~2.0 s
```

End-to-end latency here means from VAD segment end to recognition text output, including the ~700 ms trailing-silence judgment time.

### 13.6 Privacy Boundary

Privacy improvements of the current scheme:

- The full ASR neural network does not run when quiet;
- Ambient audio is not continuously saved in full;
- Temporary WAVs contain only short segments judged as speech by VAD;
- Temporary WAVs can be deleted immediately after recognition by default;
- `/tmp` retains only recognition text JSON and small status logs.

But it is still not a true wake-word system: any voice-like sound may trigger segmented recognition. If the product goal is "recognize commands only after the wake word is spoken", a KWS/wake-word frontend should still be added later.

For debugging, segment audio can be retained via environment variable:

```sh
VAD_DEBUG_WAV=/tmp/vaddbg
```

Do not set this variable in production. When set, each segment is saved as `/tmp/vaddbg-*.wav` — privacy-sensitive, delete after testing.

### 13.7 Configurable Items

`S48asr` uses by default:

```sh
ASR_SCRIPT=/opt/run-emformer-file.sh
```

To switch to Zipformer:

```sh
ASR_SCRIPT=/opt/run-ncnn-file.sh
```

The VAD service itself reads `ASR_SCRIPT` from the environment.

## 14. Recognition Accuracy, Hotwords, and Rule Engine Recommendations

### 14.1 Current Error Characteristics

Greedy output comparison of both models on the same batch of VAD-segmented audio:

| Original sentence | Zipformer 14M | conv-emformer int8 |
|---|---|---|
| 你好，今天天气怎么样 | 你要青天天天气什么样 | 你要倾天天气什么样 |
| 打开客厅灯 | 打开客客客厅灯 | 他开客厅灯 |
| 关闭客厅灯 | 管壁客厅灯 | 管壁客厅灯 |

Conclusions:

- The device noun `客厅灯` is basically stably recognized;
- `关闭` is frequently recognized as the phonetically close `管壁`;
- Zipformer is slightly better on `打开` but duplicates characters;
- conv-emformer is clearly faster and more memory-efficient;
- The current errors look like a composite of "low-cost microphone + small model + unconstrained open decoding", not VAD segmentation errors.

`modified_beam_search` without hotwords shows no clear accuracy improvement but roughly doubles cost, so using it alone is currently not recommended.

### 14.2 Hotword Boosting Validation

On PC, hotword experiments were run with sherpa-ncnn 2.1.10 on the same three audio segments. The hotword format requires units/characters separated by spaces, e.g.:

```text
打 开
关 闭
客 厅 灯
天 气
你 好
```

Effects of hotwords + `modified_beam_search`:

- `关闭客厅灯` can be corrected to the accurate `关闭客厅灯`;
- Zipformer outputs `打开客客厅灯` for `打开客厅灯`, close enough for rule engine matching;
- conv-emformer still outputs `他开客厅灯` for `打开客厅灯`;
- Excessive hotword scores produce hallucination, e.g. repeatedly inserting `你好` into the weather sentence.

Conclusion: hotwords do improve fixed command words, but they are not a panacea; fixed-command scenarios should still combine with rule-engine tolerant matching.

Note: the current on-board `/opt/ncnn/sherpa-ncnn` is an old binary; passing a hotwords file just prints usage — no hotword support. To actually deploy hotwords, a newer sherpa-ncnn must be built for ARMv7 hard-float, or a small recognition client written/cross-compiled against the newer `libsherpa-ncnn-c-api.so`. This work has not yet been deployed to the board.

**Update 2026-12-21: see section 25 — the beam width was the missing variable; with `num_active_paths=8` hotwords DO fix the critical errors on both models including conv-emformer.**

### 14.3 Rule Engine Tolerance Recommendations

For home control, open-domain ASR text should not be treated as the sole precise input. The rule engine should normalize by "action + device/location", e.g.:

Action synonym/misrecognition table:

```text
打开、开灯、他开、大开、打并 → turn_on
关闭、关掉、关壁、管壁、关灯的 → turn_off
```

Device synonyms:

```text
客厅灯、客厅的灯、客客厅灯 → living_room_light
```

Example inference:

```text
他开客厅灯       → turn_on living_room_light
打开客客客厅灯   → turn_on living_room_light
管壁客厅灯       → turn_off living_room_light
关闭客厅灯       → turn_off living_room_light
```

This suits low-compute embedded devices better than pursuing 100% correct open-domain speech recognition.

## 15. Hardware Acceleration Conclusions

T113-i ASR-related hardware capabilities:

| Module | Conclusion |
|---|---|
| Cortex-A7 NEON | The main acceleration actually in use today; ncnn already uses it |
| NPU | Not present in the chip |
| Programmable 3D GPU | Not present |
| G2D | Only image scaling/rotation/blending; cannot accelerate ASR |
| Video codec | Only for H.264/H.265/JPEG; cannot accelerate ASR |
| Crypto engine | AES/SHA/RSA, unrelated to ASR |
| HiFi4 DSP | Exists in theory, but no ready firmware/backend; high porting cost |
| C906 RISC-V | Exists in theory, but not currently used by Linux as a general CPU; needs remoteproc/firmware/IPC, high cost |

Therefore the realistic short-term optimization order is:

1. Lock CPU to 1.2 GHz;
2. Use int8 small models;
3. Use VAD segmentation to avoid continuous ASR;
4. Use hotwords/rule engine to constrain fixed commands;
5. If necessary, evaluate KWS or DSP porting later.

## 16. Recommended Product Architecture

Current prototype:

```text
VAD → segmented ASR → text hook
```

It validates low-power segmented recognition but is not yet a complete "wake then execute".

Recommended final architecture:

```text
low-cost local sampling
→ small KWS/wake-word detection
→ open a 3–5 second command window after wake
→ conv-emformer/Zipformer segmented recognition
→ hotword or fixed-command constrained decoding
→ rule engine normalizes actions and devices
→ local automation/API execution
→ USB speaker plays confirmation tone/TTS
```

If KWS is not yet implemented, the current VAD scheme can be used, but product documentation should make clear: VAD triggers recognition on all voice-like sounds and does not constitute a wake-word privacy boundary in the strict sense.

## 17. ruleintel Home Voice Rule Engine Integration (2026-12-17)

### 17.1 Integration Status

The user's own rule intelligence system has been integrated into the on-board VAD recognition chain:

- Upstream repo: `highhandli/rule-intelligence`
- Implementation used: `implementations/devin_r7`
- Local source copy: `H:\myc\rule-intelligence-zip\rule-intelligence-main\implementations\devin_r7\src\ruleintel\`
- On-board install location: `/opt/ruleintel/ruleintel/`
- Voice adaptation layer: `/opt/home_voice_rules.py`
- Local adaptation backup: `H:\myc\voice_control\home_voice_rules.py`

The adaptation layer runs inside the `/opt/vad_asr_service.py` process directly, no longer spawning a separate Python process per command. This avoids the ~1.2 s repeated cost of importing ruleintel each time.

Current chain:

```text
USB microphone 48 kHz
→ VAD segmentation
→ conv-emformer int8 offline recognition
→ home_voice_rules.py text normalization
→ ruleintel.action Planner/Executor
→ device action events / optional device control hook
```

Open-domain non-command input is forwarded to `RuleIntelligenceSystem.ask()`; that system currently defaults to quantitative rules / greenhouse demo domains, so ordinary weather sentences return `not_applicable` and do not falsely trigger home actions.

### 17.2 Python 3.7 Compatibility Patches

The repo declares a target of Python 3.10+, but only a small number of Python 3.7 runtime blockers were actually found. Minimal compatibility patches were made in both the local copy and the on-board copy:

1. `premise_truth.py`: `typing.Protocol` gains an ImportError fallback;
2. `dsl.py`: runtime type alias `list[Any]` changed to `typing.List[Any]`;
3. `learning.py`: runtime type alias `tuple[str, Any]` changed to `typing.Tuple[str, Any]`.

On-board verification results:

```text
python3 -m compileall /opt/ruleintel/ruleintel: passed
43 ruleintel submodules imported one by one: 0 failures
RuleIntelligenceSystem() import/init: success
ask('1+1=?'): answered / 2
```

First import of ruleintel takes ~1.2 s; once resident there is no repeat cost. `RuleIntelligenceSystem` initialization itself is ~5–20 ms; the first `ask()` costs ~1.4 s due to lazy initialization, subsequent similar failure paths ~20 ms.

### 17.3 Command Normalization and Tolerance Strategy

Config files:

- On board: `/opt/home_voice_rules.json`
- Local: `H:\myc\voice_control\home_voice_rules.json`

Currently preset devices:

```text
living_room_light  客厅灯
bedroom_light      卧室灯
kitchen_light      厨房灯
bathroom_light     卫生间灯
```

Action tolerance examples:

```text
打开、开启、开灯、开一下、他开、大开、开 → turn_on
关闭、关掉、关上、关灯、关壁、管壁、管闭、关 → turn_off
```

Device names allow longest-alias-first exact matching, and device aliases of length ≥ 3 allow at most 1 character edit-distance tolerance; action words only do explicit alias matching, no fuzzy guessing, to avoid wrongly controlling devices.

Text normalization strips whitespace/punctuation and compresses runs of 3+ repeated characters, e.g.:

```text
打开客客客厅灯 → 打开客厅灯
```

### 17.4 Measured Misrecognition Mapping Verification

`test_board_voice_rules.py` has been run in the on-board Python 3.7 environment with all results passing:

| ASR text | Normalized/matched result | ruleintel action |
|---|---|---|
| `他开客厅灯` | `turn_on living_room_light` | `home.living_room_light.turn_on.v1` |
| `打开客客客厅灯` | `turn_on living_room_light` | `home.living_room_light.turn_on.v1` |
| `管壁客厅灯` | `turn_off living_room_light` | `home.living_room_light.turn_off.v1` |
| `关壁客厅灯` | `turn_off living_room_light` | `home.living_room_light.turn_off.v1` |
| `关闭客厅灯` | `turn_off living_room_light` | `home.living_room_light.turn_off.v1` |
| `你好今天天气怎么样` | non-command, forwarded to ruleintel open input | no device action |

Test exit code: `0`, failures: `0`.

### 17.5 Execution Semantics and Current Limits

ruleintel `Planner/Executor` uses declarative rules:

```text
rule_id: home.<device>.<action>.v1
effect: home.<device>.on = true/false
verification: post-execution state must equal target value
contraindication: execution forbidden when system.lockout = true
```

State file:

```text
/tmp/home-device-state.json
```

Action events:

```text
/tmp/home-actions.jsonl
```

VAD recognition results now include a nested `rule_result` field, still written to:

```text
/tmp/asr-results.jsonl
```

Real relays/GPIO/MQTT are not yet connected, so the default execution is "simulated execution": the rule system updates internal state and writes the intent to `/tmp/home-actions.jsonl` without controlling real devices.

To connect real devices, copy and adapt the example:

```sh
cp /opt/device-action-example.sh /opt/device-action.sh
chmod +x /opt/device-action.sh
```

Hook argument conventions:

```text
$1 ACTION       turn_on / turn_off
$2 DEVICE       living_room_light etc.
$3 VALUE        1 / 0
$4 RAW_TEXT     original ASR text
```

Only hook exit code 0 counts as external execution success; otherwise the rule execution is not accepted as successful.

### 17.6 Service Integration and Resource Usage

The `/opt/vad_asr_service.py` startup log now shows:

```text
rule_engine=on
```

One quiet-state sample after integration:

```text
python3 /opt/vad_asr_service.py RSS: ~9.6 MB
arecord RSS: ~1.8 MB
Python 5-second jiffies sample: ~1.2% single-core CPU
```

Compared with ~6 MB Python RSS before the rule engine was connected, the increase is ~3–4 MB; in the quiet state the ASR neural network still does not run, and the rule engine only runs after text is recognized.

`/opt/asr-hook.sh` remains as a debug/external integration entry. Normally the VAD process calls the rule engine in-process; only when rule engine initialization fails does VAD fall back to invoking this hook.

The rule engine can be disabled in the startup environment with:

```sh
RULE_ENGINE=0
```

## 18. GitHub Downstream Repo and Licensing Boundary (2026-12-17)

Public downstream repo created and pushed:

```text
https://github.com/highhandli/rule-intelligence-offline-voice-box
```

Repo positioning: **T113 offline voice box / offline voice gateway**, retaining the full history of `highhandli/rule-intelligence` and adding T113-specific implementation.

Upstream baseline commit:

```text
24a1bcffecfb69a23ec94986a3da47128f9fe0e9
```

Remote main commit at initial verification (later commits will advance it):

```text
bdbbb33f4316513cd779f3b8af3d06fc64ba89bd
```

Repo governance rules:

1. Engine-generic fixes are developed in upstream `rule-intelligence`, then synced one-way downstream;
2. T113/VAD/voice tolerance/deployment scripts/hotwords/hardware integration stay only in the downstream repo;
3. `COMPAT.md` records the Python 3.7 compatibility patches and must be re-reviewed on every upstream sync;
4. `LICENSING.md` makes clear that AGPL-3.0 applies only to rule-intelligence/devin_r7 and downstream code combined with it;
5. External components like sherpa-ncnn, sherpa-onnx, ncnn, ALSA, and model files keep their own licenses and are not redistributed in the downstream repo.

Local checkout currently at:

```text
H:\myc\rule-intelligence-offline-voice-box
```

The directory name matches the canonical GitHub repo name `rule-intelligence-offline-voice-box`.

## 19. USB Speaker Feedback Tones and Real Voice Playback (2026-12-19)

### 19.1 Feedback Tone Design

`/opt/vad_asr_service.py` now has USB speaker feedback tones. The service auto-generates short WAVs in `/tmp`, independent of external audio files:

```text
/tmp/vad-feedback-ack.wav     speech segment received, recognition started
/tmp/vad-feedback-ok.wav      rule action executed successfully or already in target state
/tmp/vad-feedback-error.wav   device/action recognized but execution or verification failed
```

The playback device is auto-selected by USB ID `1b3f:2008`, currently usually `plughw:1,0`. Can be overridden with environment variables:

```text
FEEDBACK_AUDIO=0              disable feedback tones
ASR_PLAYBACK_DEVICE=...       directly specify playback device
ASR_PLAYBACK_USBID=...        change USB speaker VID:PID
```

### 19.2 Real Voice Playback Verification

A test file generated with Windows Chinese TTS was pushed to the board:

```text
/opt/voice-test-zh.wav
Signed 16 bit Little Endian, Rate 22050 Hz, Mono
```

Playback command:

```sh
aplay -D plughw:1,0 /opt/voice-test-zh.wav
```

The user confirmed hearing real human voice, showing the USB speaker can play normal speech WAVs, not just tones.

### 19.3 Speaker Self-triggering Problem and Half-duplex Protection

Measured finding: when real voice is played externally, the USB microphone picks up the speaker sound and triggers VAD, and may even be misrecognized by ASR as a command-like phrase. This is a problem every voice box must handle.

Half-duplex protection has been added inside the service:

1. When playback is invoked internally, the audio duration is recorded;
2. During playback, microphone input is discarded — noise floor is not updated and VAD does not engage;
3. An extra ~0.45 s guard time is kept after playback ends;
4. Future real voice announcements/TTS must reuse the same internal playback interface.

Note: this only protects service-internal playback. If other processes call `aplay` directly, the VAD service cannot know the playback duration and may still be triggered. System sounds should later be unified through the feedback/announcement module.

### 19.4 End-to-end Feedback Verification

Measured with the user saying "关闭客厅灯" (turn off the living room light):

```text
ASR: 管壁客厅灯
rule action: turn_off living_room_light
status: executed
ASR time: 1.026 s
RTF: 0.489
end-to-end latency: 1.54 s
```

After rule execution the success tone played, and no new round of `speech-start` appeared in the log — the internal feedback tone did not re-trigger recognition.

Execution is still simulated; real GPIO/relay/MQTT control requires implementing `/opt/device-action.sh` later.

## 20. Xiaolv Assistant, Wake Words, and Persistent Rule Grammar Boundary (2026-12-19)

### 20.1 Assistant Naming and Preset Wake Words

The voice assistant's Chinese name is **小律** (Xiaolv). The open-source edition plans to provide a small number of validated preset wake words; custom wake words fit better as a later commercial-edition capability, because they require model training, validation, signing, and licensing — not just editing a text config.

Current configuration at:

```text
/opt/home_voice_rules.json
```

Key fields:

```json
{
  "assistant": {
    "name": "小律",
    "wake_required": false,
    "wake_words": ["小律小律", "小律同学"],
    "allow_custom_wake_word": false
  }
}
```

This is currently only **text-level wake word normalization**, not a strict acoustic KWS frontend. Therefore `wake_required` defaults to `false`, to avoid hurting usability while the old sherpa-ncnn lacks hotword/KWS support.

### 20.2 Immediate Command vs Persistent Rule Boundary

First version of the grammar boundary:

```text
打开客厅灯                 → execute immediately
天黑时打开客厅灯           → rule_candidate, not executed
以后天黑都打开客厅灯       → rule_candidate, not executed
```

Persistent rule candidates are currently only parsed — not saved, not scheduled, not triggered. The return structure contains:

```text
status: rule_candidate
when:  dark
then:  turn_on living_room_light
confirmation_required: true
persisted: false
```

Example confirmation text:

```text
我理解为，天黑以后自动打开客厅灯。要保存这条规则吗？
(I understand: automatically turn on the living room light after dark. Save this rule?)
```

Still to implement: rule saving, user confirmation, rule listing, delete/undo, scheduler, sensor input, and trigger execution.

### 20.3 Real ASR Misrecognitions and Tolerance

On-board measured findings:

```text
小律小律 → 小丽小丽
天黑     → 天来 / 天台
```

Corresponding aliases have been added, and the following three inputs added to on-board regression tests:

```text
小律小律天黑打开客厅灯
小丽小丽天来打开客厅灯
小丽小丽天台打开客厅灯
```

All three should return `rule_candidate` and must not execute device actions.

Note: `天台` (rooftop) is a real word and cannot be unconditionally treated as `天黑` (dark). Therefore rule-trigger matching gained positional protection: **dark-type trigger words must appear before the action/device**. For example:

```text
天台打开客厅灯   → may be tolerantly parsed as a 天黑 misrecognition
打开天台灯       → must NOT be parsed as a 天黑 rule
```

This is only short-term tolerance. The more reliable long-term solution is still newer sherpa-ncnn hotwords or a real KWS/wake-word frontend.

## 21. DOP/HTTP Downstream Device P0 and Real Voice Closed Loop (2026-12-19)

### 21.1 P0 Device Interface Chain

This section records the first-phase downstream device adaptation oriented to "device capability/state/event". Rather than waiting for real ESP32-S3/86-panel firmware, a mock controller simulates the same HTTP JSON contract on the T113 board:

```text
voice text
→ home_voice_rules
→ /opt/device-action.sh
→ device_adapter_dop.py
→ HTTP JSON
→ mock_esp32_device_server.py
→ state changes / event sequences / three-layer receipts
```

First-version interface:

```text
GET  /dop/v1/controller
GET  /dop/v1/devices/{device_id}/descriptor
GET  /dop/v1/devices/{device_id}/state
POST /dop/v1/command
GET  /dop/v1/events?since_seq=0
```

The mock controller currently exposes:

```text
living_room_light
bedroom_light
light_sensor_01
```

Key constraint: a bare `ok` is not acceptable. Receipts must distinguish three layers:

```text
protocol_status    protocol/HTTP/JSON layer
business_status    whether device capability/parameters are accepted
execution_status   whether actual execution completed
```

### 21.2 Structured Test Results

Passed on board:

```text
dop-adapter-test-failures=0
dop-voice-integration-failures=0
voice-rule-test-failures=0
```

Coverage includes:

- `打开客厅灯` genuinely sets `on` via HTTP;
- `关闭客厅灯` genuinely sets `off` via HTTP;
- `客厅灯开着吗` only queries, no switching action executed;
- events retain `source=voice_command`;
- audit logs contain three-layer receipts;
- unknown devices, illegal states, sensor-unsupported actions are rejected at the business layer;
- when local state desynchronizes from the downstream device, correction happens before continued execution.

### 21.3 State Desync Correction

Real voice testing exposed a key problem: the rule engine locally believed the light was on, but the downstream device was actually off. The old logic directly returned `already_in_state`, so the user saying "打开客厅灯" produced no actual command.

Current fix:

```text
If the Planner thinks "already in target state"
→ first query the real device state via DOP
→ if real state disagrees with local state, write device_state_correction
→ re-plan and execute the command
```

Measured log:

```text
raw_text: 大开客厅灯
state_corrected_before_execute: true
actual_state before: off
set_state result: on
protocol_status: ok
business_status: accepted
execution_status: done
```

This is not a corner-case optimization but a required capability of downstream device systems, because panel buttons, physical switches, device reboots, or other controllers can all change real state.

### 21.4 Query and Misexecution Protection

Measured query sentences show these ASR errors:

```text
客厅灯开着吗 → 更开什么
客厅灯开着吗 → 客厅等开展吗
```

Not every erroneous text can be hard-mapped into a query, but some error forms reveal safety boundaries that must be held:

1. An interrogative sentence must not execute `turn_on` merely because it contains `开`;
2. When query vs control cannot be determined, return `unclear_query`;
3. When an unknown prefix appears before the action, do not silently treat it as an immediate command.

Current regression cases:

```text
客厅等开展吗   → query_result, not executed
客厅灯开什么   → unclear_query, not executed
天没打开客厅   → unclear_command_prefix, not executed
客厅灯关闭     → normal immediate command, executable
```

`天没打开客厅` is most likely a misrecognition of "天黑打开客厅灯". The point of unknown-prefix protection: even before this misrecognition is added to aliases, a possible persistent rule must not be mistreated as an immediate light-on command.

### 21.5 Real Voice End-to-end Results

Measured on board 2026-12-19:

```text
User: 打开客厅灯
ASR: 大开客厅灯
Result: DOP/HTTP set_state=on, mock device becomes on

User: 客厅灯开着吗
ASR: 客厅灯开着吗
Result: query_result, power_on=true
Reply: 客厅灯现在是开着的 (the living room light is currently on)
Device action: none
```

This query chain has been fully exercised:

```text
voice → VAD/ASR → rule engine → DOP/HTTP query → mock ESP32-S3 → state receipt → voice feedback
```

### 21.6 Phone-version Comparison Conclusion

In phone-version sherpa comparison, except for `小律` easily being recognized as `小绿`, the sentences `打开客厅灯`, `关闭客厅灯`, `客厅灯开着吗`, `天黑打开客厅灯` are all correctly recognized. This shows the user's accent is not the main problem.

Clear differences between the phone version and the T113 chain:

```text
Phone: sherpa-onnx streaming zipformer bilingual zh-en, 16 kHz streaming endpoint
T113: sherpa-ncnn conv-emformer int8, offline file recognition after local VAD segmentation
```

Therefore T113 misrecognitions more likely come from:

- embedded small models / int8 quantization;
- USB microphone and windscreen structure;
- VAD head/tail truncation;
- the current old sherpa-ncnn lacking hotwords;
- no real acoustic KWS yet.

A comparison after removing the microphone windscreen foam showed some improvement on query sentences, but the sample was too small to attribute conclusively. Priority directions remain newer hotwords, KWS, VAD parameters, and microphone structure testing.

## 22. English Wake Word and English Documentation Plan (2026-12-19)

### 22.1 English Wake Word Direction

The project targets public release on GitHub, so wake and reading paths for English users need to be reserved. Current recommendation:

```text
Chinese assistant name: 小律
Chinese wake words: 小律小律 / 小律同学
English assistant name: Ruley
English wake phrase: Hey Ruley
```

Reasons for choosing `Ruley`:

- Derived from rule, consistent with the rule meaning of "小律";
- More distinctive than `Hey Rule`, lowering false-wake probability in everyday English conversation;
- Easier for English users to pronounce than `Lü`, and more suitable for training an acoustic KWS later;
- The Chinese brand "小律" is preserved; English serves only as the internationalized naming.

Note: as of this section's writing, the English wake phrase is only a documentation decision, **not yet deployed to on-board configuration**. Recommended implementation order:

1. text-level wake phrase normalization;
2. add common ASR misrecognition aliases;
3. add English regression tests;
4. finally evaluate acoustic KWS models.

### 22.2 English documentation note

For international readers, the planned English assistant persona is **Ruley**,
and the candidate wake phrase is **"Hey Ruley"**. The Chinese persona `小律`
remains the primary product name. English documentation should first provide a
concise quickstart and architecture summary; full translation of this deployment
log is not required. The docs must clearly state that wake-word support is
currently text-level compatibility, not a validated acoustic KWS frontend.

*(Note: the project owner later requested a full English version anyway — this
document is the result.)*

## 23. English Wake Phrase Hey Ruley Text-level Implementation (2026-12-20)

### 23.1 Implementation Scope

The English wake phrase has moved from "documentation direction" into first-phase implementation:

```text
canonical wake phrase: Hey Ruley
normalized form:       heyruley
```

The implementation is still **text-level normalization**, not acoustic KWS. To support the English wake phrase, text normalization now strips whitespace/punctuation and lowercases Latin letters; Chinese text is unaffected by case conversion.

Currently added English misrecognition aliases include:

```text
hey really
hey truly
hey ruly
hey rouly
hey ruler
hey rulie
hey ruli
hey rulee
```

These aliases are only stripped as wake words at sentence start; it does not mean the system understands full English commands. The current command grammar is still dominated by Chinese smart-home phrases; English command grammar should be designed as a separate milestone.

### 23.2 Regression Cases

New regression inputs:

```text
Hey Ruley 打开客厅灯
hey truly 打开客厅灯
```

Expected:

```text
Hey Ruley  → wake_word.canonical=true
hey truly  → wake_word.canonical=false
both should strip the wake phrase and continue parsing the Chinese command
```

Host-side regression result:

```text
voice-rule-test-failures=0
```

On-board verification completed 2026-12-20. Both `Hey Ruley` and `hey truly` strip correctly and canonical state is recognized:

```text
Hey Ruley 打开客厅灯  → wake_word.canonical=true
hey truly 打开客厅灯  → wake_word.canonical=false
voice-rule-test-failures=0
```

`/etc/init.d/S48asr` has been restarted. Note pushes to the board must still be converted to LF line endings — Windows CRLF files cannot be pushed directly.

### 23.3 English note

`Hey Ruley` is now a text-level wake phrase compatibility target. It is not yet
an acoustic keyword-spotting model. English wake-word support does not imply full
English command grammar; that grammar should be designed and tested as a separate
milestone.

## 24. Product Name Confirmed as Ruleling (2026-12-20)

After candidate-name searching and discussion, the formal name of the product/box is confirmed as **Ruleling**. The naming meaning is `rule + -ling`, interpretable as "the little keeper of home rules" or "小律灵".

Naming boundaries:

```text
Ruleling          product/box/system brand
小律              Chinese voice assistant persona
Ruley             currently implemented English assistant persona and Hey Ruley wake phrase
pattern           internal pattern engine, rule parsing, and protocol design concept
```

Only the product name is decided this time; no change to implemented wake words, command grammar, or rule engine behavior. `Hey Ruley` remains the current text-level English wake phrase; whether to migrate to `Hey Ruleling` needs separate evaluation of acoustic KWS, false-wake rate, regression tests, and brand consistency — not part of this naming decision.

### 24.1 English note

**Ruleling** is the product/box name: a little rule keeper for the home. It is
not the same layer as the assistant persona. `小律` remains the Chinese persona,
while `Ruley` remains the currently implemented English wake persona. `pattern`
stays as an internal engine/protocol concept rather than the consumer-facing
brand.

## 25. Same-audio Model Comparison and Hotword Breakthrough (2026-12-21)

### 25.1 Memory Correction: 512 MB, Not a Constraint

`MemTotal: 496876 kB` confirms the board carries **512 MB DRAM** (not 128 MB). Even the phone model's 173 MB int8 encoder would fit physically. The binding constraint has always been **compute**, not memory: Cortex-A7 is an in-order 2011-era core, and ncnn already extracts near-peak NEON performance from it. No OS-level tuning can close a 5–10× compute gap.

### 25.2 Decisive Same-audio Experiment

A real voice segment was captured through the production path (`VAD_DEBUG_WAV`, exactly what the recognizer hears). The user confirmed the audio sounds **clear** when played back on PC. The same 4-second WAV was then decoded by three models:

| Model | Result on `小律小律，打开客厅风扇` (wake + turn on living room fan) | Notes |
|---|---|---|
| Phone model (sherpa-onnx zipformer bilingual zh-en 2023-02-20, int8, run on PC) | `小丽小丽打开客厅风扇` — command part **100% correct** | reference accuracy |
| conv-emformer int8 ncnn (current production) | `小绿小丽打开客厅封上` — 风扇 wrong | fast, RTF ~0.55 |
| zipformer-14M ncnn | `小玉是有利打开客客客厅封上` — worst | RTF ~1.0 |

Conclusions:

- The audio chain (microphone, gain, capture) is exonerated — clear audio in, wrong text out;
- The accuracy gap is **model capability**, not user pronunciation or hardware noise;
- Both small ncnn models share the systematic error 风扇→封上/封丧/封山/风沙, so switching between them gains nothing;
- The phone model cannot be adopted: onnxruntime on Cortex-A7 measures RTF 1.3–1.9 (slower than real-time), even though memory now permits it.

### 25.3 Hotword Breakthrough: Beam Width Was the Missing Variable

Earlier experiments (section 14.2) concluded hotwords helped zipformer but not conv-emformer. Re-testing on PC with the clean production audio and a parameter sweep revealed the missing variable: **`num_active_paths` (beam width)**. With the default beam of 4, hotword paths are pruned before the boost can matter. Sweep results:

```text
zipformer hw3.0 beam4 → 小律小利打开客客客厅封上     (still wrong)
emformer hw3.0 beam4  → 小弟小丽打开客厅封上         (still wrong)
zipformer hw3.0 beam8 → 小律小律打开客客客厅风扇     (wake word perfect, 风扇 correct!)
emformer hw3.0 beam8  → 小弟小丽打开客厅风扇         (风扇 correct; wake-word deviation covered by aliases)
emformer hw8.0 beam4  → 小绿小律打开客厅风扇         (correct but high scores hallucinate elsewhere)
```

Key findings:

- **hotwords_score 3.0 + num_active_paths 8** is the current sweet spot;
- Score 8.0 hallucinates (inserts extra hotwords, e.g. a duplicated 打开);
- conv-emformer + hotwords + beam8 yields fully correct device words (客厅, 风扇) — the earlier "emformer cannot be fixed" conclusion is retracted;
- Cost: beam8 roughly doubles decode time vs greedy. Estimated on-board RTF ~0.9–1.1 for emformer int8 (vs ~0.55 greedy), pushing end-to-end command latency from ~2.5 s to ~4 s. Acceptable for now; beam6 may be a better trade-off and should be tested;
- zipformer with beam8 even got the wake word 小律小律 exactly right, but its fp32 cost makes it marginal on Cortex-A7.

### 25.4 Deployment Blocker: ABI Mismatch

Hotwords require sherpa-ncnn ≥ ~2.1.x. The on-board binary predates hotword support (binary contains `modified_beam_search` but zero `hotword` strings). A piwheels-style Python binding (`_sherpa_ncnn.cpython-37m-arm-linux-gnueabihf.so` + libs, sherpa-ncnn 2.1.10) exists locally — but it is built for the **hard-float (armhf) ABI**, while the board's Python 3.7 uses the **soft-float ABI** (`/lib/ld-linux.so.3`). Hard-float libraries cannot be loaded into the soft-float Python process (`internal error` from the dynamic linker). The board does carry a full armhf glibc runtime in `/opt/sherpa/lib` — hard-float binaries run fine as standalone executables, just not inside the system Python.

Official sherpa-ncnn releases ship only Android/Windows/wasm artifacts — no linux-armv7l prebuilt exists in any release. Therefore deployment requires either:

1. **Cross-compiling sherpa-ncnn (CLI or C-API client) for ARMv7 hard-float** — the clean end state; static linking avoids all runtime library coupling; or
2. **Extracting a Debian armhf python3.7 userland** and running the existing hard-float Python binding inside it — zero compilation, but fragile dependency assembly.

This work is the next planned milestone. Hotword file format for cjkchar models: characters space-separated, one hotword per line (e.g. `风 扇`, `客 厅 风 扇`).

### 25.5 Recording-chain Pitfall Documented During This Investigation

Direct `arecord` test recordings outside the service produced noise-only audio (no speech captured) even though mixer settings looked correct, while the service's own capture path works reliably. Root cause not yet fully isolated (suspect capture window timing / device contention). Practical consequence: **for recognition-quality experiments, always capture through the production VAD service with `VAD_DEBUG_WAV` enabled** — that audio is guaranteed to be what the recognizer actually processes.


### 25.6 Cloud cross-compile landed and final parameters (2026-12-22 update)

The hotword-capable armv7 static binary was cross-compiled via the repo's
GitHub Actions workflow (`.github/workflows/build-sherpa-ncnn-armv7.yml`,
build logic in `ci/build-sherpa-ncnn-armv7.sh`) and deployed to
`/opt/ncnn/sherpa-ncnn-hw`. Key build decisions: ncnn uses its bundled
simpleomp instead of libgomp (otherwise the fully static link fails); the
alsa target is skipped entirely (the board uses file-based recognition
through the VAD service, so sherpa-ncnn-alsa is unnecessary); and
`num_active_paths=8` is patched into the CLI source at build time.

**Final parameters: hotwords_score 4.0 + num_active_paths 8** (not the
previously recorded 3.0). Real usage produced audio with weaker acoustic
evidence than the test samples — same user, same sentence, one marginal
recording where hw3.0 could not flip "fan" away from the misrecognition
but hw4.0 could. Higher scores (6.0+) raise hallucination risk; 4.0 is the
minimum effective dose.

Hotwords file format clarified:

- The canonical sherpa hotwords format is **one word per line, characters
  separated by spaces** (e.g. the two characters of "fan" separated),
  because matching runs over tokens.txt units; the python binding drops
  unspaced lines with `Cannot find ID for hotword`;
- the master-branch CLI tolerates unspaced lines (greedy internal
  segmentation against the token table) and produces identical results,
  but the spaced format remains the correct form — and is what
  `gen_hotwords.py` emits;
- the board's `/opt/hotwords.txt` (20 entries) is generated from
  `home_voice_rules.json` covering wake words, canonical device names,
  action verbs, room names and type words.

A subtle regression was also fixed: replugging the USB microphone
re-enumerates the sound cards and **resets capture gain to zero**, while
S48asr hardcoded `amixer -c 1` which then hit the wrong card — the service
ended up decoding noise floor. `vad_asr_service.py` now locates the actual
card by USB id and sets the gain every time capture opens
(`capture-gain card=N gain=12`), making replugs safe.


### 25.7 Future direction archived: enrollment recordings for dialect speakers

(2026-12-22 product discussion — parked, not implemented)

Background: China has many dialects and some users prefer speaking them
rather than Mandarin. Dialects differ from accents in kind, not degree:
an accent is a shift within the same phoneme system (absorbable by
aliases/hotwords), while a dialect is a **different phoneme system** —
text-layer aliases cannot solve it because the written form of a
dialect pronunciation may not correspond to any candidate at all.

Idea: during commissioning, the user records each device name/command
**in their own dialect**, and the system uses the recordings themselves
as the matching reference (acoustic matching, bypassing text entirely).
This fits the existing commissioning philosophy that the user's own
language habits decide what devices are called — for dialect users the
lexicon literally is their recording set. Candidate techniques: DTW or
speaker-dependent acoustic embeddings; whether the T113 has enough
compute needs measurement — hotword-style candidate narrowing followed
by fine-grained comparison may be the practical path.

Companion observation (already validated): systematic accent deviations
like Cantonese merging certain syllables are exactly what exact aliases
are designed for (on 2026-12-22 the front door gained such aliases) —
systematic deviation is cheap to cover and deterministic, unlike random
misrecognition.


### 25.8 Pinyin-normalized matching and the clarification dialogue state machine (evening of 2026-12-19)

**Root cause**: ASR errors are phonetic, not orthographic. A misheard phrase may be equidistant to two device names in character edit distance while being phonetically close to only one of them. The character-blind engine could not tell near-homophones from genuine ambiguity, producing false conflicts.

**Pinyin normalization**: both recognized text and alias tables are converted to toneless pinyin before edit-distance matching. Exact-homophone misspellings collapse to distance 0 and count as exact matches with no alias maintenance at all, while merely look-alike characters that sound nothing alike still hit the confirmation gate. pypinyin 0.56.0 is vendored at `/opt/pypinyin-pkg` (verified on the board's python 3.7); the engine degrades gracefully to character-only matching when the library is absent.

**Clarification dialogue state machine**: `device_conflict` and `device_confirm_required` are no longer dead ends. The engine persists the open question to `/tmp/home-clarify-state.json` (20s TTL, shared by the injection and audio pipelines) and resumes the original command once the user answers:

- Confirmations ("did you mean the living room light?"): yes/yeah executes, no/cancel aborts
- Conflicts ("which device?"): a bare type word suffices ("fan"), and even a misheard homophone answer resolves through pinyin containment matching — the user's reply itself is subject to ASR errors, which is exactly why this layer is a prerequisite for a usable dialogue
- Replies need no wake word inside the dialogue context; issuing a fresh wake-word command abandons the pending dialogue
- Voice feedback upgraded in step: per-device confirmation prompts, a cancellation acknowledgement, and a re-ask prompt for unintelligible replies

**Test coverage**: 14/14 local unit scenarios, three end-to-end injection scenarios on the board, and a live voice test of the full dialogue loop.
