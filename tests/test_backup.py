"""backups/backup.py and the commands of stack.py for backups, without Docker: what is kept and for how long, what is
refused, and that no failure looks like a success. A real backup and restore: tests/live_backup.py."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "backups")]
import backup  # noqa: E402
import stack  # noqa: E402

NOW = datetime(2026, 3, 1, 2, 40)
KEY = "age1" + "q" * 58
SECRET = "AGE-SECRET-KEY-" + "1ABC"
PYTHON = sys.executable


def name(series: str, days: float, suffix: str = ".dump.age") -> str:
    return f"{series}_{NOW - timedelta(days=days):%Y-%m-%d-%H%M%S}{suffix}"


# === How long the copies stay ===


def test_old_copies_go_and_new_ones_stay():
    names = [name("postgres_shop", days) for days in range(20)]
    assert sorted(backup.expired(names, 14, NOW)) == sorted(name("postgres_shop", days) for days in range(15, 20))
    # Exactly 14 days is not yet older than 14 days; a second more is
    assert backup.expired([name("a", 14), name("a", 0)], 14, NOW) == []
    assert backup.expired([name("a", 14 + 1 / 86400), name("a", 0)], 14, NOW) == [name("a", 14 + 1 / 86400)]


def test_the_last_copy_stays_however_old_it_is():
    broken_for_a_year = [name("mysql_shop", 365 + days, ".sql.gz.age") for days in range(3)]
    assert sorted(backup.expired(broken_for_a_year, 14, NOW)) == sorted(broken_for_a_year[1:])
    # Every database is a series of its own, also when one name begins like another
    two = [name("postgres_shop", 90), name("postgres_shop_old", 90), name("postgres_shop", 1)]
    assert backup.expired(two, 14, NOW) == [name("postgres_shop", 90)]


def test_a_foreign_file_is_not_deleted():
    foreign = ["notes.txt", "before-update.dump.age", "postgres_shop_2020-01-01.dump.age", name("a", 90, ".dump")]
    assert backup.expired([*foreign, name("a", 0)], 14, NOW) == []


def test_a_clock_that_jumped_into_the_future_leaves_the_last_copy():
    names = [name("files", days, ".tar.gz.age") for days in range(5)]
    assert name("files", 0, ".tar.gz.age") not in backup.expired(names, 14, NOW + timedelta(days=4000))


# === Settings ===


def test_settings_have_defaults_and_refuse_nonsense():
    example = backup.read_settings((ROOT / "backups/.env.example").read_text(encoding="utf-8"))
    assert example == backup.SETTINGS  # keys, addresses and tokens are empty in the example
    assert backup.read_settings("BACKUP_DAYS='7'\r\n# X=1\n")["BACKUP_DAYS"] == "7"
    for wrong in ("0", "-1", "two", "1.5"):
        with pytest.raises(backup.Failed):
            backup.read_settings(f"BACKUP_DAYS={wrong}")


@pytest.mark.parametrize("keys", ["", "age1short", SECRET, f"{KEY} -o/etc/passwd"])
def test_without_a_good_key_there_is_no_backup(keys):
    with pytest.raises(backup.Failed) as problem:
        backup.recipients({"BACKUP_AGE_RECIPIENTS": keys})
    assert "SECRET" not in str(problem.value)


def test_directories_of_databases():
    assert backup.database_directories("../data/postgres mysql_data ../data/pg/../redis") == [
        "data/postgres",
        "data/redis",
    ]
    assert backup.database_directories("../../elsewhere /srv/pg") == []


def test_list_of_mirrors():
    assert backup.mirrors((ROOT / "backups/data-mirrors.txt").read_text(encoding="utf-8")) == []
    assert backup.mirrors("# x\n\ndata/a/media\r\ndata/a/other\n") == ["data/a/media", "data/a/other"]
    for wrong in ("data", "/data/a", "data/../docker", "data/a b", "data/./a", "backups/db", "data/a\ndata/a/b"):
        with pytest.raises(backup.Failed):
            backup.mirrors(wrong)


# === A failure anywhere is a failure ===


def test_every_command_of_a_pipe_counts(tmp_path):
    good = [PYTHON, "-c", "import sys; sys.stdout.write(sys.stdin.read().upper())"]
    bad = [PYTHON, "-c", "import sys; print('part'); sys.exit('disk is broken')"]
    assert backup.pipe(good, good, given=b"abc") == b"ABC"
    for commands in ([bad], [bad, good], [good, bad], [good, bad, good]):
        with pytest.raises(backup.Failed, match="disk is broken"):
            backup.pipe(*commands, given=b"abc")
    with pytest.raises(backup.Failed):
        backup.pipe(good, ["no-such-program"])


def test_a_long_input_and_output_do_not_block():
    echo = [PYTHON, "-c", "import sys; [sys.stdout.write(line) for line in sys.stdin]"]
    given = b"0123456789abcdef\n" * 100_000
    assert backup.pipe(echo, given=given).replace(b"\r\n", b"\n") == given


@pytest.fixture
def places(tmp_path, monkeypatch):
    """The two directories of the container; instead of age, a program that turns the text around."""
    for part in ("stack/data/shop/media", "copies/db", "copies/files", "copies/mirror", "copies/state"):
        (tmp_path / part).mkdir(parents=True)
    monkeypatch.setattr(backup, "STACK", tmp_path / "stack")
    monkeypatch.setattr(backup, "COPIES", tmp_path / "copies")
    if os.name == "nt":
        monkeypatch.setattr(
            backup.Copy,
            "write",
            lambda copy, target, *commands, given=b"", warns=(): write(copy, target, commands, given),
        )

    def write(copy, target, commands, given):
        target.write_bytes(Path(commands[0][1]).read_bytes()[::-1] if commands[0][1:] else given[::-1])

    return tmp_path


def new_copy(days: int = 0, key: str = KEY) -> backup.Copy:
    copy = backup.Copy({**backup.SETTINGS, "BACKUP_AGE_RECIPIENTS": key}, NOW + timedelta(days=days))
    copy.age = [PYTHON, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read()[::-1])", key]
    return copy


def test_a_failed_copy_leaves_no_file(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "COPIES", tmp_path)
    (tmp_path / "db").mkdir()
    bad = [PYTHON, "-c", "import sys; print('half of the data'); sys.exit(3)"]
    with pytest.raises(backup.Failed):
        new_copy().save("postgres_shop", ".dump", bad)
    assert list((tmp_path / "db").iterdir()) == []


# === Directories from data-mirrors.txt ===

ROOTS = ["data/shop/media"]


def media(places: Path) -> Path:
    return places / "stack/data/shop/media"


def mirrored(places: Path) -> set[str]:
    root = places / "copies/mirror"
    return {path.relative_to(root).as_posix() for path in root.rglob("*.age")} - {"index.json.age"}


def test_a_file_is_encrypted_once_and_again_if_it_changes(places):
    (media(places) / "a.jpg").write_bytes(b"one")
    first = new_copy()
    backup.copy_mirror(first, ROOTS)
    assert first.size == 3 and mirrored(places) == {"data/shop/media/a.jpg.age"}
    again = new_copy(1)
    backup.copy_mirror(again, ROOTS)
    assert again.size == 0
    (media(places) / "a.jpg").write_bytes(b"three")
    changed = new_copy(2)
    backup.copy_mirror(changed, ROOTS)
    assert changed.size == 5
    other_key = new_copy(3, "age1" + "p" * 58)
    backup.copy_mirror(other_key, ROOTS)
    assert other_key.size == 5


def test_a_deleted_file_stays_for_a_month_and_comes_back_in_time(places):
    for file in ("a.jpg", "b.jpg"):
        (media(places) / file).write_bytes(b"x")
    backup.copy_mirror(new_copy(), ROOTS)
    (media(places) / "a.jpg").unlink()
    for days in (1, 15, 30):  # it is missed for the first time on day 1
        backup.copy_mirror(new_copy(days), ROOTS)
        assert "data/shop/media/a.jpg.age" in mirrored(places)
    backup.copy_mirror(new_copy(31), ROOTS)
    assert mirrored(places) == {"data/shop/media/b.jpg.age"}
    assert backup.read_index()["remote_delete"] == ["data/shop/media/a.jpg"]


def test_a_lost_disk_does_not_empty_the_mirror(places):
    (media(places) / "a.jpg").write_bytes(b"x")
    backup.copy_mirror(new_copy(), ROOTS)
    (media(places) / "a.jpg").unlink()
    (media(places) / "a.jpg").parent.rename(places / "moved")
    for days in (1, 90):
        with pytest.raises(backup.Failed, match="data/shop/media"):
            backup.copy_mirror(new_copy(days), ROOTS)
    media(places).mkdir()  # empty: a disk that is not mounted looks like this
    with pytest.raises(backup.Failed):
        backup.copy_mirror(new_copy(180), ROOTS)
    assert mirrored(places) == {"data/shop/media/a.jpg.age"}


def test_a_directory_taken_from_the_list_is_not_restored_over_newer_files(places):
    (media(places) / "a.jpg").write_bytes(b"x")
    backup.copy_mirror(new_copy(), ROOTS)
    backup.copy_mirror(new_copy(1), [])
    index = backup.read_index()
    assert index["files"] == {} and list(index["missing"]) == ["data/shop/media/a.jpg"]


# === stack.py ===


@pytest.fixture
def here(tmp_path, monkeypatch):
    for part in ("backups/db", "backups/files", "docker", "logs"):
        (tmp_path / part).mkdir(parents=True)
    (tmp_path / "backups/.env.example").write_bytes((ROOT / "backups/.env.example").read_bytes())
    (tmp_path / "docker/.env").write_text("TZ=UTC\n", encoding="utf-8")
    for attribute, value in {
        "ROOT": tmp_path,
        "DOCKER": tmp_path / "docker",
        "ENV_FILE": tmp_path / "docker/.env",
        "BACKUPS": tmp_path / "backups",
    }.items():
        monkeypatch.setattr(stack, attribute, value)
    return tmp_path


def pretend(monkeypatch, output: str, code: int) -> list[tuple[str, str, str]]:
    """The container answers this; the notifications are only written down."""
    told = []
    program = f"import sys; sys.stdout.buffer.write({output.encode()!r}); sys.exit({code})"
    monkeypatch.setattr(stack, "in_backup", lambda *args, **_kwargs: [PYTHON, "-c", program])
    monkeypatch.setattr(stack, "notify_about_backup", lambda *args: told.append(args) or "")
    return told


@pytest.mark.parametrize(
    ("output", "code", "status", "exit_code"),
    [
        ("Copied: databases 2\n", 0, "ok", 0),
        ("WARNING tar: a: file changed as we read it\nCopied: databases 2\n", 0, "warning", 0),
        ("ERROR MySQL: no answer\nNOT everything is copied: databases 1\nFailed: MySQL\n", 1, "error", 1),
        ("", 137, "error", 1),  # killed: out of memory, `docker stop`
    ],
)
def test_result_is_in_the_exit_code_the_log_and_the_notification(here, monkeypatch, output, code, status, exit_code):
    told = pretend(monkeypatch, output, code)
    try:
        result = stack.main(["backup"])
    except SystemExit as stopped:
        result = stopped.code
    assert result == exit_code
    assert [one[0] for one in told] == [status]
    log = (here / "logs/backup.log").read_text(encoding="utf-8")
    assert all(line in log for line in output.splitlines()) and ("ERROR" in log) == bool(code)


def test_failure_of_docker_itself_is_told_too(here, monkeypatch):
    told = pretend(monkeypatch, "", 0)
    monkeypatch.setattr(stack, "in_backup", lambda *args, **_kwargs: ["no-such-docker"])
    with pytest.raises(SystemExit):
        stack.main(["backup"])
    assert told[0][0] == "error" and "docker" in told[0][1]
    assert "ERROR" in (here / "logs/backup.log").read_text(encoding="utf-8")


def test_notification_is_off_by_default_and_its_failure_does_not_spoil_the_backup(here, monkeypatch):
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs["input"]))
        return subprocess.CompletedProcess(command, 1, b"", b"the api is not available")

    monkeypatch.setattr(stack.subprocess, "run", run)
    assert stack.notify_about_backup("ok", "Copied", "") == "" and calls == []
    (here / "backups/.env").write_text("NOTIFY_URL=http://127.0.0.1:1\nNOTIFY_TOKEN=very-secret\n", encoding="utf-8")
    assert "not available" in stack.notify_about_backup("error", "NOT everything", "ERROR MySQL")
    command, given = calls[0]
    assert "very-secret" not in " ".join(command) and given == b"ERROR MySQL"


def test_backup_key(here, capsys):
    assert stack.main(["backup-key", SECRET]) == 1
    printed = "".join(capsys.readouterr())
    assert SECRET not in printed and not (here / "backups/.env").exists()
    assert stack.main(["backup-key", "age1short"]) == 1
    assert stack.main(["backup-key", KEY, KEY.replace("q", "p")]) == 0
    text = (here / "backups/.env").read_text(encoding="utf-8")
    assert f"BACKUP_AGE_RECIPIENTS={KEY} {KEY.replace('q', 'p')}\n" in text and "BACKUP_DAYS=14\n" in text


def test_up_reminds_about_backups(here, capsys):
    stack.remind_about_backups()
    assert "off" in capsys.readouterr().out
    (here / "backups/.env").write_text(f"BACKUP_AGE_RECIPIENTS={KEY}\n", encoding="utf-8")
    stack.remind_about_backups()
    assert "no complete backup" in capsys.readouterr().out
    (here / "backups/state").mkdir()
    for days, warns in ((1, False), (5, True)):
        stamp = int(stack.time.time()) - days * 86400
        (here / "backups/state/last_good.txt").write_text(f"{stamp}\n", encoding="utf-8")
        stack.remind_about_backups()
        assert ("WARNING" in capsys.readouterr().out) == warns


def test_the_newest_copy_is_taken_and_only_of_that_database(here):
    names = [name("postgres_shop", 2), name("postgres_shop", 1), name("postgres_shop_old", 0)]
    for one in names:
        (here / "backups/db" / one).write_bytes(b"x")
    assert stack.newest_copy("postgres_shop") == f"db/{names[1]}"
    assert stack.newest_copy("postgres_shop", f"backups/db/{names[0]}") == f"db/{names[0]}"
    for series, chosen in (("postgres_other", None), ("postgres_shop", names[2])):
        with pytest.raises(stack.Problem):
            stack.newest_copy(series, chosen)


@pytest.mark.parametrize(
    "words",
    [
        ["postgres"],
        ["redis", "shop"],
        ["postgres", "shop", "--as", "look", "--replace"],
        ["files", "--replace"],
        ["server", "--from", "x"],
        ["mysql", "shop", "--to", "x"],
    ],
)
def test_restore_refuses_what_makes_no_sense(here, monkeypatch, words):
    monkeypatch.setattr(stack.subprocess, "run", lambda *_args, **_kwargs: pytest.fail("docker must not start"))
    assert stack.main(["restore", *words]) == 1


def test_files_are_not_restored_over_others(here, monkeypatch, capsys):
    (here / "backups/files" / name("files", 1, ".tar.gz.age")).write_bytes(b"x")
    assert stack.main(["restore", "files", "--to", str(here / "docker")]) == 1
    assert "not empty" in capsys.readouterr().err


def test_a_text_that_is_not_a_secret_key_is_refused(monkeypatch):
    monkeypatch.setattr(stack.sys, "stdin", io.StringIO(f"{KEY}\n"))
    with pytest.raises(stack.Problem):
        stack.secret_key()
    with pytest.raises(backup.Failed):
        backup.Secret(KEY)
    text = f"# created: 2026-01-01\n# public key: age1x\n{SECRET}\n"
    assert backup.Secret(text).given == f"{SECRET}\n".encode()


def test_index_of_mirrors_is_valid_json(places):
    backup.write_index({"files": {"data/a/фото.jpg": [1]}})
    assert json.loads((places / "copies/state/mirror.json").read_text(encoding="utf-8"))["files"]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
