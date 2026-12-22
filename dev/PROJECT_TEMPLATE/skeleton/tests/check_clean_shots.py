"""Перевірка `dev/tools/clean_shots.py` на тимчасовому проєкті.

Покриває: без `--apply` усі файли на місці; `--apply` видаляє лише знімки у цілях конфігу;
чужі файли і `.gitkeep` лишаються; ціль із активного плану не чіпається; посилання
(symlink/junction) не розкриваються — файли за ним цілі.

Запуск: python tests/check_clean_shots.py
"""

# ruff: noqa: S603, S607  # тест запускає скрипт і mklink у тимчасовій теці

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "dev" / "tools" / "clean_shots.py"
errors: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        errors.append(msg)


def run(root: Path, *extra: str) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *extra],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env={**os.environ, "PYTHONUTF8": "1"},
    )  # fmt: skip
    return proc.returncode, proc.stdout + proc.stderr


def put(path: Path, text: str = "x" * 100) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def make_link(link: Path, target: Path) -> bool:
    try:
        link.symlink_to(target, target_is_directory=True)
        return True
    except OSError:
        pass
    if os.name == "nt":
        res = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=False)
        return res.returncode == 0
    return False


def main() -> int:
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        root = tmp / "proj"
        outside = tmp / "outside"
        precious = put(outside / "precious.png")
        (root / "dev" / "tools").mkdir(parents=True)
        (root / "dev" / "docs").mkdir(parents=True)
        (root / "dev" / "tools" / "clean_shots.json").write_text(
            json.dumps({"targets": ["dev/stand/.local", "dev/docs/ui/*/screenshots"]}), encoding="utf-8"
        )
        shots = [
            put(root / "dev" / "stand" / ".local" / "a.png"),
            put(root / "dev" / "stand" / ".local" / "sub" / "b.png"),
            put(root / "dev" / "docs" / "ui" / "UI_0001" / "screenshots" / "c.png"),
            put(root / "dev" / "docs" / "ui" / "UI_0002" / "screenshots" / "d.png"),
        ]
        keep = [
            put(root / "dev" / "stand" / "notes.md"),
            put(root / "dev" / "stand" / ".local" / ".gitkeep", ""),
            put(root / "src.py"),
        ]
        linked = root / "dev" / "stand" / ".local" / "link"
        has_link = make_link(linked, outside)
        # Активний план згадує UI_0002.
        put(root / "dev" / "docs" / "BACKLOG.md", "# B\n\n- [~] NEW-01. Перший\n")
        put(
            root / "dev" / "docs" / "ПЛАН_0001_тест.md", "## NEW-01. Перший\n\nзнімки dev/docs/ui/UI_0002/screenshots\n"
        )

        code, out = run(root)
        check(code == 0, f"перелік: код {code}\n{out}")
        check(all(p.exists() for p in shots + keep) and precious.exists(), "без --apply щось зникло")
        check("Нічого не видалено" in out, f"без --apply немає застереження:\n{out}")

        code, out = run(root, "--apply")
        check(code == 0, f"--apply: код {code}\n{out}")
        check(not any(p.exists() for p in shots[:3]), "--apply не видалив очікуваних знімків")
        check(shots[3].exists(), "--apply видалив ціль, згадану в активному плані")
        check(all(p.exists() for p in keep), "--apply зачепив чужі файли або .gitkeep")
        check((root / "dev" / "stand" / ".local").is_dir(), "--apply видалив саму теку цілі")
        check(not (root / "dev" / "stand" / ".local" / "sub").exists(), "порожня підтека не прибрана")
        check(precious.exists(), "--apply пішов крізь посилання і видалив файл за ним")
        if has_link:
            check(linked.exists(), "--apply видалив саме посилання")

        # План закрито: ціль UI_0002 стає доступною.
        put(root / "dev" / "docs" / "BACKLOG.md", "# B\n\n- [x] NEW-01. Перший\n")
        run(root, "--apply")
        check(not shots[3].exists(), "після закриття плану ціль не прибрана")
        check(precious.exists(), "після закриття плану втрачено файл за посиланням")

    if errors:
        for err in errors:
            print(f"FAIL {err}")
        return 1
    print("OK   check_clean_shots: без --apply нічого, --apply лише очікуване, план і посилання захищені")
    return 0


if __name__ == "__main__":
    sys.exit(main())
