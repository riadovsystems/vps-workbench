"""Topics in the private chat with the owner. The bot makes a topic when it is needed and remembers its id in SQLite.

- A topic was deleted: Telegram refuses the message, the bot makes a new topic and sends again.
- Topics are off in the chat: messages go without a topic, the owner is told once what to turn on, and the bot tries
  again every few minutes. No message is lost because of a topic.
- An icon is refused: the topic is made without it.

Two processes use the same file, the bot and the monitor. `TopicStore.claim` lets only one of them make a topic.
"""

from __future__ import annotations

import io
import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path

from telebot.apihelper import ApiTelegramException
from telebot.types import InputFile, LinkPreviewOptions, ReplyParameters

from bot.emojis import TOPIC_ICONS
from bot.texts import t

logger = logging.getLogger("service_bot.topics")

LOGS, BACKUPS, CLAUDE, LEADS = "logs", "backups", "claude", "leads"
# These exist from the start. "Leads" appears with the first lead: they are off until you turn them on in the api.
AT_START = (LOGS, BACKUPS, CLAUDE)

TOPIC_GONE = ("thread not found", "topic_deleted", "topic_closed", "topic not found", "topic_id_invalid")
ICON_REFUSED = ("icon", "emoji", "premium", "sticker")
TRY_AGAIN_SECONDS = 300
MAX_RETRY_AFTER = 20  # the api waits for the answer too
UPLOAD_TIMEOUT = 120


class TopicsOff(Exception):
    """Telegram does not make a topic in this chat."""


def says(error: Exception, *parts: str) -> bool:
    text = str(getattr(error, "description", "")).lower()
    return isinstance(error, ApiTelegramException) and any(part in text for part in parts)


class TopicStore:
    def __init__(self, path: Path, wait: float = 30) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, timeout=wait, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS topics (chat_id INTEGER, topic TEXT, thread_id INTEGER NOT NULL,"
                " PRIMARY KEY (chat_id, topic))"
            )

    def _read(self, chat_id: int, topic: str) -> int | None:
        query = "SELECT thread_id FROM topics WHERE chat_id = ? AND topic = ?"
        row = self._db.execute(query, (chat_id, topic)).fetchone()
        return row[0] if row else None

    def get(self, chat_id: int, topic: str) -> int | None:
        with self._lock:
            return self._read(chat_id, topic)

    def find(self, chat_id: int, thread_id: int | None) -> str | None:
        """Which topic has this id."""
        query = "SELECT topic FROM topics WHERE chat_id = ? AND thread_id = ?"
        with self._lock:
            row = self._db.execute(query, (chat_id, thread_id)).fetchone()
        return row[0] if row else None

    def claim(self, chat_id: int, topic: str, gone: int | None, create: Callable[[], int]) -> int:
        """The id of the topic; if there is none, or it is the one that is `gone`, the id that `create` returns.

        The transaction lasts until the topic is made: the other process waits and then sees the new id.
        """
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                thread_id = self._read(chat_id, topic)
                if thread_id is None or thread_id == gone:
                    thread_id = create()
                    self._db.execute("REPLACE INTO topics VALUES (?, ?, ?)", (chat_id, topic, thread_id))
            except BaseException:
                self._db.rollback()
                raise
            self._db.commit()
        return thread_id

    def close(self) -> None:
        self._db.close()


class TopicRouter:
    """Sends messages to the topics of one chat, one at a time."""

    def __init__(self, bot, store: TopicStore, chat_id: int, *, tell_owner: bool = True) -> None:
        self.bot, self.saved, self.chat_id = bot, store, chat_id
        self._tell_owner = tell_owner  # only one of the two processes explains that topics are off
        self._told = False
        self._off_until = 0.0
        self._lock = threading.Lock()

    def ensure(self, topic: str) -> int | None:
        """The id of the topic, or None if topics are off."""
        with self._lock:
            return self._thread(topic)

    def try_now(self) -> None:
        """Do not wait until the next attempt: the owner may have just turned topics on."""
        self._off_until = 0.0

    def send(self, topic: str, text: str, *, html: bool = True, reply_to: int | None = None) -> int:
        """The id of the message. If Telegram does not take it, an error."""
        with self._lock:
            return self._to_topic(topic, lambda thread_id: self._message(thread_id, text, html, reply_to))

    def send_file(
        self, topic: str, kind: str, data: bytes, name: str, *, caption: str = "", html: bool = False, **more: object
    ) -> int:
        """`kind` is photo, audio, voice, video or document. The upload does not hold the lock: logs do not wait."""

        def upload(thread_id: int | None) -> int:
            sent = getattr(self.bot, f"send_{kind}")(
                self.chat_id,
                InputFile(io.BytesIO(data), file_name=name),
                caption=caption or None,
                parse_mode="HTML" if html else None,
                message_thread_id=thread_id,
                timeout=UPLOAD_TIMEOUT,
                **more,
            )
            return sent.message_id

        return self._to_topic(topic, lambda thread_id: _patiently(lambda: upload(thread_id)), self._lock)

    def _to_topic(self, topic: str, send: Callable[[int | None], int], lock: threading.Lock | None = None) -> int:
        """`lock` is given when the caller does not hold it: then it is taken only to look for the topic."""

        def thread(gone: int | None = None) -> int | None:
            if lock is None:
                return self._thread(topic, gone)
            with lock:
                return self._thread(topic, gone)

        thread_id = thread()
        try:
            return send(thread_id)
        except ApiTelegramException as error:
            if thread_id is None or not says(error, *TOPIC_GONE):
                raise
        logger.info("The topic %s is not there any more, making a new one", topic)
        return send(thread(gone=thread_id))

    def _message(self, thread_id: int | None, text: str, html: bool, reply_to: int | None = None) -> int:
        reply = ReplyParameters(message_id=reply_to, allow_sending_without_reply=True) if reply_to else None
        sent = _patiently(
            lambda: self.bot.send_message(
                self.chat_id,
                text,
                parse_mode="HTML" if html else None,
                message_thread_id=thread_id,
                reply_parameters=reply,
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )
        )
        return sent.message_id

    def _thread(self, topic: str, gone: int | None = None) -> int | None:
        known = self.saved.get(self.chat_id, topic)
        if known is not None and known != gone:
            return known
        if time.monotonic() < self._off_until:
            return None
        try:
            thread_id = self.saved.claim(self.chat_id, topic, gone, lambda: self._create(topic))
        except TopicsOff:
            self._off_until = time.monotonic() + TRY_AGAIN_SECONDS
            self._explain()
            return None
        self._told = False
        return thread_id

    def _explain(self) -> None:
        if self._told or not self._tell_owner:
            return
        try:
            self._message(None, t("topics.off"), html=False)
            self._told = True
        except Exception as error:
            logger.info("Could not explain that topics are off: %s", type(error).__name__)

    def _create(self, topic: str) -> int:
        name = t(f"topic.{topic}")
        icon = self._icon(TOPIC_ICONS.get(topic, ""))
        for icon_id in (icon, None) if icon else (None,):
            try:
                made = _patiently(
                    lambda icon_id=icon_id: self.bot.create_forum_topic(
                        self.chat_id, name, icon_custom_emoji_id=icon_id
                    )
                )
            except ApiTelegramException as error:
                if icon_id and says(error, *ICON_REFUSED):
                    logger.info("Telegram does not take the icon of the topic %s", topic)
                    continue
                if error.error_code != 400:
                    raise
                logger.info("Topics are off: %s", error.description)
                raise TopicsOff from None
            logger.info("The topic %s is made", topic)
            return made.message_thread_id
        raise AssertionError("unreachable")

    def _icon(self, wanted: str) -> str | None:
        """The id of the icon: the bot can use only the ones from the free set, or a custom one if it is allowed."""
        if not wanted or wanted.isdecimal():
            return wanted or None
        plain = wanted.replace("\ufe0f", "")
        try:
            for icon in self.bot.get_forum_topic_icon_stickers():
                # The library gives dictionaries here, though it promises objects
                sticker = icon if isinstance(icon, dict) else vars(icon)
                if (sticker.get("emoji") or "").replace("\ufe0f", "") == plain:
                    return sticker["custom_emoji_id"]
        except Exception as error:
            logger.info("No free icons: %s", type(error).__name__)
        return None


def _patiently[T](attempt: Callable[[], T]) -> T:
    """Telegram asks to wait when there are too many messages: wait once, but not for long."""
    try:
        return attempt()
    except ApiTelegramException as error:
        seconds = ((error.result_json or {}).get("parameters") or {}).get("retry_after", 1)
        if error.error_code != 429 or seconds > MAX_RETRY_AFTER:
            raise
        time.sleep(seconds)
    return attempt()
