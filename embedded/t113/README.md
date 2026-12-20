# T113 embedded offline voice box

This directory is the board-specific downstream implementation for the MYIR
MYD-YT113i / Allwinner T113-i. It is deliberately separate from the generic
rule-intelligence engine so upstream syncs remain understandable.

## Architecture

```text
USB microphone native 48 kHz capture
→ Python/audioop downsample to 16 kHz
→ 100 ms RMS VAD segmentation with 500 ms pre-roll
→ sherpa-ncnn conv-emformer int8 recognition
→ ASR-error tolerant command normalization
→ ruleintel.action Planner/Executor
→ /opt/device-action.sh DOP/HTTP adapter
→ downstream device controller or mock ESP32-S3 device server
→ USB speaker acknowledgement / success / failure feedback
```

The design goal is an **offline-first voice box and smart-home host**: no cloud
ASR and no continuous full transcription. Core smart-home control is local and
deterministic. Optional trusted-network or user-configured LLM fallback may be
added later for weather, encyclopedia questions and open chat, but that layer
must not bypass the rule engine for device control. The board continuously
samples audio at low cost, but only speech-like segments trigger neural ASR.
Fixed smart-home commands are constrained by deterministic aliases and
ruleintel action rules.

## Layout

```text
vad_asr_service.py       VAD + segmented ASR service; loads the rule engine in-process
voice_control/           command normalization, rule adapter, DOP adapter, mock device server, validation tools
init.d/                  boot scripts used on the board rootfs
scripts/                 sherpa-ncnn model invocation helpers and hotword notes
docs/                    deployment and measurement records
```

Deployment documentation:

- English deployment guide: [`docs/MYD-YT113i-deployment-guide-en.md`](docs/MYD-YT113i-deployment-guide-en.md)
- 中文详细部署记录（含实测数据与历史）：[`docs/MYD-YT113i-语音识别部署记录-2026-12-16.md`](docs/MYD-YT113i-语音识别部署记录-2026-12-16.md)

Note: `embedded/t113/vad_asr_service.py` is the single canonical VAD service
source. A stale duplicate previously existed under `voice_control/` and has
been removed to avoid deploying the wrong copy.

Important board paths after deployment:

```text
/opt/vad_asr_service.py
/opt/home_voice_rules.py
/opt/home_voice_rules.json
/opt/ruleintel/ruleintel/
/etc/init.d/S48asr
/tmp/asr-results.jsonl
/tmp/home-actions.jsonl
/tmp/home-device-state.json
```

## Current validated command mapping

| ASR text | Deterministic intent |
|---|---|
| `他开客厅灯` | `turn_on living_room_light` |
| `打开客客客厅灯` | `turn_on living_room_light` |
| `大开客厅等` | `turn_on living_room_light` |
| `管壁客厅灯` | `turn_off living_room_light` |
| `关壁客厅灯` | `turn_off living_room_light` |
| `关闭客厅灯` | `turn_off living_room_light` |

`你好今天天气怎么样` is not a device command and must not execute an action.

## Audio feedback and USB device coexistence

The USB speaker is selected by USB ID `1b3f:2008`; the original USB microphone
is selected by USB ID `08bb:2902`. This avoids hard-coding ALSA card numbers,
because the card order changes when both devices are attached. In the current
topology the speaker is normally `plughw:1,0` and the microphone is normally
`hw:2,0`.

`vad_asr_service.py` generates short feedback WAVs in `/tmp` and plays them
through the USB speaker:

- `ack`: speech segment accepted for recognition;
- `ok`: rule action executed or already in the desired state;
- `error`: a device/action was recognized but execution or validation failed.

Set `FEEDBACK_AUDIO=0` to disable this behavior. `ASR_CAPTURE_DEVICE`,
`ASR_CAPTURE_USBID`, `ASR_PLAYBACK_DEVICE` and `ASR_PLAYBACK_USBID` can be used
to override automatic device selection.

Playback is half-duplex protected: audio played through this service suppresses
VAD input for the duration of the WAV plus a short tail. This prevents the box
from recognizing its own prompts as commands. External `aplay` playback bypasses
that protection, so future voice/TTS output should use the same internal
playback path.

## Product/assistant names and command/rule boundary

The product/box name is **Ruleling**, a little rule keeper for the home. The
assistant persona inside the box is **小律**. `home_voice_rules.json` currently
defines the preset Chinese wake phrases `小律小律` and `小律同学`, plus the
English wake phrase **“Hey Ruley”** for the current English persona **Ruley**.
Ruleling is the product name; Ruley is only the presently implemented English
wake persona. A possible future migration to **“Hey Ruleling”** has not been
implemented or regression-tested. Observed ASR-error aliases include `小丽小丽`
for Chinese and forms such as `hey truly` or `hey really` for English. This
remains a text-level normalization layer, not an acoustic KWS frontend;
`wake_required` therefore remains `false` by default until a real KWS model is
validated.

The adapter now separates immediate commands from persistent-rule candidates:

```text
打开客厅灯                 → immediate device command
天黑时打开客厅灯           → rule_candidate, confirmation required
以后天黑都打开客厅灯       → rule_candidate, confirmation required
```

A rule candidate is deliberately not executed and not persisted yet. It is a
structured parse result containing `when` and `then`, plus a confirmation text
such as “我理解为，天黑以后自动打开客厅灯。要保存这条规则吗？”. Persistence,
scheduling, deletion, audit and sensor-triggered execution are future work.

Observed ASR errors are part of the compatibility table: `小律` may be returned
as `小丽`, and `天黑` has been returned as `天来` or `天台`. Trigger matching is
positional: the dark-like trigger must appear before the action/device, reducing
the chance of misreading real words such as `天台灯`.

## Execution boundary

Until a real `/opt/device-action.sh` is installed, action execution is
simulated: ruleintel updates internal state and appends intent events to
`/tmp/home-actions.jsonl`. This is intentional; it prevents voice tests from
controlling unexpected hardware.

The real device hook contract is:

```text
$1 ACTION       turn_on / turn_off
$2 DEVICE       living_room_light etc.
$3 VALUE        1 / 0
$4 RAW_TEXT     original ASR text
```

An exit code of 0 is required before the action layer accepts the transition.

## DOP/HTTP downstream device adapter

P0 now uses a neutral device capability/state/event model over HTTP JSON. The
current board-side mock controller emulates the future ESP32-S3/86-panel device
endpoint and exposes logical devices such as `living_room_light` and
`bedroom_light`:

```text
GET  /dop/v1/controller
GET  /dop/v1/devices/{device_id}/descriptor
GET  /dop/v1/devices/{device_id}/state
POST /dop/v1/command
GET  /dop/v1/events?since_seq=0
```

The adapter never treats a bare transport success as device success. Receipts
carry three independent layers:

```text
protocol_status    HTTP/framing/parse result
business_status    device/capability/argument acceptance
execution_status   actual command execution result
```

Power queries use the same adapter. For example `客厅灯开着吗` returns a
`query_result` and does not execute a control action. If the rule engine initially
believes a command is already in the desired state, it first re-reads the real
device state; if local state is stale, the state is corrected and the command is
planned again. This was required because downstream devices can be changed by a
panel, physical switch, reset or another controller.

Question-like input is protected from accidental execution: text such as
`客厅等开展吗` is treated as a query when it matches the observed ASR-error
compatibility table, while ambiguous forms such as `客厅灯开什么` return
`unclear_query`. Likewise, an unknown prefix before an action, for example
`天没打开客厅`, returns `unclear_command_prefix` instead of being silently treated
as an immediate `turn_on` command.

Current board validation includes:

```text
dop-adapter-test-failures=0
dop-voice-integration-failures=0
voice-rule-test-failures=0
```

A live board test on 2026-12-19 recognized `客厅灯开着吗`, queried the mock
ESP32-S3 over HTTP, received `actual_state=on`, and produced the response
`客厅灯现在是开着的` without executing a device action.

## Python version boundary

The upstream engine declares Python 3.10+. The current T113 rootfs has
Python 3.7.2, so this downstream repository carries three minimal runtime
compatibility patches. They are documented in [`../../COMPAT.md`](../../COMPAT.md)
and must be re-checked after every upstream sync.

If an independent Python 3.10+ runtime is later deployed on the board, keep
these patches unless support for the stock Python 3.7 rootfs is deliberately
dropped.

## Privacy boundary

The current implementation is VAD-triggered segmented ASR, not a strict
wake-word system. It avoids continuous full transcription and deletes temporary
segment WAVs after recognition, but any voice-like sound can still trigger a
short segment. A future KWS/wake-word stage should sit before the command
window if the product requires a stricter privacy boundary.
