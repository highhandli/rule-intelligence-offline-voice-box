# T113 On-device Neural TTS (vits zh-ll, 16kHz)

## What this is

Offline free-form Chinese speech synthesis on the T113-i, proven 2026-12-24.
Slow (RTF ~28x realtime for zh-ll fp32) but high quality — usable through the
**pre-synthesis cache architecture**: synthesize in the background at content-
creation time (rule saved, device registered), play instantly from cache at
interaction time. Clip composition covers the immediate-response fallback.

## The ABI trick (why this was hard)

The Tina Linux rootfs is **soft-float** (`armel`-style ABI, ELF flags 0x200)
even though the Cortex-A7 has a hardware FPU and the dynamic linker is named
`ld-linux-armhf.so.3`. All prebuilt sherpa-onnx arm32 binaries are **hard-float**
(0x400) — the soft-float loader *opens* system libraries, then silently rejects
them for ABI mismatch, reporting the misleading
`libm.so.6: cannot open shared object file: No such file or directory`.

Solution — no recompile needed:

1. Use the official **static** build `sherpa-onnx-vX-linux-arm-gnueabihf-static`
   (published per-release on GitHub / mirrored on hf `csukuangfj/sherpa-onnx-libs`
   `arm32/`). It is *mostly* static: still needs `libc/libm/libdl/libpthread`.
2. Sideload a **hard-float glibc** extracted from the Debian armhf `libc6` package
   (`mirrors.tuna.tsinghua.edu.cn/debian/pool/main/g/glibc/`): five files
   (`ld-linux-armhf.so.3, libc.so.6, libm.so.6, libdl.so.2, libpthread.so.0`, ~1.5MB)
   into `/opt/tts/hflib/`.
3. Invoke through the sideloaded loader explicitly:
   `/opt/tts/hflib/ld-linux-armhf.so.3 --library-path /opt/tts/hflib <binary> ...`

The kernel does not care about the floating-point ABI — it is purely a userspace
calling convention. sherpa-ncnn ASR already exploited this (fully static link).

## Layout on the board

```
/opt/tts/
  sherpa-onnx-offline-tts   static binary v1.10.11 (~12.5MB)
  hflib/                    hard-float glibc 2.36 (Debian bookworm armhf)
  m3/                       sherpa-onnx-vits-zh-ll model (16kHz, 5 speakers)
    model.onnx (121MB)  lexicon.txt  tokens.txt  date/number/phone/new_heteronym.fst
    dict/  (jieba segmentation — REQUIRED, pass --vits-dict-dir)
  m2/                       vits-icefall-zh-aishell3 (8kHz fallback, RTF~3 but muffled)
  queue/  cache/            daemon job queue + wav cache (key = sha1(text))
  tts_daemon.py  tts_client.py
```

## Measured performance (T113-i, dual Cortex-A7, num-threads=2)

| model | sr | RTF | note |
|---|---|---|---|
| vits-icefall-zh-aishell3 fp32 | 8k | ~3.3-7 | intelligible but muffled (telephone grade) |
| sherpa-onnx-vits-zh-ll fp32 sid=0 | 16k | ~28.7 | clear, natural — production choice |
| vits-piper int8 (xiao_ya) | 22k | — | INCOMPATIBLE with ≤1.10.x runtime: piper zh tokens are multi-char (`zh/ch/sh`), single-char lexicon parser rejects them. Needs ≥1.11 runtime which has no arm32 static prebuilt. Parked. |

Memory: synthesis peak is fine (MemAvailable ~390MB with all voice services
running; page cache inflates the fear but is reclaimable). Synthesis MUST stay
serial — the daemon enforces this by design.

## Playback notes

- 0.3s silence head is added by the daemon (`pad_silence`) — without it ALSA
  stream-open latency eats the first syllable.
- Playback must use the USB-ID card lookup (`1b3f:2008` → `plughw:N,0`), never
  the board default route (broken ALSA config).

## Integration contract

```python
from tts_client import enqueue, cached_path
enqueue(text)            # background synthesis starts, returns sha1 key
p = cached_path(text)    # None until ready, then instant-play wav path
```

Clients: enqueue at content-creation time; at interaction time play cache hit,
else fall back to clip composition (or silence). Never block on synthesis.

## Model/runtime sources (large artifacts, NOT in this repo)

- runtime: github k2-fsa/sherpa-onnx release `v1.10.11` (or newer) —
  `sherpa-onnx-v1.10.11-linux-arm-gnueabihf-static.tar.bz2`;
  mirror: `hf-mirror.com/csukuangfj/sherpa-onnx-libs` `arm32/` dir
- model: github release tag `tts-models` — `sherpa-onnx-vits-zh-ll.tar.bz2`;
  mirror: `hf-mirror.com/csukuangfj/sherpa-onnx-vits-zh-ll`
- hard-float glibc: Debian bookworm `libc6_*_armhf.deb` (TUNA mirror)

Network access to github is intermittent from the dev site; chunked parallel
download with retry (`parallel_download.py` in the dev toolkit) grinds through.
