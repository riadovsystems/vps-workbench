"""The inner HTTP of the bot. Only the api calls it, with `X-Internal-Token`; the port is not open outside the network.

    GET  /health                  200 while the bot hears Telegram, 503 if it has not for two minutes
    POST /internal/log            {source, level, message, module?, details?}
    POST /internal/backup         {source, status, message, details?}
    POST /internal/lead           {site, contact, task, name?, lang?, page?}
    POST /internal/claude         {text, format?, reply_to?}
    POST /internal/claude/file    ?name=&caption=&format=&as_document=   the body is the file itself

Answers are JSON: 400 is a request the bot does not understand, 502 is Telegram that did not take the message. What is
in a request never gets into the log: a lead is personal data, and a log of a service may have somebody's data in it.
"""

from __future__ import annotations

import hmac
import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl

from bot import claude
from bot.delivery import Delivery
from bot.formats import LEVELS, STATUSES, BackupEvent, Lead, LogEvent

logger = logging.getLogger("service_bot.server")

JSON_MAX = 1024 * 1024
# field: (required, longest)
LOG = {"source": (True, 40), "level": (True, 10), "message": (True, 4000), "module": (False, 120)}
LOG["details"] = (False, 20000)
BACKUP = {"source": (True, 40), "status": (True, 10), "message": (True, 4000), "details": (False, 20000)}
LEAD = {"source": (True, 60), "contact": (True, 200), "task": (True, 4000)}
LEAD |= {"name": (False, 120), "lang": (False, 8), "page": (False, 300)}
TEXT = {"text": (True, claude.TEXT_MAX), "format": (False, 4), "reply_to": (False, 12)}
FILE = {"name": (True, 255), "caption": (False, claude.CAPTION_LIMIT), "format": (False, 4), "as_document": (False, 1)}


class BadRequest(ValueError):
    pass


class Pulse:
    """When the bot last heard from Telegram."""

    def __init__(self, limit: float = 120) -> None:
        self._limit, self._last = limit, float("-inf")

    def beat(self) -> None:
        self._last = time.monotonic()

    def alive(self) -> bool:
        return time.monotonic() - self._last <= self._limit


def fields(payload: object, spec: dict[str, tuple[bool, int]]) -> dict[str, str]:
    if not isinstance(payload, dict) or not all(isinstance(value, str) for value in payload.values()):
        raise BadRequest("an object with strings is expected")
    if unknown := sorted(set(payload) - set(spec)):
        raise BadRequest(f"unknown fields: {', '.join(unknown)}")
    for name, (required, longest) in spec.items():
        value = payload.get(name, "")
        if required and not value.strip():
            raise BadRequest(f"{name} is required")
        if len(value) > longest:
            raise BadRequest(f"{name} is longer than {longest}")
    return {name: value for name, value in payload.items() if value}


def one_of(value: str, allowed: tuple[str, ...], name: str) -> str:
    if value not in allowed:
        raise BadRequest(f"{name} must be one of: {', '.join(allowed)}")
    return value


def make_handler(delivery: Delivery, internal_token: str, pulse: Pulse) -> type[BaseHTTPRequestHandler]:
    router = delivery.router

    def log(data: dict[str, str]) -> dict:
        one_of(data["level"], LEVELS, "level")
        delivered = delivery.log(LogEvent(**data))
        return {"delivered": delivered, "suppressed": not delivered}

    def backup(data: dict[str, str]) -> dict:
        one_of(data["status"], STATUSES, "status")
        return {"delivered": delivery.backup(BackupEvent(**data))}

    def lead(data: dict[str, str]) -> dict:
        return {"delivered": delivery.lead(Lead(**data))}

    def text(data: dict[str, str]) -> dict:
        html = one_of(data.get("format", "text"), ("text", "html"), "format") == "html"
        reply_to = data.get("reply_to", "0")
        if not reply_to.isdecimal():
            raise BadRequest("reply_to must be the id of a message")
        return {"message_ids": claude.send_text(router, data["text"], html=html, reply_to=int(reply_to) or None)}

    def file(data: dict[str, str], body: bytes) -> dict:
        html = one_of(data.get("format", "text"), ("text", "html"), "format") == "html"
        whole = one_of(data.get("as_document", "0"), ("0", "1"), "as_document") == "1"
        caption = data.get("caption", "")
        message_id = claude.send_file(router, body, data["name"], caption=caption, html=html, as_document=whole)
        return {"message_ids": [message_id]}

    routes = {
        "/internal/log": (LOG, log),
        "/internal/backup": (BACKUP, backup),
        "/internal/lead": (LEAD, lead),
        "/internal/claude": (TEXT, text),
    }

    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version = "service_bot", ""
        timeout = 60

        def do_GET(self) -> None:
            if self.path != "/health":
                return self._answer(404, {"ok": False, "error": "not found"})
            alive = pulse.alive()
            return self._answer(200 if alive else 503, {"ok": alive})

        def do_POST(self) -> None:
            path, _, query = self.path.partition("?")
            is_file = path == "/internal/claude/file"
            if not is_file and path not in routes:
                return self._answer(404, {"ok": False, "error": "not found"})
            given = self.headers.get("X-Internal-Token", "")
            if not hmac.compare_digest(given.encode(), internal_token.encode()):
                return self._answer(401, {"ok": False, "error": "unauthorized"})
            try:
                if is_file:
                    data = fields(dict(parse_qsl(query, keep_blank_values=True)), FILE)
                    result = file(data, self._body(claude.FILE_MAX))
                else:
                    spec, act = routes[path]
                    result = act(fields(self._json(), spec))
            except BadRequest as error:
                return self._answer(400, {"ok": False, "error": str(error)})
            except Exception as error:
                logger.warning("%s: Telegram did not take the message: %s", path, type(error).__name__)
                return self._answer(502, {"ok": False, "error": "telegram"})
            return self._answer(200, {"ok": True, **result})

        def _body(self, limit: int) -> bytes:
            length = self.headers.get("Content-Length", "")
            if not length.isdecimal() or not 0 < int(length) <= limit:
                raise BadRequest(f"the body must have from 1 to {limit} bytes")
            return self.rfile.read(int(length))

        def _json(self) -> object:
            try:
                return json.loads(self._body(JSON_MAX))
            except UnicodeDecodeError, json.JSONDecodeError:
                raise BadRequest("the body is not JSON") from None

        def _answer(self, status: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_args: object) -> None:
            """No line for every request."""

    return Handler


def start(delivery: Delivery, internal_token: str, pulse: Pulse, port: int, host: str = "") -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(delivery, internal_token, pulse))
    threading.Thread(target=server.serve_forever, name="http", daemon=True).start()
    return server
