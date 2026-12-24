"""Menus: the command /menu shows the screen of the topic where it was written.

To add a screen, write a function that returns `Screen` and add it to MENUS under the key of the topic.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from html import escape

from telebot.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.delivery import Delivery
from bot.emojis import emoji
from bot.texts import t
from bot.topics import LOGS

REFRESH = "refresh:"  # and the key of the topic


@dataclass(frozen=True)
class Screen:
    text: str
    buttons: InlineKeyboardMarkup | None = None


def sources(delivery: Delivery) -> Screen:
    """Who has sent something, to see at a glance that a service is connected."""
    rows = [
        f"{escape(name)}: "
        + t("menu.sources.row", total=heard.total, time=time.strftime("%H:%M", time.localtime(heard.last)))
        for name, heard in sorted(delivery.heard.items())
    ] or [t("menu.sources.none")]
    lines = [f"{emoji('sources')} <b>{t('menu.sources')}</b>"]
    lines += [f"{'┗' if row is rows[-1] else '┣'}━ {row}" for row in rows]
    refresh = InlineKeyboardButton(f"🔄 {t('menu.refresh')}", callback_data=REFRESH + LOGS)
    return Screen("\n".join(lines), InlineKeyboardMarkup([[refresh]]))


MENUS: dict[str, Callable[[Delivery], Screen]] = {LOGS: sources}


def screen(topic: str | None, delivery: Delivery) -> Screen:
    # Without topics there is one chat for everything, and its menu is the first one
    build = MENUS.get(topic or LOGS)
    return build(delivery) if build else Screen(t("menu.none"))
