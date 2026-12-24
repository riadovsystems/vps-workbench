"""The api with a real HTTP server in place of the bot."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl

import notify
import pytest
import uvicorn
from fastapi.testclient import TestClient

from app.main import app
from app.notify import router

SHOP, BACKUP, AGENT = "s" * 64, "b" * 64, "c" * 64
INTERNAL = "i" * 64
LOG = {"level": "error", "message": "one"}


class Bot:
    def __init__(self) -> None:
        self.got: list[tuple[str, dict]] = []
        self.status = 200
        bot = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                path, _, query = self.path.partition("?")
                assert self.headers["X-Internal-Token"] == INTERNAL
                bot.got.append((path, {**dict(parse_qsl(query)), "size": len(body)} if query else json.loads(body)))
                self.send_response(bot.status)
                self.end_headers()
                answer = {"ok": True, "delivered": True, "suppressed": False, "message_ids": [1]}
                self.wfile.write(json.dumps(answer).encode())

            def log_message(self, *_args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"


@pytest.fixture
def bot(monkeypatch):
    fake = Bot()
    monkeypatch.setenv("SERVICE_BOT_URL", fake.url)
    monkeypatch.setenv("SERVICE_BOT_INTERNAL_TOKEN", INTERNAL)
    monkeypatch.setenv(
        "NOTIFY_SOURCE_TOKENS", f"shop={SHOP}, backup={BACKUP},claude={AGENT},short=abc,Bad Name={'x' * 64}"
    )
    monkeypatch.setenv("NOTIFY_BACKUP_SOURCES", "backup")
    monkeypatch.setenv("NOTIFY_CLAUDE_SOURCES", "claude")
    monkeypatch.setenv("NOTIFY_LEAD_SITES", "")
    for limit in (router.lead_per_address, router.lead_per_site, router.claude_per_source):
        limit._hits.clear()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


client = TestClient(app)


def token(value: str) -> dict[str, str]:
    return {"X-Notify-Token": value}


def test_the_token_says_who_sends(bot):
    answer = client.post("/notify/log", json=LOG, headers=token(SHOP))
    assert answer.json() == {"ok": True, "delivered": True, "suppressed": False}
    assert bot.got == [
        ("/internal/log", {"source": "shop", "level": "ERROR", "message": "one", "module": "", "details": ""})
    ]
    assert client.post("/notify/log", json=LOG, headers={"Authorization": f"Bearer {SHOP}"}).status_code == 200


@pytest.mark.parametrize("headers", [{}, token("wrong"), token("abc"), token("x" * 64), token(""), token("ш".encode())])
def test_a_wrong_token_is_refused(bot, headers):
    for path in ("log", "backup"):
        body = LOG if path == "log" else {"status": "ok", "message": "one"}
        assert client.post(f"/notify/{path}", json=body, headers=headers).status_code == 401
    assert client.post("/notify/claude", data={"text": "one"}, headers=headers).status_code == 401
    assert not bot.got


def test_only_named_sources_write_to_backups_and_claude(bot):
    done = {"status": "OK", "message": "done"}
    assert client.post("/notify/backup", json=done, headers=token(SHOP)).status_code == 403
    assert client.post("/notify/backup", json=done, headers=token(BACKUP)).status_code == 200
    assert client.post("/notify/claude", data={"text": "hi"}, headers=token(BACKUP)).status_code == 403
    assert client.post("/notify/claude", data={"text": "hi"}, headers=token(AGENT)).json()["messages"] == 1
    assert [path for path, _ in bot.got] == ["/internal/backup", "/internal/claude"]
    assert bot.got[0][1]["status"] == "ok"


@pytest.mark.parametrize(
    "body",
    [
        {"level": "INFO", "message": "a"},
        {"level": "ERROR", "message": "  "},
        {"level": "ERROR"},
        {"level": "ERROR", "message": "a", "source": "another"},
        {"level": "ERROR", "message": "a" * 4001},
        {"level": "ERROR", "message": "a", "details": "a" * 20001},
    ],
)
def test_a_wrong_log_is_refused(bot, body):
    assert client.post("/notify/log", json=body, headers=token(SHOP)).status_code == 422
    assert not bot.got


def test_the_bot_does_not_answer(bot, monkeypatch, caplog):
    bot.status = 502
    assert client.post("/notify/log", json=LOG | {"message": "private"}, headers=token(SHOP)).status_code == 502
    monkeypatch.setenv("SERVICE_BOT_URL", "http://127.0.0.1:9")
    assert client.post("/notify/log", json=LOG, headers=token(SHOP)).status_code == 502
    assert "private" not in caplog.text and SHOP not in caplog.text and INTERNAL not in caplog.text
    monkeypatch.setenv("SERVICE_BOT_INTERNAL_TOKEN", "")
    assert client.post("/notify/log", json=LOG, headers=token(SHOP)).status_code == 503


def test_files_for_claude(bot, monkeypatch):
    files = [("file", ("a.pdf", b"12345")), ("file", ("ї.png", b"1"))]
    answer = client.post(
        "/notify/claude",
        data={"text": "two", "caption": ["first"], "as_document": "true"},
        files=files,
        headers=token(AGENT),
    )
    assert answer.json() == {"ok": True, "delivered": True, "messages": 3}
    assert [path for path, _ in bot.got] == ["/internal/claude", "/internal/claude/file", "/internal/claude/file"]
    assert bot.got[1][1] == {"name": "a.pdf", "caption": "first", "format": "text", "as_document": "1", "size": 5}
    assert bot.got[2][1]["name"] == "ї.png"

    bot.got.clear()
    monkeypatch.setattr(router, "FILE_MAX", 4)
    post = lambda **more: client.post("/notify/claude", headers=token(AGENT), **more).status_code  # noqa: E731
    assert post(data={"text": "a"}, files=files) == 413
    assert post(data={"text": " "}) == 422
    assert post(files=[("file", ("empty.txt", b""))]) == 422
    assert post(files=[("file", (f"{n}", b"1")) for n in range(11)]) == 422
    assert post(data={"text": "a", "caption": ["b"]}) == 422
    assert not bot.got, "nothing is sent if something is wrong"
    monkeypatch.setattr(router.claude_per_source, "limit", 0)
    assert post(data={"text": "a"}) == 429


def test_leads_are_off_until_turned_on(bot, monkeypatch):
    form = {"contact": "@me", "task": "a site", "page": "/en/", "new_field": 1}
    assert client.post("/notify/lead/shop", json=form).status_code == 404
    monkeypatch.setenv("NOTIFY_LEAD_SITES", "shop")
    assert client.post("/notify/lead/other", json=form).status_code == 404
    assert client.post("/notify/lead/shop", json=form | {"page": "https://bad.example.com"}).status_code == 422
    visitor = {"X-Real-IP": "127.0.0.2"}
    codes = [client.post("/notify/lead/shop", json=form, headers=visitor).status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]
    assert client.post("/notify/lead/shop", json=form, headers={"X-Real-IP": "127.0.0.3"}).status_code == 200
    assert bot.got[0] == (
        "/internal/lead",
        {"source": "shop", "contact": "@me", "task": "a site", "name": "", "lang": "", "page": "/en/"},
    )


def test_rate_limit_forgets():
    now = [0.0]
    limit = router.RateLimit(2, 10, clock=lambda: now[0])
    assert [limit.allow("a") for _ in range(3)] == [True, True, False]
    now[0] = 11
    assert limit.allow("b") and "a" not in limit._hits


def test_health_and_no_documentation():
    assert client.get("/health").json() == {"ok": True}
    assert {client.get(path).status_code for path in ("/docs", "/redoc", "/openapi.json")} == {404}


# === The examples, against the api on a real port ===


@pytest.fixture
def address(bot, monkeypatch):
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error"))
    thread = threading.Thread(target=server.run)
    thread.start()
    while not server.started:
        pass
    url = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    monkeypatch.setenv("NOTIFY_URL", url)
    monkeypatch.setenv("NOTIFY_TOKEN", SHOP)
    yield url
    server.should_exit = True
    thread.join()


def test_python_example(bot, address, monkeypatch, tmp_path):
    notify.send("log", level="ERROR", message="a" * 9000, details="b" * 30000)
    assert len(bot.got[0][1]["message"]) == 4000
    logger = logging.getLogger("example")
    handler = notify.Handler()
    logger.addHandler(handler)
    logger.warning("not sent")
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        logger.exception("failed")
    logger.removeHandler(handler)
    while len(bot.got) < 2:
        pass
    assert bot.got[1][1]["module"] == "example" and "boom" in bot.got[1][1]["details"]
    monkeypatch.setenv("NOTIFY_TOKEN", "wrong")
    with pytest.raises(notify.NotSent, match="401"):
        notify.send("log", level="ERROR", message="a")
    monkeypatch.setenv("NOTIFY_URL", "http://127.0.0.1:9")
    with pytest.raises(notify.NotSent, match="not available"):
        notify.send("log", level="ERROR", message="a")


def run(*args: str, stdin: str = "") -> subprocess.CompletedProcess:
    script = Path(notify.__file__)
    env = {name: value for name, value in os.environ.items() if not name.startswith("NOTIFY_")}
    return subprocess.run([sys.executable, script, *args], input=stdin, capture_output=True, encoding="utf-8", env=env)


def test_command_line_example(bot, address, tmp_path):
    env, report = tmp_path / ".env", tmp_path / "report.txt"
    report.write_text("data", encoding="utf-8")
    env.write_text(f"OTHER=1\nNOTIFY_URL={address}\nNOTIFY_TOKEN={BACKUP}\n", encoding="utf-8")
    done = run("--env", str(env), "backup", "ok", "done", "--details", "-", stdin="3 databases")
    assert done.returncode == 0, done.stderr
    assert bot.got == [
        ("/internal/backup", {"source": "backup", "status": "ok", "message": "done", "details": "3 databases"})
    ]
    refused = run("--env", str(env), "claude", "hi")
    assert refused.returncode == 1 and "403" in refused.stderr and BACKUP not in refused.stderr
    env.write_text(f"NOTIFY_URL={address}\nNOTIFY_TOKEN={AGENT}\n", encoding="utf-8")
    done = run("--env", str(env), "claude", "привіт", "--file", str(report))
    assert done.returncode == 0, done.stderr
    assert bot.got[1][1]["text"] == "привіт" and bot.got[2][1]["name"] == "report.txt" and bot.got[2][1]["size"] == 4
    assert run("log", "ERROR", "no settings").returncode == 1


@pytest.mark.skipif(os.name != "posix", reason="needs sh and curl")
def test_curl_example(bot, address):
    script = Path(notify.__file__).with_name("notify.sh")
    subprocess.run(["sh", script, "ERROR", 'a "quote" \\ and\na line'], check=True)
    assert bot.got[0][1]["message"] == 'a "quote" \\ and a line'
