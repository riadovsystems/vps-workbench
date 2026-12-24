#!/usr/bin/env bash
# Prepares a clean Ubuntu server: Docker, a user, a firewall, security updates. Can be run again at any time.
#
#   sudo bash scripts/setup-ubuntu.sh                  the first step; logging in with a password still works
#   sudo bash scripts/setup-ubuntu.sh --user anna      another name for the user (by default: stack)
#   sudo bash scripts/setup-ubuntu.sh --lock-ssh       the second step: SSH only with a key
#
# Between the steps log in as the new user with your key from another window. --lock-ssh looks for this login in the
# log of SSH and refuses if there was none, so you cannot lock yourself out with a key that does not work.
set -euo pipefail

STACK_USER=stack
LOCK=no
while [ $# -gt 0 ]; do
  case "$1" in
    --user) STACK_USER="${2:?--user needs a name}"; shift 2 ;;
    --lock-ssh) LOCK=yes; shift ;;
    -h | --help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "ERROR: unknown option $1" >&2; exit 2 ;;
  esac
done

say() { printf '\n== %s\n' "$*"; }
die() { echo "ERROR: $*" >&2; exit 1; }
has_systemd() { [ -d /run/systemd/system ]; }

[ "$(id -u)" = 0 ] || die "run it with sudo or as root"
. /etc/os-release
[ "${ID:-}" = ubuntu ] || die "this script is for Ubuntu, and here is ${PRETTY_NAME:-something else}"
[[ "$STACK_USER" =~ ^[a-z][a-z0-9_-]{0,30}$ ]] || die "the name of the user: small Latin letters, digits, _ and -"
[ "$STACK_USER" != root ] || die "the user must not be root"

usable_keys() { # $1 = a file; keys without options: some images give root a key that only prints "log in as ubuntu"
  [ -f "$1" ] || return 0
  grep -E '^(ssh-|ecdsa-|sk-)' "$1" || true
}

user_home() { getent passwd "$1" | cut -d: -f6; }

# === The second step ===

LOCK_FILE=/etc/ssh/sshd_config.d/00-stack.conf

effective() { sshd -T -C "user=$1,host=localhost,addr=127.0.0.1" 2>/dev/null; }

reload_ssh() {
  if has_systemd; then
    # Ubuntu may start SSH only when somebody connects; then there is nothing to reload
    if systemctl is-active --quiet ssh; then systemctl reload ssh; fi
  elif [ -f /run/sshd.pid ]; then
    kill -HUP "$(cat /run/sshd.pid)"
  fi
}

lock_ssh() {
  local keys home fingerprints line now found=no
  id "$STACK_USER" >/dev/null 2>&1 || die "there is no user $STACK_USER. First run this script without --lock-ssh"
  home="$(user_home "$STACK_USER")"
  keys="$home/.ssh/authorized_keys"
  [ -n "$(usable_keys "$keys")" ] || die "$keys has no key. Passwords stay on"
  fingerprints="$(usable_keys "$keys" | ssh-keygen -l -f - | awk '{print $2}')"

  # A login with one of the keys that are in the file now, not just any login in the past
  while IFS= read -r line; do
    for fingerprint in $fingerprints; do
      case "$line" in *"$fingerprint"*) found=yes ;; esac
    done
  done < <({
    has_systemd && journalctl -q -o cat -t sshd -t sshd-session 2>/dev/null
    cat /var/log/auth.log 2>/dev/null
  } | grep -F "Accepted publickey for $STACK_USER ")
  [ "$found" = yes ] || die "nobody has logged in as $STACK_USER with a key yet. Passwords stay on.
In another window run:  ssh $STACK_USER@THIS_SERVER
If it lets you in, repeat this command."

  say "SSH: only with a key"
  # The first value sshd reads wins, and cloud images have their own file 50-cloud-init.conf that allows passwords
  # shellcheck disable=SC2174
  mkdir -p /etc/ssh/sshd_config.d
  printf '%s\n' "# Made by setup-ubuntu.sh --lock-ssh. To allow passwords again, delete this file and reload ssh." \
    "PasswordAuthentication no" "KbdInteractiveAuthentication no" "PubkeyAuthentication yes" \
    "PermitRootLogin prohibit-password" > "$LOCK_FILE"
  if ! sshd -t; then
    rm -f "$LOCK_FILE"
    die "sshd does not accept the settings, they are removed. Nothing changed"
  fi
  # Into a variable first: `grep -q` stops reading early, and with pipefail that would look like a failure
  now="$(effective "$STACK_USER" || true)"
  if ! grep -qx 'passwordauthentication no' <<< "$now" || ! grep -qx 'pubkeyauthentication yes' <<< "$now"; then
    rm -f "$LOCK_FILE"
    die "another setting in /etc/ssh wins over $LOCK_FILE, so it is removed. Nothing changed"
  fi
  reload_ssh
  echo "Done. Keep this window open and check once more in another one that you can log in."
}

if [ "$LOCK" = yes ]; then
  mkdir -p /run/sshd # sshd -t wants it even when SSH is started on demand
  lock_ssh
  exit 0
fi

# === The first step ===

say "Packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
# rsyslog writes /var/log/auth.log, which fail2ban reads; cron renews certificates
apt-get install -y -q --no-install-recommends \
  ca-certificates cron curl git logrotate openssh-server python3 rsyslog sudo ufw unattended-upgrades
python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' \
  || die "Python here is older than 3.12: use Ubuntu 24.04 or newer"
printf '%s\n' 'APT::Periodic::Update-Package-Lists "1";' 'APT::Periodic::Unattended-Upgrade "1";' \
  > /etc/apt/apt.conf.d/20auto-upgrades

say "Docker"
if command -v docker >/dev/null && docker compose version >/dev/null 2>&1; then
  echo "already here: $(docker --version)"
else
  install -d -m 755 /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod 644 /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc]" \
    "https://download.docker.com/linux/ubuntu $VERSION_CODENAME stable" > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi

if has_systemd; then systemctl enable --quiet --now docker cron rsyslog; fi

say "User $STACK_USER"
if ! id "$STACK_USER" >/dev/null 2>&1; then
  adduser --disabled-password --gecos "" "$STACK_USER"
fi
# The group docker is as strong as root, so sudo without a password adds nothing to it. Without a password of its own
# the user could not use sudo at all.
usermod -aG docker "$STACK_USER"
echo "$STACK_USER ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/90-stack.new
chmod 440 /etc/sudoers.d/90-stack.new
visudo -cqf /etc/sudoers.d/90-stack.new || { rm -f /etc/sudoers.d/90-stack.new; die "sudo does not accept the settings"; }
mv /etc/sudoers.d/90-stack.new "/etc/sudoers.d/90-stack-$STACK_USER"

home="$(user_home "$STACK_USER")"
keys="$home/.ssh/authorized_keys"
install -d -m 700 -o "$STACK_USER" -g "$STACK_USER" "$home/.ssh"
touch "$keys"
for login in "${SUDO_USER:-root}" root; do
  source="$(user_home "$login")/.ssh/authorized_keys"
  [ "$source" != "$keys" ] || continue
  while IFS= read -r key; do
    grep -qxF "$key" "$keys" || echo "$key" >> "$keys"
  done < <(usable_keys "$source")
done
chown "$STACK_USER:$STACK_USER" "$keys"
chmod 600 "$keys"

say "Directory /opt/stack"
install -d -o "$STACK_USER" -g "$STACK_USER" /opt/stack

say "Firewall"
# First the ports of SSH, then the firewall: the ones sshd listens on and the one of this very connection
mkdir -p /run/sshd
ssh_ports="$(sshd -T | awk '$1 == "port" {print $2}')"
[ -n "$ssh_ports" ] || die "cannot find the port of SSH, the firewall stays as it was"
for port in $ssh_ports $(echo "${SSH_CONNECTION:-}" | awk '{print $4}'); do
  ufw allow "$port/tcp" >/dev/null
  echo "open: $port (SSH)"
done
for port in 80 443; do
  ufw allow "$port/tcp" >/dev/null
  echo "open: $port"
done
ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null
ufw --force enable

say "Done"
if [ -s "$keys" ]; then
  echo "1. In another window log in with your key:  ssh $STACK_USER@THIS_SERVER"
  echo "2. If it lets you in, turn passwords off:   sudo bash $0 --user $STACK_USER --lock-ssh"
else
  echo "The user $STACK_USER has no SSH key yet. On your computer run:"
  echo "  cat ~/.ssh/id_ed25519.pub"
  echo "and put this line into $keys. Do not close this window until you can log in with the key."
fi
