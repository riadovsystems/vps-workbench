#!/usr/bin/env python3
"""Makes encrypted copies of the server and puts them back. It runs in the container `backup`; start it from outside:

    python3 scripts/stack.py backup
    python3 scripts/stack.py restore ...

What is copied: every database of PostgreSQL and MySQL and their users, Redis, all files of the stack. Everything is
encrypted with age on the way, so nothing readable gets to the disk. Any part that fails makes the exit code 1, and the
other parts are still copied. Passwords come in variables, the secret key comes to the input: never as an argument.

Exit code: 0, 1 if anything has failed. A line that starts with ERROR or WARNING needs attention.
More: docs/backup.md.
"""

from __future__ import annotations

import contextlib
import json
import os
import posixpath
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterable, Iterator
from datetime import datetime, timedelta
from pathlib import Path

STACK = Path("/stack")  # the whole stack, read only
COPIES = Path("/backups")
RESTORE = Path("/restore")  # where `files` puts the files; mounted only for that
SETTINGS = {"BACKUP_DAYS": "14", "BACKUP_MIRROR_DAYS": "30", "BACKUP_REMOTE_DAYS": "30"}
# Not in the archive: the copies themselves, logs, files of running databases (they have dumps), what is made again
NOT_COPIED = ("backups/db", "backups/files", "backups/mirror", "backups/state", "backups/logs", "backups/temp", "logs")
MADE_AGAIN = ("node_modules", ".venv", "__pycache__")
KEY = re.compile(r"age1[a-z0-9]{58}")
STAMP = re.compile(r"(?P<series>.+)_(?P<stamp>\d{4}-\d\d-\d\d-\d{6})(?P<suffix>\.[a-z.]+\.age)")
DATABASE = re.compile(r"[A-Za-z0-9_$-]{1,64}")
MIRROR = re.compile(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)+")
PSQL = ["psql", "-h", "postgres", "-U", "postgres", "-w", "-X", "-qtA", "-v", "ON_ERROR_STOP=1"]
MYSQL = ["mysql", "-h", "mysql", "-u", "root", "-N", "-B", "--raw"]
REDIS = ["redis-cli", "-h", "redis", "--user", "admin", "--no-auth-warning", "-e"]
SYSTEM_MYSQL = ("information_schema", "performance_schema", "mysql", "sys")


class Failed(Exception):
    """What went wrong, in words for a person."""


def say(text: str) -> None:
    print(text, file=sys.stderr if RAW_OUTPUT else sys.stdout, flush=True)


RAW_OUTPUT: list[bool] = []  # not empty: a copy goes to the output, so words must not


def feed(stream, given: bytes) -> None:
    with contextlib.suppress(OSError):  # the command has stopped earlier; its exit code tells why
        with stream:
            stream.write(given)


def pipe(*commands: list[str], given: bytes = b"", out=None, only_warns: tuple[int, ...] = ()) -> bytes:
    """Run the commands connected with pipes. If any of them fails, all of it has failed, not only the last one.

    `given` goes to the first command. The result is returned, or written to the file `out`. `only_warns` are the exit
    codes of the first command that are a warning.
    """
    running, errors = [], []
    result = b""
    try:
        source = subprocess.PIPE
        for number, command in enumerate(commands):
            errors.append(tempfile.TemporaryFile())
            last = number == len(commands) - 1
            target = out if last and out is not None else subprocess.PIPE
            process = subprocess.Popen(command, stdin=source, stdout=target, stderr=errors[-1])
            if running:
                source.close()  # only the next command holds it now, so a failure there stops the previous one
            running.append(process)
            source = process.stdout
        # In a thread: a long input and a long output would otherwise wait for each other
        threading.Thread(target=feed, args=(running[0].stdin, given), daemon=True).start()
        if source is not None:
            result = source.read()
            source.close()
    except OSError as problem:
        for process in running:
            process.kill()
        raise Failed(str(problem)) from None
    finally:
        codes = [process.wait() for process in running]
    texts = []
    for file in errors:
        file.seek(0)
        texts.append(file.read()[-1500:].decode("utf-8", "replace").strip())
        file.close()
    bad = [n for n, code in enumerate(codes) if code and not (n == 0 and code in only_warns)]
    if bad:
        raise Failed("; ".join(f"{commands[n][0]}, code {codes[n]}: {texts[n]}".strip(": ") for n in bad))
    if codes[0]:
        for line in texts[0].splitlines():
            say(f"WARNING {line}")
    return result


# === Settings ===


def read_settings(text: str) -> dict[str, str]:
    found = dict(SETTINGS)
    for line in text.splitlines():
        name, sign, value = line.partition("=")
        if sign and re.fullmatch(r"[A-Z][A-Z0-9_]*", name) and value.strip():
            found[name] = value.strip().strip("'\"")
    for name in SETTINGS:
        if not found[name].isdecimal() or int(found[name]) < 1:
            raise Failed(f"backups/.env: {name} must be a number of days")
    return found


def recipients(settings: dict[str, str]) -> list[str]:
    keys = settings.get("BACKUP_AGE_RECIPIENTS", "").replace(",", " ").split()
    if not keys:
        raise Failed("there is no public key in backups/.env, nothing is copied. How to make one: docs/backup.md")
    if bad := [number for number, key in enumerate(keys, 1) if not KEY.fullmatch(key)]:
        raise Failed(f"backups/.env: BACKUP_AGE_RECIPIENTS, key {bad[0]} is not a public key of age (age1...)")
    return [part for key in keys for part in ("-r", key)]


def database_directories(value: str) -> list[str]:
    """POSTGRES_DATA and others from docker/.env as paths from the root; the name of a volume is not a path."""
    paths = [posixpath.normpath(posixpath.join("docker", one)) for one in value.split() if one.startswith(".")]
    return [path for path in paths if not path.startswith("..")]


def mirrors(text: str) -> list[str]:
    found: list[str] = []
    for number, line in enumerate(text.splitlines(), 1):
        path = line.strip()
        if not path or path.startswith("#"):
            continue
        parts = path.split("/")
        if not MIRROR.fullmatch(path) or {".", ".."} & set(parts) or parts[0] == "backups":
            raise Failed(f"data-mirrors.txt, line {number}: not a path inside the stack like data/my_shop/media")
        if any(path == one or path.startswith(f"{one}/") or one.startswith(f"{path}/") for one in found):
            raise Failed(f"data-mirrors.txt, line {number}: this directory is already in the list")
        found.append(path)
    return found


# === Copies ===


class Copy:
    """One run: one time in the names of all its files."""

    def __init__(self, settings: dict[str, str], now: datetime) -> None:
        self.settings = settings
        self.age = ["age", *recipients(settings)]
        self.stamp = now.strftime("%Y-%m-%d-%H%M%S")
        self.now = now
        self.size = 0
        self.databases = 0

    def save(self, series: str, suffix: str, *commands: list[str], given: bytes = b"", warns=()) -> None:
        directory = COPIES / ("files" if series == "files" else "db")
        target = directory / f"{series}_{self.stamp}{suffix}.age"
        self.write(target, *commands, given=given, warns=warns)
        self.size += target.stat().st_size

    def write(self, target: Path, *commands: list[str], given: bytes = b"", warns=()) -> None:
        """A file gets its name only when it is complete."""
        draft = target.with_name(target.name + ".tmp")
        try:
            with draft.open("wb") as out:
                os.chmod(draft, 0o600)
                pipe(*commands, self.age, given=given, out=out, only_warns=warns)
                os.fsync(out.fileno())
            give_to_owner(draft)
            os.replace(draft, target)
        except BaseException:
            draft.unlink(missing_ok=True)
            raise


def give_to_owner(path: Path) -> None:
    """The container works as root; the copies belong to the one who owns backups/ and can take them away."""
    if hasattr(os, "chown"):
        owner = COPIES.stat()
        os.chown(path, owner.st_uid, owner.st_gid)


def make_directory(path: Path) -> None:
    if not path.is_dir():
        make_directory(path.parent)
        path.mkdir(mode=0o700)
        give_to_owner(path)


def database_name(name: str) -> str:
    if not DATABASE.fullmatch(name):
        raise Failed(f"the name of the database {name!r} has characters that do not fit into a file name")
    return name


def copy_postgres(copy: Copy) -> Iterator:
    """Steps one by one, so that one broken database does not leave the others without a copy."""
    yield lambda: copy.save(
        "postgres-users",
        ".sql.gz",
        ["pg_dumpall", "-h", "postgres", "-U", "postgres", "-w", "--globals-only"],
        ["gzip"],
    )
    listed = pipe([*PSQL, "-c", "SELECT datname FROM pg_database WHERE datallowconn AND NOT datistemplate ORDER BY 1"])

    def one(name: str) -> None:
        dump = ["pg_dump", "-h", "postgres", "-U", "postgres", "-w", "--format=custom", f"--dbname={name}"]
        copy.save(f"postgres_{database_name(name)}", ".dump", dump)
        copy.databases += 1

    for name in listed.decode().splitlines():
        yield lambda name=name: one(name)


def mysql_users() -> bytes:
    """MySQL has no program that saves the users, so they are asked one by one. Passwords come as hashes."""
    query = (
        "SELECT CONCAT(QUOTE(user), '@', QUOTE(host)) FROM mysql.user WHERE user <> 'root' AND user NOT LIKE 'mysql.%'"
    )
    users = pipe([*MYSQL, "-e", query]).decode().splitlines()
    ask = "SET print_identified_with_as_hex = ON;\n"
    ask += "".join(f"SHOW CREATE USER {user};\n" for user in users)
    ask += "".join(f"SHOW GRANTS FOR {user};\n" for user in users)
    rows = pipe(MYSQL, given=ask.encode()).decode().splitlines()
    rows = [re.sub(r"^CREATE USER ", "CREATE USER IF NOT EXISTS ", row) + ";" for row in rows]
    return "\n".join(["-- Users of MySQL and what they may do", *rows, ""]).encode()


def copy_mysql(copy: Copy) -> Iterator:
    yield lambda: copy.save("mysql-users", ".sql.gz", ["gzip"], given=mysql_users())
    listed = pipe([*MYSQL, "-e", "SHOW DATABASES"])

    def one(name: str) -> None:
        # The dump does not name the database, so that it can also go into another one; its encoding is written first.
        query = (
            "SELECT CONCAT('ALTER DATABASE CHARACTER SET ', default_character_set_name, ' COLLATE ',"
            " default_collation_name, ';') FROM information_schema.schemata WHERE schema_name = "
            f"'{database_name(name)}'"
        )
        head = pipe([*MYSQL, "-e", query]).decode().strip()
        dump = ["mysqldump", "-h", "mysql", "-u", "root", "--single-transaction", "--quick", "--routines", "--events"]
        dump += ["--triggers", "--hex-blob", "--set-gtid-purged=OFF", "--default-character-set=utf8mb4", name]
        first = ["sh", "-c", 'printf "%s\\n" "$1" && shift && exec "$@"', "sh", head, *dump]
        copy.save(f"mysql_{name}", ".sql.gz", first, ["gzip"])
        copy.databases += 1

    for name in listed.decode().splitlines():
        if name not in SYSTEM_MYSQL:
            yield lambda name=name: one(name)


def copy_redis(copy: Copy) -> Iterator:
    def data() -> None:
        # In this mode redis-cli also writes to a pipe the 40 characters that mark the end of the transfer. Redis does
        # not load a snapshot with them.
        marked = pipe([*REDIS, "CONFIG", "GET", "repl-diskless-sync"]).split()[-1] == b"yes"
        trim = ["head", "--bytes=-40"] if marked else ["cat"]
        copy.save("redis-data", ".rdb.gz", [*REDIS, "--rdb", "-"], trim, ["gzip"])
        copy.databases += 1

    def users() -> None:
        listed = pipe([*REDIS, "ACL", "LIST"]).decode().splitlines()
        # The administrator comes from docker/.env at every start
        own = [line for line in listed if not re.match(r"user (default|admin) ", line)]
        copy.save("redis-users", ".acl.gz", ["gzip"], given="".join(f"{line}\n" for line in own).encode())

    yield data
    yield users


def copy_files(copy: Copy, mirrored: list[str], raw: list[str]) -> None:
    left_out = [f"--exclude=./{path}" for path in (*NOT_COPIED, *raw, *mirrored)]
    tar = ["tar", "--create", "--numeric-owner", "--directory", str(STACK), "--anchored", "--no-wildcards", *left_out]
    tar += ["--no-anchored", *(f"--exclude={name}" for name in MADE_AGAIN), "."]
    # Code 1: a file has changed while it was read. The archive is good, but that file may be half-written in it.
    copy.save("files", ".tar.gz", tar, ["gzip"], warns=(1,))


# === Directories from data-mirrors.txt: every file is a copy of its own ===


def read_index() -> dict:
    path = COPIES / "state/mirror.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"keys": [], "roots": [], "directories": {}, "files": {}, "missing": {}, "remote_delete": []}


def write_index(index: dict) -> None:
    path = COPIES / "state/mirror.json"
    draft = path.with_name("mirror.json.tmp")
    draft.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    give_to_owner(draft)
    os.replace(draft, path)


def tree(root: Path) -> Iterator[Path]:
    """Ordinary files; links are not followed. A directory that cannot be read is an error, not an empty one."""

    def failed(error: OSError) -> None:
        raise Failed(str(error))

    for base, _directories, names in os.walk(root, onerror=failed):
        for name in names:
            path = Path(base) / name
            if path.is_file() and not path.is_symlink():
                yield path


def copy_mirror(copy: Copy, mirrored: list[str]) -> None:
    index = read_index()
    before = json.dumps(index)
    index["roots"], index["directories"] = mirrored, {}
    if index["keys"] != copy.age:  # another key: the old copies could be read only with the old one
        index["files"], index["keys"] = {}, copy.age
    today = copy.now.date()
    problems, gone = [], []
    try:
        for root in mirrored:
            known = {path for path in (*index["files"], *index["missing"]) if path.startswith(f"{root}/")}
            source = STACK / root
            present = {path.relative_to(STACK).as_posix(): path for path in tree(source)} if source.is_dir() else {}
            if not present and (known or not source.is_dir()):
                # A disk that is not mounted looks the same. What is copied stays.
                problems.append(f"{root}: no files there; if that is right, delete its line from data-mirrors.txt")
                continue
            for base, _names, _files in os.walk(source):
                info = os.stat(base)
                path = Path(base).relative_to(STACK).as_posix()
                index["directories"][path] = [info.st_mode & 0o7777, info.st_uid, info.st_gid]
            for path, file in present.items():
                info = file.stat()
                facts = [info.st_size, int(info.st_mtime), info.st_mode & 0o7777, info.st_uid, info.st_gid]
                index["missing"].pop(path, None)
                target = COPIES / "mirror" / f"{path}.age"
                if index["files"].get(path) == facts and target.is_file():
                    continue
                make_directory(target.parent)
                copy.write(target, ["cat", str(file)])
                copy.size += target.stat().st_size
                index["files"][path] = facts
            gone += known - set(present)
        # A directory that is no longer in the list goes into the archive again, so its copies here are not needed
        gone += [
            path
            for path in (*index["files"], *index["missing"])
            if not any(path.startswith(f"{root}/") for root in mirrored)
        ]
        for path in gone:
            index["files"].pop(path, None)
            since = index["missing"].setdefault(path, today.isoformat())
            if (today - datetime.fromisoformat(since).date()).days >= int(copy.settings["BACKUP_MIRROR_DAYS"]):
                (COPIES / "mirror" / f"{path}.age").unlink(missing_ok=True)
                del index["missing"][path]
                index["remote_delete"].append(path)
    finally:
        write_index(index)
        listed = COPIES / "mirror/index.json.age"
        if before != json.dumps(index) or (mirrored and not listed.is_file()):
            copy.write(listed, ["cat"], given=json.dumps(index).encode())
    if problems:
        raise Failed("; ".join(problems))


# === How long the copies stay ===


def expired(names: Iterable[str], days: int, now: datetime) -> list[str]:
    """Older than `days` by the time in the name. The newest one of every series stays, however old it is."""
    series: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for name in names:
        if match := STAMP.fullmatch(name):
            series.setdefault((match["series"], match["suffix"]), []).append((match["stamp"], name))
    limit = (now - timedelta(days=days)).strftime("%Y-%m-%d-%H%M%S")
    return [name for found in series.values() for stamp, name in sorted(found)[:-1] if stamp < limit]


def clean(copy: Copy) -> None:
    for kind in ("db", "files"):
        names = [path.name for path in (COPIES / kind).iterdir()]
        old = expired(names, int(copy.settings["BACKUP_DAYS"]), copy.now)
        for name in old:
            (COPIES / kind / name).unlink()
        if old:
            say(f"{kind}: deleted {len(old)}, older than {copy.settings['BACKUP_DAYS']} days")


def copy_outside(copy: Copy, mirrored: list[str]) -> None:
    remote = copy.settings["BACKUP_REMOTE"].rstrip("/")
    given = STACK / "backups/rclone.conf"
    if not given.is_file():
        raise Failed("BACKUP_REMOTE is set, but there is no backups/rclone.conf")
    with tempfile.TemporaryDirectory() as directory:  # rclone writes to its file, and the original is read only
        config = Path(directory) / "rclone.conf"
        config.write_bytes(given.read_bytes())
        rclone = ["rclone", "--config", str(config), "--log-level", "ERROR"]
        # A name that ends with .tmp is not complete; anything not encrypted must not leave the server
        only = ["--include", "*.age"]
        days = max(int(copy.settings["BACKUP_REMOTE_DAYS"]), int(copy.settings["BACKUP_DAYS"]))
        for kind in ("db", "files"):
            pipe([*rclone, "copy", str(COPIES / kind), f"{remote}/{kind}", *only])
            names = pipe([*rclone, "lsf", "--files-only", f"{remote}/{kind}"]).decode().splitlines()
            for name in expired(names, days, copy.now):
                pipe([*rclone, "deletefile", f"{remote}/{kind}/{name}"])
        if mirrored:
            pipe([*rclone, "copy", str(COPIES / "mirror"), f"{remote}/mirror", *only])
        index = read_index()
        if gone := index["remote_delete"]:
            # `copy` never deletes. A deleted file goes by name, so an empty new server cannot empty the remote copy.
            there = set(pipe([*rclone, "lsf", "-R", "--files-only", f"{remote}/mirror"]).decode().splitlines())
            for path in gone:
                if path not in index["files"] and f"{path}.age" in there:
                    pipe([*rclone, "deletefile", f"{remote}/mirror/{path}.age"])
            index["remote_delete"] = []
            write_index(index)
    say(f"outside the server: copied to {remote}")


def human(size: int) -> str:
    return f"{size / 1024**3:.1f} GB" if size >= 1024**3 else f"{size / 1024**2:.1f} MB"


def enabled(profiles: str) -> bool:
    return bool({"mysql", "phpmyadmin", "*"} & {one.strip() for one in profiles.split(",")})


@contextlib.contextmanager
def only_one() -> Iterator[None]:
    import fcntl  # not on Windows, where the tests also run

    with (COPIES / "state/lock").open("w") as lock:
        give_to_owner(COPIES / "state/lock")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Failed("another backup is still running") from None
        yield


def make() -> int:
    started = time.monotonic()
    os.umask(0o077)
    settings_file = STACK / "backups/.env"
    settings = read_settings(settings_file.read_text(encoding="utf-8") if settings_file.is_file() else "")
    copy = Copy(settings, datetime.now())
    pipe(copy.age, given=b"x")  # a mistake in the key shows up here, before anything is read
    mirrored = mirrors((STACK / "backups/data-mirrors.txt").read_text(encoding="utf-8"))
    raw = database_directories(os.environ.get("DATABASE_DIRECTORIES", ""))
    for name in ("db", "files", "mirror", "state"):
        make_directory(COPIES / name)
    failed: list[str] = []

    def attempt(part: str, step) -> None:
        try:
            step()
        except (Failed, OSError, ValueError) as problem:
            failed.append(part)
            say(f"ERROR {part}: {problem}")

    def all_steps(part: str, steps: Iterator) -> None:
        def walk() -> None:
            for step in steps:
                attempt(part, step)

        attempt(part, walk)

    with only_one():
        for draft in [*COPIES.glob("db/*.tmp"), *COPIES.glob("files/*.tmp"), *COPIES.glob("mirror/**/*.age.tmp")]:
            draft.unlink()  # from a run that was stopped
        all_steps("PostgreSQL", copy_postgres(copy))
        if enabled(os.environ.get("COMPOSE_PROFILES", "")):
            all_steps("MySQL", copy_mysql(copy))
        else:
            say("MySQL is off in docker/.env, no copy of it")
        all_steps("Redis", copy_redis(copy))
        attempt("files", lambda: copy_files(copy, mirrored, raw))
        if mirrored or read_index()["roots"] or read_index()["missing"]:
            attempt("data-mirrors.txt", lambda: copy_mirror(copy, mirrored))
        attempt("old copies", lambda: clean(copy))
        if settings.get("BACKUP_REMOTE"):
            attempt("the copy outside the server", lambda: copy_outside(copy, mirrored))
        if not failed:
            path = COPIES / "state/last_good.txt"
            path.write_text(f"{int(time.time())}\n", encoding="utf-8")
            give_to_owner(path)
    space = os.statvfs(COPIES)
    say(
        f"{'NOT everything is copied' if failed else 'Copied'}: databases {copy.databases}, "
        f"{human(copy.size)}, {time.monotonic() - started:.0f} s; "
        f"free on the disk {human(space.f_bavail * space.f_frsize)}"
    )
    if failed:
        say(f"Failed: {', '.join(dict.fromkeys(failed))}")
    return 1 if failed else 0


# === Putting back ===


class Secret:
    """The secret key: it is in memory only and goes to age through its input."""

    def __init__(self, text: str) -> None:
        found = re.search(r"AGE-SECRET-KEY-\d[A-Z0-9]+", text)
        if not found:
            raise Failed("that is not a secret key: it starts with AGE-SECRET-KEY")
        self.given = f"{found[0]}\n".encode()

    @staticmethod
    def command(file: Path) -> list[str]:
        return ["age", "--decrypt", "--identity", "-", str(file)]

    def check(self, file: Path) -> None:
        """The whole file once, before anything is changed: then the copy is neither damaged nor cut off."""
        try:
            with open(os.devnull, "wb") as nowhere:
                pipe(self.command(file), given=self.given, out=nowhere)
        except Failed as problem:
            why = "it was made for another key" if "no identity matched" in str(problem) else "the file is damaged"
            raise Failed(f"{file.name} does not open: {why}\n{problem}") from None

    def read(self, file: Path, *then: list[str], out=None) -> bytes:
        return pipe(self.command(file), *then, given=self.given, out=out)


def quoted(name: str) -> str:
    return '"' + database_name(name) + '"'


def psql(sql: str) -> str:
    return pipe(PSQL, given=sql.encode()).decode().strip()


def restore_postgres(secret: Secret, name: str, file: Path, other: str, replace: bool) -> None:
    def there(base: str) -> bool:
        return psql(f"SELECT 1 FROM pg_database WHERE datname = '{database_name(base)}'") == "1"

    load = ["pg_restore", "-h", "postgres", "-U", "postgres", "-w", "--exit-on-error"]
    secret.check(file)
    if other:
        if there(other):
            raise Failed(f"the database {other} is already there")
        # Template0: nothing of the server gets in. Closed to the users of the projects, as every database here
        psql(
            f"CREATE DATABASE {quoted(other)} TEMPLATE template0;\nREVOKE ALL ON DATABASE {quoted(other)} FROM PUBLIC;"
        )
        try:
            secret.read(file, [*load, "--single-transaction", f"--dbname={other}"])
        except Failed:
            psql(f"DROP DATABASE {quoted(other)} WITH (FORCE)")
            raise
        return
    if name == "postgres":
        raise Failed("postgres is the database of the server itself; put its copy into a new one with --as")
    had, old = there(name), f"{name[:47]}_before_restore"
    if had:
        if not replace:
            raise Failed(f"the database {name} is there. To look at the copy: --as NEW_NAME; to replace it: --replace")
        if there(old):
            raise Failed(f"{old} is left from an earlier restore; look at it and delete it first")
        psql(
            f"ALTER DATABASE {quoted(name)} WITH ALLOW_CONNECTIONS false;\n"
            f"SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname = '{name}';\n"
            f"ALTER DATABASE {quoted(name)} RENAME TO {quoted(old)};"
        )
    try:
        secret.read(file, [*load, "--create", "--dbname=postgres"])
    except Failed as problem:
        psql(f"DROP DATABASE IF EXISTS {quoted(name)} WITH (FORCE)")
        if had:
            psql(
                f"ALTER DATABASE {quoted(old)} RENAME TO {quoted(name)};\n"
                f"ALTER DATABASE {quoted(name)} WITH ALLOW_CONNECTIONS true;"
            )
        raise Failed(f"{problem}\n{'The database is as it was' if had else 'Nothing was made'}") from None
    if had:
        psql(f"DROP DATABASE {quoted(old)}")


def restore_mysql(secret: Secret, name: str, file: Path, other: str, replace: bool) -> None:
    target = database_name(other or name)
    secret.check(file)
    there = pipe([*MYSQL, "-e", f"SELECT 1 FROM information_schema.schemata WHERE schema_name = '{target}'"]).strip()
    if there and (other or not replace):
        hint = "" if other else ". To look at the copy: --as NEW_NAME; to replace it: --replace"
        raise Failed(f"the database {target} is already there{hint}")
    # The rights of its user are kept by name, so they survive this
    drop = f"DROP DATABASE IF EXISTS `{target}`"
    pipe(MYSQL, given=f"{drop};\nCREATE DATABASE `{target}`;\n".encode())
    try:
        secret.read(file, ["gzip", "-d"], [*MYSQL, "--default-character-set=utf8mb4", target])
    except Failed as problem:
        if not there:
            pipe([*MYSQL, "-e", drop])
        state = f"{target} is NOT complete: repeat the command or take an older copy with --from"
        raise Failed(f"{problem}\n{state if there else 'Nothing was made'}") from None


def postgres_users(secret: Secret, file: Path) -> None:
    secret.check(file)
    there = set(psql("SELECT quote_ident(rolname) FROM pg_roles").splitlines())
    lines = secret.read(file, ["gzip", "-d"]).decode().splitlines(keepends=True)
    kept = [line for line in lines if not ((m := re.fullmatch(r"CREATE ROLE (.+);\n", line)) and m[1] in there)]
    pipe([*PSQL, "--single-transaction"], given="".join(kept).encode())
    psql("REVOKE ALL ON DATABASE postgres FROM PUBLIC")  # as `stack.py db` does; not a part of any copy


def newest() -> dict[str, Path]:
    """The last copy of every series, by name."""
    found: dict[str, Path] = {}
    for path in sorted(COPIES.glob("db/*.age"), key=lambda path: path.name):
        if match := STAMP.fullmatch(path.name):
            found[match["series"]] = path
    return found


def wait_for(name: str, command: list[str]) -> None:
    for _ in range(90):
        with contextlib.suppress(Failed):
            pipe(command)
            return
        time.sleep(2)
    raise Failed(f"{name} does not answer")


def restore_databases(secret: Secret) -> None:
    """For a new server: users and every database of PostgreSQL and MySQL, from the last copies."""
    copies = newest()
    if "postgres-users" not in copies:
        raise Failed("no copies of PostgreSQL in backups/db")
    with_mysql = enabled(os.environ.get("COMPOSE_PROFILES", ""))
    wait_for("PostgreSQL", [*PSQL, "-c", "SELECT 1"])
    postgres_users(secret, copies["postgres-users"])
    for series, file in copies.items():
        kind, _, name = series.partition("_")
        if series == "postgres_postgres":
            say("The database postgres is left alone. If you kept something in it: restore postgres postgres --as X")
        elif kind == "postgres" and name:
            restore_postgres(secret, name, file, "", False)
            say(f"PostgreSQL: {name}, from {file.name}")
    mysql = [series for series in copies if series.startswith("mysql")]
    if mysql and not with_mysql:
        say("WARNING there are copies of MySQL, but it is off in docker/.env: they are left alone")
    elif mysql:
        wait_for("MySQL", [*MYSQL, "-e", "SELECT 1"])
        for series in mysql:
            if series != "mysql-users":
                name = series.partition("_")[2]
                restore_mysql(secret, name, copies[series], "", False)
                say(f"MySQL: {name}, from {copies[series].name}")
        if "mysql-users" in copies:  # after the databases: a right on one table needs the table
            secret.check(copies["mysql-users"])
            secret.read(copies["mysql-users"], ["gzip", "-d"], MYSQL)


def within(path: str, root: str) -> bool:
    return path == root or path.startswith(f"{root}/")


def restore_files(secret: Secret, file: Path, paths: list[str]) -> None:
    """The archive, then the directories from data-mirrors.txt. With `paths`, only those."""
    paths = [posixpath.normpath(path) for path in paths]
    if bad := [path for path in paths if path.startswith(("..", "/", "-"))]:
        raise Failed(f"{bad[0]}: write the path from the root of the stack, for example sites/my_shop")
    index = {"roots": [], "directories": {}, "files": {}, "missing": {}}
    listed = COPIES / "mirror/index.json.age"
    if listed.is_file():
        secret.check(listed)
        index = json.loads(secret.read(listed))
    files = dict(index["files"])
    if paths:  # a file that was deleted on the server comes back only when it is asked for
        files |= dict.fromkeys(index["missing"])
    wanted = {path: facts for path, facts in files.items() if not paths or any(within(path, one) for one in paths)}
    from_archive = [one for one in paths if not any(within(one, root) for root in index["roots"])]
    if paths and not from_archive and not wanted:
        raise Failed(f"there are no copies of {', '.join(paths)}")
    if not paths or from_archive:
        secret.check(file)
        tar = ["tar", "--extract", "--numeric-owner", "--preserve-permissions", "--directory", str(RESTORE)]
        secret.read(file, ["gzip", "-d"], [*tar, *(f"./{path}" for path in from_archive)])
        say(f"From {file.name}: {', '.join(from_archive) or 'everything'}")
    for path, facts in wanted.items():
        target = RESTORE / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("wb") as out:
            secret.read(COPIES / "mirror" / f"{path}.age", out=out)
        if facts:
            _size, changed, mode, user, group = facts
            os.chown(target, user, group)
            os.chmod(target, mode)
            os.utime(target, (changed, changed))
    # Without its owner the project could not add files there. The archive does not have these directories.
    for path, (mode, user, group) in index["directories"].items():
        target = RESTORE / path
        if not paths:
            target.mkdir(parents=True, exist_ok=True)
        if target.is_dir():
            os.chown(target, user, group)
            os.chmod(target, mode)
    if wanted:
        say(f"From mirror/: {len(wanted)} files")
    if not paths and listed.is_file() and not (COPIES / "state/mirror.json").is_file():
        make_directory(COPIES / "state")  # a new server goes on from here and does not encrypt everything again
        write_index(index)


def restore(what: str, file: str, name: str, other: str, replace: str, *paths: str) -> int:
    secret = Secret(sys.stdin.read())
    path = COPIES / file
    if what == "postgres":
        restore_postgres(secret, name, path, other, bool(replace))
    elif what == "mysql":
        restore_mysql(secret, name, path, other, bool(replace))
    elif what == "databases":
        restore_databases(secret)
    elif what == "files":
        restore_files(secret, path, list(paths))
    elif what == "show":  # to the output, for Redis: its files are changed only in its own container
        RAW_OUTPUT.append(True)
        secret.check(path)
        secret.read(path, ["gzip", "-d"], out=sys.stdout.buffer)
    return 0


def main(argv: list[str]) -> int:
    try:
        return restore(*argv[1:]) if argv[0] == "restore" else make()
    except Failed as problem:
        say(f"ERROR {problem}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
