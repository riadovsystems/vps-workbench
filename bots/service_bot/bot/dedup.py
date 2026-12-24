"""Holds back repeats: a program that fails in a loop sends one message, not hundreds.

The same record is the same source, level, module and first line of the text. The first one goes at once, the others
in the next 5 minutes are only counted, and the count goes with the first one after that. The counters are in memory.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from bot.formats import LogEvent

WINDOW_SECONDS = 300
FORGET_AFTER = WINDOW_SECONDS * 4

Key = tuple[str, str, str, str]


def fingerprint(event: LogEvent) -> Key:
    first_line = (event.message.strip().splitlines() or [""])[0]
    return event.source, event.level, event.module, first_line[:200]


class Deduplicator:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._seen: dict[Key, tuple[float, int]] = {}  # when the last one was sent, how many were held after it

    def check(self, event: LogEvent) -> tuple[bool, int]:
        """(send it?, how many were held before it)"""
        key, now = fingerprint(event), self._clock()
        with self._lock:
            for old in [key for key, (sent, _) in self._seen.items() if now - sent > FORGET_AFTER]:
                del self._seen[old]
            sent_at, held = self._seen.get(key, (None, 0))
            if sent_at is not None and now - sent_at < WINDOW_SECONDS:
                self._seen[key] = (sent_at, held + 1)
                return False, held + 1
            self._seen[key] = (now, 0)
            return True, held

    def rollback(self, event: LogEvent, held: int) -> None:
        """It was not delivered: the next one goes at once, with the same count."""
        with self._lock:
            self._seen[fingerprint(event)] = (self._clock() - WINDOW_SECONDS, held)
