"""Which event goes to which topic. A new kind of events starts here: a format, a topic and a method."""

from __future__ import annotations

import time
from dataclasses import dataclass

from bot.dedup import WINDOW_SECONDS, Deduplicator
from bot.formats import BackupEvent, Lead, LogEvent, backup_text, lead_text, log_text, monitor_text
from bot.topics import BACKUPS, LEADS, LOGS, TopicRouter


@dataclass
class Heard:
    total: int = 0
    last: float = 0


class Delivery:
    """Methods return False if the event was held back as a repeat; if Telegram does not take it, there is an error."""

    def __init__(self, router: TopicRouter, dedup: Deduplicator | None = None) -> None:
        self.router = router
        self.dedup = dedup or Deduplicator()
        self.heard: dict[str, Heard] = {}  # source: how much came from it since the start

    def _count(self, source: str) -> None:
        heard = self.heard.setdefault(source, Heard())
        heard.total += 1
        heard.last = time.time()

    def log(self, event: LogEvent) -> bool:
        self._count(event.source)
        send, held = self.dedup.check(event)
        if not send:
            return False
        try:
            self.router.send(LOGS, log_text(event, held=held, minutes=WINDOW_SECONDS // 60))
        except Exception:
            self.dedup.rollback(event, held)
            raise
        return True

    def backup(self, event: BackupEvent) -> bool:
        self._count(event.source)
        self.router.send(BACKUPS, backup_text(event))
        return True

    def lead(self, lead: Lead) -> bool:
        self.router.send(LEADS, lead_text(lead))
        return True

    def monitor(self, name: str, up: bool, message: str) -> bool:
        self.router.send(LOGS, monitor_text(name, up, message))
        return True
