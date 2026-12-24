#!/usr/bin/env python3
"""Send a notification to yourself. One file without dependencies: copy it into your project.

From a terminal or a script:

    python3 api/examples/notify.py --env sites/my_shop/.env log ERROR "The payment page does not open"
    python3 api/examples/notify.py --env backups/.env backup ok "done in 4 min" --details "databases: 3"
    python3 api/examples/notify.py --env .env claude "The report is ready" --file report.pdf

From Python: `notify.send("log", level="ERROR", message="...")`, or every error of a program at once:

    logging.getLogger().addHandler(notify.Handler())

NOTIFY_URL and NOTIFY_TOKEN come from the environment or from the file after --env; `manage.py add-source` writes them.
The token is not an argument on purpose: other users of the server can see the arguments of a process.
"""

from __future__ import annotations

import argparse
import http.client
import json
import logging
import os
import queue
import sys
import threading
import traceback
import urllib.error
import urllib.request
import uuid
from pathlib import Path


class NotSent(Exception):
    """Why the notification did not go."""


def _post(path: str, data: bytes, kind: str, timeout: float) -> dict:
    url, token = os.environ.get("NOTIFY_URL", ""), os.environ.get("NOTIFY_TOKEN", "")
    if not url.startswith(("http://", "https://")) or not token:
        raise NotSent("NOTIFY_URL and NOTIFY_TOKEN are not set")
    # Cloudflare refuses the usual name of a Python program
    headers = {"Content-Type": kind, "X-Notify-Token": token, "User-Agent": "notify/1"}
    request = urllib.request.Request(f"{url.rstrip('/')}/notify/{path}", data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            return json.loads(answer.read())
    except urllib.error.HTTPError as error:
        raise NotSent(f"the api answered {error.code}: {error.read(500).decode('utf-8', 'replace')}") from None
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise NotSent(f"the api is not available ({type(error).__name__})") from None


def send(kind: str, **fields: str) -> dict:
    """`send("log", level=, message=, module=, details=)` or `send("backup", status=, message=, details=)`"""
    fields["message"] = fields["message"][:4000]
    if "details" in fields:
        fields["details"] = fields["details"][-20000:]
    return _post(kind, json.dumps(fields).encode(), "application/json", 60)


def send_to_claude(text: str = "", files: list[Path] = [], html: bool = False) -> dict:  # noqa: B006
    border = uuid.uuid4().hex
    parts = []
    for name, value in (("text", text), ("format", "html" if html else "text")):
        parts.append(f'--{border}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    for path in files:
        name = "".join("_" if char in '"\\\r\n' else char for char in path.name)
        head = f'--{border}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n\r\n'
        parts.append(head.encode() + path.read_bytes() + b"\r\n")
    data = b"".join(parts) + f"--{border}--\r\n".encode()
    return _post("claude", data, f"multipart/form-data; boundary={border}", 600)


class Handler(logging.Handler):
    """Errors of a program go to the topic "Logs". A thread sends them, so the program does not wait for the network."""

    def __init__(self, level: int = logging.ERROR) -> None:
        super().__init__(level)
        self._queue: queue.Queue[dict[str, str]] = queue.Queue(maxsize=100)
        threading.Thread(target=self._run, name="notify", daemon=True).start()

    def emit(self, record: logging.LogRecord) -> None:
        details = "".join(traceback.format_exception(*record.exc_info)) if record.exc_info else ""
        level = record.levelname if record.levelname in ("WARNING", "CRITICAL") else "ERROR"
        fields = {"level": level, "message": record.getMessage() or "-", "module": record.name[:120]}
        try:
            self._queue.put_nowait({**fields, "details": details})
        except queue.Full:
            pass

    def _run(self) -> None:
        while True:
            fields = self._queue.get()
            try:
                send("log", **fields)
            except NotSent:
                pass  # a notification is not worth stopping for; the record is in the log of the program


def read_env(path: Path) -> None:
    for line in path.read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition("=")
        if name in ("NOTIFY_URL", "NOTIFY_TOKEN"):
            os.environ[name] = value.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="Send a notification to the service bot.")
    parser.add_argument("--env", type=Path, metavar="FILE", help="the .env file with NOTIFY_URL and NOTIFY_TOKEN")
    kinds = parser.add_subparsers(dest="kind", required=True)
    log = kinds.add_parser("log")
    log.add_argument("level", choices=("WARNING", "ERROR", "CRITICAL"))
    log.add_argument("message")
    log.add_argument("--module", default="", help="which part of the program")
    backup = kinds.add_parser("backup")
    backup.add_argument("status", choices=("ok", "warning", "error"))
    backup.add_argument("message")
    for one in (log, backup):
        one.add_argument("--details", default="", help="a longer text; - reads it from the input")
    claude = kinds.add_parser("claude")
    claude.add_argument("text", nargs="?", default="")
    claude.add_argument("--file", type=Path, action="append", default=[], metavar="FILE")
    claude.add_argument("--html", action="store_true", help="the text is in the HTML of Telegram")
    args = vars(parser.parse_args())
    env, kind = args.pop("env"), args.pop("kind")
    try:
        if env:
            read_env(env)
        if kind == "claude":
            send_to_claude(args["text"], args["file"], args["html"])
        else:
            if args["details"] == "-":
                args["details"] = sys.stdin.read()
            send(kind, **args)
    except (NotSent, OSError) as problem:
        print(f"ERROR: not sent: {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
