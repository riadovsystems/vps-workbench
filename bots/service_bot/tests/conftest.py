from __future__ import annotations

import time
from pathlib import Path

import pytest
from fake_telegram import TOKEN, Telegram, serve
from telebot import TeleBot, apihelper

from bot import texts
from bot.delivery import Delivery
from bot.topics import TopicRouter, TopicStore

OWNER = 777


@pytest.fixture(autouse=True)
def english():
    texts.use("en")


@pytest.fixture
def telegram(monkeypatch):
    fake = Telegram()
    server = serve(fake)
    fake.url = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(apihelper, "API_URL", fake.url + "/bot{0}/{1}")
    yield fake
    server.shutdown()
    server.server_close()


@pytest.fixture
def bot(telegram):
    return TeleBot(TOKEN, threaded=False)


@pytest.fixture
def store(tmp_path: Path):
    made = TopicStore(tmp_path / "topics.sqlite3")
    yield made
    made.close()


@pytest.fixture
def router(bot, store):
    return TopicRouter(bot, store, OWNER)


@pytest.fixture
def delivery(router):
    return Delivery(router)


def wait_for(what, seconds: float = 10):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if found := what():
            return found
        time.sleep(0.02)
    raise AssertionError("did not happen in time")
