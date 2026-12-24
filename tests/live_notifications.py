"""The notifications from end to end: a copy of the stack in Docker and a fake Telegram instead of the real one.

A bot is connected and services are added with the same commands that a person runs. Then: a wrong token is refused; a
log, a backup, a file and a lead come to their topics; the monitor tells about a stopped service, even when it is the
bot itself; the bot works without topics; nothing runs as root; there are no secrets in the logs.

The copy has its own name, network and ports, and everything it made is removed at the end.

    python tests/live_notifications.py       # needs Docker, 2 GB of disk and about 5 minutes at the first run

Exit code: 0 or 1. Not a part of run_tests.py: it downloads images. In CI it is a job of its own.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import live_stack
from check_deploy import copy_repository
from live_stack import NAME, Stack, expect, free_port, remove, run

FAKE = f"{NAME}-telegram"
OWNER = 777
TARGETS = """
[defaults]
interval = 5
timeout = 2
failures = 2
[[target]]
name = "redis"
url = "tcp://redis:6379"
[[target]]
name = "service_bot"
url = "http://service_bot:8080/health"
"""


def request(url: str, body: object = None, **headers: str) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode()
    headers = {name.replace("_", "-"): value for name, value in headers.items()}
    asked = urllib.request.Request(url, data, {"Content-Type": "application/json", **headers})  # noqa: S310
    try:
        with urllib.request.urlopen(asked, timeout=60) as answer:  # noqa: S310
            return answer.status, json.load(answer)
    except urllib.error.HTTPError as error:
        return error.code, {}


class Telegram:
    def __init__(self, port: int) -> None:
        self.url = f"http://127.0.0.1:{port}"

    def state(self, **change: object) -> dict:
        return request(f"{self.url}/state", change or None)[1]

    def sent(self, topic: str | None) -> list[dict]:
        state = self.state()
        names = {int(number): name for number, name in state["made"].items()}
        messages = [call for call in state["calls"] if call["method"].startswith("send")]
        return [call for call in messages if names.get(int(call.get("message_thread_id") or 0)) == topic]


def soon(what: str, found, seconds: int = 90) -> None:
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        try:
            if found():
                return expect(True, what)
        except (OSError, ValueError):
            pass
        time.sleep(1)
    return expect(False, f"{what}: not in {seconds} s")


def connect_bot(root: Path, telegram: Telegram, token: str) -> None:
    """The person at the terminal: pastes the token, opens the link and presses Start."""
    command = [sys.executable, str(root / "bots/service_bot/manage.py"), "setup"]
    env = {**os.environ, "TELEGRAM_API_URL": telegram.url, "PYTHONUTF8": "1"}
    pipes = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT}
    process = subprocess.Popen(command, env=env, encoding="utf-8", **pipes)
    process.stdin.write(token + "\n")
    process.stdin.close()
    out = ""
    for line in process.stdout:
        out += line
        if code := re.search(r"\?start=(\w+)", line):
            person = {"id": OWNER, "is_bot": False, "first_name": "Me"}
            message = {"message_id": 1, "date": 0, "from": person, "chat": {"id": OWNER, "type": "private"}}
            telegram.state(updates=[{"update_id": 1, "message": message | {"text": f"/start {code[1]}"}}])
    expect(process.wait() == 0 and token not in out, f"manage.py setup {out if process.returncode else ''}")


def check(stack: Stack) -> None:
    root = stack.root
    sys.path.insert(0, str(root / "bots/service_bot/tests"))
    from fake_telegram import TOKEN

    def manage(*args: str) -> None:
        code, out = run(sys.executable, str(root / "bots/service_bot/manage.py"), *args)
        expect(code == 0 and TOKEN not in out, f"manage.py {args[0]} {args[1]} {out if code else ''}")

    stack.script("init", "--local")
    api_port, fake_port = free_port(), free_port()
    ports = {f"{name}_PORT": free_port() for name in ("POSTGRES", "REDIS")}
    ports |= {"HTTP_PORT": f"127.0.0.1:{free_port()}", "HTTPS_PORT": f"127.0.0.1:{free_port()}", "API_PORT": api_port}
    stack.set(COMPOSE_PROJECT_NAME=NAME, STACK_NETWORK=NAME, **ports)
    code, out = stack.compose("up", "-d", "redis")
    expect(code == 0, f"the network is there {out if code else ''}")
    script = (root / "bots/service_bot/tests/fake_telegram.py").read_text(encoding="utf-8")
    code, out = run(
        "docker", "run", "-d", "--rm", "--name", FAKE, "--network", NAME, "--network-alias", "telegram",
        "-p", f"127.0.0.1:{fake_port}:8081", "python:3.15.3-slim-trixie", "python", "-c", script, "8081",
    )  # fmt: skip
    expect(code == 0, f"the fake Telegram {out if code else ''}")
    telegram = Telegram(fake_port)
    soon("the fake Telegram answers", telegram.state)

    telegram.state(topics=False)
    connect_bot(root, telegram, TOKEN)
    expect(telegram.state()["topics"], "setup has turned topics on")
    expect(stack.values(stack.env_file)["COMPOSE_PROFILES"] == "notify", "setup has turned the profile on")
    # The setup talked to the fake from this computer, the containers see it by its name in the network
    bot_env = root / "bots/service_bot/.env"
    bot_env.write_text(
        re.sub("TELEGRAM_API_URL=.*", "TELEGRAM_API_URL=http://telegram:8081", bot_env.read_text(encoding="utf-8")),
        encoding="utf-8",
    )
    (root / "sites/my_shop").mkdir()
    lead_vhost = re.search(r"```nginx\n(.*?)```", (root / "docs/notifications.md").read_text(encoding="utf-8"), re.S)[1]
    shop, host = root / "sites/my_shop/.env", root / ".env"
    manage("add-source", "my_shop", "--env", str(shop))
    manage("add-source", "backup", "--kind", "backup", "--on-host", "--env", str(host))
    (root / "bots/service_bot/monitor/targets.toml").write_text(TARGETS, encoding="utf-8")
    stack.script("site", "my_shop", "shop.example.org")
    vhost = root / "docker/nginx/conf.d/my_shop.conf"
    stack.script("up")

    api = f"http://127.0.0.1:{api_port}"
    soon("the api is up", lambda: request(f"{api}/health")[0] == 200)
    soon("the bot makes its topics", lambda: len(telegram.state()["made"]) == 3)
    log = {"level": "ERROR", "message": "one"}
    expect(request(f"{api}/notify/log", log, X_Notify_Token="wrong" * 8)[0] == 401, "a wrong token is refused")
    expect(request(f"{api}/notify/log", log)[0] == 401, "without a token too")
    expect(not telegram.sent("Logs"), "and nothing came to Telegram")

    # From another container of the network, as a project does, with curl
    script = (root / "api/examples/notify.sh").read_text(encoding="utf-8")
    image = ["--rm", "-i", "--network", NAME, "--env-file", str(shop), "nginx:1.30.9-alpine"]
    code, out = run("docker", "run", *image, "sh", "-s", "ERROR", 'It "broke"', stdin=script)
    expect(code == 0, f"notify.sh in a container {out if code else ''}")
    logs = telegram.sent("Logs")
    expect(len(logs) == 1 and "my_shop" in logs[0]["text"] and "broke" in logs[0]["text"], "the log is in its topic")
    expect(logs and int(logs[0]["chat_id"]) == OWNER, "and it went to the owner")

    def notify(*args: str) -> tuple[int, str]:
        return run(sys.executable, str(root / "api/examples/notify.py"), "--env", str(host), *args)

    code, out = notify("backup", "ok", "done in 4 min", "--details", "databases: 3")
    expect(code == 0 and "databases: 3" in telegram.sent("Backups")[0]["text"], f"the backup is in its topic {out}")
    expect(notify("claude", "hello")[0] == 1, "a source of backups may not write to Claude")
    manage("add-source", "claude", "--kind", "claude", "--on-host", "--env", str(host), "--new-token")
    form = {"contact": "@somebody", "task": "a new site"}
    expect(request(f"{api}/notify/lead/my_shop", form)[0] == 404, "leads are off")
    manage("leads", "on", "my_shop")
    stack.script("up")
    soon("the api is up again", lambda: request(f"{api}/health")[0] == 200)
    code, out = notify("claude", "the report", "--file", str(root / "README.md"))
    sent = [call["method"] for call in telegram.sent("Claude")]
    expect(code == 0 and sent == ["sendMessage", "sendDocument"], f"a text and a file are in Claude {out}")
    vhost.write_text(
        vhost.read_text(encoding="utf-8").replace("    location / {", lead_vhost + "    location / {"), encoding="utf-8"
    )
    code, out = stack.compose("exec", "-T", "nginx", "nginx", "-s", "reload")
    expect(code == 0, f"nginx takes the settings from docs/notifications.md {out if code else ''}")
    site = f"http://{ports['HTTP_PORT']}/api/lead"
    soon("a lead from the site is taken", lambda: request(site, form, Host="shop.example.org")[0] == 200, 20)
    expect("a new site" in (telegram.sent("Leads") or [{"text": ""}])[0]["text"], "and it is in its topic")
    expect(len(telegram.state()["made"]) == 4, "after a restart the topics are the same")

    def told(name: str, words: str):
        return lambda: any(name in call["text"] and words in call["text"] for call in telegram.sent("Logs"))

    stack.compose("stop", "redis")
    soon("the monitor tells about a stopped service", told("redis", "does not answer"))
    stack.compose("start", "redis")
    soon("and that it is back", told("redis", "answers again"))
    stack.compose("stop", "service_bot")
    soon("the monitor tells about the bot itself", told("service_bot", "does not answer"))
    code = request(f"{api}/notify/log", log, X_Notify_Token=stack.values(shop)["NOTIFY_TOKEN"])[0]
    expect(code == 502, "the api says that the bot did not deliver")
    stack.compose("start", "service_bot")
    soon("and that the bot is back", told("service_bot", "answers again"))

    telegram.state(topics=False)
    logger = {"level": "CRITICAL", "message": "without topics"}
    request(f"{api}/notify/log", logger, X_Notify_Token=stack.values(shop)["NOTIFY_TOKEN"])
    texts = [call["text"] for call in telegram.sent(None)]
    expect(any("without topics" in text for text in texts), "topics are off: the message comes anyway")
    expect(any("BotFather" in text for text in texts), "and the bot says what to turn on")

    for service in ("api", "service_bot", "service_bot_monitor"):
        user = stack.compose("exec", "-T", service, "id", "-u")[1].strip()
        expect(user.isdecimal() and user != "0", f"{service} does not run as root")
    out = stack.compose("logs", "--no-color")[1]
    values = [stack.values(path) for path in (bot_env, shop, host)]
    secrets = [TOKEN, values[0]["SERVICE_BOT_INTERNAL_TOKEN"], values[1]["NOTIFY_TOKEN"], values[2]["NOTIFY_TOKEN"]]
    expect("The bot is started" in out and not any(secret in out for secret in secrets), "no secrets in the logs")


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
            if live_stack.problems:
                print(stack.compose("logs", "--tail", "30", "api", "service_bot", "service_bot_monitor")[1][-6000:])
        except (RuntimeError, OSError) as problem:
            expect(False, str(problem))
            print(stack.compose("logs", "--tail", "30")[1][-6000:])
        finally:
            run("docker", "rm", "-f", FAKE)
            remove(stack)
    print(f"{'FAIL' if live_stack.problems else 'OK'}: notifications from a clean copy, {NAME}")
    return 1 if live_stack.problems else 0


if __name__ == "__main__":
    sys.exit(main())
