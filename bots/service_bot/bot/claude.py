"""The topic "Claude": texts and files that an agent sends you. They come exactly as they were sent, without a header.

Limits of Telegram for bots: 4096 characters in a message, 1024 in a caption, 10 MB for a photo, 50 MB for a file.
"""

from __future__ import annotations

import logging
import re
from pathlib import PurePosixPath

from telebot.apihelper import ApiTelegramException

from bot.formats import LIMIT, tg_len
from bot.mp4 import video_info
from bot.topics import CLAUDE, TopicRouter, says

logger = logging.getLogger("service_bot.claude")

TEXT_MAX = 40_000
CAPTION_LIMIT = 1024
FILE_MAX = 50 * 1024 * 1024
PHOTO_MAX = 10 * 1024 * 1024
KINDS = {
    ".jpg": "photo", ".jpeg": "photo", ".png": "photo", ".webp": "photo",
    ".mp3": "audio", ".m4a": "audio",
    ".ogg": "voice", ".oga": "voice", ".opus": "voice",
    ".mp4": "video",
}  # fmt: skip
# Where a long text is cut, from the best place to the worst; the second part puts the pieces together again
CUTS = ((r"\n\s*\n", "\n\n"), (r"\n", "\n"), (r"(?<=[.!?…])\s+", " "), (r" +", " "))


def _cut_anywhere(text: str, limit: int) -> list[str]:
    pieces = [""]
    size = 0
    for char in text:
        width = tg_len(char)
        if size + width > limit:
            pieces.append("")
            size = 0
        pieces[-1] += char
        size += width
    return pieces


def split_text(text: str, limit: int = LIMIT, level: int = 0) -> list[str]:
    """Pieces that fit into a message: whole paragraphs, or lines, or sentences, or words."""
    text = text.strip()
    if tg_len(text) <= limit:
        return [text] if text else []
    if level == len(CUTS):
        return _cut_anywhere(text, limit)
    pattern, glue = CUTS[level]
    pieces: list[str] = []
    current = ""
    for part in filter(str.strip, re.split(pattern, text)):
        together = f"{current}{glue}{part}" if current else part
        if tg_len(together) <= limit:
            current = together
            continue
        if current:
            pieces.append(current)
        *whole, current = split_text(part, limit, level + 1)
        pieces += whole
    return [*pieces, current] if current else pieces


def clean_name(name: str) -> str:
    """The name of the file without directories and control characters."""
    name = re.sub(r"[\x00-\x1f\x7f]", "", PurePosixPath(name.replace("\\", "/")).name).strip()
    suffix = PurePosixPath(name).suffix[:10]
    return name if len(name) <= 120 else name[: 120 - len(suffix)] + suffix


def send_text(router: TopicRouter, text: str, *, html: bool = False, reply_to: int | None = None) -> list[int]:
    """The ids of the messages; only the first one is a reply. A piece whose HTML is broken goes as plain text."""
    ids = []
    for piece in split_text(text):
        answer_to = reply_to if not ids else None
        try:
            ids.append(router.send(CLAUDE, piece, html=html, reply_to=answer_to))
        except ApiTelegramException as error:
            if not html or not says(error, "can't parse entities"):
                raise
            ids.append(router.send(CLAUDE, piece, html=False, reply_to=answer_to))
    return ids


def send_file(
    router: TopicRouter, data: bytes, name: str, *, caption: str = "", html: bool = False, as_document: bool = False
) -> int:
    """What Telegram does not take as a photo, audio or video goes as a document."""
    name = clean_name(name) or "file"
    kind = KINDS.get(PurePosixPath(name).suffix.lower(), "document")
    if as_document or (kind == "photo" and len(data) > PHOTO_MAX):
        kind = "document"
    while True:
        more = {"supports_streaming": True, **video_info(data)} if kind == "video" else {}
        try:
            return router.send_file(CLAUDE, kind, data, name, caption=caption, html=html and bool(caption), **more)
        except ApiTelegramException as error:
            if html and says(error, "can't parse entities"):
                html = False
            elif kind != "document" and error.error_code == 400:
                logger.info("Telegram did not take a file as %s, sending it as a document", kind)
                kind = "document"
            else:
                raise
