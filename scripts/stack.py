#!/usr/bin/env python3
"""The shared services of the server: settings, start and stop, sites, certificates, databases.

    python3 scripts/stack.py init [--with php,mysql] [--local]      make docker/.env with random passwords
    python3 scripts/stack.py up                                     start, or apply a change of the settings
    python3 scripts/stack.py down                                   stop; the data stays
    python3 scripts/stack.py site my_shop shop.example.com          add a site (--type static, php or proxy)
    python3 scripts/stack.py cert my_shop --email me@example.com    get a certificate and switch the site to https
    python3 scripts/stack.py renew                                  renew certificates; cron runs it every night
    python3 scripts/stack.py db my_shop postgres --env sites/my_shop/.env       a database (or mysql, redis)
    python3 scripts/stack.py backup-key age1...                     your public key; without it there are no backups
    python3 scripts/stack.py backup                                 an encrypted copy of everything, every night by cron
    python3 scripts/stack.py restore postgres my_shop --as check    put a copy back (or mysql, redis, files, server)

Works from any directory; needs Python 3.12 and, except for `init`, Docker with Compose. Passwords are never printed
and never put on a command line, where other users of the server could see them in the list of processes.
On Windows write `python` instead of `python3`. More: docs/server.md, docs/backup.md.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import hmac
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCKER = ROOT / "docker"
ENV_FILE = DOCKER / ".env"
VHOSTS = DOCKER / "nginx/conf.d"
APACHE_SITES = DOCKER / "apache/sites"
PROFILES = ("php", "mysql", "phpmyadmin", "pgadmin", "tunnel", "fail2ban", "notify")
VOLUMES = {"POSTGRES_DATA": "postgres_data", "MYSQL_DATA": "mysql_data", "REDIS_DATA": "redis_data"}
BACKUPS = ROOT / "backups"
AGE_KEY = re.compile(r"age1[a-z0-9]{58}")
VARIABLE = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")
NAME = re.compile(r"[a-z][a-z0-9_-]{0,27}")  # 28 characters: with "_app" it fits into 32, the limit of MySQL
DOMAIN = re.compile(r"(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]")
UPSTREAM = re.compile(r"http://[a-z0-9][a-z0-9_.-]*:\d{1,5}")
HTTP_LINE = "    listen 80;\n"
# Only its own keys, only database 1, nothing that administers the server or walks through the keys of others
REDIS_RULES = "+@all -@admin -@dangerous -keys -flushdb -flushall -move -select +select|1"


class Problem(Exception):
    """What went wrong, in words for the person at the terminal."""


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else str(path)


def write_private(path: Path, text: str) -> None:
    """Readable by the owner only from the first moment. Replaces the file as a whole, so it is never half-written."""
    draft = path.with_name(path.name + ".new")
    draft.unlink(missing_ok=True)
    with os.fdopen(
        os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8", newline="\n"
    ) as f:
        f.write(text)
    if path.exists() and hasattr(os, "chown"):  # started with sudo: the file still belongs to its owner
        owner = path.stat()
        if (owner.st_uid, owner.st_gid) != (os.geteuid(), os.getegid()) and os.geteuid() == 0:
            os.chown(draft, owner.st_uid, owner.st_gid)
    os.replace(draft, path)


# === init ===


def fill_example(text: str, values: dict[str, str]) -> str:
    """The example with `values` in it and a random password under every comment that starts with "Generated"."""
    lines, generated = [], False
    for line in text.splitlines():
        if line.startswith("#"):
            generated = generated or line.startswith("# Generated")
        elif match := VARIABLE.match(line):
            name, value = match.groups()
            if name in values:
                value = values[name]
            elif generated and not value:
                value = secrets.token_hex(32)
            line, generated = f"{name}={value}", False
        else:
            generated = False
        lines.append(line)
    return "\n".join(lines) + "\n"


def names_in(text: str) -> list[str]:
    return [match[1] for line in text.splitlines() if (match := VARIABLE.match(line))]


def bind_mounts_are_native() -> bool:
    """False on Windows, macOS and in the Windows disks of WSL: there a database needs a volume of Docker."""
    return sys.platform == "linux" and not str(ROOT).startswith("/mnt/")


def cmd_init(args: argparse.Namespace) -> None:
    example = (DOCKER / ".env.example").read_text(encoding="utf-8")
    if ENV_FILE.exists():
        text = ENV_FILE.read_text(encoding="utf-8")
        missing = [name for name in names_in(example) if name not in names_in(text)]
        if missing and args.add_missing:
            filled = dict(line.split("=", 1) for line in fill_example(example, {}).splitlines() if VARIABLE.match(line))
            added = "".join(f"{name}={filled[name]}\n" for name in missing)
            write_private(ENV_FILE, text.rstrip("\n") + "\n" + added)
            print(f"docker/.env: added {', '.join(missing)}; the rest is as it was")
            return
        print("docker/.env is already there, nothing changed")
        if missing:
            print(f"The example has new settings: {', '.join(missing)}. To add them: stack.py init --add-missing")
        return
    profiles = [name.strip() for name in args.profiles.split(",") if name.strip()]
    if unknown := sorted(set(profiles) - set(PROFILES)):
        raise Problem(f"no such profile: {', '.join(unknown)}. There are: {', '.join(PROFILES)}")
    values = {"COMPOSE_PROFILES": ",".join(profiles)}
    if args.local:
        values |= {"HTTP_PORT": "127.0.0.1:8080", "HTTPS_PORT": "127.0.0.1:8443"}
    if not bind_mounts_are_native():
        values |= VOLUMES
    write_private(ENV_FILE, fill_example(example, values))
    print("docker/.env is ready, the passwords are in it. Next: stack.py up")


# === Docker ===


def compose(
    *args: str, stdin: str | None = None, check: bool = True, quiet: bool = False
) -> subprocess.CompletedProcess:
    if not ENV_FILE.is_file():
        raise Problem("there is no docker/.env yet. First: stack.py init")
    command = ["docker", "compose", "-f", str(DOCKER / "compose.yml"), "--env-file", str(ENV_FILE), *args]
    capture = quiet or stdin is not None
    try:
        # Bytes: as text, Windows would turn every line end into \r\n and spoil what goes into a container
        done = subprocess.run(command, input=None if stdin is None else stdin.encode(), capture_output=capture)
    except FileNotFoundError:
        raise Problem("the command `docker` is not found: install Docker") from None
    done.stdout, done.stderr = ((part or b"").decode("utf-8", "replace") for part in (done.stdout, done.stderr))
    if check and done.returncode:
        raise Problem(f"docker compose {args[0]} failed\n{done.stdout}{done.stderr}".rstrip())
    return done


def running(service: str) -> bool:
    return service in compose("ps", "--services", "--status", "running", quiet=True).stdout.split()


# Files that compose.yml mounts one by one, and how to check a new one. `git pull` puts a new file in place of the old,
# and the container keeps the old one until a restart: a reload is not enough. servers.json of pgAdmin is not here:
# it is read only at the very first start.
SINGLE_FILES = {
    "nginx": ("nginx/nginx.conf", "/etc/nginx/nginx.conf", ["nginx", "-t"]),
    "apache": ("apache/httpd.conf", "/usr/local/apache2/conf/httpd.conf", ["httpd", "-t"]),
    "redis": ("redis/start.sh", "/start.sh", ["sh", "-n", "/start.sh"]),
}


def restart_changed() -> None:
    """Restart the services that still have an old version of such a file. A mistake leaves the old one at work."""
    for service, (source, target, test) in SINGLE_FILES.items():
        if not running(service):
            continue
        inside = compose("exec", "-T", service, "cat", target, quiet=True).stdout
        if inside == (DOCKER / source).read_bytes().decode("utf-8", "replace"):
            continue
        # A new container gets the new file
        fresh = ["run", "--rm", "--no-deps", "-T", "--entrypoint", test[0], service, *test[1:]]
        tested = compose(*fresh, check=False, quiet=True)
        if tested.returncode:
            raise Problem(f"{service} does not accept docker/{source}\n{tested.stdout}{tested.stderr}".rstrip())
        print(f"docker/{source} has changed: {service} restarts")
        compose("restart", service, quiet=True)


def reload_web() -> None:
    """Check the settings of the web servers and apply them without a stop. A mistake leaves the old ones at work."""
    for service, test, reload in (
        ("apache", ["httpd", "-t"], ["httpd", "-k", "graceful"]),
        ("nginx", ["nginx", "-t"], ["nginx", "-s", "reload"]),
    ):
        if not running(service):
            continue
        tested = compose("exec", "-T", service, *test, check=False, quiet=True)
        if tested.returncode:
            raise Problem(f"{service} does not accept the settings\n{tested.stdout}{tested.stderr}".rstrip())
        compose("exec", "-T", service, *reload, quiet=True)


def cmd_up(_args: argparse.Namespace) -> None:
    start()
    remind_about_backups()


def start() -> None:
    compose("up", "-d", "--build")
    if backup_settings().get("BACKUP_AGE_RECIPIENTS"):
        # Now, and not at night: then the backup does not need the network
        compose("--profile", "backup", "build", "--quiet", "backup")
    time.sleep(3)  # a service with a mistake in its settings stops at once and starts again and again
    broken = compose("ps", "--services", "--status", "restarting", "--status", "exited", quiet=True).stdout.split()
    if broken:
        raise Problem(
            f"did not start: {', '.join(broken)}\n{compose('logs', '--tail', '15', *broken, quiet=True).stdout}"
        )
    restart_changed()
    reload_web()
    compose("ps")


def cmd_down(_args: argparse.Namespace) -> None:
    compose("--profile", "*", "down")
    print("Stopped. The data is where it was; to start again: stack.py up")


# === Sites ===


def site_files(name: str, domain: str, kind: str, upstream: str, *, tunnel: bool = False) -> dict[Path, str]:
    """Settings of a site, made from the examples with the placeholders example.com and my_site."""

    def fill(path: str) -> str:
        text = (DOCKER / path).read_text(encoding="utf-8")
        if upstream:
            text = text.replace("http://my_site-app:8000", upstream)
        return text.replace("my_site", name).replace("example.com", domain)

    vhost = fill(f"nginx/examples/{kind}.conf")
    if tunnel:
        vhost = vhost.replace(HTTP_LINE, "    include snippets/tunnel.conf;\n")
    files = {VHOSTS / f"{name}.conf": vhost}
    if kind == "php":
        files[APACHE_SITES / f"{name}.conf"] = fill("apache/examples/site.conf")
    return files


def cmd_site(args: argparse.Namespace) -> None:
    if args.kind == "proxy" and not args.to:
        raise Problem("--type proxy needs --to, for example --to http://my_shop-app:8000")
    if args.to and args.kind != "proxy":
        raise Problem("--to goes only with --type proxy")
    if args.to and not UPSTREAM.fullmatch(args.to):
        raise Problem("--to is the address of a container without a path, for example http://my_shop-app:8000")
    files = site_files(args.name, args.domain, args.kind, args.to or "", tunnel=args.tunnel)
    if taken := [rel(path) for path in files if path.exists()]:
        raise Problem(f"already there: {', '.join(taken)}. Edit it, or delete it to start again")
    for path, text in files.items():
        path.write_text(text, encoding="utf-8", newline="\n")
    public = ROOT / "sites" / args.name / "public"
    if args.kind != "proxy" and not public.exists():
        source = "apache" if args.kind == "php" else "nginx"
        shutil.copytree(DOCKER / source / "examples/public", public)
        print(f"{rel(public)}: a first page, replace it with your site")
    print("\n".join(f"{rel(path)}: made" for path in files))
    if not ENV_FILE.is_file():
        print("The stack is not set up yet. Next: stack.py init, then stack.py up")
        return
    if args.kind == "php" and not running("apache"):
        print("PHP is off: add php to COMPOSE_PROFILES in docker/.env, then stack.py up")
    try:
        reload_web()
    except Problem:
        for path in files:
            path.unlink()
        print("The settings of the site are deleted again: the web server does not accept them")
        raise
    if args.tunnel:
        print(f"In the Cloudflare panel send {args.domain} to http://nginx:8080")
    else:
        print(f"Point {args.domain} at this server, then: stack.py cert {args.name} --email YOUR_EMAIL")


def with_https(vhost: str, name: str) -> str:
    """The same site on https; what comes by http is sent there."""
    if "snippets/https.conf" in vhost:
        raise Problem(f"{name} is on https already; cron renews the certificate")
    if HTTP_LINE not in vhost:
        raise Problem(f"no `{HTTP_LINE.strip()}` in the settings of {name}. Behind a tunnel no certificate is needed")
    names = " ".join(server_names(vhost))
    certificate = (
        "    include snippets/https.conf;\n"
        f"    ssl_certificate /etc/letsencrypt/live/{name}/fullchain.pem;\n"
        f"    ssl_certificate_key /etc/letsencrypt/live/{name}/privkey.pem;\n"
    )
    redirect = (
        f"\nserver {{\n{HTTP_LINE}    server_name {names};\n    include snippets/common.conf;\n"
        "    location / {\n        return 301 https://$host$request_uri;\n    }\n}\n"
    )
    return vhost.replace(HTTP_LINE, certificate, 1) + redirect


def server_names(vhost: str) -> list[str]:
    names = re.search(r"^\s*server_name\s+([^;]+);", vhost, re.MULTILINE)
    if not names:
        raise Problem("no server_name in the settings of the site")
    return names[1].split()


def cmd_cert(args: argparse.Namespace) -> None:
    path = VHOSTS / f"{args.name}.conf"
    if not path.is_file():
        raise Problem(f"no {rel(path)}. First: stack.py site {args.name} DOMAIN")
    vhost = path.read_text(encoding="utf-8")
    secure = with_https(vhost, args.name)
    if not running("nginx"):
        raise Problem("nginx is not running: Let's Encrypt has nobody to ask. First: stack.py up")
    domains = [part for name in server_names(vhost) for part in ("-d", name)]
    staging = ["--dry-run"] if args.dry_run else []
    issue = ["certonly", "--webroot", "-w", "/var/www/acme", "--cert-name", args.name, "--email", args.email]
    compose("run", "--rm", "certbot", *issue, "--agree-tos", "--no-eff-email", "--non-interactive", *staging, *domains)
    if args.dry_run:
        print("Let's Encrypt can reach the site. Now the same without --dry-run")
        return
    path.write_text(secure, encoding="utf-8", newline="\n")
    try:
        reload_web()
    except Problem:
        path.write_text(vhost, encoding="utf-8", newline="\n")
        raise
    print(f"https://{server_names(vhost)[0]} is ready")


def cmd_renew(_args: argparse.Namespace) -> None:
    compose("run", "--rm", "certbot", "renew", "--quiet")
    reload_web()


# === Databases ===


def scram(password: str, salt: bytes | None = None) -> str:
    """The hash PostgreSQL stores. It gets the hash, not the password, so the password cannot get into its log."""
    salt, rounds = salt or secrets.token_bytes(16), 4096
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, rounds)
    stored = hashlib.sha256(hmac.digest(salted, b"Client Key", "sha256")).digest()
    server = hmac.digest(salted, b"Server Key", "sha256")
    return "SCRAM-SHA-256${}:{}${}:{}".format(rounds, *(base64.b64encode(x).decode() for x in (salt, stored, server)))


def postgres(sql: str) -> str:
    return compose(
        "exec", "-T", "postgres", "psql", "-U", "postgres", "-qtAX", "-v", "ON_ERROR_STOP=1", stdin=sql
    ).stdout


def mysql(sql: str) -> str:
    # The variable is expanded inside the container: the password is not in the arguments of any process.
    client = 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysql -uroot -N'
    return compose("exec", "-T", "mysql", "sh", "-c", client, stdin=sql).stdout


def redis(commands: str) -> str:
    client = 'REDISCLI_AUTH="$REDIS_ADMIN_PASSWORD" exec redis-cli --user admin --no-auth-warning -e'
    return compose("exec", "-T", "redis", "sh", "-c", client, stdin=commands).stdout


def add_postgres(project: str, password: str, *, reset: bool) -> dict[str, str]:
    base = project.replace("-", "_")
    role = f"{base}_app"
    there = postgres(
        f"SELECT 1 FROM pg_database WHERE datname = '{base}' UNION SELECT 1 FROM pg_roles WHERE rolname = '{role}'"
    )
    if reset:
        need(there, f"the database {base}")
        postgres(f"ALTER ROLE {role} PASSWORD '{scram(password)}'")
    else:
        refuse(there, f"the database {base} or the user {role}")
        # The database is closed to the users of other projects: by default every user may connect to every database.
        postgres(
            f"CREATE ROLE {role} LOGIN PASSWORD '{scram(password)}';\n"
            f"CREATE DATABASE {base} OWNER {role};\n"
            f"REVOKE ALL ON DATABASE {base} FROM PUBLIC;\n"
            "REVOKE ALL ON DATABASE postgres FROM PUBLIC;\n"
        )
    return {"HOST": "postgres", "PORT": "5432", "DB": base, "USER": role, "PASSWORD": password}


def add_mysql(project: str, password: str, *, reset: bool) -> dict[str, str]:
    base = project.replace("-", "_")
    user = f"{base}_app"
    there = mysql(
        f"SELECT 1 FROM mysql.user WHERE user = '{user}' UNION "
        f"SELECT 1 FROM information_schema.schemata WHERE schema_name = '{base}'"
    )
    if reset:
        need(there, f"the database {base}")
        mysql(f"ALTER USER '{user}'@'%' IDENTIFIED BY '{password}'")
    else:
        refuse(there, f"the database {base} or the user {user}")
        # In GRANT the character _ means "any character": without \ my_shop would also open myxshop.
        pattern = base.replace("_", "\\_")
        mysql(
            f"CREATE DATABASE `{base}` CHARACTER SET utf8mb4;\n"
            f"CREATE USER '{user}'@'%' IDENTIFIED BY '{password}';\n"
            f"GRANT ALL PRIVILEGES ON `{pattern}`.* TO '{user}'@'%';\n"
        )
    return {"HOST": "mysql", "PORT": "3306", "DB": base, "USER": user, "PASSWORD": password}


def add_redis(project: str, password: str, *, reset: bool) -> dict[str, str]:
    user = project.replace("-", "_")
    if user in ("admin", "default"):
        raise Problem(f"{user} is a user of Redis itself, choose another name")
    there = f"user {user} " in redis("ACL LIST\n")
    if reset:
        need(there, f"the user {user}")
    else:
        refuse(there, f"the user {user}")
    digest = hashlib.sha256(password.encode()).hexdigest()
    rules = f"reset on #{digest} ~{user}:* &{user}:* {REDIS_RULES}"
    answer = redis(f"ACL SETUSER {user} {rules}\nACL SAVE\n")
    if answer.split() != ["OK", "OK"]:
        raise Problem(f"Redis did not accept the user: {answer.strip()}")
    return {"HOST": "redis", "PORT": "6379", "DB": "1", "USER": user, "PASS": password, "PREFIX": f"{user}:"}


def refuse(there: object, what: str) -> None:
    if there:
        raise Problem(f"{what} is already there. A new password for it: the same command with --new-password")


def need(there: object, what: str) -> None:
    if not there:
        raise Problem(f"{what} is not there yet: run the command without --new-password")


def put_variables(text: str, values: dict[str, str]) -> str:
    """Replace the variables that are in the file and add the others at the end. Comments stay."""
    left = dict(values)
    lines = []
    for line in text.splitlines():
        match = VARIABLE.match(line)
        lines.append(f"{match[1]}={left.pop(match[1])}" if match and match[1] in left else line)
    return "\n".join([*lines, *(f"{name}={value}" for name, value in left.items())]) + "\n"


def cmd_db(args: argparse.Namespace) -> None:
    path = Path(args.env).resolve()
    if path.name != ".env":
        raise Problem(
            "--env is the .env file of the project: git ignores a file with this name, a password is safe there"
        )
    if path == ENV_FILE:
        raise Problem("docker/.env is for the administrators; give the .env of the project")
    if not path.parent.is_dir():
        raise Problem(f"no directory {path.parent}")
    prefix = f"{args.name.replace('-', '_').upper()}_{args.engine.upper()}_"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    if not args.new_password and re.search(rf"^{prefix}PASS(WORD)?=.", text, re.MULTILINE):
        raise Problem(f"{path} already has a password for {args.engine}")
    if not running(args.engine):
        hint = "" if args.engine != "mysql" else ": add mysql to COMPOSE_PROFILES in docker/.env, then stack.py up"
        raise Problem(f"{args.engine} is not running{hint}")
    add = {"postgres": add_postgres, "mysql": add_mysql, "redis": add_redis}[args.engine]
    values = add(args.name, secrets.token_hex(32), reset=args.new_password)
    write_private(path, put_variables(text, {prefix + name: value for name, value in values.items()}))
    print(f"{args.engine}: ready for {args.name}. The address, user and password are in {path}, variables {prefix}*")


# === Backups. The work is done by backups/backup.py in the container `backup` ===


def backup_settings() -> dict[str, str]:
    path = BACKUPS / ".env"
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    return {match[1]: match[2].strip().strip("'\"") for line in lines if (match := VARIABLE.match(line))}


def remind_about_backups() -> None:
    if not backup_settings().get("BACKUP_AGE_RECIPIENTS"):
        print("Backups are off: there is no key. How to turn them on: docs/backup.md")
        return
    path = BACKUPS / "state/last_good.txt"
    days = (time.time() - int(path.read_text(encoding="utf-8"))) / 86400 if path.is_file() else None
    if days is None:
        print("WARNING: there is no complete backup yet. To make one: stack.py backup")
    elif days > 2:
        print(f"WARNING: the last complete backup was {days:.0f} days ago. See logs/backup.log")


def cmd_backup_key(args: argparse.Namespace) -> None:
    if any("SECRET" in key.upper() for key in args.keys):
        raise Problem(
            "this is the SECRET key, it must not come to the server, and now it is in the history of the terminal. "
            "Nothing is written. Make a new pair and give the line that starts with age1"
        )
    if bad := [key for key in args.keys if not AGE_KEY.fullmatch(key)]:
        raise Problem(f"not a public key of age: {bad[0]}. It is age1 and 58 more letters and digits")
    path = BACKUPS / ".env"
    source = path if path.is_file() else BACKUPS / ".env.example"
    write_private(
        path, put_variables(source.read_text(encoding="utf-8"), {"BACKUP_AGE_RECIPIENTS": " ".join(args.keys)})
    )
    print(f"The key is in {rel(path)}. Next: stack.py up, then stack.py backup")


def in_backup(*args: str, mount: Path | None = None) -> list[str]:
    where = ["--volume", f"{mount}:/restore"] if mount else []
    command = ["docker", "compose", "--progress", "quiet", "-f", str(DOCKER / "compose.yml")]
    return [*command, "--env-file", str(ENV_FILE), *"run --rm -T --no-deps".split(), *where, "backup", *args]


def run_backup(say) -> int:
    if not ENV_FILE.is_file():
        raise Problem("there is no docker/.env yet. First: stack.py init")
    try:
        process = subprocess.Popen(
            in_backup("make"), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
    except FileNotFoundError:
        raise Problem("the command `docker` is not found: install Docker") from None
    with process:
        for line in process.stdout:
            say(line.decode("utf-8", "replace").rstrip())
    return process.returncode


def cmd_backup(_args: argparse.Namespace) -> None:
    """Every failure gets to the exit code, to logs/backup.log and, if they are set up, to the notifications."""
    lines: list[str] = []
    log = ROOT / "logs/backup.log"

    def say(line: str) -> None:
        lines.append(line)
        print(line)
        try:
            with log.open("a", encoding="utf-8", newline="\n") as file:
                file.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}\n")
        except OSError as problem:  # the copy matters more than the log, but it has to be seen
            if (told := f"WARNING nothing can be written to {rel(log)}: {problem.strerror}") not in lines:
                lines.append(told)
                print(told)

    say("Backup")
    try:
        code = run_backup(say)
        if code and not any(line.startswith("ERROR") for line in lines):
            say(f"ERROR the container of the backup stopped with code {code}")
    except (Problem, OSError) as problem:
        code = 1
        say(f"ERROR {problem}")
    status = "error" if code else "warning" if any(line.startswith("WARNING") for line in lines) else "ok"
    result = next((line for line in reversed(lines) if line.startswith(("Copied", "NOT", "ERROR"))), "no result")
    details = [line for line in lines if line.startswith(("ERROR", "WARNING"))]
    if told := notify_about_backup(status, result, "\n".join(details)):
        say(f"WARNING the notification is not sent: {told}")
    if code:
        raise SystemExit(1)


def notify_about_backup(status: str, message: str, details: str) -> str:
    """Empty if it is sent or notifications are not set up; otherwise why not. It does not spoil a good backup."""
    settings = backup_settings()
    if not settings.get("NOTIFY_URL") or not settings.get("NOTIFY_TOKEN"):
        return ""
    client = ["api/examples/notify.py", "--env", "backups/.env", "backup", status, message, "--details", "-"]
    environment = {**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run(
        [sys.executable, *client], cwd=ROOT, env=environment, input=details.encode(), capture_output=True
    )
    return "" if done.returncode == 0 else done.stderr.decode("utf-8", "replace").strip() or "no answer"


def secret_key() -> bytes:
    if sys.stdin.isatty():
        text = getpass.getpass("The secret key (AGE-SECRET-KEY-...), it stays invisible: ")
    else:
        text = sys.stdin.read()
    if "AGE-SECRET-KEY-" not in text:
        raise Problem("that is not a secret key of age: it starts with AGE-SECRET-KEY. See docs/backup.md")
    return text.encode()


def newest_copy(series: str, chosen: str | None = None) -> str:
    """The path of a copy from backups/. The time in the names has a fixed width, so the last by name is the newest."""
    kind = "files" if series == "files" else "db"
    pattern = re.compile(rf"{re.escape(series)}_\d{{4}}-\d\d-\d\d-\d{{6}}\.[a-z.]+\.age")
    found = sorted(path.name for path in (BACKUPS / kind).glob("*.age") if pattern.fullmatch(path.name))
    if chosen:
        name = Path(chosen).name
        if name not in found:
            there = "\n  ".join(found) or "nothing"
            raise Problem(f"{name} is not a copy of {series} in backups/{kind}/. There are:\n  {there}")
        return f"{kind}/{name}"
    if not found:
        raise Problem(f"there are no copies of {series} in backups/{kind}/")
    return f"{kind}/{found[-1]}"


def restore(key: bytes, *args: str, mount: Path | None = None) -> None:
    done = subprocess.run(in_backup("restore", *args, mount=mount), input=key)
    if done.returncode:
        raise Problem("the copy is not restored, see above")


def restore_redis(key: bytes, data: str, users: str, replace: bool) -> None:
    if not replace and re.search(r"^db\d+:keys=", redis("INFO keyspace\n"), re.MULTILINE):
        raise Problem("Redis is not empty. To replace everything in it, with its users: --replace")
    shown = subprocess.run(in_backup("restore", "show", users, "", "", ""), input=key, stdout=subprocess.PIPE)
    if shown.returncode:
        raise Problem("the copy is not restored, see above")
    script = (BACKUPS / "redis-restore.sh").read_text(encoding="utf-8")
    files = ["-f", str(DOCKER / "compose.yml"), "--env-file", str(ENV_FILE)]
    into = ["run", "--rm", "-T", "--no-deps", "--entrypoint", "sh", "redis", "-c", script]
    compose("stop", "redis", quiet=True)
    try:
        source = subprocess.Popen(
            in_backup("restore", "show", data, "", "", ""), stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )
        target = subprocess.Popen(["docker", "compose", *files, *into], stdin=subprocess.PIPE)
        try:
            source.stdin.write(key)
            source.stdin.close()
            target.stdin.write(base64.b64encode(shown.stdout) + b"\n")
            shutil.copyfileobj(source.stdout, target.stdin)
            target.stdin.close()
        except OSError:  # it has stopped earlier; its exit code tells that
            source.kill()
        codes = target.wait(), source.wait()
    finally:
        compose("up", "-d", "redis", quiet=True)
    if any(codes):
        raise Problem("Redis is not restored, see above")


def restore_server(key: bytes) -> None:
    """On a new server: the files with all the settings, then the services, then the databases."""
    if not ENV_FILE.is_file():
        cmd_init(argparse.Namespace(profiles="", local=False, add_missing=False))
    if running("postgres") or running("nginx"):
        raise Problem("the stack is already working here. This command is for a new server, before the first `up`")
    archive, data, users = newest_copy("files"), newest_copy("redis-data"), newest_copy("redis-users")
    restore(key, "files", archive, "", "", "", mount=ROOT)
    start()
    restore(key, "databases", "", "", "", "")
    restore_redis(key, data, users, False)
    print("The server is back. Next: start the projects and move the domains. See docs/backup.md")


def cmd_restore(args: argparse.Namespace) -> None:
    what, names = args.what, args.names
    if what in ("postgres", "mysql") and len(names) != 1:
        raise Problem(f"name one database: stack.py restore {what} my_shop")
    if what in ("redis", "server") and names:
        raise Problem(f"stack.py restore {what} takes no names")
    allowed = {"postgres": "as from replace", "mysql": "as from replace", "redis": "replace", "files": "from to"}
    given = {"as": args.other, "from": args.file, "replace": args.replace, "to": args.to}
    if wrong := [name for name, value in given.items() if value and name not in allowed.get(what, "").split()]:
        raise Problem(f"--{wrong[0]} does not go with {what}")
    if args.other and args.replace:
        raise Problem("--as makes a new database, --replace replaces the old one: choose one")
    if what == "server":
        restore_server(secret_key())
        return
    if not ENV_FILE.is_file():
        raise Problem("there is no docker/.env yet. First: stack.py init")
    if what == "redis":
        data, users = newest_copy("redis-data"), newest_copy("redis-users")
        restore_redis(secret_key(), data, users, args.replace)
        print(f"Redis is restored from {data}")
    elif what == "files":
        file = newest_copy("files", args.file)
        target = Path(args.to or BACKUPS / f"temp/{time.strftime('%Y%m%d-%H%M%S')}-restored").resolve()
        if target.exists() and any(target.iterdir()):
            raise Problem(f"{target} is not empty: the files go to a new directory, take from there what you need")
        key = secret_key()
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        restore(key, "files", file, "", "", "", *names, mount=target)
        print(f"The files are in {target}. There are passwords among them: delete it when you are done")
    else:
        file = newest_copy(f"{what}_{names[0]}", args.file)
        if not running(what):
            raise Problem(f"{what} is not running: stack.py up")
        restore(secret_key(), what, file, names[0], args.other or "", "yes" if args.replace else "")
        print(f"{args.other or names[0]} is restored from {file}")


# === Command line ===


def matching(pattern: re.Pattern, what: str):
    def check(value: str) -> str:
        if not pattern.fullmatch(value):
            raise argparse.ArgumentTypeError(what)
        return value

    return check


def parser() -> argparse.ArgumentParser:
    name = matching(NAME, "a name: small Latin letters, digits, _ and -, up to 28 characters, starts with a letter")
    domain = matching(DOMAIN, "a domain in small Latin letters, for example shop.example.com")
    email = matching(re.compile(r"[^@\s-][^@\s]*@[^@\s]+"), "an email address")
    main = argparse.ArgumentParser(prog="stack.py", description=__doc__.split("\n")[0])
    commands = main.add_subparsers(required=True, metavar="COMMAND")

    def add(command: str, func, text: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(command, help=text, description=text)
        sub.set_defaults(func=func)
        return sub

    init = add("init", cmd_init, "make docker/.env with random passwords; a file that is there is not changed")
    init.add_argument("--with", dest="profiles", default="", metavar="LIST", help=", ".join(PROFILES))
    init.add_argument("--local", action="store_true", help="for your own computer: ports 8080 and 8443 on 127.0.0.1")
    init.add_argument("--add-missing", action="store_true", help="add settings that are new in .env.example")
    add("up", cmd_up, "start the services, or apply a change of the settings")
    add("down", cmd_down, "stop all services; the data stays")
    site = add("site", cmd_site, "add a site")
    site.add_argument("name", type=name, help="its directory in sites/")
    site.add_argument("domain", type=domain)
    site.add_argument("--type", dest="kind", choices=("static", "php", "proxy"), default="static")
    site.add_argument("--to", metavar="URL", help="for proxy: the container, http://my_shop-app:8000")
    site.add_argument("--tunnel", action="store_true", help="the visitors come through a Cloudflare Tunnel")
    cert = add("cert", cmd_cert, "get a certificate of Let's Encrypt and switch the site to https")
    cert.add_argument("name", type=name)
    cert.add_argument("--email", type=email, required=True, help="for letters about the certificate")
    cert.add_argument("--dry-run", action="store_true", help="only check that Let's Encrypt can reach the site")
    add("renew", cmd_renew, "renew the certificates that end soon")
    db = add("db", cmd_db, "a database and a user for a project; the password goes to the .env of the project")
    db.add_argument("name", type=name)
    db.add_argument("engine", choices=("postgres", "mysql", "redis"))
    db.add_argument("--env", required=True, metavar="FILE", help="sites/my_shop/.env")
    db.add_argument("--new-password", action="store_true", help="only a new password for a database that is there")
    key = add("backup-key", cmd_backup_key, "set the public key of age that the backups are encrypted with")
    key.add_argument("keys", nargs="+", metavar="KEY", help="age1...; several people can each have a key")
    add("backup", cmd_backup, "make an encrypted copy of the databases, files and settings")
    back = add("restore", cmd_restore, "put a copy back; it asks for the secret key and does not store it")
    back.add_argument("what", choices=("postgres", "mysql", "redis", "files", "server"))
    back.add_argument("names", nargs="*", metavar="NAME", help="the database; for files, paths like sites/my_shop")
    back.add_argument("--from", dest="file", metavar="FILE", help="a copy from backups/, not the newest one")
    back.add_argument("--as", dest="other", type=name, metavar="NEW_NAME", help="into a new database, to look at it")
    back.add_argument("--replace", action="store_true", help="instead of what is there now")
    back.add_argument("--to", metavar="DIR", help="for files: an empty directory; usually in backups/temp/")
    return main


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    args = parser().parse_args(argv)
    try:
        args.func(args)
    except Problem as problem:
        print(f"ERROR: {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
