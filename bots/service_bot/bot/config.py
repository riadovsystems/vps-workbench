"""Settings from the environment. `manage.py setup` writes them to `.env`, Compose passes them to the container."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from bot.texts import LANGUAGES

ROOT = Path(__file__).resolve().parents[1]
TOKEN = re.compile(r"\d{5,}:[A-Za-z0-9_-]{30,}")
TELEGRAM = "https://api.telegram.org"


class ConfigError(Exception):
    """Names the variable, never its value."""


@dataclass(frozen=True)
class Config:
    token: str = field(repr=False)
    owner_id: int
    internal_token: str = field(repr=False)
    language: str = "en"
    telegram_url: str = TELEGRAM
    db_path: Path = ROOT / "storage/topics.sqlite3"
    port: int = 8080
    log_level: str = "INFO"

    @property
    def secrets(self) -> tuple[str, ...]:
        return self.token, self.internal_token


def load(env: Mapping[str, str] = os.environ) -> Config:
    def get(name: str, default: str = "") -> str:
        return env.get(name, "").strip() or default

    token, owner, internal = get("SERVICE_BOT_TOKEN"), get("SERVICE_BOT_OWNER_ID"), get("SERVICE_BOT_INTERNAL_TOKEN")
    problems = []
    if not TOKEN.fullmatch(token):
        problems.append("SERVICE_BOT_TOKEN is empty or is not a token of @BotFather")
    # The id of a person is positive; groups and channels are negative, and the bot does not work there.
    if not owner.isdecimal() or int(owner) == 0:
        problems.append("SERVICE_BOT_OWNER_ID is empty or is not the id of a person")
    if len(internal) < 32:
        problems.append("SERVICE_BOT_INTERNAL_TOKEN is shorter than 32 characters")
    language = get("SERVICE_BOT_LANGUAGE", "en")
    if language not in LANGUAGES:
        problems.append(f"SERVICE_BOT_LANGUAGE must be one of: {', '.join(LANGUAGES)}")
    if problems:
        raise ConfigError(
            "; ".join(problems) + ". The command `python3 bots/service_bot/manage.py setup` fills in the settings"
        )
    return Config(
        token=token,
        owner_id=int(owner),
        internal_token=internal,
        language=language,
        telegram_url=get("TELEGRAM_API_URL", TELEGRAM).rstrip("/"),
        db_path=Path(get("SERVICE_BOT_DB", str(ROOT / "storage/topics.sqlite3"))),
        log_level=get("LOG_LEVEL", "INFO").upper(),
    )
