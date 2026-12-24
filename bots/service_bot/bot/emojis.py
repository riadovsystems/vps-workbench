"""The emoji of the bot: ordinary ones, and the place for your own.

Custom ("premium") emoji are pictures drawn by someone; this repository has none. To use yours, send them to the bot in
a message: it answers with their ids. Put an id next to the ordinary emoji, which stays for the places where Telegram
cannot show the custom one. Telegram lets a bot use them only if the owner of the bot has Telegram Premium.
"""

from __future__ import annotations

# name: (ordinary emoji, id of the custom emoji or "")
EMOJI = {
    "ok": ("✅", ""),
    "warning": ("⚠️", ""),
    "error": ("❗️", ""),
    "critical": ("‼️", ""),
    "lead": ("✉️", ""),
    "sources": ("📡", ""),
}

# Icon of a topic: an ordinary emoji from the set that Telegram gives to everybody, or the id of a custom one.
# It is used when the topic is created. An icon you change by hand in Telegram stays as you left it.
TOPIC_ICONS = {"logs": "💻", "backups": "📁", "claude": "🤖", "leads": "💬"}


def emoji(name: str) -> str:
    """The emoji for a message in HTML."""
    plain, custom = EMOJI[name]
    return f'<tg-emoji emoji-id="{custom}">{plain}</tg-emoji>' if custom else plain
