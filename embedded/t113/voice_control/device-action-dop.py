#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""device-action hook backed by the DOP/HTTP adapter.

Arguments match device-action-example.sh:
  ACTION DEVICE VALUE RAW_TEXT

Exit status is zero only when protocol, business, and execution layers all
indicate that the command was accepted and executed/executing.
"""
from __future__ import print_function

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from device_adapter_dop import DEFAULT_REGISTRY_PATH, DopHttpDeviceAdapter  # noqa: E402


def main(argv):
    if len(argv) < 4:
        print('usage: device-action-dop.py ACTION DEVICE VALUE [RAW_TEXT]')
        return 2
    action = argv[1]
    device_id = argv[2]
    raw_value = argv[3]
    raw_text = argv[4] if len(argv) > 4 else ''
    value = raw_value in ('1', 'true', 'on', 'yes')
    registry_path = os.environ.get('DEVICE_REGISTRY', DEFAULT_REGISTRY_PATH)
    adapter = DopHttpDeviceAdapter(registry_path=registry_path)
    result = adapter.execute_semantic(device_id, action, value=value, source='voice_command')
    result['hook'] = 'device-action-dop.py'
    result['raw_text'] = raw_text
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0 if result.get('success') else 1


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
