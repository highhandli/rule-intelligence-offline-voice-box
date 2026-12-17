# COMPAT.md — T113 Python compatibility ledger

This file is the explicit compatibility ledger required for every upstream sync.
Do not treat these as incidental edits: they are the difference between the
upstream Python 3.10+ declaration and the current T113 rootfs Python 3.7.2.

Upstream base commit:

```text
24a1bcffecfb69a23ec94986a3da47128f9fe0e9
```

## Current runtime targets

| Target | Python | Notes |
|---|---|---|
| T113 rootfs current | 3.7.2 | Requires the downstream patches below |
| Upstream declared minimum | 3.10+ | No compatibility patches required |
| Planned optional runtime | 3.10+ | Preferably independent `/opt/python3xx`, not system replacement |

## Python 3.7 patch inventory

### 1. `implementations/devin_r7/src/ruleintel/premise_truth.py`

Upstream uses:

```python
from typing import Any, Protocol
```

Python 3.7's `typing` does not provide `Protocol` in the board runtime.
Downstream patch:

```python
from typing import Any
try:
    from typing import Protocol
except ImportError:
    class Protocol:
        pass
```

Runtime effect: `Protocol` is only used as a structural typing marker here;
the fallback class is sufficient for the embedded runtime.

### 2. `implementations/devin_r7/src/ruleintel/dsl.py`

Upstream evaluates this module-level alias at import time:

```python
Primitive = Callable[["ExecutionContext", list[Any]], Any]
```

Python 3.7 builtin `list` is not subscriptable at runtime. Downstream patch:

```python
from typing import List
Primitive = Callable[["ExecutionContext", List[Any]], Any]
```

Annotations inside function signatures may remain `list[Any]` because
`from __future__ import annotations` postpones their evaluation.

### 3. `implementations/devin_r7/src/ruleintel/learning.py`

Upstream evaluates this module-level alias at import time:

```python
ReplayRunner = Callable[[Proposal, ReplayCase], tuple[str, Any]]
```

Python 3.7 builtin `tuple` is not subscriptable at runtime. Downstream patch:

```python
from typing import Tuple
ReplayRunner = Callable[[Proposal, ReplayCase], Tuple[str, Any]]
```

## Validation performed on the T113 board

After the three patches:

```text
python3 -m compileall /opt/ruleintel/ruleintel: pass
43 ruleintel submodules imported: 0 failures
RuleIntelligenceSystem().ask('1+1=?'): answered / 2
```

Voice-command validation also passed:

```text
他开客厅灯       → turn_on living_room_light
打开客客客厅灯   → turn_on living_room_light
管壁客厅灯       → turn_off living_room_light
关壁客厅灯       → turn_off living_room_light
关闭客厅灯       → turn_off living_room_light
```

## Upstream sync checklist

Whenever syncing `implementations/devin_r7/src/ruleintel/` from upstream:

1. Record the new upstream commit hash in this file and README.
2. Re-check whether `typing.Protocol` is still imported directly in
   `premise_truth.py`.
3. Re-check module-level/runtime-evaluated type aliases for builtin generic
   syntax: `list[...]`, `tuple[...]`, `dict[...]`, `set[...]`.
4. Do not rely on syntax compilation alone; import every module on the board.
5. Run the voice-rule sample validation in
   `embedded/t113/voice_control/test_board_voice_rules.py`.
6. If an independent Python 3.10+ runtime becomes the default, document whether
   these patches are still needed for fallback Python 3.7 operation.

## Directional rule

These patches are embedded-platform compatibility debt. They must not flow
back into the upstream Python 3.10+ repository unless upstream explicitly
decides to support Python 3.7.
