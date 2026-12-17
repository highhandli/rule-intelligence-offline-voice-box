#!/bin/sh
# Example only. Copy to /opt/device-action.sh and chmod +x after adapting it to
# real GPIO, relay, MQTT, or Home Assistant control.
# Arguments: ACTION DEVICE VALUE RAW_TEXT
# Example: turn_on living_room_light 1 打开客厅灯

ACTION="$1"
DEVICE="$2"
VALUE="$3"
RAW_TEXT="$4"

echo "$(date +%s) action=$ACTION device=$DEVICE value=$VALUE text=$RAW_TEXT" >>/tmp/device-action.log

# Replace this with real hardware control, then exit nonzero on failure:
# gpio write ...
# mosquitto_pub -t "home/$DEVICE/set" -m "$VALUE"
exit 0
