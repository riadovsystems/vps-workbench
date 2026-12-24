from __future__ import annotations

import re
import struct
from html import unescape

import pytest
from telebot.apihelper import ApiTelegramException

from bot import claude, emojis, formats, texts
from bot.dedup import FORGET_AFTER, WINDOW_SECONDS, Deduplicator
from bot.delivery import Delivery
from bot.formats import BackupEvent, Lead, LogEvent, tg_len
from bot.mp4 import video_info
from bot.texts import UK


def plain(html: str) -> str:
    return unescape(re.sub(r"<[^>]+>", "", html))


def test_log_is_escaped_and_fits():
    event = LogEvent("shop", "ERROR", "<b>&" + "я" * 4000, "pay<ments", "Traceback\n" + "🙂" * 20000 + "\nthe end")
    text = formats.log_text(event, held=3)
    assert text.startswith("❗️ <b>shop</b> · <code>pay&lt;ments</code>\n<pre>&lt;b&gt;&amp;я")
    assert "┗ 3 more like this in 5 min" in text and text.endswith("the end</pre>")
    assert 3500 < tg_len(plain(text)) <= 4096


def test_backup_monitor_and_lead():
    assert formats.backup_text(BackupEvent("backup", "ok", "a < b", "x")) == "✅ <b>backup</b>\na &lt; b\n<pre>x</pre>"
    assert formats.monitor_text("api", False, "down").startswith("❗️ <b>api</b>")
    texts.use("uk")
    text = formats.lead_text(Lead("shop", "@me", "т" * 4000, page="/uk/", lang="uk"))
    assert "Заявка</b> · shop" in text and "┗━ Сторінка: UK · /uk/" in text and tg_len(plain(text)) <= 4096


def test_every_event_has_an_emoji_and_your_own_one_is_used(monkeypatch):
    for level in formats.LEVELS:
        formats.log_text(LogEvent("a", level, "b"))
    for status in formats.STATUSES:
        formats.backup_text(BackupEvent("a", status, "b"))
    monkeypatch.setitem(emojis.EMOJI, "ok", ("✅", "42"))
    assert emojis.emoji("ok") == '<tg-emoji emoji-id="42">✅</tg-emoji>'


def test_the_languages_say_the_same():
    assert texts.EN.keys() == UK.keys()
    for key, text in texts.EN.items():
        assert set(re.findall(r"{\w+}", text)) == set(re.findall(r"{\w+}", UK[key])), key


def test_repeats_are_counted_not_sent(telegram, router):
    now = [0.0]
    delivery = Delivery(router, Deduplicator(clock=lambda: now[0]))
    event = LogEvent("shop", "ERROR", "same\nline 7")
    assert [delivery.log(event), delivery.log(LogEvent("shop", "ERROR", "same\nline 8"))] == [True, False]
    assert delivery.log(LogEvent("other", "ERROR", "same"))
    now[0] = WINDOW_SECONDS
    assert delivery.log(event)
    assert "1 more like this" in telegram.sent("Logs")[-1]["text"]
    now[0] += FORGET_AFTER + 1
    delivery.log(event)
    assert "more like this" not in telegram.sent("Logs")[-1]["text"]


def test_a_log_that_did_not_go_is_not_a_repeat(telegram, delivery):
    event = LogEvent("shop", "ERROR", "one")
    telegram.refuse = {"sendMessage": [500, "Internal Server Error"]}
    with pytest.raises(ApiTelegramException):
        delivery.log(event)
    telegram.refuse = {}
    assert delivery.log(event)


def test_long_text_is_cut_between_paragraphs():
    text = "\n\n".join(f"{number} " + "слово " * 200 for number in range(10))
    pieces = claude.split_text(text)
    assert all(tg_len(piece) <= 4096 and piece[0].isdigit() for piece in pieces)
    assert " ".join(pieces).split() == text.split()
    assert "".join(claude.split_text("🙂" * 5000)) == "🙂" * 5000
    assert claude.split_text("  \n ") == []


def test_text_and_files_for_claude(telegram, router):
    first, _ = claude.send_text(router, "a" * 4000 + " " + "b" * 4000)
    assert claude.send_text(router, "<broken", html=True)
    assert "parse_mode" not in telegram.sent("Claude")[-1]
    claude.send_text(router, "about it", reply_to=first)
    assert str(first) in telegram.sent("Claude")[-1]["reply_parameters"]

    for name in ("a.PNG", "b.mp3", "c.ogg", "d.mp4", "../../e.pdf", "no_suffix"):
        claude.send_file(router, b"12345", name)
    sent = telegram.sent("Claude")[-6:]
    assert [call["method"] for call in sent] == [
        "sendPhoto", "sendAudio", "sendVoice", "sendVideo", "sendDocument", "sendDocument",
    ]  # fmt: skip
    assert sent[4]["file"] == "e.pdf" and sent[4]["size"] == 5
    claude.send_file(router, b"1", "a.png", as_document=True, caption="about", html=True)
    assert telegram.sent()[-1]["method"] == "sendDocument" and telegram.sent()[-1]["caption"] == "about"


def test_what_is_not_taken_as_a_photo_goes_as_a_document(telegram, router):
    telegram.refuse = {"sendPhoto": [400, "Bad Request: PHOTO_INVALID_DIMENSIONS"]}
    claude.send_file(router, b"1", "a.png", caption="<broken", html=True)
    assert telegram.sent("Claude")[-1]["method"] == "sendDocument"
    telegram.refuse = {"sendDocument": [500, "Internal Server Error"]}
    with pytest.raises(ApiTelegramException):
        claude.send_file(router, b"1", "a.pdf")


def test_clean_name():
    assert claude.clean_name("dir\\a\n.txt") == "a.txt"
    assert len(claude.clean_name("a" * 300 + ".pdf")) == 120 and claude.clean_name("a" * 300 + ".pdf").endswith(".pdf")


def box(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I4s", len(body) + 8, kind) + body


def movie(a: int, b: int) -> bytes:
    header = struct.pack(">IIIII", 0, 0, 0, 1000, 12500) + bytes(80)
    matrix = struct.pack(">9i", a, b, 0, -b, a, 0, 0, 0, 1 << 30)
    track = bytes(40) + matrix + struct.pack(">II", 1920 << 16, 1080 << 16)
    media = box(b"mdia", box(b"hdlr", bytes(8) + b"vide" + bytes(12)))
    return box(b"ftyp", b"isom") + box(b"moov", box(b"mvhd", header) + box(b"trak", box(b"tkhd", track) + media))


def test_size_of_a_video(telegram, router):
    one = 1 << 16
    assert video_info(movie(one, 0)) == {"width": 1920, "height": 1080, "duration": 12}
    assert video_info(movie(0, one)) == {"width": 1080, "height": 1920, "duration": 12}
    for broken in (b"", b"text", movie(one, 0)[:200], bytes(100)):
        assert video_info(broken) == {}
    claude.send_file(router, movie(0, one), "a.mp4")
    assert telegram.sent()[-1]["width"] == "1080"
