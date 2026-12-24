"""The log of the bot: to the output of the container (Docker rotates it), without secrets, and to the topic "Logs".

Libraries put the address of a request into their errors, and the address of a Telegram request has the token in it.
So every line, a traceback too, goes through `Redactor`, and nothing is printed past it.
"""

from __future__ import annotations

import logging
import queue
import sys
import threading
from collections.abc import Callable
from urllib.parse import quote

from bot.formats import LogEvent

APP = "service_bot"
FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


class Redactor(logging.Formatter):
    def __init__(self, secrets: tuple[str, ...]) -> None:
        super().__init__(FORMAT)
        # A token is written in an address either as it is or with %3A instead of the colon
        self._secrets = [form for secret in secrets if secret for form in {secret, quote(secret, safe="")}]

    def clean(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return text

    def format(self, record: logging.LogRecord) -> str:
        return self.clean(super().format(record))


class SelfAlert(logging.Handler):
    """Warnings and errors of the bot itself go to its own topic.

    A thread sends them: a warning may come from a place that holds the lock of the topics. What this thread itself
    logs is skipped, otherwise a failure of Telegram would make new messages about the failure without end.
    """

    def __init__(self, send: Callable[[LogEvent], object], redactor: Redactor, source: str) -> None:
        super().__init__(logging.WARNING)
        self._send, self._redactor, self._source = send, redactor, source
        self.queue: queue.Queue[LogEvent] = queue.Queue(maxsize=100)
        self._worker = threading.Thread(target=self._run, name="self-alert", daemon=True)
        self._worker.start()

    def emit(self, record: logging.LogRecord) -> None:
        if threading.current_thread() is self._worker:
            return
        clean = self._redactor.clean
        details = clean(self._redactor.formatException(record.exc_info)) if record.exc_info else ""
        level = record.levelname if record.levelname in ("WARNING", "CRITICAL") else "ERROR"
        try:
            self.queue.put_nowait(
                LogEvent(self._source, level, clean(record.getMessage()), record.name.removeprefix(f"{APP}."), details)
            )
        except queue.Full:
            pass  # the line is in the log of the container

    def _run(self) -> None:
        while True:
            event = self.queue.get()
            try:
                self._send(event)
            except Exception:  # noqa: S110  # Telegram is not available; the line is in the log of the container
                pass
            finally:
                self.queue.task_done()


def setup(secrets: tuple[str, ...], level: str, send: Callable[[LogEvent], object], source: str = APP) -> None:
    redactor = Redactor(secrets)
    output = logging.StreamHandler(sys.stdout)
    output.setFormatter(redactor)
    root = logging.getLogger()
    root.handlers = [output]
    root.setLevel(logging.WARNING)
    # The library writes to stderr by itself, past the redactor
    library = logging.getLogger("TeleBot")
    library.handlers, library.propagate = [], True

    app = logging.getLogger(APP)
    app.setLevel(level if level in logging.getLevelNamesMapping() else "INFO")
    app.addHandler(SelfAlert(send, redactor, source))

    def uncaught(kind, error, trace, _thread=None) -> None:
        if not issubclass(kind, KeyboardInterrupt):
            app.critical("Stopped by an error", exc_info=(kind, error, trace))

    sys.excepthook = uncaught
    threading.excepthook = lambda args: uncaught(args.exc_type, args.exc_value, args.exc_traceback)
