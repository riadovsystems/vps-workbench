"""POST /notify/log, /backup, /claude with the token of a source; /lead/{site} from a form, without a token.

The token says who sends, so one source cannot sign as another. Nothing is stored, and what is in a request does not
get into the log. The functions are not `async`: FastAPI runs them in threads, and waiting for the bot stops nobody.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, UploadFile
from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field

from app.notify import bot_client, settings

logger = logging.getLogger("uvicorn.error")
router = APIRouter(prefix="/notify")

TEXT_MAX = 40_000
CAPTION_MAX = 1024
FILE_MAX = 50 * 1024 * 1024  # the limit of Telegram for bots
FILES_MAX = 10


def _not_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value


def _path_or_empty(value: str) -> str:
    if value and not value.startswith("/"):
        raise ValueError("must start with /")
    return value


def _changed(change: Callable[[str], str]) -> BeforeValidator:
    return BeforeValidator(lambda value: change(value.strip()) if isinstance(value, str) else value)


Message = Annotated[str, Field(max_length=4000), AfterValidator(_not_blank)]
Details = Annotated[str, Field(max_length=20000)]


class Log(BaseModel):
    model_config = ConfigDict(extra="forbid")
    level: Annotated[Literal["WARNING", "ERROR", "CRITICAL"], _changed(str.upper)]
    message: Message
    module: Annotated[str, Field(max_length=120)] = ""
    details: Details = ""


class Backup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Annotated[Literal["ok", "warning", "error"], _changed(str.lower)]
    message: Message
    details: Details = ""


class Lead(BaseModel):
    # A new field in the form must not break it, so what is not known is left out
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)
    contact: Annotated[str, Field(min_length=3, max_length=200)]
    task: Annotated[str, Field(min_length=3, max_length=4000)]
    name: Annotated[str, Field(max_length=120)] = ""
    lang: Annotated[str, Field(max_length=8)] = ""
    page: Annotated[str, Field(max_length=300), AfterValidator(_path_or_empty)] = ""


class RateLimit:
    """So many in a window of time. In memory: the api is one process."""

    def __init__(self, limit: int, seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit, self.seconds, self._clock = limit, seconds, clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self._clock()
        with self._lock:
            for old in [key for key, hits in self._hits.items() if now - hits[-1] > self.seconds]:
                del self._hits[old]
            hits = self._hits.get(key, deque())
            while hits and now - hits[0] > self.seconds:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            self._hits[key] = hits
            return True


lead_per_address = RateLimit(5, 10 * 60)
lead_per_site = RateLimit(30, 60 * 60)
claude_per_source = RateLimit(60, 10 * 60)


def source(x_notify_token: Annotated[str, Header()] = "", authorization: Annotated[str, Header()] = "") -> str:
    """The name of the sender, by its token: `X-Notify-Token: ...` or `Authorization: Bearer ...`."""
    scheme, _, bearer = authorization.partition(" ")
    token = x_notify_token or (bearer.strip() if scheme.lower() == "bearer" else "")
    name = settings.source_of(token) if token else None
    if name is None:
        raise HTTPException(401, "unknown token")
    return name


Source = Annotated[str, Depends(source)]


def _to_bot(send: Callable[..., dict], *args: object) -> dict:
    if not settings.internal_token():
        raise HTTPException(503, "the service bot is not set up")
    try:
        return send(*args)
    except bot_client.BotUnavailable as error:
        logger.warning("notify: not delivered, %s", error)
        raise HTTPException(502, "the bot did not deliver the message") from None


@router.post("/log")
def log(body: Log, sender: Source) -> dict[str, bool]:
    answer = _to_bot(bot_client.post, "/internal/log", {"source": sender, **body.model_dump()})
    return {"ok": True, "delivered": answer["delivered"], "suppressed": answer["suppressed"]}


@router.post("/backup")
def backup(body: Backup, sender: Source) -> dict[str, bool]:
    if sender not in settings.backup_sources():
        raise HTTPException(403, "this source may not report backups")
    _to_bot(bot_client.post, "/internal/backup", {"source": sender, **body.model_dump()})
    return {"ok": True, "delivered": True}


@router.post("/claude")
def claude(
    sender: Source,
    text: Annotated[str, Form(max_length=TEXT_MAX)] = "",
    format: Annotated[Literal["text", "html"], Form()] = "text",
    as_document: Annotated[bool, Form()] = False,
    file: Annotated[list[UploadFile], File()] = [],
    caption: Annotated[list[str], Form()] = [],
) -> dict[str, bool | int]:
    """A text, or files with captions in the same order, or both. Everything is checked before the first message."""
    if sender not in settings.claude_sources():
        raise HTTPException(403, 'this source may not write to "Claude"')
    if not text.strip() and not file:
        raise HTTPException(422, "text or file is required")
    if len(file) > FILES_MAX or len(caption) > len(file):
        raise HTTPException(422, f"at most {FILES_MAX} files, and not more captions than files")
    if any(len(one.encode("utf-16-le")) // 2 > CAPTION_MAX for one in caption):
        raise HTTPException(422, f"a caption is longer than {CAPTION_MAX}, send it as text")
    files = []
    for one, about in zip(file, caption + [""] * len(file), strict=False):
        name = (one.filename or "file")[-255:]
        if not one.size or one.size > FILE_MAX:
            raise HTTPException(413 if one.size else 422, f"{name}: a file must have from 1 byte to 50 MB")
        files.append((one, name, about))
    if not claude_per_source.allow(sender):
        raise HTTPException(429, "too many requests")

    messages = 0
    if text.strip():
        answer = _to_bot(bot_client.post, "/internal/claude", {"text": text, "format": format})
        messages += len(answer["message_ids"])
    for one, name, about in files:
        about = {"name": name, "caption": about, "format": format, "as_document": str(int(as_document))}
        _to_bot(bot_client.post_file, "/internal/claude/file", about, one.file.read())
        messages += 1
    return {"ok": True, "delivered": True, "messages": messages}


@router.post("/lead/{site}")
def lead(site: str, body: Lead, request: Request) -> dict[str, bool]:
    if site not in settings.lead_sites():
        raise HTTPException(404, "no such site")
    # nginx of the stack puts the address of the visitor here
    address = request.headers.get("X-Real-IP") or (request.client.host if request.client else "")
    if not lead_per_address.allow(f"{site} {address}") or not lead_per_site.allow(site):
        raise HTTPException(429, "too many requests")
    _to_bot(bot_client.post, "/internal/lead", {"source": site, **body.model_dump()})
    return {"ok": True}
