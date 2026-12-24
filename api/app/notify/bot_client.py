"""Hands an event over to the bot. Only the bot knows the token of Telegram and the chat of the owner."""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request
from urllib.parse import urlencode

from app.notify import settings

TIMEOUT = 45  # the bot may wait up to 20 seconds when Telegram asks to slow down
UPLOAD_TIMEOUT = 150


class BotUnavailable(Exception):
    """The bot or Telegram did not take the message."""


def post(path: str, payload: dict[str, str]) -> dict:
    return _send(path, json.dumps(payload).encode(), "application/json", TIMEOUT)


def post_file(path: str, about: dict[str, str], data: bytes) -> dict:
    return _send(f"{path}?{urlencode(about)}", data, "application/octet-stream", UPLOAD_TIMEOUT)


def _send(path: str, data: bytes, kind: str, timeout: float) -> dict:
    headers = {"Content-Type": kind, "X-Internal-Token": settings.internal_token()}
    request = urllib.request.Request(settings.bot_url() + path, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            return json.loads(answer.read())
    except urllib.error.HTTPError as error:
        raise BotUnavailable(f"the bot answered {error.code}") from None
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise BotUnavailable(type(error).__name__) from None
