"""How messages look, in the HTML of Telegram. Everything that comes from outside goes through `escape`.

    ❗️ <b>my_shop</b> · <code>payments</code>            a log: level, source, module
    <pre>Signature mismatch</pre>
    ┗ 3 more like this in 5 min                          repeats that were held back, see dedup.py
    <pre>Traceback (most recent call last): …</pre>

    ✅ <b>backup</b>                                      a backup: status, source
    done in 4 min
    <pre>databases: 3 …</pre>

Telegram takes up to 4096 characters. A long text is cut: of a message the beginning stays, of the details the end,
because the last lines of a traceback say what happened.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape

from bot.emojis import emoji
from bot.texts import t

LEVELS = ("WARNING", "ERROR", "CRITICAL")
STATUSES = ("ok", "warning", "error")
LIMIT = 4096
MESSAGE_LIMIT = 1000
SPARE = 64  # line breaks and dots that are not counted below


@dataclass(frozen=True)
class LogEvent:
    source: str
    level: str
    message: str
    module: str = ""
    details: str = ""


@dataclass(frozen=True)
class BackupEvent:
    source: str
    status: str
    message: str
    details: str = ""


@dataclass(frozen=True)
class Lead:
    source: str
    contact: str
    task: str
    name: str = ""
    lang: str = ""
    page: str = ""


def tg_len(text: str) -> int:
    """Length as Telegram counts it: an emoji is 2."""
    return len(text.encode("utf-16-le")) // 2


def _units(text: str) -> bytes:
    return text.encode("utf-16-le")


def keep_head(text: str, limit: int) -> str:
    if tg_len(text) <= limit:
        return text
    return _units(text)[: max(limit - 1, 0) * 2].decode("utf-16-le", "ignore").rstrip() + "…"


def keep_tail(text: str, limit: int) -> str:
    if tg_len(text) <= limit:
        return text
    if limit <= 1:
        return "…"
    return "…" + _units(text)[-(limit - 1) * 2 :].decode("utf-16-le", "ignore").lstrip()


def _with_details(parts: list[str], used: int, details: str) -> str:
    if details.strip():
        parts.append(f"<pre>{escape(keep_tail(details.strip(chr(10)), LIMIT - used - SPARE))}</pre>")
    return "\n".join(parts)


def log_text(event: LogEvent, *, held: int = 0, minutes: int = 5) -> str:
    head = f"{emoji(event.level.lower())} <b>{escape(event.source)}</b>"
    if event.module:
        head += f" · <code>{escape(event.module)}</code>"
    message = keep_head(event.message.strip(), MESSAGE_LIMIT)
    parts = [head, f"<pre>{escape(message)}</pre>"]
    if held:
        parts.append(f"┗ {t('repeats', count=held, minutes=minutes)}")
    used = tg_len(event.source + event.module + message) + SPARE
    return _with_details(parts, used, event.details)


def backup_text(event: BackupEvent) -> str:
    message = keep_head(event.message.strip(), MESSAGE_LIMIT)
    parts = [f"{emoji(event.status)} <b>{escape(event.source)}</b>", escape(message)]
    return _with_details(parts, tg_len(event.source + message), event.details)


def monitor_text(name: str, up: bool, message: str) -> str:
    return (
        f"{emoji('ok' if up else 'error')} <b>{escape(name)}</b> · <code>monitor</code>\n<pre>{escape(message)}</pre>"
    )


def lead_text(lead: Lead) -> str:
    page = " · ".join(part for part in (lead.lang.upper(), lead.page) if part) or "—"
    rows = [(t("lead.name"), lead.name or "—"), (t("lead.contact"), lead.contact), (t("lead.page"), page)]
    lines = [f"{emoji('lead')} <b>{t('lead.title')}</b> · {escape(lead.source)}"]
    lines += [f"{'┗' if row == rows[-1] else '┣'}━ {row[0]}: {escape(row[1])}" for row in rows]
    task = keep_head(lead.task.strip(), LIMIT - sum(map(tg_len, lines)) - SPARE)
    return "\n".join([*lines, f"<blockquote expandable>{escape(task)}</blockquote>"])
