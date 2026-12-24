"""Work on a schedule, for example a report every morning: `jobs.every("report", 3600, send_report)`.

Every job has a thread of its own. The next run is counted from the end of the last one, so a job never runs twice at
once. An error goes to the log and to the topic "Logs"; the job runs again next time.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

logger = logging.getLogger("service_bot.jobs")


class Jobs:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._names: set[str] = set()

    def every(self, name: str, seconds: float, task: Callable[[], object], *, first_after: float = 0) -> None:
        if name in self._names:
            raise ValueError(f"the job {name} is already there")
        self._names.add(name)
        threading.Thread(target=self._repeat, args=(name, seconds, task, first_after), name=name, daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _repeat(self, name: str, seconds: float, task: Callable[[], object], delay: float) -> None:
        while not self._stop.wait(delay):
            try:
                task()
            except Exception:
                logger.exception("The job %s failed", name)
            delay = seconds
