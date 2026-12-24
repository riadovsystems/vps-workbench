"""Перевірка `dev/tools/run_tests.py` на тимчасовому git-репозиторії.

Покриває: зміна одного модуля запускає лише його тести; зміна файла ядра — усі; незіставлений файл — усі;
змінений тест запускається сам; `--all`; збійний тест дає код 1; `*.md` тестів не потребує;
`slow` не йде в `--changed`/`--fast`, але йде в `--all`; паралельний прогін збирає всі збої; без конфігу — не збій;
`--suggest-map` (імпорт -> карта, conftest/settings -> core, файли без тестів), `--files`, змішаний набір;
довгий список файлів (>8191 символ) іде в pytest через `@файл`;
поле `timeout` (секунди) обриває довгий тест кодом 124, типово 1800 с, хибне значення — типове;
`finish_item.py` викликає `--changed` і зупиняється на збійному тесті (`--no-tests` вимикає).

Запуск: python tests/check_run_tests.py
"""

# ruff: noqa: S603, S607  # тест запускає git і скрипт у тимчасовому репозиторії

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "dev" / "tools"
errors: list[str] = []

CONFIG = {
    "tests": ["tests/check_*.py"],
    "map": {"src/a/": ["tests/check_a.py"], "src/b/": ["tests/check_b.py"]},
    "core": ["src/settings.py", "src/core/"],
}


def check(cond: bool, msg: str) -> None:
    if not cond:
        errors.append(msg)


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, capture_output=True, check=True)


def make_repo(
    tmp: Path, *, fail_b: bool = False, config: dict | None = CONFIG, fail_names: tuple[str, ...] = ()
) -> Path:
    repo = tmp / "repo"
    (repo / "dev" / "tools").mkdir(parents=True)
    (repo / "tests").mkdir()
    for d in ("a", "b", "core"):
        (repo / "src" / d).mkdir(parents=True)
        (repo / "src" / d / "m.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "src" / "settings.py").write_text("S = 1\n", encoding="utf-8")
    for name in ("a", "b", "c"):
        body = "import sys\nsys.exit(1)\n" if ((fail_b and name == "b") or name in fail_names) else "pass\n"
        # кожен тест лишає слід у журналі — за ним видно, які саме запускались
        (repo / "tests" / f"check_{name}.py").write_text(
            f"from pathlib import Path\nPath(__file__).with_name('ran_{name}.log').write_text('x')\n{body}",
            encoding="utf-8",
        )
    shutil.copy(TOOLS / "run_tests.py", repo / "dev" / "tools" / "run_tests.py")
    if config is not None:
        (repo / "dev" / "tools" / "run_tests.json").write_text(json.dumps(config), encoding="utf-8")
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "T")
    git(repo, "config", "core.autocrlf", "false")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "старт")
    return repo


def run_tests(repo: Path, mode: str, *extra: str) -> tuple[int, str, list[str]]:
    for old in (repo / "tests").glob("ran_*.log"):
        old.unlink()
    cmd = [sys.executable, str(repo / "dev" / "tools" / "run_tests.py"), mode, "--root", str(repo), *extra]
    proc = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
    ran = sorted(f.stem.removeprefix("ran_") for f in (repo / "tests").glob("ran_*.log"))
    return proc.returncode, (proc.stdout or "") + (proc.stderr or ""), ran


def touch(repo: Path, rel: str) -> None:
    with (repo / rel).open("a", encoding="utf-8") as fh:
        fh.write("# зміна\n")


def reset(repo: Path) -> None:
    git(repo, "checkout", "-q", "--", ".")
    git(repo, "clean", "-fdq", "-e", "tests/ran_*.log")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        repo = make_repo(tmp)

        touch(repo, "src/a/m.py")
        code, out, ran = run_tests(repo, "--changed")
        check(code == 0 and ran == ["a"], f"модуль: код {code}, запущено {ran}, вивід {out}")
        reset(repo)

        touch(repo, "src/settings.py")
        code, out, ran = run_tests(repo, "--changed")
        check(code == 0 and ran == ["a", "b", "c"], f"ядро (файл): код {code}, запущено {ran}")
        reset(repo)

        touch(repo, "src/core/m.py")
        _, _, ran = run_tests(repo, "--changed")
        check(ran == ["a", "b", "c"], f"ядро (тека): запущено {ran}")
        reset(repo)

        (repo / "unmapped.txt").write_text("?\n", encoding="utf-8")
        _, _, ran = run_tests(repo, "--changed")
        check(ran == ["a", "b", "c"], f"незіставлений файл: запущено {ran}, а мав запуститись весь набір")
        reset(repo)

        touch(repo, "tests/check_c.py")
        _, _, ran = run_tests(repo, "--changed")
        check(ran == ["c"], f"змінений тест: запущено {ran}")
        reset(repo)

        touch(repo, "src/a/m.py")
        touch(repo, "src/b/m.py")
        _, _, ran = run_tests(repo, "--changed")
        check(ran == ["a", "b"], f"два модулі: запущено {ran}")
        reset(repo)

        (repo / "notes.md").write_text("текст\n", encoding="utf-8")
        code, _, ran = run_tests(repo, "--changed")
        check(code == 0 and ran == [], f"*.md: код {code}, запущено {ran}")
        reset(repo)

        code, _, ran = run_tests(repo, "--all")
        check(code == 0 and ran == ["a", "b", "c"], f"--all: код {code}, запущено {ran}")

        # Збійний тест: код 1, у виводі його назва.
        repo = make_repo(tmp / "f", fail_b=True)
        touch(repo, "src/b/m.py")
        code, out, _ = run_tests(repo, "--changed")
        check(code == 1 and "check_b.py" in out, f"збій: код {code}, вивід {out}")

        # slow: --changed і --fast його пропускають, --all запускає; змінений slow-тест у --changed іде сам.
        slow_cfg = {**CONFIG, "slow": ["tests/check_c.py"], "jobs": 3}
        repo = make_repo(tmp / "s", config=slow_cfg)
        (repo / "unmapped.txt").write_text("?\n", encoding="utf-8")
        _, out, ran = run_tests(repo, "--changed")
        check(ran == ["a", "b"] and "slow" in out, f"slow у --changed: запущено {ran}, вивід {out}")
        reset(repo)
        _, _, ran = run_tests(repo, "--fast")
        check(ran == ["a", "b"], f"--fast: запущено {ran}")
        _, _, ran = run_tests(repo, "--all")
        check(ran == ["a", "b", "c"], f"--all зі slow: запущено {ran}")
        touch(repo, "tests/check_c.py")
        _, _, ran = run_tests(repo, "--changed")
        check(ran == ["c"], f"змінений slow-тест: запущено {ran}")
        reset(repo)

        # Паралельний прогін збирає всі збої (а не лише перший); час тесту й загальний — у виводі.
        repo = make_repo(tmp / "p", fail_names=("a", "b"))
        code, out, ran = run_tests(repo, "--all", "--jobs", "3")
        check(
            code == 1 and "check_a.py" in out and "check_b.py" in out and "2 з 3 збій" in out, f"паралельні збої: {out}"
        )
        check(ran == ["a", "b", "c"], f"паралельний прогін: запущено {ran}")
        check("ok   tests/check_c.py:" in out and " с" in out, f"час тесту у виводі: {out}")

        # `timeout` у конфігу: довгий тест обривається за цим лімітом (код 124), короткий — ні; типово 1800 с.
        slow_cfg = {**CONFIG, "timeout": 2}
        repo = make_repo(tmp / "t", config=slow_cfg)
        (repo / "tests" / "check_a.py").write_text("import time\ntime.sleep(60)\n", encoding="utf-8")
        code, out, _ = run_tests(repo, "--all", "--jobs", "3")
        check(code == 1 and "check_a.py (код 124)" in out and "ліміт 2 с" in out, f"timeout: код {code}, {out}")
        spec = importlib.util.spec_from_file_location("run_tests_mod", TOOLS / "run_tests.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        check(mod.cfg_timeout({}) == 1800, "типовий timeout не 1800 с")
        check(mod.cfg_timeout({"timeout": 3600}) == 3600, "timeout 3600 не прочитано")
        check(
            all(mod.cfg_timeout({"timeout": v}) == 1800 for v in (0, -5, "x", None, True)), "хибний timeout не скинуто"
        )

        # Без конфігу — не збій: порада про карту й запуск усіх tests/check_*.py.
        repo = make_repo(tmp / "n", config=None)
        touch(repo, "src/a/m.py")
        code, out, ran = run_tests(repo, "--changed")
        check(code == 0 and ran == ["a", "b", "c"] and "--suggest-map" in out, f"без конфігу: код {code}, {ran}, {out}")
        code, out, ran = run_tests(repo, "--all")
        check(code == 0 and ran == ["a", "b", "c"], f"без конфігу --all: код {code}, {ran}")

        # finish_item викликає run_tests --changed; --no-tests вимикає.
        repo = make_repo(tmp / "g", fail_b=True)
        d = repo / "dev" / "docs"
        d.mkdir(parents=True)
        (d / "ПЛАН_0001_тест.md").write_text("# План\n\n## NEW-01. Перший\n", encoding="utf-8")
        (d / "BACKLOG.md").write_text("- [~] NEW-01. Перший\n", encoding="utf-8")
        (d / "PROGRESS.md").write_text("# P\n\n---\n", encoding="utf-8")
        shutil.copy(TOOLS / "finish_item.py", repo / "dev" / "tools" / "finish_item.py")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "docs")
        touch(repo, "src/b/m.py")
        fin = [
            sys.executable,
            str(repo / "dev" / "tools" / "finish_item.py"),
            "NEW-01",
            "--title",
            "t",
            "--changed",
            "c",
        ]
        fin += [
            "--checks",
            "k",
            "--risk",
            "r",
            "--message",
            "ПЛАН_0001 NEW-01: тест",
            "--no-ruff",
            "--deploy",
            "не потрібен",
            "--root",
            str(repo),
        ]
        proc = subprocess.run(fin, cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
        check(proc.returncode == 1 and "check_b.py" in proc.stdout, f"finish_item зі збійним тестом: {proc.stdout}")
        proc = subprocess.run(
            [*fin, "--no-tests"], cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        check(proc.returncode == 0, f"finish_item --no-tests: {proc.stdout}{proc.stderr}")

        # --suggest-map: імпорт модуля -> його тест у карті; conftest.py/settings -> core; без тесту — у списку.
        repo = make_repo(tmp / "m", config=None)
        (repo / "conftest.py").write_text("X = 1\n", encoding="utf-8")
        (repo / "requirements.txt").write_text("pytest\n", encoding="utf-8")
        (repo / "tests" / "check_a.py").write_text(
            "from pathlib import Path\nif False:\n    from src.a import m\n"
            "Path(__file__).with_name('ran_a.log').write_text('x')\n",
            encoding="utf-8",
        )
        (repo / "tests" / "check_b.py").write_text(
            "from pathlib import Path\nif False:\n    import src.b.m\n"
            "Path(__file__).with_name('ran_b.log').write_text('x')\n",
            encoding="utf-8",
        )
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "карта")
        cmd = [sys.executable, str(repo / "dev" / "tools" / "run_tests.py"), "--suggest-map", "--root", str(repo)]
        proc = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
        try:
            draft = json.loads(proc.stdout)
        except ValueError:
            draft = {}
            check(False, f"--suggest-map: stdout не JSON: {proc.stdout!r} {proc.stderr}")
        check(draft.get("map", {}).get("src/a/") == ["tests/check_a.py"], f"імпорт a -> тест a: {draft.get('map')}")
        check(draft.get("map", {}).get("src/b/") == ["tests/check_b.py"], f"імпорт b -> тест b: {draft.get('map')}")
        check("src/core/" not in draft.get("map", {}), f"блок без тестів не в карті: {draft.get('map')}")
        check("conftest.py" in draft.get("core", []), f"conftest.py -> core: {draft.get('core')}")
        check("requirements.txt" in draft.get("core", []), f"requirements -> core: {draft.get('core')}")
        check("src/settings.py" in draft.get("core", []), f"settings -> core: {draft.get('core')}")
        check("src/core/m.py" in proc.stderr, f"файл без тестів у списку: {proc.stderr}")
        # складена карта працює: --files задає змінені файли замість git status; безпека поділу зберігається
        (repo / "dev" / "tools" / "run_tests.json").write_text(json.dumps(draft), encoding="utf-8")
        _, _, ran = run_tests(repo, "--changed", "--files", "src/a/m.py")
        check(ran == ["a"], f"--files модуль: запущено {ran}")
        _, _, ran = run_tests(repo, "--changed", "--files", "conftest.py")
        check(ran == ["a", "b", "c"], f"--files conftest.py (core): запущено {ran}")
        _, _, ran = run_tests(repo, "--changed", "--files", "src/core/m.py")
        check(ran == ["a", "b", "c"], f"--files файл без тестів: запущено {ran}")

        # Змішаний набір: `test_*.py` — одним процесом `pytest` (тут підставка), решта — скриптами.
        fake = tmp / "fake_pytest.py"
        fake.write_text(
            "import sys\nfrom pathlib import Path\nPath('tests/ran_pytest.log').write_text(' '.join(sys.argv[1:]))\n",
            encoding="utf-8",
        )
        mixed = {"tests": ["tests/check_*.py", "tests/test_*.py"], "pytest": f'"{sys.executable}" "{fake}"'}
        repo = make_repo(tmp / "x", config=mixed)
        (repo / "tests" / "test_x.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
        code, out, ran = run_tests(repo, "--all", "--jobs", "2")
        logged = (repo / "tests" / "ran_pytest.log").read_text(encoding="utf-8") if "pytest" in ran else ""
        check(code == 0 and ran == ["a", "b", "c", "pytest"], f"змішаний набір: код {code}, {ran}, {out}")
        check("test_x.py" in logged and "check_a.py" not in logged, f"pytest отримав лише test_*: {logged}")

        # Довгий список: 420 pytest-файлів із довгими іменами (> 8191 символ) доходять до pytest через `@файл`.
        runner = f'"{sys.executable}" -m pytest -q -p no:cacheprovider {{files}}'
        many = {"tests": ["tests/test_*.py"], "runner": runner, "xdist": False}
        repo = make_repo(tmp / "y", config=many)
        for i in range(420):
            name = f"test_{'x' * 40}_{i:04d}.py"
            (repo / "tests" / name).write_text(
                "from pathlib import Path\n\n\ndef test_ok():\n"
                f"    Path(__file__).with_name('ran_{i}.log').write_text('')\n",
                encoding="utf-8",
            )
        code, out, ran = run_tests(repo, "--all")
        check(code == 0 and len(ran) == 420, f"довгий список файлів: код {code}, дійшло {len(ran)} з 420, {out[-400:]}")

    if errors:
        print("FAIL check_run_tests:")
        for e in errors:
            print(f"  - {e}")
        return 1
    print("OK check_run_tests")
    return 0


if __name__ == "__main__":
    sys.exit(main())
