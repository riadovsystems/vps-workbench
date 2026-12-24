"""A small Telegram for tests: the methods that the service bot calls, over real HTTP. No message leaves the computer.

    python fake_telegram.py 8081        # as a separate program, for tests/live_notifications.py

The test looks and decides through the state: GET /state returns what was sent, POST /state changes the behaviour:
`topics` (does the chat have topics), `deleted` (ids of topics that are gone), `refuse` ({method: [status, reason]}),
`updates` (messages from people, waiting for getUpdates).
"""

from __future__ import annotations

import json
import re
import sys
import threading
import time
from email import message_from_bytes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl

TOKEN = "123456:" + "x" * 35  # does not look like a real one, so that scanners stay calm
FLAGS = (
    "can_join_groups can_read_all_group_messages supports_guest_queries supports_inline_queries "
    "needs_inline_query_location can_connect_to_business has_main_web_app allows_users_to_create_topics "
    "has_topic_sidebar can_manage_bots supports_join_request_queries can_communicate_with_bots"
).split()
ICONS = {"💻": "101", "📁": "102", "🤖": "103", "💬": "104"}


class Refuse(Exception):
    def __init__(self, status: int, reason: str, **parameters: object) -> None:
        self.status, self.reason, self.parameters = status, reason, parameters


class Telegram:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.topics = True
        self.deleted: list[int] = []
        self.refuse: dict[str, list] = {}
        self.updates: list[dict] = []
        self.calls: list[dict] = []
        self.made: dict[int, str] = {}  # id of a topic: its name
        self.last_id = 1000

    def state(self) -> dict:
        with self.lock:
            return {"calls": self.calls, "made": self.made, "topics": self.topics}

    def change(self, change: dict) -> None:
        with self.lock:
            for name, value in change.items():
                setattr(self, name, value)

    def sent(self, topic: str | None = "any") -> list[dict]:
        """Messages, or only the ones in a topic; None is the chat outside of topics."""
        messages = [call for call in list(self.calls) if call["method"].startswith("send")]
        if topic == "any":
            return messages
        return [call for call in messages if self.made.get(int(call.get("message_thread_id") or 0)) == topic]

    def call(self, method: str, params: dict) -> object:
        if method in self.refuse:
            status, reason, *more = self.refuse[method]
            raise Refuse(status, reason, **(more[0] if more else {}))
        if method == "getUpdates":
            return self._updates(int(params.get("offset") or 0), min(float(params.get("timeout") or 0), 1))
        with self.lock:
            if method == "getMe":
                bot = {"id": 123456, "is_bot": True, "first_name": "Test", "username": "test_bot"}
                return bot | dict.fromkeys(FLAGS, False) | {"has_topics_enabled": self.topics}
            if method == "setMySettings":
                self.topics = bool(params["has_topics_enabled"])
                return True
            if method == "getForumTopicIconStickers":
                sticker = {"file_id": "f", "file_unique_id": "u", "type": "custom_emoji", "width": 1, "height": 1}
                sticker |= {"is_animated": False, "is_video": False}
                return [sticker | {"emoji": emoji, "custom_emoji_id": icon} for emoji, icon in ICONS.items()]
            if method == "createForumTopic":
                return self._topic(params)
            if method.startswith("send") or method == "editMessageText":
                return self._message(method, params)
            self.calls.append({"method": method, **params})
            return True

    def _topic(self, params: dict) -> dict:
        icon = params.get("icon_custom_emoji_id")
        if not self.topics:
            raise Refuse(400, "Bad Request: the chat is not a forum")
        if icon and icon not in ICONS.values():
            raise Refuse(400, "Bad Request: PREMIUM_ACCOUNT_REQUIRED")
        self.last_id += 1
        self.made[self.last_id] = params["name"]
        self.calls.append({"method": "createForumTopic", **params})
        topic = {"message_thread_id": self.last_id, "name": params["name"], "icon_color": 7322096}
        return topic | ({"icon_custom_emoji_id": icon} if icon else {})

    def _message(self, method: str, params: dict) -> dict:
        thread = int(params.get("message_thread_id") or 0)
        if thread and (thread in self.deleted or thread not in self.made or not self.topics):
            raise Refuse(400, "Bad Request: message thread not found")
        if params.get("parse_mode") == "HTML" and "<broken" in params.get("text", "") + params.get("caption", ""):
            raise Refuse(400, "Bad Request: can't parse entities: unsupported start tag")
        if len(params.get("text", "").encode("utf-16-le")) // 2 > 4096 + len(re.findall("<[^>]+>|&", str(params))) * 40:
            raise Refuse(400, "Bad Request: message is too long")
        self.last_id += 1
        self.calls.append({"method": method, "message_id": self.last_id, **params})
        chat = {"id": int(params["chat_id"]), "type": "private"}
        return {"message_id": self.last_id, "date": 0, "chat": chat, "text": params.get("text", "")}

    def _updates(self, offset: int, wait: float) -> list[dict]:
        until = time.monotonic() + wait
        while True:
            with self.lock:
                self.updates = [update for update in self.updates if update["update_id"] >= offset]
                if self.updates or time.monotonic() >= until:
                    return list(self.updates)
            time.sleep(0.02)

    def says(self, text: str, user: int = 777, *, chat: str = "private", **more: object) -> None:
        """A person writes to the bot."""
        self.last_id += 1
        person = {"id": user, "is_bot": False, "first_name": "Somebody"}
        message = {
            "message_id": self.last_id,
            "date": 0,
            "from": person,
            "chat": {"id": user, "type": chat},
            "text": text,
        }
        if text.startswith("/"):
            more.setdefault("entities", [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}])
        with self.lock:
            self.updates.append({"update_id": self.last_id, "message": message | more})

    def presses(self, data: str, user: int = 777) -> None:
        self.last_id += 1
        person = {"id": user, "is_bot": False, "first_name": "Somebody"}
        message = {"message_id": 5, "date": 1, "chat": {"id": user, "type": "private"}, "text": "menu"}
        call = {"id": "1", "from": person, "chat_instance": "1", "data": data, "message": message}
        with self.lock:
            self.updates.append({"update_id": self.last_id, "callback_query": call})


def parameters(headers, body: bytes, query: str) -> dict:
    kind = headers.get("Content-Type", "")
    params = dict(parse_qsl(query))
    if kind.startswith("application/json"):
        return params | json.loads(body or b"{}")
    if not kind.startswith("multipart/"):
        return params | dict(parse_qsl(body.decode()))
    for part in message_from_bytes(f"Content-Type: {kind}\r\n\r\n".encode() + body).walk():
        name = part.get_param("name", header="content-disposition")
        if name and part.get_filename():
            params |= {"file": part.get_filename(), "size": len(part.get_payload(decode=True))}
        elif name:
            params[name] = part.get_payload(decode=True).decode("utf-8")
    return params


def serve(telegram: Telegram, port: int = 0, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _answer(self, status: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            self._handle()

        def do_POST(self) -> None:
            self._handle()

        def _handle(self) -> None:
            path, _, query = self.path.partition("?")
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if path == "/state":
                if body:
                    telegram.change(json.loads(body))
                return self._answer(200, telegram.state())
            _, bot, method = path.split("/", 2)
            if bot != f"bot{TOKEN}":
                return self._answer(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
            try:
                result = telegram.call(method, parameters(self.headers, body, query))
            except Refuse as no:
                answer = {"ok": False, "error_code": no.status, "description": no.reason, "parameters": no.parameters}
                return self._answer(no.status, answer)
            return self._answer(200, {"ok": True, "result": result})

        def log_message(self, *_args: object) -> None:
            pass

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    return server


if __name__ == "__main__":
    serve(Telegram(), int(sys.argv[1]), "0.0.0.0")  # noqa: S104  # inside a container of the test
    threading.Event().wait()
