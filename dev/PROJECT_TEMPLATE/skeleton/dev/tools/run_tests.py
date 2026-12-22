"""Рівні тестів: запуск лише потрібних тестів проєкту.

    python dev/tools/run_tests.py --changed   # під час роботи: тести зміненого модуля (без `slow`)
    python dev/tools/run_tests.py --fast      # весь набір, крім `slow` (перед комітом ядра)
    python dev/tools/run_tests.py --all       # усе, разом зі `slow` (перед деплоєм, закриття плану)
    python dev/tools/run_tests.py --suggest-map > draft.json   # чернетка `map`/`core` + файли без тестів (stderr)
    python dev/tools/run_tests.py --changed --files a.py b.py  # змінені файли задано вручну, а не з `git status`

Конфіг проєкту `dev/tools/run_tests.json` (усе, крім `tests`, необов'язкове):

    {
      "tests": ["tests/check_*.py"],             // весь набір (glob від кореня)
      "map": {"src/billing/": ["tests/check_billing*.py"]},   // тека/glob коду -> тести
      "core": ["src/settings.py", "src/models/", "src/utils/"],  // спільне ядро -> ВЕСЬ набір
      "slow": ["tests/check_site_consent.py"],   // повільні: лише `--all`; `--changed`/`--fast` їх пропускають
      "ignore": ["*.md"],                        // файли, що тестів не потребують (за замовчуванням *.md)
      "jobs": 4,                                 // паралельних процесів (типово ядра / 2; `--jobs N` перебиває)
      "timeout": 1800,                           // ліміт одного процесу тесту, с (типово 1800)
      "runner": "python -m pytest -q {files}", // усе одним процесом; без «runner» кожен файл — `python файл`
      "pytest": "python -m pytest -q",         // змішаний набір: `test_*.py` — одним pytest, решта — скриптами
      "python": ".venv\\Scripts\\python.exe"        // інтерпретатор скриптів (типово той, що запускає раннер)
    }

Шлях у `map`/`core`/`ignore`/`slow`, що закінчується на `/`, — префікс теки, інакше glob (`*` перетинає `/`).
`--changed` бере змінені файли з `git status`: змінений тест запускається сам; файл із `map` — його тести;
файл із `core` — весь набір; файл, не зіставлений ні з чим, — теж ВЕСЬ набір (не «нічого»). `slow`-тести
`--changed` не запускає (виняток: сам змінений slow-тест); про пропуск каже рядок виводу.

Поштучні `check_*.py` ідуть паралельно пулом (`jobs`); усі збої збираються, а не лише перший. З `{files}` у `runner`
весь набір іде одним процесом; якщо `runner` — `… -m pytest …` і встановлено `pytest-xdist`, додається `-n auto`
(`"xdist": false` вимикає). Для pytest список файлів іде через файл аргументів `@файл`
(pytest >= 8.2; ліміт cmd.exe — 8191 символ). У виводі — час кожного тесту й загальний; тест > 60 с позначається
«повільний» із підказкою внести його в `slow`. Без конфігу — не збій: порада (`--suggest-map` складе карту) і запуск
усіх `tests/check_*.py` (чи `tests/test_*.py` через pytest). Збій: код 1 і перші рядки виводу збійних тестів.
`--suggest-map` не запускає тестів: за структурою (apps/<x>/, src/<x>/, тека верхнього рівня) і AST-імпортами тестів
складає `map` (модуль -> тести, що його імпортують чи лежать у його теці), `core` (settings, conftest.py, migrations,
utils, requirements*, pyproject) і друкує JSON у stdout, а файли коду без жодного тесту — у stderr. Блок без тестів
у `map` не потрапляє, тож його зміна запускає ВЕСЬ набір (безпечний бік).
Стандартна бібліотека, без мережі.
"""

# ruff: noqa: S603, S604, S607  # команди тестів задає сам проєкт (конфіг), git — з PATH

from __future__ import annotations

import argparse
import ast
import fnmatch
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CONFIG = Path("dev") / "tools" / "run_tests.json"
DEFAULT_IGNORE = ["*.md"]
HEAD_LINES = 8
SLOW_SECONDS = 60
DEFAULT_TIMEOUT = 1800  # секунд на один процес тесту (скрипт чи весь pytest); `timeout` у конфігу перебиває


def run(cmd: str | list[str], cwd: Path, *, shell: bool = False, timeout: float = DEFAULT_TIMEOUT) -> tuple[int, str]:
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    try:
        proc = subprocess.run(cmd, cwd=cwd, shell=shell, capture_output=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return 124, f"перевищено ліміт {timeout} с"
    except OSError as exc:
        return 127, str(exc)
    return proc.returncode, (proc.stdout + proc.stderr).decode("utf-8", errors="replace").strip()


def head(text: str, n: int = HEAD_LINES) -> str:
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    more = f"\n      … ще {len(lines) - n} рядків" if len(lines) > n else ""
    return "\n".join("      " + line for line in lines[:n]) + more


def matches(path: str, pattern: str) -> bool:
    if pattern.endswith("/"):
        return path.startswith(pattern)
    return fnmatch.fnmatchcase(path, pattern)


def any_match(path: str, patterns: list[str]) -> bool:
    return any(matches(path, p) for p in patterns)


def git_root(start: Path) -> Path:
    code, out = run(["git", "rev-parse", "--show-toplevel"], start)
    if code != 0:
        raise SystemExit("failed: це не git-репозиторій")
    return Path(out)


def changed_files(root: Path) -> list[str]:
    proc = subprocess.run(
        ["git", "status", "--porcelain", "-z", "--untracked-files=all"], cwd=root, capture_output=True, check=True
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
        if "R" in status or "C" in status:
            i += 1
        paths.append(path)
    return paths


def all_tests(root: Path, cfg: dict) -> list[str]:
    found: set[str] = set()
    for pat in cfg["tests"]:
        found.update(p.relative_to(root).as_posix() for p in root.glob(pat) if p.is_file())
    return sorted(found)


def select(files: list[str], cfg: dict, suite: list[str]) -> tuple[list[str], str]:
    """Повертає (тести до запуску, причина). Порожній список — запускати нічого."""
    ignore = cfg.get("ignore", DEFAULT_IGNORE)
    chosen: set[str] = set()
    for f in files:
        if any_match(f, ignore):
            continue
        if f in suite:  # змінений тест запускається сам
            chosen.add(f)
        elif any_match(f, cfg.get("core", [])):
            return suite, f"ядро: {f}"
        else:
            hit = False
            for code_pat, test_pats in cfg.get("map", {}).items():
                if matches(f, code_pat):
                    hit = True
                    chosen.update(t for t in suite if any_match(t, test_pats))
            if not hit:
                return suite, f"не зіставлено: {f}"
    return sorted(chosen), "зіставлені модулі"


SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    "site-packages",
    "staticfiles",
    "build",
    "dist",
}
CORE_DIRS = {"migrations", "utils", "settings"}
CORE_NAMES = {"conftest.py", "pyproject.toml", "setup.py", "setup.cfg", "pytest.ini", "tox.ini"}
FILE_UNIT_TOPS = {"dev", "scripts", "tools"}
TWO_LEVEL_TOPS = {"apps", "src"}


def tracked_files(root: Path) -> list[str]:
    proc = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=root, capture_output=True, check=True
    )
    return [p for p in proc.stdout.decode("utf-8", errors="replace").split("\0") if p]


def unit_of(path: str) -> str:
    """Блок коду, до якого належить файл: `apps/<x>/`, `src/<x>/`, тека верхнього рівня або сам файл."""
    parts = path.split("/")
    if len(parts) == 1 or parts[0] in FILE_UNIT_TOPS:
        return path
    if parts[0] in TWO_LEVEL_TOPS:
        return "/".join(parts[:2]) + "/" if len(parts) >= 3 else path  # `apps/__init__.py` — не весь `apps/`
    return parts[0] + "/"


def core_pattern(path: str) -> str | None:
    """Шаблон `core` для спільного файла (settings, conftest, migrations, utils, requirements*, pyproject)."""
    parts = path.split("/")
    for i, part in enumerate(parts[:-1]):
        if part in CORE_DIRS:
            return "/".join(parts[: i + 1]) + "/"
    name = parts[-1]
    if name in CORE_NAMES or (
        name.startswith(("requirements", "constraints", "settings")) and name.endswith((".py", ".txt"))
    ):
        return path
    return None


def module_names(path: str) -> list[str]:
    """Усі суфікси точкового імені модуля (`apps/x/m.py` -> apps.x.m, x.m, m): надлишок лише додає тестів."""
    parts = path.removesuffix(".py").split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return [".".join(parts[i:]) for i in range(len(parts))]


def test_imports(path: str, text: str) -> set[str]:
    """Імена модулів, які імпортує тест (відносні імпорти — від теки тесту)."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set()
    base = path.split("/")[:-1]
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                anchor = base[: len(base) - (node.level - 1)]
                mod = ".".join([*anchor, *([node.module] if node.module else [])])
            else:
                mod = node.module or ""
            if mod:
                names.add(mod)
                names.update(f"{mod}.{a.name}" for a in node.names)
    return names


def suggest_map(root: Path, cfg: dict) -> int:
    suite = all_tests(root, cfg)
    suite_set = set(suite)
    files = [f for f in tracked_files(root) if f not in suite_set and not (set(f.split("/")) & SKIP_DIRS)]
    code = [f for f in files if f.endswith(".py")]
    names: dict[str, set[str]] = {}
    for f in code:
        for n in module_names(f):
            names.setdefault(n, set()).add(f)
    core = sorted({c for f in files if (c := core_pattern(f))})
    units = {unit_of(f) for f in code if unit_of(f).endswith("/")}
    by_unit: dict[str, set[str]] = {}
    imported: set[str] = set()
    for t in suite:
        text = (root / t).read_text(encoding="utf-8", errors="replace")
        hits: set[str] = set()
        for n in test_imports(t, text):
            hits.update(names.get(n, ()))
        hits.update(f for f in code if "/" in f and f in text)  # скрипт, що запускається за шляхом
        imported.update(hits)
        for f in hits:
            by_unit.setdefault(unit_of(f), set()).add(t)
        for unit in units:  # тест лежить усередині теки блоку
            if t.startswith(unit):
                by_unit.setdefault(unit, set()).add(t)
    mapping = {u: sorted(ts) for u, ts in sorted(by_unit.items()) if not any_match(u, core)}
    out = {**{k: v for k, v in cfg.items() if k not in ("map", "core")}, "map": mapping, "core": core}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    ignore = cfg.get("ignore", DEFAULT_IGNORE)
    uncovered = sorted(
        f
        for f in code
        if not any_match(f, [*core, *ignore])
        and "tests" not in f.split("/")
        and unit_of(f) not in mapping
        and f not in imported
    )
    print(
        f"map: {len(mapping)} блок(ів), core: {len(core)}; файлів коду без жодного тесту: {len(uncovered)}"
        " (їх зміна запустить ВЕСЬ набір)",
        file=sys.stderr,
    )
    for f in uncovered:
        print(f"  без тестів: {f}", file=sys.stderr)
    return 0


def cfg_timeout(cfg: dict) -> float:
    """`timeout` з конфігу (секунди, > 0); не число чи не додатне — типове значення."""
    value = cfg.get("timeout", DEFAULT_TIMEOUT)
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return DEFAULT_TIMEOUT
    return value


def default_jobs() -> int:
    return max(1, (os.cpu_count() or 2) // 2)


def xdist_available(runner: str, root: Path) -> bool:
    """`pytest-xdist` є в інтерпретаторі, який бере `runner` (`<python> -m pytest …`)."""
    tokens = runner.split()
    if "-m" not in tokens or tokens.index("-m") + 1 >= len(tokens) or tokens[tokens.index("-m") + 1] != "pytest":
        return False
    interp = " ".join(tokens[: tokens.index("-m")])
    code, _ = run(f'{interp} -c "import xdist"', root, shell=True, timeout=60)
    return code == 0


def run_timed(
    cmd: str | list[str], root: Path, *, shell: bool, timeout: float = DEFAULT_TIMEOUT
) -> tuple[int, str, float]:
    t0 = time.monotonic()
    code, out = run(cmd, root, shell=shell, timeout=timeout)
    return code, out, time.monotonic() - t0


def fmt(sec: float) -> str:
    return f"{sec // 60:.0f} хв {sec % 60:.0f} с" if sec >= 120 else f"{sec:.1f} с"


def is_pytest_file(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return name == "tests.py" or name.startswith("test_") or name.endswith("_tests.py")


def execute(
    root: Path, cfg: dict, tests: list[str], jobs: int, *, parallel_pytest: bool
) -> tuple[int, list[str], list[tuple[str, float]]]:
    """Повертає (код, збої, час кожного тесту). Збої збираються всі, не лише перший."""
    failures: list[str] = []
    timings: list[tuple[str, float]] = []
    runner = cfg.get("runner")
    pytest_cmd = None if runner else cfg.get("pytest")
    python = cfg.get("python")
    timeout = cfg_timeout(cfg)
    lock = threading.Lock()

    def one_process(template: str, files: list[str]) -> None:
        """Усі файли одним процесом (pytest); `-n auto`, якщо є pytest-xdist."""
        tpl = template
        if parallel_pytest and cfg.get("xdist", True) and " -n " not in tpl and xdist_available(tpl, root):
            tpl = tpl.replace("{files}", "-n auto {files}")
            print("  pytest-xdist: додано `-n auto`")
        argfile: str | None = None
        if re.search(r"(?<![\w.-])pytest(\.exe)?(?![\w.-])", tpl):
            # Довгий список у рядку впирається в ліміт cmd.exe (8191 символ) — файл аргументів pytest (>= 8.2)
            fd, argfile = tempfile.mkstemp(prefix="run_tests_", suffix=".args")
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("\n".join(files) + "\n")
            joined = f'"@{argfile}"'
        else:
            joined = " ".join(f'"{t}"' for t in files)
        try:
            code, out, sec = run_timed(tpl.replace("{files}", joined), root, shell=True, timeout=timeout)
        finally:
            if argfile:
                Path(argfile).unlink(missing_ok=True)
        label = f"{len(files)} файл(ів) одним процесом"
        with lock:
            timings.append((label, sec))
            print(f"  {'ok  ' if code == 0 else 'FAIL'} {label}: {fmt(sec)}", flush=True)
            if code != 0:
                failures.append(f"`{tpl}` (код {code})\n{head(out)}")

    if runner and "{files}" in runner:
        one_process(runner, tests)
        return (1 if failures else 0), failures, timings

    group = [t for t in tests if pytest_cmd and is_pytest_file(t)]
    scripts = [t for t in tests if t not in group]

    def one(t: str) -> None:
        if runner:
            cmd, shell = f'{runner} "{t}"', True
        elif python:
            cmd, shell = f'{python} "{t}"', True
        else:
            cmd, shell = [sys.executable, t], False
        code, out, sec = run_timed(cmd, root, shell=shell, timeout=timeout)
        with lock:
            timings.append((t, sec))
            print(f"  {'ok  ' if code == 0 else 'FAIL'} {t}: {fmt(sec)}", flush=True)
            if code != 0:
                failures.append(f"{t} (код {code})\n{head(out)}")

    work = [lambda t=t: one(t) for t in scripts]
    if group:
        work.insert(0, lambda: one_process(f"{pytest_cmd} {{files}}", group))
    if jobs <= 1 or len(work) == 1:
        for w in work:
            w()
    else:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            list(pool.map(lambda w: w(), work))
    return (1 if failures else 0), sorted(failures), timings


def default_config(root: Path) -> dict | None:
    """Конфіг за замовчуванням, коли `run_tests.json` немає: усі `tests/check_*.py`, а без них — pytest-набір."""
    if any(root.glob("tests/check_*.py")):
        return {"tests": ["tests/check_*.py"]}
    if any(root.glob("tests/test_*.py")):
        return {"tests": ["tests/test_*.py"], "runner": f'"{sys.executable}" -m pytest -q {{files}}'}
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Запуск тестів проєкту за рівнем: --changed, --fast або --all.")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--changed", action="store_true", help="тести зміненого модуля (ядро чи незіставлене — всі), без slow"
    )
    mode.add_argument("--fast", action="store_true", help="весь набір, крім slow")
    mode.add_argument("--all", action="store_true", help="весь набір разом зі slow (перед деплоєм)")
    mode.add_argument(
        "--suggest-map", action="store_true", help="чернетка `map`/`core` у stdout, файли без тестів — у stderr"
    )
    ap.add_argument("--files", nargs="+", default=None, help="з --changed: змінені файли вручну замість `git status`")
    ap.add_argument(
        "--jobs", type=int, default=None, help="паралельних процесів (типово `jobs` з конфігу або ядра / 2)"
    )
    ap.add_argument("--root", default=".", help="тека всередині git-репозиторію")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")

    t0 = time.monotonic()
    root = git_root(Path(args.root).resolve())
    cfg_path = root / CONFIG
    has_cfg = cfg_path.is_file()
    if has_cfg:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    else:
        cfg = default_config(root)
        if cfg is None:
            print(f"OK тести: немає ні {CONFIG.as_posix()}, ні tests/check_*.py чи tests/test_*.py — запускати нічого")
            return 0
        if not args.suggest_map:
            print(
                f"ПОРАДА: немає {CONFIG.as_posix()} — запускаю весь набір ({cfg['tests'][0]}), без карти\n"
                "  `--changed` не звужує.\n"
                " Скласти карту «код -> тести»: `python dev/tools/run_tests.py --suggest-map`."
            )
    if args.suggest_map:
        return suggest_map(root, cfg)
    suite = all_tests(root, cfg)
    if not suite:
        print("FAIL: у конфігу `tests` не знайдено жодного файлу")
        return 1
    slow = [t for t in suite if any_match(t, cfg.get("slow", []))]

    if args.all:
        tests, why = suite, "--all"
    elif args.fast:
        tests, why = [t for t in suite if t not in slow], "--fast"
    else:
        files = [f.replace("\\", "/") for f in args.files] if args.files else changed_files(root)
        tests, why = select(files, cfg, suite) if has_cfg else (suite, "немає конфігу")
        if not tests:
            print("OK тести: змінених файлів, що потребують тестів, немає")
            return 0
        # змінений slow-тест запускається сам; решта slow у --changed пропускається
        tests = [t for t in tests if t not in slow or t in files]
    skipped = [t for t in slow if t not in tests]
    if skipped and not args.all:
        print(f"  пропущено slow: {len(skipped)} (запускаються лише з --all)")
    if not tests:
        print(f"OK тести ({why}): усі зіставлені тести — slow, пропущено {len(skipped)}")
        return 0

    jobs = args.jobs or int(cfg.get("jobs", 0)) or default_jobs()
    print(f"тести ({why}): {len(tests)} з {len(suite)}, паралельно {jobs}")
    code, failures, timings = execute(root, cfg, tests, jobs, parallel_pytest=not args.changed)
    total = time.monotonic() - t0
    for name, sec in sorted(timings, key=lambda x: -x[1]):
        if sec > SLOW_SECONDS:
            hint = "" if name in slow else f" — внесіть у `slow` у {CONFIG.as_posix()}, якщо це свідомо довгий тест"
            print(f"  повільний (> {SLOW_SECONDS} с): {name}: {fmt(sec)}{hint}")
    if code:
        print(f"FAIL тести ({why}): {len(failures)} з {len(tests)} збій(ів), {fmt(total)}")
        for f in failures:
            print(f"  - {f}")
        return 1
    print(f"OK тести ({why}): {len(tests)} з {len(suite)}, {fmt(total)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
