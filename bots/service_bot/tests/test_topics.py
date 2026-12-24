from __future__ import annotations

import threading
import time

import pytest
from conftest import OWNER
from telebot.apihelper import ApiTelegramException

from bot import emojis, topics
from bot.topics import BACKUPS, CLAUDE, LOGS, TopicRouter, TopicStore


def test_a_topic_is_made_once_with_a_free_icon(telegram, router):
    router.send(LOGS, "one")
    router.send(LOGS, "two")
    made = [call for call in telegram.calls if call["method"] == "createForumTopic"]
    assert [(call["name"], call["icon_custom_emoji_id"]) for call in made] == [("Logs", "101")]
    assert [call["text"] for call in telegram.sent("Logs")] == ["one", "two"]
    assert {call["chat_id"] for call in telegram.sent()} == {str(OWNER)}


def test_a_deleted_topic_is_made_again_and_the_message_is_not_lost(telegram, router, store):
    router.send(LOGS, "one")
    telegram.deleted = [store.get(OWNER, LOGS)]
    router.send(LOGS, "two")
    router.send_file(LOGS, "document", b"data", "a.txt")
    assert len(telegram.made) == 2
    assert [call["method"] for call in telegram.sent("Logs")] == ["sendMessage", "sendMessage", "sendDocument"]
    assert int(telegram.sent()[-1]["message_thread_id"]) == store.get(OWNER, LOGS) != telegram.deleted[0]


def test_a_custom_icon_that_is_refused_does_not_stop_the_topic(telegram, router, monkeypatch):
    monkeypatch.setitem(emojis.TOPIC_ICONS, LOGS, "999")
    router.send(LOGS, "one")
    assert "icon_custom_emoji_id" not in telegram.calls[0]
    assert telegram.sent("Logs")


def test_topics_off_messages_come_anyway_and_the_owner_is_told_once(telegram, router, monkeypatch):
    telegram.topics = False
    router.send(LOGS, "one")
    router.send(BACKUPS, "two")
    texts = [call["text"] for call in telegram.sent(None)]
    assert "BotFather" in texts[0] and texts[1:] == ["one", "two"]

    telegram.topics = True
    router.send(LOGS, "too early to ask again")
    assert not telegram.made
    router.try_now()
    router.send(LOGS, "three")
    assert [call["text"] for call in telegram.sent("Logs")] == ["three"]


def test_topics_turned_off_later(telegram, router):
    router.send(LOGS, "one")
    telegram.topics = False
    router.send(LOGS, "two")
    assert [call["text"] for call in telegram.sent(None)][-1] == "two"


def test_the_monitor_does_not_explain_about_topics(telegram, bot, store):
    telegram.topics = False
    TopicRouter(bot, store, OWNER, tell_owner=False).send(LOGS, "one")
    assert [call["text"] for call in telegram.sent()] == ["one"]


def test_two_processes_make_one_topic(telegram, bot, tmp_path):
    stores = [TopicStore(tmp_path / "same.sqlite3") for _ in range(2)]
    routers = [TopicRouter(bot, store, OWNER) for store in stores]
    threads = [threading.Thread(target=router.send, args=(CLAUDE, "text")) for router in routers * 3]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    for store in stores:
        store.close()
    assert len(telegram.made) == 1 and len(telegram.sent("Claude")) == 6


def test_waits_when_telegram_asks_but_not_for_long(telegram, router, monkeypatch):
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        telegram.refuse = {}

    router.ensure(LOGS)
    monkeypatch.setattr(topics, "time", type("Time", (), {"sleep": sleep, "monotonic": time.monotonic}))
    telegram.refuse = {"sendMessage": [429, "Too Many Requests", {"retry_after": 3}]}
    router.send(LOGS, "one")
    assert slept == [3] and telegram.sent("Logs")
    telegram.refuse = {"sendMessage": [429, "Too Many Requests", {"retry_after": 900}]}
    with pytest.raises(ApiTelegramException):
        router.send(LOGS, "two")
    assert slept == [3]


def test_another_error_is_not_hidden(telegram, router):
    telegram.refuse = {"createForumTopic": [403, "Forbidden: bot was blocked by the user"]}
    with pytest.raises(ApiTelegramException):
        router.send(LOGS, "one")
