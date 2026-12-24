"""Starts the stack from a copy of this repository and looks at it from outside, then removes everything it made.

The copy has its own name, network and ports, so a stack that already works on this computer is not touched. Checked:
every database lets its administrator and a project in and refuses others; Redis wants a password; a static site, a PHP
site and a hidden file; an unknown name gets no answer; nothing but nginx is open to other computers; a
certificate, from a test authority instead of Let's Encrypt; the data survives a restart. fail2ban and the tunnel are
not checked: they need a real server.

    python tests/live_stack.py           # needs Docker, several GB of disk and about 5 minutes at the first run

Exit code: 0 or 1. Not a part of run_tests.py: it downloads images. In CI it is a job of its own.
"""

from __future__ import annotations

import http.client
import json
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from check_deploy import copy_repository

PEBBLE = "ghcr.io/letsencrypt/pebble:2.10.3"
NAME = f"stack-test-{secrets.token_hex(3)}"
problems: list[str] = []


def expect(ok: object, what: str) -> None:
    print(f"{'ok  ' if ok else 'FAIL'} {what}", flush=True)
    if not ok:
        problems.append(what)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def run(*command: str, stdin: str | None = None) -> tuple[int, str]:
    # Bytes: as text, Windows would turn every line end into \r\n
    done = subprocess.run(command, input=None if stdin is None else stdin.encode(), capture_output=True)
    return done.returncode, (done.stdout + done.stderr).decode("utf-8", "replace").replace("\r\n", "\n")


class Stack:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.env_file = root / "docker/.env"

    def script(self, *args: str) -> str:
        code, out = run(sys.executable, str(self.root / "scripts/stack.py"), *args)
        if code:
            raise RuntimeError(f"stack.py {' '.join(args)}: {out}")
        return out

    def compose(self, *args: str, stdin: str | None = None) -> tuple[int, str]:
        files = ["-f", str(self.root / "docker/compose.yml"), "--env-file", str(self.env_file)]
        return run("docker", "compose", *files, *args, stdin=stdin)

    def values(self, path: Path) -> dict[str, str]:
        return dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines() if "=" in line[:40])

    def set(self, **values: object) -> None:
        text = self.env_file.read_text(encoding="utf-8")
        lines = [line for line in text.splitlines() if line.split("=")[0] not in values]
        lines += [f"{name}={value}" for name, value in values.items()]
        self.env_file.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def wait(what: str, ready) -> None:
    for _ in range(180):
        if ready():
            print(f"ok   {what} is up", flush=True)
            return
        time.sleep(1)
    expect(False, f"{what} did not start in 3 minutes")


def get(port: int, host: str, path: str = "/") -> tuple[int, str]:
    """Status 0 means that the connection was closed without an answer."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.request("GET", path, headers={"Host": host})
        answer = connection.getresponse()
        return answer.status, answer.read().decode("utf-8", "replace")
    except (http.client.HTTPException, OSError):
        return 0, ""
    finally:
        connection.close()


def get_https(port: int, host: str) -> str:
    """The answer over https; empty if the server refuses to talk about this name."""
    context = ssl._create_unverified_context()  # noqa: S323  # the test authority is not a trusted one
    request = f"GET / HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n"
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=10) as raw:
            with context.wrap_socket(raw, server_hostname=host) as secure:
                secure.sendall(request.encode())
                return b"".join(iter(lambda: secure.recv(4096), b"")).decode("utf-8", "replace")
    except OSError:
        return ""


def psql(stack: Stack, user: str, password: str, base: str, sql: str) -> tuple[int, str]:
    # -h postgres: over the network, as a project does; inside the container itself no password is asked
    script = f'read -r PGPASSWORD; export PGPASSWORD; exec psql -h postgres -U {user} -d {base} -tAc "{sql}"'
    return stack.compose("exec", "-T", "postgres", "sh", "-c", script, stdin=password + "\n")


def mysql(stack: Stack, user: str, password: str, sql: str) -> tuple[int, str]:
    script = f'read -r MYSQL_PWD; export MYSQL_PWD; exec mysql -h mysql -u {user} -N -e "{sql}"'
    return stack.compose("exec", "-T", "mysql", "sh", "-c", script, stdin=password + "\n")


def redis(stack: Stack, user: str, password: str, *commands: str) -> str:
    script = f"read -r REDISCLI_AUTH; export REDISCLI_AUTH; exec redis-cli --no-auth-warning --user {user}"
    if not user:
        script = "read -r _; exec redis-cli"
    return stack.compose("exec", "-T", "redis", "sh", "-c", script, stdin="\n".join([password, *commands, ""]))[1]


def check_databases(stack: Stack) -> None:
    admin = stack.values(stack.env_file)
    wait("PostgreSQL", lambda: psql(stack, "postgres", admin["POSTGRES_PASSWORD"], "postgres", "SELECT 1")[0] == 0)
    wait("MySQL", lambda: mysql(stack, "root", admin["MYSQL_ROOT_PASSWORD"], "SELECT 1")[0] == 0)
    expect(psql(stack, "postgres", "wrong", "postgres", "SELECT 1")[0], "PostgreSQL refuses a wrong password")
    expect(mysql(stack, "root", "wrong", "SELECT 1")[0], "MySQL refuses a wrong password")
    expect("PONG" in redis(stack, "admin", admin["REDIS_ADMIN_PASSWORD"], "PING"), "Redis: the administrator is in")
    expect("NOAUTH" in redis(stack, "", "", "PING"), "Redis refuses without a password")

    made = {}
    for project in ("my_shop", "other"):
        env = stack.root / "sites" / project / ".env"
        env.parent.mkdir(exist_ok=True)
        for engine in ("postgres", "mysql", "redis"):
            stack.script("db", project, engine, "--env", str(env))
        made[project] = stack.values(env)
    shop = made["my_shop"]
    code, out = psql(stack, "my_shop_app", shop["MY_SHOP_POSTGRES_PASSWORD"], "my_shop", "CREATE TABLE t(); SELECT 7")
    expect(code == 0 and "7" in out, "PostgreSQL: the project works in its database")
    for base in ("other", "postgres"):
        code, out = psql(stack, "my_shop_app", shop["MY_SHOP_POSTGRES_PASSWORD"], base, "SELECT 1")
        expect(code and "permission denied" in out, f"PostgreSQL: the project cannot open {base}")
    password = shop["MY_SHOP_MYSQL_PASSWORD"]
    code, out = mysql(stack, "my_shop_app", password, "CREATE TABLE my_shop.t (id int); SELECT 7")
    expect(code == 0 and "7" in out, "MySQL: the project works in its database")
    code, out = mysql(stack, "my_shop_app", password, "USE other")
    expect(code and "denied" in out, "MySQL: the project cannot open the database of another one")
    answers = redis(stack, "my_shop", shop["MY_SHOP_REDIS_PASS"], "SELECT 1", "SET my_shop:a 7", "GET my_shop:a")
    expect(answers.split() == ["OK", "OK", "7"], "Redis: the project works with its keys")
    for command in ("GET other:a", "SELECT 0", "KEYS *", "FLUSHALL", "CONFIG GET maxmemory", "SUBSCRIBE other:a"):
        expect("NOPERM" in redis(stack, "my_shop", shop["MY_SHOP_REDIS_PASS"], command), f"Redis refuses {command}")

    stack.script("db", "my_shop", "postgres", "--env", str(stack.root / "sites/my_shop/.env"), "--new-password")
    new = stack.values(stack.root / "sites/my_shop/.env")["MY_SHOP_POSTGRES_PASSWORD"]
    expect(psql(stack, "my_shop_app", new, "my_shop", "SELECT 1")[0] == 0, "PostgreSQL: the new password works")
    old = shop["MY_SHOP_POSTGRES_PASSWORD"]
    expect(psql(stack, "my_shop_app", old, "my_shop", "SELECT 1")[0], "PostgreSQL: the old password does not")


def check_sites(stack: Stack, port: int, secure_port: int) -> None:
    stack.script("site", "static_demo", "static.example.org")
    stack.script("site", "php_demo", "php.example.org", "--type", "php")
    stack.script("site", "off_demo", "off.example.org", "--type", "proxy", "--to", "http://not-started:8000")
    code, page = get(port, "static.example.org")
    expect(code == 200 and "static page" in page, "the static site opens")
    wait("PHP", lambda: get(port, "php.example.org")[0] == 200)
    code, page = get(port, "php.example.org")
    expect("made by PHP 8" in page and "<?" not in page, "the PHP site opens and PHP works")

    public = stack.root / "sites/php_demo/public"
    (public / "test.php").write_text(
        "<?php echo json_encode([extension_loaded('pdo_mysql'), extension_loaded('gd'), extension_loaded('intl'),"
        " @file_get_contents('/var/www/sites/my_shop/.env')]);",
        encoding="utf-8",
    )
    code, page = get(port, "php.example.org", "/test.php")
    expect(code == 200 and json.loads(page) == [True, True, True, False], "PHP has extensions, not files of others")
    (public / ".htaccess").write_text("RewriteEngine On\nRewriteRule ^nice$ test.php [L]\n", encoding="utf-8")
    expect(get(port, "php.example.org", "/nice")[0] == 200, "PHP: .htaccess works")
    expect(get(port, "php.example.org", "/none.php")[0] == 404, "PHP: a missing file is 404")
    (public / ".env").write_text("SECRET=1\n", encoding="utf-8")
    (stack.root / "sites/static_demo/public/.env").write_text("SECRET=1\n", encoding="utf-8")
    for host in ("php.example.org", "static.example.org"):
        expect("SECRET" not in get(port, host, "/.env")[1], f"{host}: .env does not open")
    # For about 0.1 s after a reload nginx still answers by the old settings, and this site was added last
    wait("502 for a stopped application", lambda: get(port, "off.example.org")[0] == 502)
    expect(get(port, "static.example.org")[0] == 200, "a stopped application does not stop the others")

    expect(get(port, "unknown.example.org") == (0, ""), "an unknown name gets no answer")
    expect(get(port, "127.0.0.1") == (0, ""), "the bare IP address gets no answer")
    expect(not get_https(secure_port, "unknown.example.org"), "an unknown name gets no answer over https")


def check_certificate(stack: Stack, port: int, secure_port: int) -> None:
    """Pebble is a small authority made by Let's Encrypt for tests. It asks the site for the same proof."""
    settings = {
        "listenAddress": "0.0.0.0:14000",
        "managementListenAddress": "0.0.0.0:15000",
        "certificate": "test/certs/localhost/cert.pem",
        "privateKey": "test/certs/localhost/key.pem",
        "httpPort": 80,
        "tlsPort": 443,
    }
    (stack.root / "pebble.json").write_text(json.dumps({"pebble": settings}), encoding="utf-8")
    nginx = stack.compose("ps", "-q", "nginx")[1].strip()
    template = f'{{{{(index .NetworkSettings.Networks "{NAME}").IPAddress}}}}'
    address = run("docker", "inspect", "-f", template, nginx)[1].strip()
    label = f"com.docker.compose.project={NAME}"
    where = ["--network", NAME, "--network-alias", "pebble", "--add-host", f"static.example.org:{address}"]
    mount = f"{stack.root / 'pebble.json'}:/pebble.json:ro"
    code, out = run(
        "docker", "run", "-d", "--rm", "--name", f"{NAME}-pebble", "--label", label, *where, "-v", mount,
        PEBBLE, "-config", "/pebble.json",
    )  # fmt: skip
    expect(code == 0, f"the test authority starts {out if code else ''}".strip())
    # The settings file of certbot, so that stack.py runs exactly as it does for a real site
    settings_of_certbot = "server = https://pebble:14000/dir\nno-verify-ssl = true\n"
    write = ["run", "--rm", "-T", "--entrypoint", "sh", "certbot", "-c", "cat > /etc/letsencrypt/cli.ini"]
    stack.compose(*write, stdin=settings_of_certbot)
    try:
        stack.script("cert", "static_demo", "--email", "me@example.org")
        # nginx applies new settings a moment after the command ends
        wait("the site over https", lambda: "static page" in get_https(secure_port, "static.example.org"))
        expect(get(port, "static.example.org")[0] == 301, "http sends to https")
        expect(not get_https(secure_port, "unknown.example.org"), "an unknown name still gets no answer over https")
        stack.script("renew")
        print("ok   stack.py renew", flush=True)
    finally:
        run("docker", "rm", "-f", f"{NAME}-pebble")


def check_ports(stack: Stack) -> None:
    listed = stack.compose("ps", "--format", "json")[1]
    rows = [json.loads(line) for line in listed.splitlines() if line.startswith("{")]
    for row in rows:
        public = {p["URL"] for p in row["Publishers"] if p["PublishedPort"]} - {"127.0.0.1"}
        if row["Service"] != "nginx":
            expect(not public, f"{row['Service']}: not open to other computers")
        expect(row["State"] == "running", f"{row['Service']}: running")


def check_panels(stack: Stack) -> None:
    values = stack.values(stack.env_file)
    for name, path, text in (("PHPMYADMIN", "/", "phpMyAdmin"), ("PGADMIN", "/login", "pgAdmin")):
        port = int(values[f"{name}_PORT"])
        wait(text, lambda port=port, path=path, text=text: text in get(port, "127.0.0.1", path)[1])


def check(stack: Stack) -> None:
    print(stack.script("init", "--with", "php,mysql,phpmyadmin,pgadmin", "--local"), end="")
    port, secure_port = free_port(), free_port()
    stack.set(
        COMPOSE_PROJECT_NAME=NAME,
        STACK_NETWORK=NAME,
        HTTP_PORT=port,  # on all addresses, as on a server
        HTTPS_PORT=f"127.0.0.1:{secure_port}",
        **{f"{name}_PORT": free_port() for name in ("POSTGRES", "MYSQL", "REDIS", "PHPMYADMIN", "PGADMIN")},
    )
    started = time.monotonic()
    stack.script("up")
    print(f"ok   stack.py up, {time.monotonic() - started:.0f} s", flush=True)
    check_ports(stack)
    check_databases(stack)
    check_sites(stack, port, secure_port)
    check_panels(stack)
    check_certificate(stack, port, secure_port)

    stack.script("down")
    left = run("docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={NAME}")[1].split()
    expect(not left, "stack.py down stops everything")
    stack.script("up")
    shop = stack.values(stack.root / "sites/my_shop/.env")
    sign_in = lambda: psql(stack, "my_shop_app", shop["MY_SHOP_POSTGRES_PASSWORD"], "my_shop", "SELECT * FROM t")  # noqa: E731
    wait("PostgreSQL again", lambda: sign_in()[0] == 0)
    answer = redis(stack, "my_shop", shop["MY_SHOP_REDIS_PASS"], "SELECT 1", "GET my_shop:a")
    expect(answer.split() == ["OK", "7"], "after a restart: the users and data of Redis are there")
    expect("static page" in get_https(secure_port, "static.example.org"), "after a restart: the site opens")
    check_new_file(stack, secure_port)


def check_new_file(stack: Stack, secure_port: int) -> None:
    """`git pull` does not write into nginx.conf, it puts a new file in its place."""
    conf, new = stack.root / "docker/nginx/nginx.conf", stack.root / "docker/nginx/nginx.conf.new"
    good = conf.read_text(encoding="utf-8")
    opens = lambda: "static page" in get_https(secure_port, "static.example.org")  # noqa: E731

    def replace(text: str) -> None:
        new.write_text(text, encoding="utf-8", newline="\n")
        new.replace(conf)

    expect("restarts" not in stack.script("up"), "stack.py up restarts nothing without a reason")
    replace(good.replace("server_tokens off;", "server_tokens off;\n    client_header_timeout 41s;"))
    stack.script("up")
    wait("the site with a new nginx.conf", opens)
    expect(
        "client_header_timeout 41s" in stack.compose("exec", "-T", "nginx", "nginx", "-T")[1], "nginx has the new file"
    )
    replace(good + "a mistake\n")
    try:
        stack.script("up")
        expect(False, "stack.py up says that nginx.conf has a mistake")
    except RuntimeError as problem:
        expect("does not accept" in str(problem), "stack.py up says that nginx.conf has a mistake")
    expect(opens(), "with a mistake in nginx.conf the site still opens")
    replace(good)
    stack.script("up")


def remove(stack: Stack) -> None:
    """Only what has the name of this run."""
    if stack.env_file.exists():
        print(stack.compose("--profile", "*", "down", "--volumes", "--rmi", "local", "--timeout", "20")[1][-600:])
    # On Linux the files of the databases belong to other users
    if sys.platform == "linux":
        command = ["--rm", "-v", f"{stack.root}:/copy", "nginx:1.30.9-alpine"]
        run("docker", "run", *command, "sh", "-c", "rm -rf /copy/data /copy/logs")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    if not shutil.which("docker"):
        print("FAIL: Docker is not installed")
        return 1
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        stack = Stack(Path(folder).resolve() / "stack")
        copy_repository(stack.root)
        try:
            check(stack)
        except RuntimeError as problem:
            expect(False, str(problem))
            print(stack.compose("logs", "--tail", "15")[1][-6000:])
        finally:
            remove(stack)
    print(f"{'FAIL' if problems else 'OK'}: the stack from a clean copy, {NAME}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
