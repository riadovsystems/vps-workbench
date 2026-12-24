# Puts a copy into the data directory of Redis. `stack.py restore redis` stops Redis and runs this in its container.
# Input: the first line is users.acl in base64, the rest is a snapshot (RDB).
# Redis started with a journal (appendonly) ignores a snapshot, so here it starts once without the journal and makes one.
set -eu
umask 077
cd /data

undo() {
  rm -rf appendonlydir dump.rdb users.acl
  find before-restore -mindepth 1 -maxdepth 1 -exec mv {} . \;
  rmdir before-restore
}

[ ! -d before-restore ] || undo # an earlier restore was cut off
read -r users
cat > restore.rdb
redis-check-rdb restore.rdb > /tmp/check || { cat /tmp/check >&2; rm -f restore.rdb; exit 1; }

mkdir before-restore
trap '[ ! -d before-restore ] || { undo; echo "Redis is as it was" >&2; }' EXIT
for name in appendonlydir dump.rdb users.acl; do
  [ ! -e "$name" ] || mv "$name" before-restore/
done
mv restore.rdb dump.rdb
echo "$users" | base64 -d > users.acl
chown -R redis:redis /data

ask() { redis-cli -s /tmp/restore.sock "$@"; }
SKIP_FIX_PERMS=1 docker-entrypoint.sh redis-server --port 0 --unixsocket /tmp/restore.sock --save "" --appendonly no \
  > /tmp/redis.log 2>&1 &
server=$!
until [ "$(ask PING 2> /dev/null)" = PONG ]; do
  kill -0 "$server" 2> /dev/null || { tail -n 15 /tmp/redis.log >&2; exit 1; }
  sleep 1
done
[ "$(ask CONFIG SET appendonly yes)" = OK ]
while ask INFO persistence | grep -Eq '^aof_rewrite_(in_progress|scheduled):1'; do sleep 1; done
ask INFO persistence | grep -q '^aof_last_bgrewrite_status:ok'
ask SHUTDOWN || true
wait "$server"
rm -rf before-restore dump.rdb
