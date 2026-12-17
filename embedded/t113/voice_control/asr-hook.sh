#!/bin/sh
# Fallback/manual entry point. The VAD service normally calls the Python rule
# engine in-process; this hook is kept for debugging and external integrations.
if [ -z "$1" ]; then
  echo "usage: $0 TEXT" >&2
  exit 2
fi
exec python3 /opt/home_voice_rules.py "$1" >>/tmp/asr-hook.log 2>&1
