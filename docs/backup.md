# Backup and restore

English | [Українська](backup.uk.md)

Every night the server makes an encrypted copy of the databases, files and settings. Only you can open it: the key that opens it is on your
computer, not on the server.

**A copy on the same server does not save you if you lose the server.** It helps after a wrong `DELETE` or a bad update. If the disk dies, the
account is closed or somebody breaks in, the copies are gone together with the rest. So take step 4 seriously.

## Turn it on

You need a working stack: [Server](server.md), steps 1 to 3.

### 1. Make a pair of keys on your own computer

Not on the server. Install [age](https://github.com/FiloSottile/age), a small program for encryption:

| System | Command |
|--------|---------|
| Windows | `winget install FiloSottile.age` |
| macOS | `brew install age` |
| Ubuntu, Debian | `sudo apt install age` |

Then, in a new terminal window:

```bash
age-keygen -o my-age-key.txt
```

The file has two keys. The **public** one starts with `age1` and only encrypts; the command also shows it on the screen. The **secret** one
starts with `AGE-SECRET-KEY` and opens the copies.

**Keep the secret key in two places**, for example in a password manager and on paper. If you lose it, nobody can open the copies, and
there is no way around that.

### 2. Give the server the public key

On the server, in the directory of the stack:

```bash
python3 scripts/stack.py backup-key age1...
python3 scripts/stack.py up
```

The first line writes the key to `backups/.env`, the second one builds the container for backups. Several people can each have a key: write all
the public keys in one command, and any one of the secret keys will open the copies.

### 3. Make the first copy and open it

```bash
python3 scripts/stack.py backup
python3 scripts/stack.py restore postgres my_shop --as my_shop_check
```

The second command puts the copy of the database `my_shop` into a new one, `my_shop_check`. Look into it, then delete it. **Do this once now and
then every few months**: a copy that nobody has ever opened is only a hope.

From here cron makes a copy every night at 02:40, if you have run `scripts/setup-host.sh`. After an update of an older stack run it again.

### 4. Keep a copy outside the server

**The simple way, without other services: take it to your computer.** The files are encrypted, so an ordinary disk is fine. On your computer:

```bash
scp -r stack@YOUR_SERVER:/opt/stack/backups/db stack@YOUR_SERVER:/opt/stack/backups/files stack@YOUR_SERVER:/opt/stack/backups/mirror server-copy/
```

Make the directory `server-copy` first. Do it once a week, or as often as you can afford to lose data. On macOS and Linux
`rsync -a --ignore-existing` instead of `scp -r` for `db` and `files` takes only what is new. Delete old files on your computer yourself.

The server has no access to your computer, so an intruder on the server cannot delete these copies.

**By itself, to a cloud.** Off by default. [Rclone](https://rclone.org) works with Google Drive, S3 and many others:

1. On your computer install rclone and run `rclone config`. For Google Drive choose the type `drive` and the scope `drive.file`: then rclone
   sees only the files it has made. Rclone recommends a [client ID of your own](https://rclone.org/drive/#making-your-own-client-id).
2. `rclone config file` shows where the settings are. Copy the file to the server as `backups/rclone.conf` and close it to others:
   `chmod 600 backups/rclone.conf`.
3. In `backups/.env` write the name you gave to the place and a directory: `BACKUP_REMOTE=gdrive:server-backups`.
4. Run `stack.py backup` and look into the cloud.

Only encrypted files go there. But the server can delete them, so an intruder can too: once in a while also take a copy to your computer.

### 5. Hear about failures

With the [service bot](notifications.md) the result comes to Telegram, to the topic "Backups":

```bash
python3 bots/service_bot/manage.py add-source backup --kind backup --env backups/.env --on-host
python3 scripts/stack.py up
```

Without it the backup works the same, and the result is in `logs/backup.log`.

## What is copied

| What | Where the copy is | How |
|------|-------------------|-----|
| each database of PostgreSQL, and the users with their passwords | `backups/db/postgres_*`, `postgres-users_*` | `pg_dump` over the network |
| each database of MySQL, and the users; only if the profile `mysql` is on | `backups/db/mysql_*`, `mysql-users_*` | `mysqldump` |
| all of Redis, and the users | `backups/db/redis-*` | a snapshot |
| the whole directory of the stack: `docker/.env` and the other `.env` files, settings, certificates, sites, bots, `data/` | `backups/files/` | one archive |
| large directories from the list, see below | `backups/mirror/` | a file for a file |

Everything is encrypted before it gets to the disk. The names of the databases, and of the files in `mirror/`, stay readable: do not put
personal data into names.

**Not copied:**

- `logs/`, and what is made again: `node_modules`, `.venv`, `__pycache__`;
- the volumes of Docker, except for the shared databases. If a project has a database or files in a volume of its own, that is up to the project;
- anything outside the directory of the stack. The settings of Ubuntu itself are made again by `setup-ubuntu.sh` and `setup-host.sh`.

A file that changes at the moment of copying may be broken in the copy; the log names such files. This concerns SQLite: if a bot keeps something
important in it, let the bot make a copy with `sqlite3 bot.db ".backup copy.db"` before 02:40.

### Large directories

Photos and other uploads that only grow should not go into the archive every night. Write them to `backups/data-mirrors.txt`, one path in a
line, for example `data/my_shop/media`. Each file is encrypted once, and again only if it changes. There are no older versions of a changed file.

## How long it is kept

| What | How long | In `backups/.env` |
|------|----------|-------------------|
| databases and the archive | 14 days | `BACKUP_DAYS` |
| a file from `mirror/` that you have deleted on the server | 30 days | `BACKUP_MIRROR_DAYS` |
| the same in the cloud | 30 days; not less than on the server | `BACKUP_REMOTE_DAYS` |

The newest copy of each database always stays, even if it is a year old. So if backups break, the last good copy is not deleted. If you have
deleted a database for good, delete its last copy yourself, also in the cloud.

If a directory from `data-mirrors.txt` suddenly has no files, this is an error, and nothing is deleted: a disk that is not mounted looks the same.

If you process personal data: somebody you have deleted stays in the copies until these days pass. Write it in your privacy policy, and after a
restore delete them again.

## If something fails

**Without a key nothing is copied at all.** The command stops with an error instead of making a copy that anybody can read: all your passwords
would be in it. `stack.py up` reminds you while backups are off or if the last complete one is older than two days.

If one part fails, for example one database, the others are still copied, but the result is a failure: exit code 1, `ERROR` in
`logs/backup.log`, a notification. A warning means that everything is copied, but there is something to look at.

| What you see | What to do |
|--------------|-----------|
| `there is no public key` | step 2 |
| `PostgreSQL: ... could not translate host name` or `Connection refused` | the database is stopped: `stack.py up` |
| `server version mismatch` | you have updated PostgreSQL: the same version goes to `backups/Dockerfile`, then `stack.py up` |
| `No space left on device` | free some space or make `BACKUP_DAYS` smaller |
| nothing in the log for last night | cron: run `sudo bash scripts/setup-host.sh` again |

## Restore

Every command asks for the secret key: paste it, it stays invisible. The key goes to the program through its input. It is not written to the disk
and is not in the arguments of a process. If you do not trust the server any more, make a new pair afterwards.

You can also give it from the file on your computer, without pasting:

```bash
ssh stack@YOUR_SERVER "python3 /opt/stack/scripts/stack.py restore postgres my_shop --as check" < my-age-key.txt
```

In PowerShell: `Get-Content my-age-key.txt | ssh stack@YOUR_SERVER "..."`.

Before anything is changed, the whole copy is checked. A damaged file or another key gives an error, and the data stays as it was.

### One database

```bash
python3 scripts/stack.py restore postgres my_shop --as my_shop_old     # next to the present one, to look or to take a few rows
python3 scripts/stack.py restore postgres my_shop --replace            # instead of the present one
```

The same with `mysql`. The newest copy is taken; for another one add `--from`, for example
`--from backups/db/postgres_my_shop_2026-12-24-024000.dump.age`. Stop the project before `--replace`: what it writes meanwhile is lost.

With PostgreSQL the old database is deleted only after the new one is complete. MySQL cannot do that: if the restore breaks off in the middle,
the database is incomplete, and you have to repeat the command. So first try the same copy with `--as`.

On another server the user of the database has to exist first: `stack.py db my_shop postgres --env ...`, then `restore ... --replace`.

### Redis

```bash
python3 scripts/stack.py restore redis --replace
```

Only as a whole: all the keys and users are replaced, and Redis stops for some seconds.

### Files

```bash
python3 scripts/stack.py restore files sites/my_shop data/my_shop/media
```

The files go to a new directory in `backups/temp/`, or to an empty one after `--to`. Take from there what you need, then delete it: there are
passwords in it. Without paths you get everything. A deleted file from `mirror/` comes back only if you name it or its directory.

To open one file on your computer, without the server: `age -d -i my-age-key.txt -o files.tar.gz files_....tar.gz.age`.

### The whole server from nothing

You need the copies from your computer or the cloud, the secret key and a new server.

1. Prepare Ubuntu: [Server](server.md), steps 1 and 2, and `sudo chown -R stack:stack /opt/stack` from step 3. Do **not** run
   `stack.py init` and `stack.py up`.
2. From your computer, put the copies back: the directories `db`, `files` and `mirror`, if you have it.

   ```bash
   scp -r server-copy/db server-copy/files server-copy/mirror stack@NEW_SERVER:/opt/stack/backups/
   ```

3. On the new server:

   ```bash
   cd /opt/stack
   sudo bash scripts/setup-host.sh
   python3 scripts/stack.py restore server
   ```

   The second command puts back the files with the old passwords, starts the services and fills the databases from the newest copies. It refuses
   if the stack is already running.
4. Start the projects, each with its own `docker compose up -d`.
5. Move the domains to the address of the new server. The certificates have come back with the files.

If the command stops halfway, start again from an empty server: a second run will not go over what the first one has made.

If the old server was a Linux one and the new place is Windows or macOS, set `POSTGRES_DATA`, `MYSQL_DATA` and `REDIS_DATA` as `docker/.env.example`
says: there the databases live in volumes.

## What has been checked

On 2026-12-24, on Windows 11 with Docker Desktop and in Linux with the databases in `data/`, by `python tests/live_backup.py`: data in PostgreSQL, MySQL, Redis and in the files of a site; a
backup; the copies cannot be read without the key or with another one; one database next to the old one and instead of it; then the stack was
deleted with its data, and `restore server` in a clean copy brought back the same data, users and files. A damaged and a cut copy, a stopped
database and a lost directory gave an error. The place outside the server was another directory, through rclone.

The days of storage are checked on made-up dates by `tests/test_backup.py`.

**Not checked:** a real cloud, including Google Drive; the night run by cron on a real server; databases of many gigabytes; macOS; ARM servers. The check passed in GitHub Actions on 2026-12-24.
