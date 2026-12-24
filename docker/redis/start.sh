#!/bin/sh
# Before Redis starts: the user `admin` gets the password from docker/.env, the user `default` is off.
# Without a line for `default` Redis would let everyone in without a password. The users of the projects stay as they
# are: `stack.py db ... redis` adds them. The file has hashes, not passwords.
set -eu
umask 077
file=/data/users.acl
new=/data/users.acl.new
touch "$file"
hash=$(printf %s "$REDIS_ADMIN_PASSWORD" | sha256sum | cut -d' ' -f1)
grep -Ev '^user (default|admin) ' "$file" > "$new" || true
echo 'user default off resetpass resetkeys resetchannels -@all' >> "$new"
echo "user admin on #$hash ~* &* +@all" >> "$new"
mv "$new" "$file"
# The script of the image gives /data to the user redis only while there is nothing unknown in it, and users.acl is
chown -R redis:redis /data
export SKIP_FIX_PERMS=1
exec docker-entrypoint.sh "$@"
