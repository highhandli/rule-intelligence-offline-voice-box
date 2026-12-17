# T113 embedded offline voice gateway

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
```

The design goal is an **offline voice gateway**: no cloud ASR, no LLM, no
continuous full transcription. The board continuously samples audio at low
cost, but only speech-like segments trigger neural ASR. Fixed smart-home
commands are constrained by deterministic aliases and ruleintel action rules.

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
| `管壁客厅灯` | `turn_off living_room_light` |
| `关壁客厅灯` | `turn_off living_room_light` |
| `关闭客厅灯` | `turn_off living_room_light` |

`你好今天天气怎么样` is not a device command and must not execute an action.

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
