"""Перевірка `dev/tools/gen_map.py` на тимчасовому дереві.

Покриває: `.venv`, `node_modules`, `.git`, збірки, кеші й медіа не потрапляють у карту; ліміт 150 рядків при
сотнях тек і модулів; точки входу й перший рядок docstring/коментаря; `--check` попереджає (код 0), якщо карти
немає або структура тек змінилась, і мовчить, якщо карта актуальна; нова тека без змін коду теж «старіє» карта.

Запуск: python tests/check_gen_map.py
"""

# ruff: noqa: S603  # тест запускає власний скрипт у тимчасовому дереві

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "dev" / "tools" / "gen_map.py"
errors: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        errors.append(msg)


def put(base: Path, rel: str, text: str = "x = 1\n") -> None:
    path = base / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def run(root: Path, *args: str) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(TOOL), "--root", str(root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1"},
    )
    return proc.returncode, proc.stdout + proc.stderr


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        proj = Path(tmp) / "proj"
        put(proj, "main.py", '"""Точка входу бота.\n\nДалі подробиці."""\n')
        put(proj, "src/billing/pay.py", "#!/usr/bin/env python\n# ruff: noqa\n# Оплата карткою\nx = 1\n")
        put(proj, "src/billing/__init__.py", '"""Не має потрапити."""\n')
        put(proj, "web/app.js", "// Вхід вебзастосунку\nconsole.log(1)\n")
        put(proj, "tests/check_pay.py", '"""Тест не модуль."""\n')
        for junk in (
            ".venv/lib/evil.py",
            "node_modules/pkg/index.js",
            ".git/hooks/h.py",
            "dist/bundle.js",
            "__pycache__/m.py",
            ".ruff_cache/c.py",
            "build/out.py",
        ):
            put(proj, junk, '"""ЗАЙВЕ"""\n')
        put(proj, "assets/logo.png", "png")
        out = proj / "dev" / "docs" / "MAP.md"

        code, msg = run(proj, "--check")
        check(code == 0 and "warning" in msg, f"без карти --check має попередити з кодом 0: {code} {msg!r}")

        code, msg = run(proj)
        check(code == 0 and out.is_file(), f"генерація не створила MAP.md: {code} {msg!r}")
        text = out.read_text(encoding="utf-8")
        for bad in (
            ".venv",
            "node_modules",
            ".git",
            "dist",
            "__pycache__",
            "ruff_cache",
            "ЗАЙВЕ",
            "logo.png",
            "__init__",
            "check_pay",
        ):
            check(bad not in text, f"у карті не має бути «{bad}»")
        for good in ("`src/billing/`", "`main.py`", "Точка входу бота.", "Оплата карткою", "Вхід вебзастосунку"):
            check(good in text, f"у карті бракує «{good}»")
        check("Далі подробиці" not in text, "береться лише перший рядок docstring")

        code, msg = run(proj, "--check")
        check(code == 0 and "warning" not in msg, f"свіжа карта не має давати попередження: {msg!r}")

        put(proj, "src/newpkg/m.py", '"""Новий пакет."""\n')
        code, msg = run(proj, "--check")
        check(code == 0 and "старіша" in msg, f"нова тека має зістарити карту (код 0): {code} {msg!r}")

        code, _ = run(proj)
        code, msg = run(proj, "--check")
        check("warning" not in msg, f"після перегенерації попередження зникає: {msg!r}")

        # Багато тек і модулів: ліміт 150 рядків
        big = Path(tmp) / "big"
        put(big, "main.py", '"""Вхід."""\n')
        for i in range(120):
            put(big, f"pkg{i:03d}/sub{i % 7}/mod.py", f'"""Модуль номер {i}."""\n')
            put(big, f"pkg{i:03d}/other.py", f"# Допоміжний {i}\n")
        code, msg = run(big)
        lines = (big / "dev" / "docs" / "MAP.md").read_text(encoding="utf-8").splitlines()
        check(code == 0 and len(lines) <= 150, f"карта великого дерева має бути ≤150 рядків, а не {len(lines)}")
        check(any("… ще" in line for line in lines), "переповнення має закінчуватись рядком «… ще N»")

        # --out пише в інше місце й не чіпає dev/docs проєкту
        alt = Path(tmp) / "alt.md"
        put(big, "marker.txt", "m")
        (big / "dev" / "docs" / "MAP.md").unlink()
        run(big, "--out", str(alt))
        check(alt.is_file() and not (big / "dev" / "docs" / "MAP.md").exists(), "--out має писати лише у вказаний файл")

    if errors:
        print("\n".join(f"FAIL: {e}" for e in errors))
        return 1
    print("OK: gen_map")
    return 0


if __name__ == "__main__":
    sys.exit(main())
