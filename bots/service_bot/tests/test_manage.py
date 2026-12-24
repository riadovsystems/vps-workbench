"""manage.py as a person runs it: a separate process, a copy of the stack, a fake Telegram."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fake_telegram import TOKEN

STACK = Path(__file__).resolve().parents[3]
FILES = ("scripts/stack.py", "docker/.env.example", "api/.env.example")


class Copy:
    def __init__(self, root: Path, url: str) -> None:
        self.root = root
        self.env = {**os.environ, "TELEGRAM_API_URL": url, "PYTHONUTF8": "1"}
        for rel in FILES:
            (root / rel).parent.mkdir(parents=True)
            shutil.copy(STACK / rel, root / rel)
        for rel in ("manage.py", ".env.example", "bot"):
            source, target = STACK / "bots/service_bot" / rel, root / "bots/service_bot" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            (shutil.copytree if source.is_dir() else shutil.copy)(source, target)
        (root / "sites/my_shop").mkdir(parents=True)

    def start(self, *args: str) -> subprocess.Popen:
        command = [sys.executable, str(self.root / "bots/service_bot/manage.py"), *args]
        pipes = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT}
        return subprocess.Popen(command, env=self.env, encoding="utf-8", **pipes)

    def run(self, *args: str, stdin: str = "") -> tuple[int, str]:
        process = self.start(*args)
        out, _ = process.communicate(stdin, timeout=60)
        self.no_secrets_in(out)
        return process.returncode, out

    def values(self, rel: str) -> dict[str, str]:
        text = (self.root / rel).read_text(encoding="utf-8")
        return dict(line.split("=", 1) for line in text.splitlines() if re.match(r"[A-Z_]+=", line))

    def no_secrets_in(self, out: str) -> None:
        assert TOKEN not in out and TOKEN.split(":")[1] not in out
        for path in self.root.rglob(".env"):
            for secret in re.findall(r"[0-9a-f]{64}", path.read_text(encoding="utf-8")):
                assert secret not in out


@pytest.fixture
def copy(telegram, tmp_path):
    return Copy(tmp_path / "stack", telegram.url)


def set_up(copy: Copy, telegram, *args: str) -> str:
    process = copy.start("setup", *args)
    process.stdin.write(TOKEN + "\n")
    process.stdin.close()
    out = ""
    for line in process.stdout:
        out += line
        if code := re.search(r"\?start=(\w+)", line):
            telegram.says("/start", user=555)  # a stranger who found the bot
            telegram.says(f"/start {code[1]}", user=555, chat="group")
            telegram.says(f"/start {code[1]}", user=777)
    assert process.wait(60) == 0, out
    copy.no_secrets_in(out)
    return out


def test_setup(copy, telegram):
    telegram.topics = False
    out = set_up(copy, telegram)
    assert "@test_bot" in out and telegram.topics, "topics are turned on without a person"
    bot, api = copy.values("bots/service_bot/.env"), copy.values("api/.env")
    assert bot["SERVICE_BOT_TOKEN"] == TOKEN and bot["SERVICE_BOT_OWNER_ID"] == "777"
    assert bot["SERVICE_BOT_INTERNAL_TOKEN"] == api["SERVICE_BOT_INTERNAL_TOKEN"]
    assert re.fullmatch(r"[0-9a-f]{64}", api["SERVICE_BOT_INTERNAL_TOKEN"])
    assert api["NOTIFY_LEAD_SITES"] == "", "leads are off"
    assert telegram.sent()[-1]["chat_id"] == 777
    if os.name == "posix":
        for rel in ("bots/service_bot/.env", "api/.env"):
            assert (copy.root / rel).stat().st_mode & 0o777 == 0o600

    code, out = copy.run("setup")
    assert code == 0 and "nothing changed" in out
    assert copy.values("bots/service_bot/.env") == bot
    assert copy.run("setup", "--language", "uk")[0] == 0
    assert copy.values("bots/service_bot/.env") == bot | {"SERVICE_BOT_LANGUAGE": "uk"}

    (copy.root / "docker/.env").write_text("COMPOSE_PROFILES=mysql\n", encoding="utf-8")
    set_up(copy, telegram, "--new-token")
    assert copy.values("docker/.env")["COMPOSE_PROFILES"] == "mysql,notify"
    assert copy.values("api/.env") == api, "a new bot does not change the tokens of the services"


def test_setup_says_what_is_wrong(copy, telegram):
    code, out = copy.run("setup", stdin="hello\n")
    assert code == 1 and "not a token" in out and "Traceback" not in out
    code, out = copy.run("setup", stdin="123456:" + "y" * 35 + "\n")
    assert code == 1 and "does not know this token" in out and "y" * 35 not in out
    telegram.refuse = {"getUpdates": [409, "Conflict: terminated by other getUpdates request"]}
    code, out = copy.run("setup", stdin=TOKEN + "\n")
    assert code == 1 and "another program" in out
    telegram.refuse = {}
    telegram.topics, telegram.refuse = False, {"setMySettings": [400, "Bad Request"]}
    assert "BotFather" in set_up(copy, telegram), "it does not ask for the token that it already has"

    copy.env["TELEGRAM_API_URL"] = "http://127.0.0.1:9"
    code, out = copy.run("setup", "--new-token", stdin=TOKEN + "\n")
    assert code == 1 and "not available" in out and "Traceback" not in out


def test_sources(copy, telegram):
    code, out = copy.run("add-source", "my_shop", "--env", str(copy.root / "sites/my_shop/.env"))
    assert code == 1 and "manage.py setup" in out
    set_up(copy, telegram)
    shop = copy.root / "sites/my_shop/.env"
    shop.write_text("# mine\nDEBUG=0\n", encoding="utf-8")
    code, out = copy.run("add-source", "my_shop", "--env", str(shop))
    assert code == 0, out
    given = copy.values("sites/my_shop/.env")
    assert given["DEBUG"] == "0" and given["NOTIFY_URL"] == "http://api:8000"
    assert copy.values("api/.env")["NOTIFY_SOURCE_TOKENS"] == f"my_shop={given['NOTIFY_TOKEN']}"

    host = ("add-source", "backup", "--kind", "backup", "--on-host", "--env", str(copy.root / ".env"))
    assert copy.run(*host)[0] == 0
    api = copy.values("api/.env")
    assert copy.values(".env")["NOTIFY_URL"] == "http://127.0.0.1:8010"
    assert api["NOTIFY_BACKUP_SOURCES"] == "backup" and api["NOTIFY_CLAUDE_SOURCES"] == ""
    assert api["NOTIFY_SOURCE_TOKENS"].startswith("my_shop=") and api["NOTIFY_SOURCE_TOKENS"].count("=") == 2

    assert copy.run("add-source", "my_shop", "--env", str(shop))[0] == 1
    assert copy.run("add-source", "other", "--env", str(shop))[0] == 1, "the token of another service stays"
    assert copy.run("add-source", "my_shop", "--env", str(shop), "--new-token")[0] == 0
    assert copy.values("sites/my_shop/.env")["NOTIFY_TOKEN"] != given["NOTIFY_TOKEN"]
    for wrong in ("api/.env", "sites/none/.env", "sites/my_shop/settings.txt"):
        assert copy.run("add-source", "third", "--env", str(copy.root / wrong))[0] == 1
    assert copy.run("sources")[1].splitlines() == ["backup: log, backup", "my_shop: log", "leads: off"]

    assert copy.run("remove-source", "backup")[0] == 0
    api = copy.values("api/.env")
    assert api["NOTIFY_BACKUP_SOURCES"] == "" and "backup" not in api["NOTIFY_SOURCE_TOKENS"]
    assert copy.run("remove-source", "backup")[0] == 1


def test_leads(copy, telegram):
    set_up(copy, telegram)
    assert copy.run("leads", "on")[0] == 1
    copy.run("leads", "on", "my_shop")
    copy.run("leads", "on", "other")
    assert copy.values("api/.env")["NOTIFY_LEAD_SITES"] == "my_shop,other"
    copy.run("leads", "off", "other")
    assert copy.values("api/.env")["NOTIFY_LEAD_SITES"] == "my_shop"
    copy.run("leads", "off")
    assert copy.values("api/.env")["NOTIFY_LEAD_SITES"] == ""
