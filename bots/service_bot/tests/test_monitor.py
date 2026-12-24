from __future__ import annotations

import socket
from pathlib import Path

import pytest
from fake_telegram import Telegram, serve

from bot import monitor
from bot.monitor import Monitor, Target


class Watch:
    """A monitor with a clock and answers of its own."""

    def __init__(self, failures: int = 3) -> None:
        self.now, self.error, self.broken, self.told = 1000.0, None, False, []
        target = Target("api", "http://api:8000/health", failures=failures)
        self.monitor = Monitor([target], self.notify, probe=lambda _: self.error, clock=lambda: self.now)

    def notify(self, name: str, up: bool, text: str) -> None:
        if self.broken:
            raise OSError("no network")
        self.told.append((name, up, text))

    def minutes(self, count: int, error: str | None) -> None:
        self.error = error
        for _ in range(count):
            self.monitor.check()
            self.now += 60


def test_one_message_when_down_and_one_when_back():
    watch = Watch()
    watch.minutes(2, "HTTP 500")
    assert not watch.told
    watch.minutes(10, "HTTP 500")
    assert len(watch.told) == 1 and watch.told[0][:2] == ("api", False) and "failures in a row: 3" in watch.told[0][2]
    watch.minutes(3, None)
    assert len(watch.told) == 2 and watch.told[1][1] and "was down for 12 min" in watch.told[1][2]


def test_a_short_failure_is_silent():
    watch = Watch()
    for _ in range(3):
        watch.minutes(2, "HTTP 500")
        watch.minutes(1, None)
    assert not watch.told


def test_telegram_down_the_message_comes_later():
    watch = Watch()
    watch.broken = True
    watch.minutes(5, "HTTP 500")
    watch.broken = False
    watch.minutes(1, "HTTP 500")
    assert len(watch.told) == 1
    watch.broken = True
    watch.minutes(2, None)
    watch.broken = False
    watch.minutes(1, None)
    assert [up for _, up, _ in watch.told] == [False, True]


def test_probe():
    server = serve(Telegram())
    address = f"127.0.0.1:{server.server_port}"
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        closed = free.getsockname()[1]
    assert monitor.probe(Target("a", f"http://{address}/state")) is None
    assert monitor.probe(Target("a", f"http://{address}/bot1/x")) == "HTTP 401"
    assert monitor.probe(Target("a", f"http://{address}/bot1/x", expect=401)) is None
    assert monitor.probe(Target("a", f"tcp://{address}")) is None
    assert monitor.probe(Target("a", f"tcp://127.0.0.1:{closed}", timeout=1)) in (
        "connection refused",
        "no answer in 1 s",
    )
    assert "no such name" in monitor.probe(Target("a", "http://not-there.example.com/"))
    server.shutdown()
    server.server_close()


def test_the_list_of_targets(tmp_path: Path):
    example = monitor.targets_file()
    assert example.name == "targets.example.toml"
    assert {"api", "service_bot"} <= {target.name for target in monitor.load(example)}

    own = tmp_path / "targets.toml"
    own.write_text('[defaults]\ninterval = 30\n[[target]]\nname = "a"\nurl = "http://a/"\n', encoding="utf-8")
    assert monitor.targets_file(tmp_path) == own
    assert monitor.load(own) == [Target("a", "http://a/", interval=30)]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not toml",
        '[[target]]\nname = "a"',
        '[[target]]\nname = "a"\nurl = "ftp://a/"',
        '[[target]]\nname = "a"\nurl = "tcp://a"',
        '[[target]]\nname = "a"\nurl = "http://a/"\nexpected = 200',
        '[[target]]\nname = "a"\nurl = "http://a/"\ninterval = "60"',
        '[[target]]\nname = "a"\nurl = "http://a/"\n[[target]]\nname = "a"\nurl = "http://b/"',
    ],
)
def test_a_mistake_in_the_list_is_explained(tmp_path: Path, text: str):
    path = tmp_path / "targets.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=r"\w"):
        monitor.load(path)
