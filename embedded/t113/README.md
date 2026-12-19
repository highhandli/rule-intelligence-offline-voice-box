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
→ simulated action event or /opt/device-action.sh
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
voice_control/           command normalization, rule adapter, validation tools
init.d/                  boot scripts used on the board rootfs
scripts/                 sherpa-ncnn model invocation helpers and hotword notes
docs/                    deployment and measurement records
```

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

## Assistant name and command/rule boundary

The assistant persona is **小律**. `home_voice_rules.json` currently defines the
preset wake phrases `小律小律` and `小律同学`, plus observed ASR-error aliases
such as `小丽小丽`. This is currently a text-level normalization layer, not an
acoustic KWS frontend; `wake_required` therefore remains `false` by default.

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
