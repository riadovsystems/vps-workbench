"""Закриття пункту плану одним викликом.

Робить за один запуск те, на що раніше йшло 10+ окремих викликів:

1. збирає змінені файли з `git status` і проганяє Ruff лише по ним (`check --fix`, `format`,
   підсумкова `check`) — не по всьому репозиторію;
2. запускає перевірки проєкту (`--check "<команда>"`, можна кілька, плюс `checks` із конфігу
   `dev/tools/finish_item.json`: `{"checks": ["python tests/check_x.py"]}`) і, якщо є конфіг
   `dev/tools/run_tests.json`, тести зміненого модуля: `run_tests.py --changed` (`--no-tests` вимикає);
3. ставить `[x]` у заголовку пункту плану й у рядку `BACKLOG.md`;
4. дописує запис у `dev/docs/PROGRESS.md` з аргументів (`--title`, `--changed`, `--checks`, `--risk`, `--deploy`);
5. робить `git commit` (без push) із повідомлення `--message`.

Провал Ruff чи будь-якої перевірки зупиняє все до кроку 3: стан-файли й коміт не чіпаються, друкуються
лише назви збійних кроків і перші рядки їхнього виводу. Успіх — менше 15 рядків.

    python dev/tools/finish_item.py NEW-08 --title "..." --changed "..." --checks "..." --risk "..." \\
        --deploy "не потрібен" --message "ПЛАН_0001 NEW-08: ..." --trailer "Co-Authored-By: Ім'я <пошта>"

`--deploy` обов'язковий (без нього відмова до будь-яких змін): `не потрібен` | `чекає` (кроки деплою в
BACKLOG) | `виконано <РРРР-ММ-ДД>, <коміт>`; скрипт пише його рядком «Деплой» у запис PROGRESS.

Кінцевий рядок коміту (`--trailer`, можна кілька) не зашитий у скрипт: його задає платформа агента.
Ruff пропускається лише явним `--no-ruff` (проєкт без Ruff). Стандартна бібліотека, без мережі.
"""

# ruff: noqa: S603, S604, S607  # команди перевірок задає сам проєкт (аргументи й конфіг), git — з PATH

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

HEAD_LINES = 8  # скільки перших рядків виводу показувати при провалі
PLAN_GLOB = "ПЛАН_*.md"
DEPLOY_WAITING = "чекає — «Кроки деплою» BACKLOG"
DEPLOY_DONE_RE = re.compile(r"^виконано \d{4}-\d{2}-\d{2}, [0-9a-f]{7,40}$")


def normalize_deploy(value: str | None) -> str | None:
    """Значення `--deploy` -> текст рядка «Деплой»; None, якщо воно не одне з трьох допустимих."""
    v = " ".join((value or "").split())
    if v == "не потрібен":
        return v
    if v in {"чекає", DEPLOY_WAITING}:
        return DEPLOY_WAITING
    return v if DEPLOY_DONE_RE.match(v) else None


def run(cmd: str | list[str], cwd: Path, *, shell: bool = False, timeout: int = 900) -> tuple[int, str]:
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    try:
        proc = subprocess.run(cmd, cwd=cwd, shell=shell, capture_output=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return 124, f"перевищено ліміт {timeout} с"
    except OSError as exc:
        return 127, str(exc)
    out = (proc.stdout + proc.stderr).decode("utf-8", errors="replace")
    return proc.returncode, out.strip()


def head(text: str, n: int = HEAD_LINES) -> str:
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    more = f"\n    … ще {len(lines) - n} рядків" if len(lines) > n else ""
    return "\n".join("    " + line for line in lines[:n]) + more


def ruff_command() -> list[str]:
    """`python -m ruff`, якщо Ruff встановлено в цьому інтерпретаторі, інакше `ruff` з PATH (глобальний)."""
    if importlib.util.find_spec("ruff") is not None:
        return [sys.executable, "-m", "ruff"]
    exe = shutil.which("ruff")
    return [exe] if exe else [sys.executable, "-m", "ruff"]


def git_root(start: Path) -> Path:
    code, out = run(["git", "rev-parse", "--show-toplevel"], start)
    if code != 0:
        raise SystemExit("failed: це не git-репозиторій")
    return Path(out)


def changed_files(root: Path) -> list[str]:
    """Змінені, нові й видалені шляхи відносно кореня."""
    proc = subprocess.run(
        ["git", "status", "--porcelain", "-z", "--untracked-files=all"],
        cwd=root,
        capture_output=True,
        check=True,
    )
    parts = proc.stdout.decode("utf-8", errors="replace").split("\0")
    paths: list[str] = []
    i = 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        status, path = entry[:2], entry[3:]
        if "R" in status or "C" in status:  # у -z після запису йде ще старий шлях
            i += 1
        paths.append(path)
    return paths


def load_config(root: Path) -> dict:
    cfg = root / "dev" / "tools" / "finish_item.json"
    if cfg.is_file():
        return json.loads(cfg.read_text(encoding="utf-8"))
    return {}


def read_text(path: Path) -> str:
    with path.open(encoding="utf-8", newline="") as fh:
        return fh.read()


def write_text(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def mark_plan(text: str, item: str) -> str | None:
    """Заголовок `## NEW-08. ... `[~]`` або `## [~] NEW-08. ...` -> `[x]`; None, якщо заголовка немає."""
    head_re = re.compile(rf"^##\s+(?:\[[ ~x!]\]\s+)?{re.escape(item)}(?![0-9A-Za-z])")
    prefix_re = re.compile(r"^(##\s+)\[[ ~x!]\]\s+")
    tail_re = re.compile(r"\s*`\[[ ~x!]\]`\s*$")
    out, found = [], False
    for line in text.splitlines(keepends=True):
        if not found and head_re.match(line):
            found = True
            body = line.rstrip("\r\n")
            eol = line[len(body) :]
            if prefix_re.match(body):
                line = prefix_re.sub(r"\1[x] ", body)
                line = tail_re.sub("", line).rstrip() + eol
            else:
                line = tail_re.sub("", body).rstrip() + " `[x]`" + eol
        out.append(line)
    return "".join(out) if found else None


def mark_backlog(text: str, item: str) -> str | None:
    """Рядок `- [~] NEW-08. ...` -> `- [x] ...`; None, якщо рядка немає."""
    line_re = re.compile(rf"^(\s*[-*]\s+)\[[ ~x!]\](\s+{re.escape(item)}(?![0-9A-Za-z]))", re.M)
    new, count = line_re.subn(r"\1[x]\2", text, count=1)
    return new if count else None


def add_progress(text: str, header: str, changed: str, checks: str, risk: str, deploy: str = "") -> str | None:
    """Запис зверху: після першого `---` (старий формат) або списком після заголовка `# …`."""
    eol = "\r\n" if "\r\n" in text else "\n"
    # Файл-список: після заголовка `# …` записи `- дата — текст`, без роздільників `---`.
    head = re.match(r"(#[^\r\n]*\r?\n(?:[ \t]*\r?\n)*)", text)
    first = text[head.end() :] if head else ""
    if head and (first.startswith("- ") or not re.search(r"^---[ \t]*\r?$", text, re.M)):

        def tidy(s: str) -> str:
            return s.strip().rstrip(".")

        dep_inline = f" Деплой: {tidy(deploy)}." if deploy else ""
        line = f"- {header}: {changed.strip()} Перевірки: {tidy(checks)}. Ризик: {tidy(risk)}.{dep_inline}{eol}{eol}"
        return text[: head.end()] + line + first
    entry = (
        f"## {header}{eol}{eol}**Що змінилось.** {changed}{eol}{eol}"
        f"**Перевірки.** {checks}{eol}{eol}**Ризик.** {risk}{eol}{eol}"
        f"{f'**Деплой.** {deploy}{eol}{eol}' if deploy else ''}---{eol}{eol}"
    )
    m = re.search(r"^---[ \t]*\r?\n(\r?\n)?", text, re.M)
    if not m:
        return None
    return text[: m.end()] + entry + text[m.end() :]


def find_plan(root: Path, explicit: str | None) -> Path:
    if explicit:
        return root / explicit
    plans = sorted((root / "dev" / "docs").glob(PLAN_GLOB))
    if len(plans) != 1:
        raise SystemExit(f"failed: потрібен рівно один план dev/docs/{PLAN_GLOB}, знайдено {len(plans)}; --plan")
    return plans[0]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Закрити пункт плану: Ruff, перевірки, [x], PROGRESS, коміт.")
    ap.add_argument("item", help="номер пункту, наприклад NEW-08")
    ap.add_argument("--title", required=True, help="заголовок запису PROGRESS після «NEW-xx: »")
    ap.add_argument("--changed", required=True, help="«Що змінилось»")
    ap.add_argument("--checks", required=True, help="«Перевірки» (текст для PROGRESS)")
    ap.add_argument("--risk", required=True, help="«Ризик»")
    ap.add_argument("--deploy", help="стан деплою: не потрібен | чекає | виконано <РРРР-ММ-ДД>, <коміт> (обов'язково)")
    ap.add_argument("--message", required=True, help="повідомлення коміту (перший рядок — заголовок)")
    ap.add_argument("--trailer", action="append", default=[], help="кінцевий рядок коміту (Co-Authored-By ...)")
    ap.add_argument("--check", action="append", default=[], help="команда перевірки; можна кілька")
    ap.add_argument("--plan", help="шлях до плану від кореня (за замовчуванням єдиний dev/docs/ПЛАН_*.md)")
    ap.add_argument("--no-ruff", action="store_true", help="проєкт без Ruff")
    ap.add_argument("--no-tests", action="store_true", help="не запускати run_tests.py --changed")
    ap.add_argument("--root", default=".", help="тека всередині git-репозиторію")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # консоль Windows у cp1251 не друкує все, що є в повідомленнях
        stream.reconfigure(encoding="utf-8", errors="replace")

    deploy = normalize_deploy(args.deploy)
    if deploy is None:
        print(
            "FAIL: потрібен --deploy: «не потрібен» | «чекає» (кроки деплою в BACKLOG) | "
            f"«виконано РРРР-ММ-ДД, <коміт>»; отримано {args.deploy!r}; нічого не змінено"
        )
        return 1

    root = git_root(Path(args.root).resolve())
    plan = find_plan(root, args.plan)
    backlog = root / "dev" / "docs" / "BACKLOG.md"
    progress = root / "dev" / "docs" / "PROGRESS.md"
    item = args.item.strip()

    # Крок 0: пункт є в плані й BACKLOG, PROGRESS має роздільник — до будь-яких змін.
    missing = [p.name for p in (plan, backlog, progress) if not p.is_file()]
    if missing:
        print(f"FAIL {item}: немає файлів {', '.join(missing)}")
        return 1
    originals = {p: read_text(p) for p in (plan, backlog, progress)}
    plan_no = re.search(r"ПЛАН_(\d+)", plan.name)
    prefix = f"ПЛАН_{plan_no.group(1)} " if plan_no else ""
    header = f"{date.today().isoformat()} — {prefix}{item}: {args.title}"
    new_plan = mark_plan(originals[plan], item)
    new_backlog = mark_backlog(originals[backlog], item)
    new_progress = add_progress(originals[progress], header, args.changed, args.checks, args.risk, deploy)
    for name, val in (
        ("план: немає пункту", new_plan),
        ("BACKLOG: немає пункту", new_backlog),
        ("PROGRESS: немає «---» і заголовка «# …»", new_progress),
    ):
        if val is None:
            print(f"FAIL {item}: {name}; нічого не змінено")
            return 1

    files = [f for f in changed_files(root) if not (root / f).is_dir()]
    failures: list[str] = []
    steps: list[str] = []

    # Крок 1: Ruff лише по змінених .py, що існують.
    py_files = [f for f in files if f.endswith(".py") and (root / f).is_file()]
    if py_files and not args.no_ruff:
        ruff = ruff_command()
        for label, cmd in (
            ("ruff check --fix", [*ruff, "check", "--fix", "--quiet", *py_files]),
            ("ruff format", [*ruff, "format", "--quiet", *py_files]),
            ("ruff check", [*ruff, "check", "--quiet", *py_files]),
        ):
            code, out = run(cmd, root)
            if code != 0:
                failures.append(f"{label} (код {code})\n{head(out)}")
                break
        else:
            steps.append(f"ruff: {len(py_files)} файл(ів) чисто")
    elif not args.no_ruff:
        steps.append("ruff: змінених .py немає")

    # Крок 2: перевірки проєкту (без ранньої зупинки на Ruff, щоб видно було всі збої одразу).
    for cmd in [*load_config(root).get("checks", []), *args.check]:
        code, out = run(cmd, root, shell=True)
        if code != 0:
            failures.append(f"перевірка `{cmd}` (код {code})\n{head(out)}")
        else:
            steps.append(f"ok: {cmd}")

    # Тести зміненого модуля: лише якщо в проєкті є і скрипт, і його конфіг.
    runner = root / "dev" / "tools" / "run_tests.py"
    if not args.no_tests and runner.is_file() and (root / "dev" / "tools" / "run_tests.json").is_file():
        code, out = run([sys.executable, str(runner), "--changed", "--root", str(root)], root)
        if code != 0:
            failures.append(f"тести (код {code})\n{head(out)}")
        else:
            steps.append(out.splitlines()[-1] if out else "ok: run_tests --changed")

    if failures:
        print(f"FAIL {item}: стан-файли й коміт не чіпано ({len(failures)} збій(ів))")
        for f in failures:
            print(f"  - {f}")
        return 1

    # Кроки 3-5: стан-файли й коміт; при збої коміту стан-файли відкочуються.
    write_text(plan, new_plan or "")
    write_text(backlog, new_backlog or "")
    write_text(progress, new_progress or "")
    state = [p.relative_to(root).as_posix() for p in (plan, backlog, progress)]
    to_add = sorted({*files, *state})
    msg = args.message.rstrip() + ("\n\n" + "\n".join(args.trailer) if args.trailer else "") + "\n"
    code, out = run(["git", "add", "-A", "--", *to_add], root)
    if code == 0:
        proc = subprocess.run(["git", "commit", "-F", "-"], cwd=root, input=msg.encode("utf-8"), capture_output=True)
        code = proc.returncode
        out = (proc.stdout + proc.stderr).decode("utf-8", errors="replace")
    if code != 0:
        for p, text in originals.items():
            write_text(p, text)
        run(["git", "reset", "-q", "--", *to_add], root)
        print(f"FAIL {item}: коміт не вдався, стан-файли відкочено\n{head(out)}")
        return 1

    _, sha = run(["git", "rev-parse", "--short", "HEAD"], root)
    print(f"OK {item}: закрито")
    for s in steps:
        print(f"  {s}")
    print(f"  [x] у {plan.name} і BACKLOG, запис у PROGRESS")
    print(f"  коміт {sha} ({len(to_add)} файл(ів)), без push")
    return 0


if __name__ == "__main__":
    sys.exit(main())
