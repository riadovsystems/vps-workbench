"""Settings from the environment; `bots/service_bot/manage.py` writes them to api/.env.

- NOTIFY_SOURCE_TOKENS: who may send, `my_shop=TOKEN,backup=TOKEN`. The name is what you see in the message.
- NOTIFY_BACKUP_SOURCES, NOTIFY_CLAUDE_SOURCES: which of them may write to the topics "Backups" and "Claude".
- NOTIFY_LEAD_SITES: sites whose forms may send leads. Empty: leads are off.
- SERVICE_BOT_INTERNAL_TOKEN: the same as in the .env of the bot. SERVICE_BOT_URL: where the bot is.
"""

from __future__ import annotations

import hmac
import os
import re

NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,39}")


def _names(variable: str) -> set[str]:
    return {name.strip() for name in os.environ.get(variable, "").split(",") if name.strip()}


def source_of(token: str) -> str | None:
    """Whose token it is. A token shorter than 32 characters in the settings does not work."""
    found = None
    for pair in _names("NOTIFY_SOURCE_TOKENS"):
        name, _, known = pair.partition("=")
        if NAME.fullmatch(name) and len(known) >= 32 and hmac.compare_digest(known.encode(), token.encode()):
            found = name
    return found


def backup_sources() -> set[str]:
    return _names("NOTIFY_BACKUP_SOURCES")


def claude_sources() -> set[str]:
    return _names("NOTIFY_CLAUDE_SOURCES")


def lead_sites() -> set[str]:
    return _names("NOTIFY_LEAD_SITES")


def bot_url() -> str:
    return (os.environ.get("SERVICE_BOT_URL", "").strip() or "http://service_bot:8080").rstrip("/")


def internal_token() -> str:
    return os.environ.get("SERVICE_BOT_INTERNAL_TOKEN", "").strip()
