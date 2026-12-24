#!/usr/bin/env bash
# What the stack needs from the Linux host itself: rotation of logs, renewal of certificates, backups at night,
# a record of the load.
# Run it once after `stack.py init`, and again after `git pull` or if you move the stack:
#
#   sudo bash scripts/setup-host.sh
#
# To undo: rm /etc/logrotate.d/stack /etc/cron.d/stack; systemctl disable --now loadwatch
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
[ "$(id -u)" = 0 ] || { echo "ERROR: run it with sudo" >&2; exit 1; }
[ -d /run/systemd/system ] || { echo "ERROR: this is for a Linux server with systemd" >&2; exit 1; }
case "$ROOT" in *[\"%\\\&\|]*) echo "ERROR: move the stack to a simpler path, for example /opt/stack" >&2; exit 1 ;; esac

put() { # $1 = a file of the stack, $2 = where it goes; root owns it, otherwise cron and logrotate ignore it
  sed "s|@STACK_ROOT@|$ROOT|g" "$ROOT/$1" > "$2.new"
  chown root:root "$2.new"
  chmod 644 "$2.new"
  mv "$2.new" "$2"
  echo "$2"
}

owner="$(stat -c '%U:%G' "$ROOT")"
for directory in nginx fail2ban loadwatch; do
  [ -d "$ROOT/logs/$directory" ] || install -d -o "${owner%:*}" -g "${owner#*:}" "$ROOT/logs/$directory"
done
# fail2ban does not start if one of its logs is missing
[ -e "$ROOT/logs/nginx/access.log" ] || touch "$ROOT/logs/nginx/access.log"
[ -e /var/log/auth.log ] || { touch /var/log/auth.log; chown syslog:adm /var/log/auth.log 2>/dev/null || true; chmod 640 /var/log/auth.log; }

# Cron works as root, and a backup by hand has to write to the same log
[ -e "$ROOT/logs/backup.log" ] || install -m 640 -o "${owner%:*}" -g "${owner#*:}" /dev/null "$ROOT/logs/backup.log"

# The new file is written next to the old one and renamed; logrotate would also read a file named *.new, so not there
put docker/host/logrotate.conf /etc/stack-logrotate
mv /etc/stack-logrotate /etc/logrotate.d/stack
logrotate --debug /etc/logrotate.d/stack >/dev/null 2>&1 || { echo "ERROR: logrotate does not accept its settings" >&2; exit 1; }
put docker/host/cron /etc/stack-cron
mv /etc/stack-cron /etc/cron.d/stack

put scripts/loadwatch/loadwatch.service /etc/systemd/system/loadwatch.service
ln -sfn "$ROOT/scripts/loadwatch/loadwatch.py" /usr/local/bin/loadwatch
chmod +x "$ROOT/scripts/loadwatch/loadwatch.py"
systemctl daemon-reload
systemctl enable --quiet loadwatch
systemctl restart loadwatch
echo "Ready. The load a few minutes from now: loadwatch peaks --hours 1"
