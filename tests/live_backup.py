"""Makes a backup of a real stack, loses the server and builds it again from the copies. Everything runs in Docker.

In a copy of this repository with its own name, network and ports: data in PostgreSQL, MySQL, Redis and in the files of
a site; without a key nothing is copied; the copies cannot be read without the secret key and with another one; one
database next to the old one and instead of it; a damaged and a cut file, a stopped database and a lost directory give
an error and a notification, not "Copied"; old copies are deleted; a copy outside the server; passwords are not in the
arguments of the processes. Then the first stack is deleted with its data, and `restore server` in a clean copy has to
bring back the same data, users and files.

    python tests/live_backup.py          # needs Docker, several GB of disk and about 5 minutes at the first run

Exit code: 0 or 1. Not a part of run_tests.py: it downloads images. In CI it is a job of its own.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import live_stack as live
from check_deploy import copy_repository
from live_stack import NAME, Stack, expect, free_port, mysql, psql, redis, run, wait

# Text that would be visible in a copy that is not encrypted
MARK = "visible-to-everyone"
HELPER = "nginx:1.30.9-alpine"
heard: list[tuple[str, dict]] = []


class Notifications(BaseHTTPRequestHandler):
    """Instead of the api: remembers what it was told."""

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        heard.append((self.path, json.loads(body)))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *_args: object) -> None:
        pass


def command(stack: Stack, *args: str, key: str = "") -> tuple[int, str]:
    return run(sys.executable, str(stack.root / "scripts/stack.py"), *args, stdin=key)


def new_key(stack: Stack) -> tuple[str, str]:
    code, out = stack.compose("run", "--rm", "-T", "--no-deps", "--entrypoint", "age-keygen", "backup")
    secret = next((line for line in out.splitlines() if line.startswith("AGE-SECRET-KEY-")), "")
    public = next((line.split()[-1] for line in out.splitlines() if "public key: age1" in line), "")
    if code or not secret or not public:
        raise RuntimeError(f"age-keygen: {out[-1500:]}")
    return public, secret


def copies(stack: Stack, pattern: str) -> list[Path]:
    return sorted((stack.root / "backups").glob(pattern))


def settings(stack: Stack, **values: object) -> None:
    path = stack.root / "backups/.env"
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.split("=")[0] not in values]
    path.write_text("\n".join([*lines, *(f"{k}={v}" for k, v in values.items())]) + "\n", encoding="utf-8")


class Shop:
    """The data of one project in every place, and the questions about it."""

    def __init__(self, stack: Stack) -> None:
        self.stack = stack
        self.env = stack.values(stack.root / "sites/my_shop/.env")

    def pg(self, sql: str, base: str = "my_shop") -> str:
        return psql(self.stack, "my_shop_app", self.env["MY_SHOP_POSTGRES_PASSWORD"], base, sql)[1].strip()

    def my(self, sql: str) -> str:
        return mysql(self.stack, "my_shop_app", self.env["MY_SHOP_MYSQL_PASSWORD"], sql)[1].strip()

    def red(self, *commands: str) -> str:
        return redis(self.stack, "my_shop", self.env["MY_SHOP_REDIS_PASS"], "SELECT 1", *commands).strip()

    def fill(self) -> None:
        self.pg(
            f"CREATE TABLE orders (id serial PRIMARY KEY, note text, at timestamptz DEFAULT now());"
            f" INSERT INTO orders (note) SELECT '{MARK} Замовлення ' || n FROM generate_series(1, 5000) n;"
            " CREATE VIEW last_orders AS SELECT * FROM orders WHERE id > 4990"
        )
        self.my(
            "CREATE TABLE my_shop.goods (id int PRIMARY KEY, title varchar(99), raw blob);"
            f" INSERT INTO my_shop.goods VALUES (1, '{MARK} Кава ☕', x'00FF10'), (2, 'Чай', NULL);"
            " CREATE VIEW my_shop.names AS SELECT title FROM my_shop.goods;"
            " CREATE TRIGGER my_shop.t BEFORE INSERT ON my_shop.goods FOR EACH ROW SET NEW.title = TRIM(NEW.title)"
        )
        self.red(f"SET my_shop:cart {MARK}", "HSET my_shop:user name Олена", "EXPIRE my_shop:cart 90000")

    def state(self) -> dict[str, str]:
        return {
            "PostgreSQL": self.pg(
                "SELECT count(*), md5(string_agg(id || note || at::text, ',' ORDER BY id)),"
                " (SELECT count(*) FROM last_orders) FROM orders"
            ),
            "MySQL": self.my(
                "SELECT GROUP_CONCAT(id, title, IFNULL(HEX(raw), '-') ORDER BY id) FROM my_shop.goods;"
                " SELECT COUNT(*) FROM my_shop.names; SELECT trigger_name FROM information_schema.triggers"
                " WHERE trigger_schema = 'my_shop'"
            ),
            "Redis": self.red("GET my_shop:cart", "HGETALL my_shop:user"),
        }


def watch_arguments(stop: threading.Event, seen: list[str]) -> None:
    labels = ["--filter", f"label=com.docker.compose.project={NAME}"]
    labels += ["--filter", "label=com.docker.compose.service=backup"]
    while not stop.is_set():
        for container in run("docker", "ps", "-q", *labels)[1].split():
            seen.append(run("docker", "top", container, "-eo", "pid,args")[1])
        time.sleep(0.05)


def check_first_copy(stack: Stack, port: int) -> tuple[str, str]:
    code, out = command(stack, "backup")
    log = stack.root / "logs/backup.log"
    expect(code == 1 and "no public key" in out and not copies(stack, "db/*"), "without a key nothing is copied")
    expect("ERROR" in log.read_text(encoding="utf-8"), "without a key: the log says so")

    public, secret = new_key(stack)
    stack.script("backup-key", public)
    settings(stack, NOTIFY_URL=f"http://127.0.0.1:{port}", NOTIFY_TOKEN="x", BACKUP_REMOTE="box:/backups/temp/b")
    (stack.root / "backups/rclone.conf").write_text("[box]\ntype = local\n", encoding="utf-8")
    (stack.root / "backups/data-mirrors.txt").write_text("data/my_shop/media\n", encoding="utf-8")
    # Copies of an earlier year: one of a database that is there, one of a database that is gone
    (stack.root / "backups/db").mkdir()
    (stack.root / "backups/temp").mkdir()
    for name in ("postgres_my_shop", "postgres_gone"):
        (stack.root / f"backups/db/{name}_2020-01-01-000000.dump.age").write_bytes(b"old")

    stop, seen = threading.Event(), []
    watcher = threading.Thread(target=watch_arguments, args=(stop, seen))
    watcher.start()
    code, out = command(stack, "backup")
    stop.set()
    watcher.join()
    expect(code == 0 and "Copied" in out and "WARNING" not in out, f"the backup is made\n{out}")
    listed = "".join(seen)
    values = stack.values(stack.env_file)
    passwords = [value for name, value in values.items() if name.endswith("PASSWORD")]
    expect("backup.py" in listed and not any(p in listed for p in passwords), "no passwords in the arguments")
    expect(heard[-1][0] == "/notify/backup" and heard[-1][1]["status"] == "ok", "the notification: ok")

    if sys.platform == "linux":  # the place outside is made by root here; a real one is not on this server
        run("docker", "run", "--rm", "-v", f"{stack.root}/backups/temp:/t", HELPER, "chmod", "-R", "a+rX", "/t")
    left = [path.name for path in copies(stack, "db/*2020*")]
    expect(left == ["postgres_gone_2020-01-01-000000.dump.age"], "old copies are deleted, the last one stays")
    files = [path for path in (stack.root / "backups").rglob("*.age") if "2020-01-01" not in path.name]
    expect(len(files) > 20 and all(f.read_bytes().startswith(b"age-encryption.") for f in files), "encrypted")
    text = b"".join(path.read_bytes() for path in (stack.root / "backups").rglob("*") if path.is_file())
    hidden = [MARK, values["POSTGRES_PASSWORD"], stack.values(stack.root / "sites/my_shop/.env")["MY_SHOP_REDIS_PASS"]]
    expect(not any(word.encode() in text for word in hidden), "no data and no passwords can be read in backups/")
    names = {path.name for path in copies(stack, "db/*.age")} - set(left)
    outside = {path.name for path in copies(stack, "temp/b/db/*")}
    expect(names and names <= outside and copies(stack, "temp/b/files/*.age"), "the copy outside the server")
    expect(copies(stack, "temp/b/mirror/data/my_shop/media/*.age"), "the copy outside: files from data-mirrors.txt")
    return public, secret


def check_one_database(stack: Stack, shop: Shop, secret: str) -> None:
    before = shop.state()
    _public, other = new_key(stack)
    code, out = command(stack, "restore", "postgres", "my_shop", "--as", "look", key=other)
    expect(code == 1 and "another key" in out, "another key does not open a copy")

    for engine in ("postgres", "mysql"):
        code, out = command(stack, "restore", engine, "my_shop", key=secret)
        expect(code == 1 and "--replace" in out, f"{engine}: a database that is there is not touched")
        code, out = command(stack, "restore", engine, "my_shop", "--as", "look", key=secret)
        expect(code == 0, f"{engine}: a copy next to the old one {out if code else ''}")
    admin = stack.values(stack.env_file)
    count = psql(stack, "postgres", admin["POSTGRES_PASSWORD"], "look", "SELECT count(*) FROM orders")[1]
    expect(count.strip() == "5000", "postgres: the copy has all rows")
    expect("denied" in shop.pg("SELECT 1", "look"), "postgres: the copy is closed to the projects")
    count = mysql(stack, "root", admin["MYSQL_ROOT_PASSWORD"], "SELECT COUNT(*) FROM look.goods")[1]
    expect(count.strip() == "2", "mysql: the copy has all rows")

    shop.pg("DELETE FROM orders WHERE id > 10")
    shop.my("DELETE FROM my_shop.goods")
    shop.red("DEL my_shop:cart my_shop:user", "SET my_shop:new 1")
    spoiled = shop.state()
    for engine, suffix in (("postgres", "dump"), ("mysql", "sql.gz")):
        copy = copies(stack, f"db/{engine}_my_shop_*.{suffix}.age")[-1]
        whole = copy.read_bytes()
        middle = len(whole) // 2
        for how, data in (
            ("damaged", whole[:middle] + bytes([whole[middle] ^ 1]) + whole[middle + 1 :]),
            ("cut", whole[: middle + 5]),
        ):
            copy.write_bytes(data)
            code, out = command(stack, "restore", engine, "my_shop", "--replace", key=secret)
            expect(code == 1 and "damaged" in out, f"{engine}: a {how} copy is refused")
        copy.write_bytes(whole)
    expect(shop.state() == spoiled, "after a refused copy the databases are as they were")
    code, out = command(stack, "restore", "redis", key=secret)
    expect(code == 1 and "--replace" in out, "redis: what is there is not touched")

    for what in (("postgres", "my_shop"), ("mysql", "my_shop"), ("redis",)):
        code, out = command(stack, "restore", *what, "--replace", key=secret)
        expect(code == 0, f"{what[0]}: restored instead of the old one {out if code else ''}")
    wait("Redis after the restore", lambda: "OK" in shop.red())
    for name, value in shop.state().items():
        expect(value == before[name], f"{name}: the data is the same as before {value!r:.200}")
    stack.compose("restart", "redis")
    wait("Redis after a restart", lambda: "OK" in shop.red())
    expect(shop.state()["Redis"] == before["Redis"], "Redis: the data is there after a restart")

    code, out = command(stack, "restore", "files", "sites/my_shop", "data/my_shop/media/gone.jpg", key=secret)
    found = [path for path in copies(stack, "temp/*-restored/**/*") if path.is_file()]
    names = {path.name for path in found}
    expect(
        code == 0 and {".env", "index.html", "gone.jpg"} <= names, f"files: only what was asked {out if code else ''}"
    )


def check_failures(stack: Stack) -> None:
    def fails(what: str, word: str) -> None:
        good = (stack.root / "backups/state/last_good.txt").read_text(encoding="utf-8")
        before = len(copies(stack, "files/*.age"))
        code, out = command(stack, "backup")
        expect(code == 1 and word in out and "Copied" not in out, f"{what}: an error {out if code != 1 else ''}")
        expect(heard[-1][1]["status"] == "error" and word in str(heard[-1][1]), f"{what}: the notification")
        expect(f"ERROR {word}" in (stack.root / "logs/backup.log").read_text(encoding="utf-8"), f"{what}: the log")
        expect(len(copies(stack, "files/*.age")) == before + 1, f"{what}: the rest is still copied")
        same = (stack.root / "backups/state/last_good.txt").read_text(encoding="utf-8") == good
        expect(same, f"{what}: it does not count as a good backup")
        expect(not copies(stack, "**/*.tmp"), f"{what}: no half-written files")

    for service, word in (("mysql", "MySQL"), ("postgres", "PostgreSQL"), ("redis", "Redis")):
        stack.compose("stop", service)
        fails(f"{service} is stopped", word)
        stack.compose("start", service)
    media = stack.root / "data/my_shop/media"
    media.rename(media.with_name("moved"))
    fails("a directory from data-mirrors.txt is lost", "data-mirrors.txt")
    expect(copies(stack, "mirror/data/my_shop/media/*.age"), "its copies stay")
    media.with_name("moved").rename(media)


def tree(root: Path) -> dict[str, bytes]:
    left_out = ("backups/", "logs/", "data/postgres", "data/mysql", "data/redis")
    paths = {path.relative_to(root).as_posix(): path for path in root.rglob("*") if path.is_file()}
    return {rel: path.read_bytes() for rel, path in paths.items() if not rel.startswith(left_out)}


def check_new_server(old: Stack, new: Stack, before: dict[str, str], files: dict[str, bytes], secret: str) -> None:
    copy_repository(new.root)
    new.script("init")
    new.set(COMPOSE_PROJECT_NAME=NAME, STACK_NETWORK=NAME)  # the test only: not to meet another stack here
    for name in ("db", "files", "mirror"):
        shutil.copytree(old.root / "backups" / name, new.root / "backups" / name, dirs_exist_ok=True)
    gone = next((new.root / "backups/db").glob("postgres_gone*"))
    gone.unlink()  # it is not a real copy
    code, out = command(new, "restore", "server", key=secret)
    expect(code == 0, f"the whole server from the copies {out[-3000:] if code else ''}")
    after = tree(new.root)
    # Docker on Windows and macOS keeps databases in volumes; the rest has to be the same byte by byte
    differ = sorted(rel for rel in files if after.get(rel) != files[rel])
    expect(not differ, f"all {len(files)} files are the same {differ[:10]}")
    if sys.platform == "linux":
        for rel, mode in (("data/my_shop/media", 0o2777), ("data/my_shop/media/фото 1.jpg", None)):
            info = (new.root / rel).stat()
            same = (info.st_uid, info.st_gid) == (10005, 10006) and mode in (None, info.st_mode & 0o7777)
            expect(same, f"new server: the owner of {rel} is the same")
        expect((new.root / "docker/.env").stat().st_mode & 0o777 == 0o600, "new server: docker/.env is still closed")
    shop = Shop(new)
    wait("Redis on the new server", lambda: "OK" in shop.red())
    for name, value in shop.state().items():
        expect(value == before[name], f"new server, {name}: the same data, the old password works {value!r:.200}")
    expect("denied" in shop.pg("SELECT 1", "other"), "new server, PostgreSQL: a project cannot open another database")
    expect("denied" in shop.pg("SELECT 1", "postgres"), "new server, PostgreSQL: nor the database postgres")
    expect("denied" in shop.my("USE other"), "new server, MySQL: a project cannot open another database")
    expect("NOPERM" in shop.red("GET other:a"), "new server, Redis: a project cannot read foreign keys")
    code, out = command(new, "backup")
    expect(code == 0, f"new server: the next backup works {out if code else ''}")
    code, out = command(new, "restore", "server", key=secret)
    expect(code == 1 and "already working" in out, "restore server refuses on a working server")


def check(old: Stack, new: Stack, port: int) -> None:
    print(old.script("init", "--with", "mysql", "--local"), end="")
    old.set(
        COMPOSE_PROJECT_NAME=NAME,
        STACK_NETWORK=NAME,
        HTTP_PORT=f"127.0.0.1:{free_port()}",
        HTTPS_PORT=f"127.0.0.1:{free_port()}",
        **{f"{name}_PORT": free_port() for name in ("POSTGRES", "MYSQL", "REDIS")},
    )
    expect("Backups are off" in old.script("up"), "stack.py up says that there are no backups")
    admin = old.values(old.env_file)
    wait("PostgreSQL", lambda: psql(old, "postgres", admin["POSTGRES_PASSWORD"], "postgres", "SELECT 1")[0] == 0)
    wait("MySQL", lambda: mysql(old, "root", admin["MYSQL_ROOT_PASSWORD"], "SELECT 1")[0] == 0)
    old.script("site", "my_shop", "shop.example.org")
    (old.root / "sites/other").mkdir()
    for project in ("my_shop", "other"):
        for engine in ("postgres", "mysql", "redis"):
            old.script("db", project, engine, "--env", str(old.root / "sites" / project / ".env"))
    media = old.root / "data/my_shop/media"
    media.mkdir(parents=True)
    (media / "фото 1.jpg").write_bytes(MARK.encode() * 999)
    (media / "gone.jpg").write_bytes(b"soon deleted")
    if sys.platform == "linux":  # as a project in a container: the files belong to a user of its own
        run("docker", "run", "--rm", "-v", f"{media}:/m", HELPER, "sh", "-c", "chown -R 10005:10006 /m; chmod 2777 /m")
    shop = Shop(old)
    shop.fill()
    before = shop.state()
    expect("5000|" in before["PostgreSQL"] and "Кава" in before["MySQL"] and MARK in before["Redis"], "data is there")

    _public, secret = check_first_copy(old, port)
    (media / "gone.jpg").unlink()
    code, out = command(old, "backup")
    expect(code == 0, f"the second backup {out if code else ''}")
    check_one_database(old, shop, secret)
    check_failures(old)

    wait("everything again", lambda: shop.state() == before)
    psql(old, "postgres", admin["POSTGRES_PASSWORD"], "postgres", "DROP DATABASE look")
    mysql(old, "root", admin["MYSQL_ROOT_PASSWORD"], "DROP DATABASE look")
    code, out = command(old, "backup")
    expect(code == 0, f"the last backup before the loss {out if code else ''}")
    files = tree(old.root)
    old.compose("--profile", "*", "down", "--volumes", "--timeout", "20")
    print("ok   the first server is gone with its data", flush=True)
    check_new_server(old, new, before, files, secret)


def remove(stack: Stack) -> None:
    if stack.env_file.exists():
        stack.compose("--profile", "*", "down", "--volumes", "--rmi", "local", "--timeout", "20")
    if sys.platform == "linux":  # there the files belong to other users
        run("docker", "run", "--rm", "-v", f"{stack.root}:/copy", HELPER, "sh", "-c", "rm -rf /copy/*")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    if not shutil.which("docker"):
        print("FAIL: Docker is not installed")
        return 1
    server = ThreadingHTTPServer(("127.0.0.1", 0), Notifications)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        old, new = (Stack(Path(folder).resolve() / name) for name in ("old", "new"))
        copy_repository(old.root)
        try:
            check(old, new, server.server_port)
        except Exception as problem:
            traceback.print_exc()
            expect(False, repr(problem))
        finally:
            remove(new)
            remove(old)
    print(f"{'FAIL' if live.problems else 'OK'}: backup and restore, {NAME}")
    return 1 if live.problems else 0


if __name__ == "__main__":
    sys.exit(main())
