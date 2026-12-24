"""Asks every service from the list whether it is alive and writes to the topic "Logs" when one is not.

Instead of a Docker healthcheck, which starts a process in every container again and again and tells nobody. After
several failures in a row there is one message, then silence, then one message when the service is back. A short failure
gives nothing. The state is in memory: after a restart the monitor starts counting again.
"""

from __future__ import annotations

import http.client
import logging
import re
import socket
import threading
import time
import tomllib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from bot.texts import t

logger = logging.getLogger("service_bot.monitor")

DIRECTORY = Path(__file__).resolve().parents[1] / "monitor"
DEFAULTS = {"expect": 200, "interval": 60, "timeout": 5, "failures": 3}


@dataclass(frozen=True)
class Target:
    name: str
    url: str
    host: str = ""
    expect: int = 200
    interval: float = 60
    timeout: float = 5
    failures: int = 3

    def __post_init__(self) -> None:
        parts = urlsplit(self.url)
        if not self.name or not parts.hostname or parts.scheme not in ("http", "https", "tcp"):
            raise ValueError(
                f"target {self.name!r}: needs a name and a url that starts with http://, https:// or tcp://"
            )
        if parts.scheme == "tcp" and not parts.port:
            raise ValueError(f"target {self.name!r}: a tcp:// address needs a port")
        if self.interval < 5 or not 0 < self.timeout <= 30 or self.failures < 1:
            raise ValueError(f"target {self.name!r}: interval from 5, timeout from 0 to 30, failures from 1")


def targets_file(directory: Path = DIRECTORY) -> Path:
    own = directory / "targets.toml"
    return own if own.is_file() else directory / "targets.example.toml"


def load(path: Path) -> list[Target]:
    """ValueError explains what is wrong with the file."""
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    try:
        targets = [Target(**{**DEFAULTS, **raw.get("defaults", {}), **row}) for row in raw.get("target", [])]
    except TypeError as error:  # an unknown field, or a text instead of a number
        raise ValueError(re.sub(r"^\S+\(\) ", "", str(error))) from None
    if not targets or len({target.name for target in targets}) != len(targets):
        raise ValueError("there must be at least one target, and every name must be different")
    return targets


def probe(target: Target) -> str | None:
    """None if the service answers as expected, otherwise what is wrong. The answer itself is not shown to anybody."""
    parts = urlsplit(target.url)
    try:
        if parts.scheme == "tcp":
            socket.create_connection((parts.hostname, parts.port), target.timeout).close()
            return None
        secure = parts.scheme == "https"
        kind = http.client.HTTPSConnection if secure else http.client.HTTPConnection
        connection = kind(parts.hostname, parts.port, timeout=target.timeout)
        try:
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            headers = {"User-Agent": "service_bot-monitor", "Connection": "close"}
            connection.request("GET", path, headers=headers | ({"Host": target.host} if target.host else {}))
            answer = connection.getresponse()
            answer.read(65536)
        finally:
            connection.close()
    except TimeoutError:
        return t("monitor.timeout", seconds=f"{target.timeout:g}")
    except socket.gaierror:
        return t("monitor.name")
    except ConnectionRefusedError:
        return t("monitor.refused")
    except Exception as error:
        return type(error).__name__
    return None if answer.status == target.expect else f"HTTP {answer.status}"


def clock_time(moment: float) -> str:
    return time.strftime("%H:%M", time.localtime(moment))


def duration(seconds: float) -> str:
    hours, minutes = divmod(max(1, round(seconds / 60)), 60)
    return t("hours", hours=hours, minutes=minutes) if hours else t("minutes", minutes=minutes)


@dataclass
class State:
    failures: int = 0
    since: float = 0
    told: bool = False
    next_at: float = 0


class Monitor:
    """`notify(name, up, text)` sends a message; if it fails, the monitor tries again at the next check."""

    def __init__(
        self,
        targets: list[Target],
        notify: Callable[[str, bool, str], object],
        probe: Callable[[Target], str | None] = probe,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.targets, self._notify, self._probe, self._clock = targets, notify, probe, clock
        self.states = {target.name: State() for target in targets}
        self._pool = ThreadPoolExecutor(max_workers=min(8, len(targets)))

    def check(self) -> None:
        """Every target whose time has come."""
        now = self._clock()
        due = [target for target in self.targets if self.states[target.name].next_at <= now]
        for target, error in zip(due, self._pool.map(self._probe, due), strict=True):
            self.states[target.name].next_at = now + target.interval
            self._record(target, error, now)

    def _record(self, target: Target, error: str | None, now: float) -> None:
        state = self.states[target.name]
        if error is None:
            back = t("monitor.up", now=clock_time(now), duration=duration(now - state.since)) if state.told else ""
            if not back or self._send(target.name, True, back):
                self.states[target.name] = State(next_at=state.next_at)
            return
        if not state.failures:
            state.since = now
        state.failures += 1
        if not state.told and state.failures >= target.failures:
            text = t("monitor.down", since=clock_time(state.since), error=error, failures=state.failures)
            state.told = self._send(target.name, False, text)

    def _send(self, name: str, up: bool, text: str) -> bool:
        try:
            self._notify(name, up, text)
        except Exception as error:
            # Not a warning: warnings go to Telegram, and it is Telegram that does not answer
            logger.info("%s: the message is not delivered (%s), trying again later", name, type(error).__name__)
            return False
        logger.info("%s: %s", name, "is back" if up else "does not answer")
        return True

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                self.check()
            except Exception:
                logger.exception("A round of checks failed")
            nearest = min(state.next_at for state in self.states.values())
            stop.wait(min(max(nearest - self._clock(), 1), 30))
