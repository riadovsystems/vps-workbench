"""Перевірка `dev/tools/finish_item.py` на тимчасовому git-репозиторії.

Покриває: успіх (Ruff по змінених файлах, `[x]` у плані й BACKLOG, запис у PROGRESS, коміт із
кінцевим рядком, вивід коротший за 15 рядків), провал перевірки й провал Ruff (стан-файли й
коміт не чіпаються), невідомий пункт (нічого не змінено).

Запуск: python tests/check_finish_item.py
"""

# ruff: noqa: S603, S604, S607  # тест запускає git і скрипт у тимчасовому репозиторії

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "dev" / "tools" / "finish_item.py"
TRAILER = "Co-Authored-By: Test <test@example.com>"
errors: list[str] = []

PLAN = "# План\n\n## NEW-01. Перший `[~]`\n\nтекст\n\n## NEW-02. Другий\n"
BACKLOG = "# BACKLOG\n\n- [~] NEW-01. Перший\n- [ ] NEW-02. Другий\n"
PROGRESS = "# PROGRESS\n\nвступ\n\n---\n\n## 2026-01-01 — старий запис\n\n---\n"


def check(cond: bool, msg: str) -> None:
    if not cond:
        errors.append(msg)


def git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8", check=True)
    return proc.stdout.strip()


def make_repo(tmp: Path) -> Path:
    repo = tmp / "repo"
    (repo / "dev" / "docs").mkdir(parents=True)
    (repo / "dev" / "tools").mkdir()
    shutil.copy(SCRIPT, repo / "dev" / "tools" / "finish_item.py")
    (repo / "dev" / "docs" / "ПЛАН_0001_тест.md").write_text(PLAN, encoding="utf-8")
    (repo / "dev" / "docs" / "BACKLOG.md").write_text(BACKLOG, encoding="utf-8")
    (repo / "dev" / "docs" / "PROGRESS.md").write_text(PROGRESS, encoding="utf-8")
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "T")
    git(repo, "config", "core.autocrlf", "false")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "старт")
    return repo


def finish(repo: Path, item: str, *extra: str) -> tuple[int, str]:
    cmd = [
        sys.executable,
        str(repo / "dev" / "tools" / "finish_item.py"),
        item,
        "--title", "заголовок",
        "--changed", "зміна",
        "--checks", "перевірки",
        "--risk", "ризик",
        *(() if "--deploy" in extra else ("--deploy", "не потрібен")),
        "--message", f"ПЛАН_0001 {item}: тест",
        "--trailer", TRAILER,
        "--root", str(repo),
        *extra,
    ]  # fmt: skip
    proc = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def state(repo: Path) -> tuple[str, str, str, str]:
    d = repo / "dev" / "docs"
    return (
        (d / "ПЛАН_0001_тест.md").read_text(encoding="utf-8"),
        (d / "BACKLOG.md").read_text(encoding="utf-8"),
        (d / "PROGRESS.md").read_text(encoding="utf-8"),
        git(repo, "rev-list", "--count", "HEAD"),
    )


def has_ruff() -> bool:
    """Ruff, який знайде сам інструмент (`python -m ruff` або `ruff` з PATH) — та сама логіка, що в скрипті."""
    spec = importlib.util.spec_from_file_location("finish_item_ruff", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return subprocess.run([*mod.ruff_command(), "--version"], capture_output=True, check=False).returncode == 0


def main() -> int:
    ok_check = f'"{sys.executable}" -c "print(1)"'
    bad_check = f'"{sys.executable}" -c "import sys; print(\'ПОМИЛКА тесту\'); sys.exit(3)"'
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)

        # mark_plan: обидва формати заголовка.
        spec = importlib.util.spec_from_file_location("finish_item_mod", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for status in (" ", "~", "!", "x"):
            res = mod.mark_plan(f"# П\n\n## [{status}] NEW-33. Назва\n\n## [ ] NEW-34. Інша\n", "NEW-33")
            want = "# П\n\n## [x] NEW-33. Назва\n\n## [ ] NEW-34. Інша\n"
            check(res == want, f"mark_plan префікс [{status}]: {res!r}")
        res = mod.mark_plan("## NEW-33. Назва `[~]`\r\n", "NEW-33")
        check(res == "## NEW-33. Назва `[x]`\r\n", f"mark_plan хвіст: {res!r}")
        check(mod.mark_plan("## [ ] NEW-330. X\n", "NEW-33") is None, "mark_plan: NEW-330 не має збігатися з NEW-33")

        # add_progress: формат-список (без `---`), LF і CRLF; старий формат із `---`.
        lst = "# PROGRESS — X\n\n- 2026-01-01 — старий.\n\n- 2025-12-31 — давніший.\n"
        res = mod.add_progress(lst, "2026-02-02 — ПЛАН_0001 NEW-05: назва", "Зроблено.", "ruff ок.", "низький")
        want = (
            "# PROGRESS — X\n\n- 2026-02-02 — ПЛАН_0001 NEW-05: назва: "
            "Зроблено. Перевірки: ruff ок. Ризик: низький.\n\n"
            "- 2026-01-01 — старий.\n\n- 2025-12-31 — давніший.\n"
        )
        check(res == want, f"add_progress список: {res!r}")
        res = mod.add_progress(lst.replace("\n", "\r\n"), "H", "З.", "п", "р")
        check(
            res is not None and "\n" not in res.replace("\r\n", "") and res.startswith("# PROGRESS — X\r\n\r\n- H: З."),
            f"add_progress список CRLF: {res!r}",
        )
        res = mod.add_progress(PROGRESS, "H", "З", "п", "р")
        check(res is not None and res.startswith("# PROGRESS\n\nвступ\n\n---\n\n## H\n"), f"add_progress ---: {res!r}")

        # add_progress з деплоєм: рядок у обох форматах.
        res = mod.add_progress(lst, "H", "З.", "п", "р", "не потрібен")
        check(res is not None and "Ризик: р. Деплой: не потрібен.\n" in res, f"add_progress деплой список: {res!r}")
        res = mod.add_progress(PROGRESS, "H", "З", "п", "р", "чекає")
        check(
            res is not None and "**Ризик.** р\n\n**Деплой.** чекає\n\n---\n" in res, f"add_progress деплой ---: {res!r}"
        )

        # normalize_deploy: три значення, решта — None.
        nd = mod.normalize_deploy
        check(nd("не потрібен") == "не потрібен", "normalize_deploy: не потрібен")
        check(nd("чекає") == "чекає — «Кроки деплою» BACKLOG", "normalize_deploy: чекає")
        check(nd("виконано 2026-12-17, 5016a4c5") == "виконано 2026-12-17, 5016a4c5", "normalize_deploy: виконано")
        for bad in (
            None,
            "",
            "так",
            "виконано",
            "виконано 2026-12-17",
            "виконано 17.12.2026, 5016a4c",
            "виконано 2026-12-17, zzz",
        ):
            check(nd(bad) is None, f"normalize_deploy: {bad!r} має відхилятись")

        # Успіх.
        repo = make_repo(tmp)
        (repo / "mod.py").write_text("import os\nx=1\n", encoding="utf-8")  # F401 + формат: Ruff виправить
        extra = ("--check", ok_check) + (() if has_ruff() else ("--no-ruff",))
        code, out = finish(repo, "NEW-01", *extra)
        plan, backlog, progress, count = state(repo)
        check(code == 0, f"успіх: код {code}, вивід: {out}")
        check(len(out.strip().splitlines()) < 15, f"успіх: вивід довший за 14 рядків:\n{out}")
        check("## NEW-01. Перший `[x]`" in plan, "успіх: план не позначено [x]")
        check("NEW-02. Другий\n" in plan and "`[x]`" not in plan.split("NEW-02")[1], "успіх: зачеплено NEW-02")
        check("- [x] NEW-01." in backlog and "- [ ] NEW-02." in backlog, f"успіх: BACKLOG {backlog!r}")
        check(
            "NEW-01: заголовок" in progress and progress.index("NEW-01: заголовок") < progress.index("старий запис"),
            f"успіх: запис не зверху (код {code}): {out}",
        )
        check("**Ризик.** ризик" in progress, "успіх: у PROGRESS немає блоку «Ризик»")
        check("**Деплой.** не потрібен" in progress, "успіх: у PROGRESS немає рядка «Деплой»")
        check(count == "2", f"успіх: комітів {count}, очікувалось 2")
        check(TRAILER in git(repo, "log", "-1", "--format=%B"), "успіх: немає кінцевого рядка коміту")
        check(git(repo, "status", "--porcelain") == "", "успіх: робоче дерево не чисте після коміту")
        if has_ruff():
            check("import os" not in (repo / "mod.py").read_text(encoding="utf-8"), "успіх: Ruff не прибрав F401")

        # Провал перевірки: стан і коміт не змінились, у виводі назва й початок помилки.
        repo = make_repo(tmp / "b")
        before = state(repo)
        code, out = finish(repo, "NEW-01", "--check", bad_check, "--no-ruff")
        check(code == 1, f"провал перевірки: код {code}")
        check(state(repo) == before, "провал перевірки: стан-файли або коміт змінились")
        check("ПОМИЛКА тесту" in out and "код 3" in out, f"провал перевірки: вивід без причини:\n{out}")
        check(len(out.strip().splitlines()) < 15, "провал перевірки: вивід задовгий")

        # Провал Ruff (синтаксична помилка).
        if has_ruff():
            repo = make_repo(tmp / "c")
            (repo / "broken.py").write_text("def f(:\n", encoding="utf-8")
            before = state(repo)
            code, out = finish(repo, "NEW-01")
            check(code == 1, f"провал Ruff: код {code}")
            check(state(repo) == before, "провал Ruff: стан-файли або коміт змінились")
            check("ruff" in out, f"провал Ruff: у виводі немає ruff:\n{out}")

        # Без --deploy й з хибним значенням: відмова, нічого не змінено.
        repo = make_repo(tmp / "e")
        before = state(repo)
        script = str(repo / "dev" / "tools" / "finish_item.py")
        cmd = [sys.executable, script, "NEW-01", "--title", "з", "--changed", "з", "--checks", "п", "--risk", "р"]
        cmd += ["--message", "m", "--root", str(repo), "--no-ruff"]
        proc = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
        check(proc.returncode == 1 and "--deploy" in proc.stdout, f"без --deploy: код {proc.returncode}: {proc.stdout}")
        check(state(repo) == before, "без --deploy: стан змінено")
        code, out = finish(repo, "NEW-01", "--no-ruff", "--deploy", "потім")
        check(code == 1 and state(repo) == before, f"хибний --deploy: код {code}, стан змінено")

        # Невідомий пункт.
        repo = make_repo(tmp / "d")
        before = state(repo)
        code, out = finish(repo, "NEW-99", "--no-ruff")
        check(code == 1 and state(repo) == before, f"невідомий пункт: код {code}, стан змінено")

    if errors:
        for err in errors:
            print(f"FAIL {err}")
        return 1
    print("OK   check_finish_item: успіх, --deploy, провал перевірки, провал Ruff, невідомий пункт")
    return 0


if __name__ == "__main__":
    sys.exit(main())
