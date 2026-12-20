# MYD-YT113i Offline Voice Box — Deployment Guide

Product: **Ruleling** (the box/system). Assistant persona: **小律** (Chinese),
**Ruley** (English, text-level wake phrase `Hey Ruley`).

This is the English deployment guide for the T113 embedded target. It is a
practical summary, not a full translation of the Chinese deployment log
[`MYD-YT113i-语音识别部署记录-2026-12-16.md`](MYD-YT113i-语音识别部署记录-2026-12-16.md),
which remains the authoritative detailed record with measurements and history.

## 1. Hardware and system environment

| Item | Value |
|---|---|
| Board | MYIR MYD-YT113i |
| SoC | Allwinner T113-i, dual-core Cortex-A7 (ARMv7 hard-float) |
| CPU | locked to 1.2 GHz at boot |
| Kernel | 5.4.61+ |
| Python | 3.7.2 (stock rootfs — see `COMPAT.md` for the runtime patches) |
| Microphone | USB audio, VID:PID `08bb:2902`, native 48 kHz |
| Speaker | USB audio, VID:PID `1b3f:2008` |
| Debug | adb over USB or Wi-Fi |

Key constraints that shaped the design:

- No NPU/GPU acceleration is usable for ASR on this board; everything runs on
  the CPU.
- sherpa-onnx is **not** viable: measured RTF 1.3–1.9 on ARMv7 (int8 onnxruntime
  is not optimized for Cortex-A7). Use sherpa-ncnn instead.
- ALSA card numbers change depending on which USB devices are attached. Always
  select audio devices by USB VID:PID, never by hard-coded card index.

## 2. What is and is not in this repository

### 2.1 Tracked in this repository

```text
embedded/t113/vad_asr_service.py        VAD + segmented ASR service (canonical copy)
embedded/t113/voice_control/            rule adapter, DOP adapter, mock device server, tests
embedded/t113/scripts/                  sherpa-ncnn invocation helpers
embedded/t113/init.d/                   boot scripts (S41cpufreq … S48asr)
implementations/devin_r7/src/ruleintel/ the rule engine itself
```

### 2.2 External artifacts you must obtain separately

These are too large or externally licensed to vendor into this repository:

| Artifact | Board path | Source |
|---|---|---|
| sherpa-ncnn ARMv7 binaries (`sherpa-ncnn`, `sherpa-ncnn-alsa`) | `/opt/ncnn/` | sherpa-ncnn release / own cross-build |
| hard-float runtime libs incl. `ld-linux-armhf.so.3` | `/opt/sherpa/lib/` | sherpa-onnx ARM hard-float package |
| Zipformer zh-14M ncnn model (optional fallback) | `/opt/model-ncnn/` | `sherpa-ncnn-streaming-zipformer-zh-14M-2023-02-23` |
| conv-emformer int8 model (**default**) | `/opt/model-emformer-zh-int8/` | `csukuangfj/sherpa-ncnn-conv-emformer-transducer-2022-12-08` |
| USB audio kernel modules (`snd-usb-audio.ko` etc.) | `/lib/modules/5.4.61+/extra/` | built against the board kernel tree |

Respect each artifact's own license; see `LICENSING.md` for the project's
four-layer licensing boundary (code / docs / evaluation data / model packages).

## 3. Runtime architecture

```text
USB microphone native 48 kHz capture (arecord)
→ Python/audioop downsample to 16 kHz
→ 100 ms RMS-energy VAD (3 frames to start, 500 ms pre-roll, 700 ms silence to end)
→ sherpa-ncnn conv-emformer int8, offline file recognition per segment
→ ASR-error tolerant normalization + wake phrase stripping
→ ruleintel Planner/Executor (in-process, no per-command python startup)
→ /opt/device-action.sh → DOP/HTTP adapter → device controller
→ USB speaker feedback tones (ack / ok / error), half-duplex protected
```

Important board paths once deployed:

```text
/opt/vad_asr_service.py
/opt/home_voice_rules.py
/opt/home_voice_rules.json
/opt/device_adapter_dop.py
/opt/device-action-dop.py
/opt/device-action.sh            local wrapper, see §5.3
/opt/device_registry.json
/opt/ruleintel/ruleintel/
/opt/run-emformer-file.sh        default ASR_SCRIPT
/etc/init.d/S48asr               service autostart
/tmp/asr-results.jsonl           recognition results
/tmp/vad-asr-status.log          service status incl. empty-recognition events
/tmp/home-actions.jsonl          action/audit events
/tmp/home-device-state.json      local device state cache
```

## 4. Pre-deployment checklist on the board

1. Wi-Fi up (optional but convenient): `/etc/wpa_supplicant.conf` plus
   `sh /etc/init.d/S45wifi start`.
2. USB audio kernel modules loadable: `sh /etc/init.d/S46usbaudio start`, then
   verify with `cat /proc/asound/cards` and `arecord -l`.
3. Microphone capture test:

   ```sh
   arecord -D hw:1,0 -f S16_LE -r 48000 -c 1 -d 10 /tmp/voice48.wav
   ```

   (Card number depends on enumeration order — check `cat /proc/asound/card*/usbid`.)
4. sherpa-ncnn smoke test on a WAV file:

   ```sh
   sh //opt/run-emformer-file.sh /tmp/voice48.wav
   ```

   Note the double slash — see §5.1 for the Windows Git Bash path-conversion pitfall.

## 5. Deploying this repository to the board

### 5.1 Windows Git Bash pitfalls (read first)

- Set `export MSYS_NO_PATHCONV=1` before adb commands, or `/opt/...` arguments
  get rewritten into Windows paths.
- Inside `adb shell`, prefer `sh //opt/run-emformer-file.sh` style paths
  (double leading slash) for the same reason.
- **Line endings matter.** Files pushed with CRLF endings break executables:
  the kernel reads the shebang as `python3\r` and the file silently fails to
  execute even though `python3 file.py` works. This repository's
  `.gitattributes` forces LF in the git object store, but files edited outside
  git on Windows may still be CRLF. Before pushing, convert with:

  ```sh
  sed -i 's/\r$//' embedded/t113/vad_asr_service.py embedded/t113/voice_control/*.py \
      embedded/t113/voice_control/*.sh embedded/t113/scripts/*.sh embedded/t113/init.d/*
  ```

### 5.2 Push the files

```sh
export MSYS_NO_PATHCONV=1
adb connect <board-ip>:5555     # only for Wi-Fi adb; skip for USB adb
adb devices                     # must list exactly one device

adb shell mkdir -p /opt/ruleintel

adb push embedded/t113/vad_asr_service.py /opt/vad_asr_service.py
adb push embedded/t113/voice_control/home_voice_rules.py /opt/home_voice_rules.py
adb push embedded/t113/voice_control/home_voice_rules.json /opt/home_voice_rules.json
adb push embedded/t113/voice_control/device_adapter_dop.py /opt/device_adapter_dop.py
adb push embedded/t113/voice_control/device-action-dop.py /opt/device-action-dop.py
adb push embedded/t113/voice_control/device-action-example.sh /opt/device-action-example.sh
adb push embedded/t113/voice_control/device_registry.example.json /opt/device_registry.json
adb push embedded/t113/voice_control/mock_esp32_device_server.py /opt/mock_esp32_device_server.py
adb push embedded/t113/voice_control/asr-hook.sh /opt/asr-hook.sh
adb push embedded/t113/scripts/run-emformer-file.sh /opt/run-emformer-file.sh
adb push embedded/t113/scripts/run-emformer-mic.sh /opt/run-emformer-mic.sh
adb push embedded/t113/scripts/run-ncnn-file.sh /opt/run-ncnn-file.sh
adb push embedded/t113/scripts/run-ncnn-mic.sh /opt/run-ncnn-mic.sh
adb push implementations/devin_r7/src/ruleintel/. /opt/ruleintel/ruleintel/

for s in S41cpufreq S45wifi S46usbaudio S47audio S48asr; do
  adb push embedded/t113/init.d/$s /etc/init.d/$s
done
```

Then on the board:

```sh
adb shell chmod +x /opt/asr-hook.sh /opt/run-*.sh /etc/init.d/S4*
```

### 5.3 The device-action hook contract

`home_voice_rules.py` invokes `/opt/device-action.sh` (override with the
`DEVICE_ACTION_HOOK` environment variable) with positional arguments:

```text
$1 ACTION     turn_on / turn_off
$2 DEVICE     e.g. living_room_light
$3 VALUE      1 / 0
$4 RAW_TEXT   original ASR text
```

Exit code 0 is required before the action layer accepts the transition.

Two hook flavors exist:

1. **DOP/HTTP adapter** (current default for validation) — create the wrapper:

   ```sh
   cat > /opt/device-action.sh <<'EOF'
   #!/bin/sh
   exec python3 /opt/device-action-dop.py "$@"
   EOF
   chmod +x /opt/device-action.sh
   ```

   Ensure the file has LF endings; a CRLF shebang is the classic failure here.

2. **Direct hardware control** — copy `/opt/device-action-example.sh` to
   `/opt/device-action.sh` and edit it for your GPIO/relay/MQTT integration.

### 5.4 Start the service

```sh
sh /etc/init.d/S48asr start      # or: stop / restart
```

`S48asr` waits up to 15 s for the USB capture device, sets the mic mixer level,
and starts `vad_asr_service.py` under `start-stop-daemon` with
`ASR_SCRIPT=/opt/run-emformer-file.sh`. To use the Zipformer model instead,
edit `ASR_SCRIPT` to `/opt/run-ncnn-file.sh`.

Verify:

```sh
ps w | grep vad_asr | grep -v grep
tail -f /tmp/asr-results.jsonl
cat /tmp/vad-asr-status.log
```

## 6. Validation

### 6.1 Structured regression tests

Push the test files to the board, then run:

```sh
python3 /opt/test_dop_adapter.py          # adapter unit tests, spins its own mock server
python3 /opt/test_dop_voice_integration.py # end-to-end voice-rule ↔ DOP integration
python3 /opt/test_board_voice_rules.py     # command/wake/rule parsing regressions
```

Expected output on the validated build:

```text
dop-adapter-test-failures=0
dop-voice-integration-failures=0
voice-rule-test-failures=0
```

### 6.2 Mock ESP32-S3 controller (P0 device validation)

For validation without real downstream hardware, run the mock controller that
speaks the same DOP/HTTP JSON contract as the future ESP32-S3/86-panel firmware:

```sh
python3 /opt/mock_esp32_device_server.py 18080 127.0.0.1 &
```

It exposes `living_room_light`, `bedroom_light` and `light_sensor_01` with:

```text
GET  /dop/v1/controller
GET  /dop/v1/devices/{device_id}/descriptor
GET  /dop/v1/devices/{device_id}/state
POST /dop/v1/command
GET  /dop/v1/events?since_seq=0
```

Receipts always carry three independent layers — never treat a bare HTTP 200 as
device success:

```text
protocol_status    HTTP/framing/parse result
business_status    device/capability/argument acceptance
execution_status   actual command execution result
```

### 6.3 Live voice test

With the service running and the mock controller up:

1. Say `打开客厅灯` → expect `set_state=on` at the mock device (ASR may hear
   `大开客厅灯` / `他开客厅灯`; the tolerance table covers these).
2. Say `客厅灯开着吗` → expect a `query_result` (`客厅灯现在是开着的`) with **no**
   control action executed.
3. Say `关闭客厅灯` → expect `set_state=off`.

Inspect `/tmp/home-actions.jsonl` for the audit trail including the three-layer
receipt and `source=voice_command`.

## 7. Measured performance (reference numbers)

| Metric | Zipformer 14M ncnn | conv-emformer int8 (default) |
|---|---:|---:|
| Offline RTF | ~0.73 | ~0.49 |
| Realtime process RSS | ~64 MB | ~40 MB |
| Realtime CPU | ~77–91% | ~52% |

VAD segmented service (the actual product mode):

```text
idle CPU (python3 + arecord):   ~0.5–0.7%
python3 RSS incl. rule engine:  ~9.6 MB
end-to-end latency per command: ~1.5–2.0 s (incl. 700 ms end-of-speech silence)
MemAvailable at boot:           ~458 MB
```

Continuous full streaming recognition is deliberately **not** the product mode;
the VAD service only runs the neural ASR on speech-like segments.

## 8. Command, query and rule semantics

- Immediate commands: `打开客厅灯` / `关闭客厅灯` (plus an ASR-error tolerance
  table — see `home_voice_rules.json`).
- Power queries: `客厅灯开着吗` queries real device state over DOP/HTTP; it never
  executes a control action.
- Persistent-rule candidates: `天黑时打开客厅灯` parses as a `rule_candidate`
  requiring confirmation — it is neither executed nor persisted yet.
- Safety rails validated on-board:
  - question-like input containing `开` must not become a `turn_on`
    (`客厅灯开什么` → `unclear_query`);
  - an unknown prefix before an action blocks execution
    (`天没打开客厅` → `unclear_command_prefix`), so a misheard persistent rule
    cannot silently become an immediate command;
  - if local cached state says "already in target state", the engine re-reads
    the real device state first and corrects desync before deciding — physical
    switches, panels and reboots can all change downstream state.

## 9. Wake phrases: current boundary

Preset wake phrases in `home_voice_rules.json`:

```text
小律小律 / 小律同学      canonical Chinese
Hey Ruley                canonical English (text-level)
```

ASR-error aliases are normalized too (`小丽小丽`, `hey truly`, `hey really`, …).
This is a **text-level normalization layer only** — there is no acoustic
keyword-spotting model yet, so `wake_required` stays `false` by default and any
voice-like sound can trigger a segment. A real KWS frontend (and possibly a
migration to `Hey Ruleling`) is a separate future milestone.

## 10. Privacy boundary

- No continuous full transcription; only VAD speech segments are recognized.
- Temporary segment WAVs are deleted after recognition by default.
- `/tmp` keeps only result JSON and small status logs.
- `VAD_DEBUG_WAV=/tmp/vaddbg` keeps every segment as WAV — for debugging only,
  never in production, and delete the files afterwards.

## 11. Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| `python3\r: bad interpreter` or silent non-execution | CRLF line endings — convert to LF and re-push |
| `no USB capture device` at service start | kernel modules not loaded; run `S46usbaudio start`, check `arecord -l` |
| wrong capture/playback card after plugging the speaker | card order changed; the service selects by USB VID:PID — check `ASR_CAPTURE_USBID`/`ASR_PLAYBACK_USBID` overrides |
| empty recognition with no log line at all | check `/tmp/vad-asr-status.log` for `asr-empty` entries; speech may be truncated by VAD |
| high idle CPU | you are running continuous `run-*-mic.sh` instead of the VAD service |
| command accepted but device unchanged | inspect `/tmp/home-actions.jsonl` for the three-layer receipt; check the mock/real controller and `/opt/device-action.sh` |
| `adb push` lands in wrong path on Windows | set `MSYS_NO_PATHCONV=1`; use `//opt` inside adb shell |
| the box recognizes its own speaker output | use the service's internal playback path only; external `aplay` bypasses half-duplex protection |

Environment overrides supported by `vad_asr_service.py`:
`ASR_SCRIPT`, `ASR_CAPTURE_DEVICE`, `ASR_CAPTURE_USBID`, `ASR_PLAYBACK_DEVICE`,
`ASR_PLAYBACK_USBID`, `FEEDBACK_AUDIO=0`, `VAD_DEBUG_WAV`.

## 12. Known limitations / not yet done

- No acoustic KWS/wake-word model (text-level compatibility only).
- The on-board sherpa-ncnn binary is an old build without hotwords support;
  a newer ARMv7 hard-float build is needed for hotword boosting.
- J3 onboard analog audio output is unverified; USB speaker is the validated path.
- Real ESP32-S3 / 86-panel firmware integration is pending; P0 validation uses
  the mock controller.
- Python 3.7 compatibility patches must be re-checked after every upstream sync
  of `ruleintel` (see `COMPAT.md`).

## 13. Licensing reminder

Code is AGPL-3.0 (commercial licensing available); evaluation data, full
training corpora and signed model packages follow the four-layer boundary in
[`LICENSING.md`](../../../LICENSING.md). Voice recordings require informed
consent independent of copyright licensing.
