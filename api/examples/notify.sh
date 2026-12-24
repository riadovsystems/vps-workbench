#!/bin/sh
# Send a log with curl. NOTIFY_URL and NOTIFY_TOKEN: from the .env that `manage.py add-source` has filled in.
#
#   set -a; . sites/my_shop/.env; set +a
#   sh api/examples/notify.sh ERROR "The payment page does not open"
#
# The token goes to curl through its input, not as an argument: other users of the server can see arguments.
set -eu
level=$1
# A text inside JSON: \ and " need a backslash, line breaks become spaces
message=$(printf '%s' "$2" | tr '\n\r\t' '   ' | sed 's/\\/\\\\/g; s/"/\\"/g')
printf 'X-Notify-Token: %s\n' "$NOTIFY_TOKEN" | curl --fail-with-body -sS --max-time 60 -H @- \
    -H 'Content-Type: application/json' --data-binary "{\"level\": \"$level\", \"message\": \"$message\"}" \
    "$NOTIFY_URL/notify/log"
echo
