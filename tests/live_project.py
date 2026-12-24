"""The way of one project from the first command to a restored backup, by the commands of docs/getting-started.md.

In a copy of this repository with its own name, network and ports: `init --stack django`, then every command from the
section "Putting a project on the server", read from the page itself. Checked: the page and the static files open
through nginx; somebody signs in, so Django reads and writes its database with the variables of `stack.py db`; a
message of the project, and the news that it has stopped, come to a fake Telegram; a backup is made, the data and the
uploads are lost, and both come back.

    python tests/live_project.py         # needs Docker, 3 GB of disk and about 5 minutes at the first run

Exit code: 0 or 1. Not a part of run_tests.py: it downloads images. In CI it is a job of its own.
"""

from __future__ import annotations

import http.client
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path
from urllib.parse import urlencode

import live_stack
from check_deploy import copy_repository
from live_backup import command, new_key
from live_notifications import Telegram, connect_bot, soon
from live_stack import NAME, Stack, expect, free_port, get, psql, remove, run

FAKE = f"{NAME}-telegram"
SHOP = f"shop_{NAME.rsplit('-', 1)[1]}"
HOST = "shop.example.com"
PASSWORD = secrets.token_hex(12)
TARGETS = f"""
[defaults]
interval = 5
timeout = 2
failures = 2
[[target]]
name = "{SHOP}"
url = "http://{SHOP}-app:8000/health/"
host = "localhost"
"""


def steps(root: Path) -> list[str]:
    """The commands of the page, for this project."""
    page = (root / "docs/getting-started.md").read_text(encoding="utf-8")
    section = page.split("## Putting a project on the server\n")[1].split("\n## ")[0]
    blocks = re.findall(r"```bash\n(.*?)```", section, re.DOTALL)
    return [line.strip().replace("my_shop", SHOP) for block in blocks for line in block.splitlines() if line.strip()]


def step(stack: Stack, line: str) -> None:
    args = shlex.split(line)
    env = {**os.environ, "STACK_ROOT": stack.root.as_posix(), "PYTHONUTF8": "1"}
    if args[0] == "python3":
        args[0] = sys.executable
    if args[-1] == "createsuperuser":  # a person answers its questions
        user = {"USERNAME": "owner", "EMAIL": "me@example.com", "PASSWORD": PASSWORD}
        at = args.index("--rm") + 1
        args[at:at] = [part for name, value in user.items() for part in ("-e", f"DJANGO_SUPERUSER_{name}={value}")]
        args.append("--noinput")
    if args[0] == "cp":
        shutil.copyfile(stack.root / args[1], stack.root / args[2])
        return
    done = subprocess.run(args, cwd=stack.root, env=env, capture_output=True)
    out = (done.stdout + done.stderr).decode("utf-8", "replace")
    expect(done.returncode == 0, f"{line} {out[-1500:] if done.returncode else ''}")


def compose(stack: Stack, *args: str, stdin: str | None = None) -> tuple[int, str]:
    os.environ["STACK_ROOT"] = stack.root.as_posix()
    file = stack.root / "sites" / SHOP / "docker/docker-compose.yml"
    return run("docker", "compose", "-f", str(file), *args, stdin=stdin)


def sign_in(port: int) -> bool:
    """Reads the user and writes a session. By hand, because a browser would not send these cookies without https."""
    jar: dict[str, str] = {}

    def ask(method: str, path: str, **form: str) -> tuple[int, str]:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        cookies = "; ".join(f"{name}={value}" for name, value in jar.items())
        headers = {"Host": HOST, "Cookie": cookies, "Content-Type": "application/x-www-form-urlencoded"}
        connection.request(method, path, urlencode(form), headers)
        answer = connection.getresponse()
        for line in answer.headers.get_all("Set-Cookie") or []:
            name, value = line.split(";")[0].split("=", 1)
            jar[name] = value
        body = answer.read().decode("utf-8", "replace")
        connection.close()
        return answer.status, body

    page = ask("GET", "/admin/login/")[1]
    token = re.search(r'name="csrfmiddlewaretoken" value="(\w+)"', page)
    if not token:
        return False
    ask("POST", "/admin/login/", username="owner", password=PASSWORD, csrfmiddlewaretoken=token[1])
    code, page = ask("GET", "/admin/")
    return code == 200 and "owner" in page


def uncomment(path: Path, *lines: str) -> None:
    """What a person does in an editor."""
    text = path.read_text(encoding="utf-8")
    for line in lines:
        text, count = re.subn(rf"^(\s*)# ({re.escape(line)}.*)$", r"\1\2", text, flags=re.MULTILINE)
        expect(count == 1, f"{path.name}: there is an example of {line}")
    path.write_text(text, encoding="utf-8", newline="\n")


def start_stack(stack: Stack) -> tuple[int, Telegram]:
    port, fake_port = free_port(), free_port()
    stack.script("init", "--local")
    ports = {f"{name}_PORT": free_port() for name in ("POSTGRES", "REDIS", "API")}
    ports |= {"HTTP_PORT": f"127.0.0.1:{port}", "HTTPS_PORT": f"127.0.0.1:{free_port()}"}
    stack.set(COMPOSE_PROJECT_NAME=NAME, STACK_NETWORK=NAME, **ports)
    stack.script("up")
    script = (stack.root / "bots/service_bot/tests/fake_telegram.py").read_text(encoding="utf-8")
    code, out = run(
        "docker", "run", "-d", "--rm", "--name", FAKE, "--network", NAME, "--network-alias", "telegram",
        "-p", f"127.0.0.1:{fake_port}:8081", "python:3.15.3-slim-trixie", "python", "-c", script, "8081",
    )  # fmt: skip
    expect(code == 0, f"the fake Telegram {out if code else ''}")
    telegram = Telegram(fake_port)
    soon("the fake Telegram answers", telegram.state)
    return port, telegram


def start_project(stack: Stack, port: int) -> None:
    root = stack.root
    project = root / "sites" / SHOP
    init = ["src/stack_cli/cli.py", "init", f"sites/{SHOP}", "--stack", "django", "--title", "My shop"]
    done = subprocess.run([sys.executable, *init], cwd=root, capture_output=True)
    expect(done.returncode == 0, f"init --stack django {done.stderr.decode('utf-8', 'replace')}")
    file = project / "docker/docker-compose.yml"
    text = file.read_text(encoding="utf-8")
    expect("name: shared_net" in text, "the project joins the network of the stack")
    file.write_text(text.replace("name: shared_net", f"name: {NAME}"), encoding="utf-8", newline="\n")

    values = {
        "DJANGO_SECRET_KEY": secrets.token_hex(32),
        "DJANGO_ALLOWED_HOSTS": f"{HOST},localhost",
        "DJANGO_CSRF_TRUSTED_ORIGINS": f"https://{HOST}",
    }
    for line in steps(root):
        if line.endswith("stack.py up"):
            missing = lambda: get(port, HOST, "/static/admin/css/base.css")[0] == 404  # noqa: E731
            soon("without nginx there are no static files", missing)
            mounts = [f"- ../data/my_shop/{kind}" for kind in ("static", "media")]
            uncomment(root / "docker/compose.yml", *mounts)
            nginx = root / "docker/compose.yml"
            nginx.write_text(nginx.read_text(encoding="utf-8").replace("my_shop", SHOP), encoding="utf-8", newline="\n")
            uncomment(root / f"docker/nginx/conf.d/{SHOP}.conf", "location /static/", "location /media/")
        step(stack, line)
        if line.startswith("cp "):
            env = project / ".env"
            lines = env.read_text(encoding="utf-8").splitlines()
            lines = [f"{name}={values[name]}" if (name := line.rstrip("=")) in values else line for line in lines]
            env.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
            expect(all(f"{k}={v}" in lines for k, v in values.items()), ".env.example has the variables of Django")


def check_project(stack: Stack, port: int) -> dict[str, str]:
    soon("the page opens through nginx", lambda: get(port, HOST)[0] == 200)
    soon("and the static files", lambda: get(port, HOST, "/static/admin/css/base.css")[0] == 200)
    expect(get(port, HOST, "/static/")[0] in (403, 404), "but not a list of them")
    expect(sign_in(port), "the owner signs in to the admin panel")
    env = stack.values(stack.root / "sites" / SHOP / ".env")
    prefix = f"{SHOP.upper()}_POSTGRES_"
    asked = "from django.db import connection as c; k = c.cursor(); k.execute('select user, current_database()')"
    asked += "; print(*k.fetchone())"
    code, out = compose(
        stack, "exec", "-T", f"{SHOP}-app", "python", "manage.py", "shell", "-v", "0", "-c", asked
    )  # fmt: skip
    expect(
        f"{env[prefix + 'USER']} {env[prefix + 'DB']}" in out, f"Django works as the user from {prefix}* {out[-300:]}"
    )
    code, out = psql(stack, env[prefix + "USER"], env[prefix + "PASSWORD"], SHOP, "SELECT username FROM auth_user")
    expect(code == 0 and out.strip() == "owner", "and the row is in that database")
    return env


def check_notifications(stack: Stack, telegram: Telegram) -> None:
    root = stack.root
    sys.path.insert(0, str(root / "bots/service_bot/tests"))
    from fake_telegram import TOKEN

    connect_bot(root, telegram, TOKEN)
    # The setup talked to the fake from this computer, the containers see it by its name in the network
    bot_env = root / "bots/service_bot/.env"
    text = re.sub("TELEGRAM_API_URL=.*", "TELEGRAM_API_URL=http://telegram:8081", bot_env.read_text(encoding="utf-8"))
    bot_env.write_text(text, encoding="utf-8")
    (root / "bots/service_bot/monitor/targets.toml").write_text(TARGETS, encoding="utf-8")
    manage = [sys.executable, str(root / "bots/service_bot/manage.py"), "add-source"]
    code, out = run(*manage, SHOP, "--env", str(root / "sites" / SHOP / ".env"))
    expect(code == 0, f"add-source for the project {out if code else ''}")
    code, out = run(*manage, "backup", "--kind", "backup", "--env", str(root / "backups/.env"), "--on-host")
    expect(code == 0, f"add-source for the backup {out if code else ''}")
    stack.script("up")
    soon("the bot makes its topics", lambda: len(telegram.state()["made"]) == 3)
    code, out = compose(stack, "up", "-d")  # reads its .env again
    expect(code == 0, f"the project starts again {out if code else ''}")

    script = (root / "api/examples/notify.py").read_text(encoding="utf-8")
    message = ["log", "ERROR", "The payment page does not open"]
    soon(
        "the project sends a message from its container",
        lambda: compose(stack, "exec", "-T", f"{SHOP}-app", "python", "-", *message, stdin=script)[0] == 0,
    )
    texts = [call["text"] for call in telegram.sent("Logs")]
    expect(any(SHOP in text and message[-1] in text for text in texts), "and it is in the topic Logs")

    def told(words: str) -> bool:
        return any(SHOP in call["text"] and words in call["text"] for call in telegram.sent("Logs"))

    expect(not told("does not answer"), "the monitor is content with the project")
    compose(stack, "stop", f"{SHOP}-app")
    soon("the monitor tells that the project has stopped", lambda: told("does not answer"))
    compose(stack, "start", f"{SHOP}-app")
    soon("and that it is back", lambda: told("answers again"))


def check_backup(stack: Stack, port: int, env: dict[str, str], telegram: Telegram) -> None:
    prefix = f"{SHOP.upper()}_POSTGRES_"

    def users(base: str = SHOP, user: str = env[prefix + "USER"], password: str = env[prefix + "PASSWORD"]) -> str:
        return psql(stack, user, password, base, "SELECT username FROM auth_user")[1].strip()

    upload = (
        "from django.core.files.storage import default_storage as s; from django.core.files.base import ContentFile"
    )
    save = f"{upload}; s.save('photo.txt', ContentFile(b'a photo'))"
    code, out = compose(stack, "exec", "-T", f"{SHOP}-app", "python", "manage.py", "shell", "-c", save)
    media = stack.root / "data" / SHOP / "media/photo.txt"
    expect(code == 0 and media.is_file(), f"the project saves an upload in data/ {out if code else ''}")
    expect(get(port, HOST, "/media/photo.txt") == (200, "a photo"), "and nginx gives it out")

    stack.script("up")
    public, secret = new_key(stack)
    stack.script("backup-key", public)
    stack.script("up")
    code, out = command(stack, "backup")
    expect(code == 0, f"the backup is made {out[-800:] if code else ''}")
    expect(any("Copied" in call["text"] or "backup" in call["text"].lower() for call in telegram.sent("Backups")),
           "the result is in the topic Backups")  # fmt: skip

    psql(stack, env[prefix + "USER"], env[prefix + "PASSWORD"], SHOP, "TRUNCATE auth_user CASCADE")
    compose(stack, "exec", "-T", f"{SHOP}-app", "rm", "/app/mediafiles/photo.txt")
    expect(users() == "" and not media.exists() and not sign_in(port), "the data is lost")

    admin = stack.values(stack.env_file)["POSTGRES_PASSWORD"]
    code, out = command(stack, "restore", "postgres", SHOP, "--as", f"{SHOP}_check", key=secret + "\n")
    expect(
        code == 0 and users(f"{SHOP}_check", "postgres", admin) == "owner", f"a copy next to it {out if code else ''}"
    )
    compose(stack, "stop", f"{SHOP}-app")
    code, out = command(stack, "restore", "postgres", SHOP, "--replace", key=secret + "\n")
    expect(code == 0 and users() == "owner", f"the database is back {out if code else ''}")
    back = stack.root / "backups/temp/back"
    code, out = command(stack, "restore", "files", f"data/{SHOP}/media", "--to", str(back), key=secret + "\n")
    copies = list(back.rglob("photo.txt"))
    expect(code == 0 and len(copies) == 1, f"the upload is back {out if code else ''}")
    compose(stack, "start", f"{SHOP}-app")
    # On a server the directory belongs to the user of the project
    put = ["exec", "-T", f"{SHOP}-app", "sh", "-c", "cat > /app/mediafiles/photo.txt"]
    compose(stack, *put, stdin=copies[0].read_text(encoding="utf-8") if copies else "")
    soon("the owner signs in again", lambda: sign_in(port))
    expect(get(port, HOST, "/media/photo.txt") == (200, "a photo"), "and the upload opens")


def check(stack: Stack) -> None:
    port, telegram = start_stack(stack)
    start_project(stack, port)
    env = check_project(stack, port)
    check_notifications(stack, telegram)
    check_backup(stack, port, env, telegram)
    user = compose(stack, "exec", "-T", f"{SHOP}-app", "id", "-u")[1].strip()
    expect(user.isdecimal() and user != "0", "the project does not run as root")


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
        except Exception:
            expect(False, traceback.format_exc())
        finally:
            if live_stack.problems:
                print(compose(stack, "logs", "--tail", "30")[1][-5000:])
                print(stack.compose("logs", "--tail", "20")[1][-5000:])
            print(compose(stack, "down", "--rmi", "local", "--timeout", "10")[1][-300:])
            run("docker", "rm", "-f", FAKE)
            remove(stack)
    print(f"{'FAIL' if live_stack.problems else 'OK'}: a project from a clean copy, {NAME}")
    return 1 if live_stack.problems else 0


if __name__ == "__main__":
    sys.exit(main())
