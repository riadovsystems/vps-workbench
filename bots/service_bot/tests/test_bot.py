"""The bot as a whole: updates from Telegram, requests from the api, and no secrets in the log."""

from __future__ import annotations

import http.client
import io
import json
import logging
import sys
import threading

import pytest
from conftest import OWNER, wait_for
from fake_telegram import TOKEN
from telebot import apihelper

from bot import config, handlers, logs, server
from bot.main import with_pulse
from bot.topics import LOGS

INTERNAL = "i" * 64


@pytest.fixture
def polling(telegram, bot, delivery):
    handlers.register(bot, delivery, OWNER)
    thread = threading.Thread(target=bot.infinity_polling, kwargs={"timeout": 5, "long_polling_timeout": 1})
    thread.start()
    yield bot
    bot.stop_polling()
    thread.join(10)


def test_start_makes_the_topics(telegram, polling):
    telegram.says("/start")
    answer = wait_for(lambda: telegram.sent(None))[0]
    assert list(telegram.made.values()) == ["Logs", "Backups", "Claude"]
    assert "Logs: topic is ready" in answer["text"]


def test_strangers_and_groups_get_silence(telegram, polling):
    telegram.says("/start", user=555)
    telegram.says("/menu", user=555)
    telegram.presses("refresh:logs", user=555)
    telegram.says("/start", chat="group")
    telegram.says("/menu")
    wait_for(telegram.sent)
    assert len(telegram.sent()) == 1 and not telegram.made
    assert telegram.sent()[0]["chat_id"] == str(OWNER)


def test_menu_and_refresh(telegram, polling, delivery, router, store):
    delivery.log(logs.LogEvent("shop", "ERROR", "one"))
    telegram.says("/menu", message_thread_id=store.get(OWNER, LOGS), is_topic_message=True)
    menu = wait_for(lambda: telegram.sent("Logs")[1:])[0]
    assert "shop: 1, last at" in menu["text"] and "refresh:logs" in menu["reply_markup"]
    telegram.presses("refresh:logs")
    wait_for(lambda: [call for call in telegram.calls if call["method"] == "editMessageText"])
    telegram.says("/menu", message_thread_id=router.ensure("claude"), is_topic_message=True)
    assert "no menu" in wait_for(lambda: telegram.sent("Claude"))[0]["text"]


def test_ids_of_custom_emoji(telegram, polling):
    entity = {"type": "custom_emoji", "offset": 0, "length": 2, "custom_emoji_id": "4242"}
    telegram.says("🙂", entities=[entity, entity])
    assert wait_for(telegram.sent)[0]["text"].count("4242") == 1


class Api:
    def __init__(self, port: int) -> None:
        self.port = port

    def __call__(self, path: str, body: object, token: str = INTERNAL, method: str = "POST") -> tuple[int, dict]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        connection.request(method, path, data, {"X-Internal-Token": token})
        answer = connection.getresponse()
        result = answer.status, json.loads(answer.read())
        connection.close()
        return result


@pytest.fixture
def pulse():
    return server.Pulse()


@pytest.fixture
def api(delivery, pulse):
    running = server.start(delivery, INTERNAL, pulse, 0, "127.0.0.1")
    yield Api(running.server_port)
    running.shutdown()
    running.server_close()


def test_events_go_to_their_topics(telegram, api):
    log = {"source": "shop", "level": "ERROR", "message": "one", "details": "я" * 20000}
    assert api("/internal/log", log) == (200, {"ok": True, "delivered": True, "suppressed": False})
    assert api("/internal/log", log)[1]["suppressed"]
    assert api("/internal/backup", {"source": "backup", "status": "ok", "message": "done"})[0] == 200
    assert api("/internal/lead", {"source": "shop", "contact": "@me", "task": "a site"})[0] == 200
    assert api("/internal/claude", {"text": "hello"})[1]["message_ids"]
    assert api("/internal/claude/file?name=a.pdf&caption=%D1%8F", b"data")[0] == 200
    assert [len(telegram.sent(topic)) for topic in ("Logs", "Backups", "Leads", "Claude")] == [1, 1, 1, 2]


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/internal/log", {"source": "a", "level": "INFO", "message": "b"}),
        ("/internal/log", {"source": "a", "level": "ERROR", "message": " "}),
        ("/internal/log", {"source": "a", "level": "ERROR", "message": "b", "more": "c"}),
        ("/internal/log", {"source": "a", "level": "ERROR", "message": "b" * 4001}),
        ("/internal/log", ["a"]),
        ("/internal/log", b"{"),
        ("/internal/log", b""),
        ("/internal/backup", {"source": "a", "status": "fine", "message": "b"}),
        ("/internal/claude", {"text": "a", "reply_to": "x"}),
        ("/internal/claude/file?name=", b"data"),
        ("/internal/claude/file?name=a&format=pdf", b"data"),
    ],
)
def test_a_wrong_request_is_refused(telegram, api, path, body):
    status, answer = api(path, body)
    assert status == 400 and answer["error"]
    assert not telegram.sent()


def test_who_may_ask(telegram, api):
    log = {"source": "a", "level": "ERROR", "message": "b"}
    assert api("/internal/log", log, token="wrong")[0] == 401
    assert api("/internal/log", log, token="")[0] == 401
    assert api("/internal/none", log)[0] == 404
    telegram.refuse = {"sendMessage": [403, "Forbidden: bot was blocked by the user"]}
    assert api("/internal/log", log) == (502, {"ok": False, "error": "telegram"})


def test_health_is_about_hearing_telegram(telegram, api, bot, pulse):
    with_pulse(bot, pulse)
    assert api("/health", b"", method="GET")[0] == 503
    bot.get_updates()
    assert api("/health", b"", method="GET")[0] == 200


@pytest.fixture
def log_as_it_was():
    kept = {name: logging.getLogger(name).handlers[:] for name in (None, "TeleBot", "service_bot")}
    hooks = sys.excepthook, threading.excepthook
    yield
    sys.excepthook, threading.excepthook = hooks
    for name, handlers_ in kept.items():
        logging.getLogger(name).handlers = handlers_


def test_the_token_does_not_get_into_the_log(bot, log_as_it_was, monkeypatch):
    """The library puts the address with the token into the text of a network error."""
    output, sent = io.StringIO(), []
    monkeypatch.setattr(sys, "stdout", output)
    logs.setup((TOKEN, INTERNAL), "INFO", sent.append)
    monkeypatch.setattr(apihelper, "API_URL", "http://127.0.0.1:9/bot{0}/{1}")
    app = logging.getLogger("service_bot.test")
    try:
        bot.get_me()
    except Exception as error:
        assert TOKEN in str(error), "the library has changed, look at what this test is for"
        app.exception("Failed: %s", error)
        logging.getLogger("TeleBot").error("polling: %s", error)
        logging.getLogger("urllib3").warning("%s", str(error).replace(":", "%3A"))

    def fails():
        bot.get_me()

    thread = threading.Thread(target=fails)
    thread.start()
    thread.join()
    wait_for(lambda: len(sent) == 2)
    text = output.getvalue() + repr(sent)
    assert "Traceback" in text and "polling" in text and "Stopped by an error" in text
    for secret in (TOKEN, TOKEN.replace(":", "%3A"), INTERNAL):
        assert secret not in text


def test_settings():
    good = {"SERVICE_BOT_TOKEN": TOKEN, "SERVICE_BOT_OWNER_ID": "777", "SERVICE_BOT_INTERNAL_TOKEN": INTERNAL}
    loaded = config.load(good)
    assert loaded.owner_id == 777 and loaded.telegram_url == "https://api.telegram.org"
    assert TOKEN not in repr(loaded) and INTERNAL not in repr(loaded)
    for wrong in (
        {"SERVICE_BOT_TOKEN": "secret-value"},
        {"SERVICE_BOT_OWNER_ID": "-100"},
        {"SERVICE_BOT_INTERNAL_TOKEN": "secret-value"},
        {"SERVICE_BOT_LANGUAGE": "xx"},
    ):
        with pytest.raises(config.ConfigError, match="manage.py setup") as problem:
            config.load(good | wrong)
        assert next(iter(wrong)) in str(problem.value) and "secret-value" not in str(problem.value)
