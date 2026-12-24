"""Прибирання знімків і локальних стендів.

За замовчуванням лише ПОКАЗУЄ, що й скільки було б видалено, і нічого не чіпає. Видалення — тільки з
явним `--apply` (у процесі плану — після підтвердження власника: спершу показати йому перелік).

    python dev/tools/clean_shots.py            # перелік і розміри
    python dev/tools/clean_shots.py --apply    # видалити

Що вважається ціллю: шаблони шляхів (glob від кореня проєкту) з `dev/tools/clean_shots.json`:
`{"targets": ["dev/stand/.local", "dev/docs/ui/*/screenshots"]}`. Без конфігу — розумний дефолт `DEFAULT_TARGETS`.
Ціль — тека; видаляються файли в ній (самої теки не видаляємо, порожні підтеки — так).

Захист:
- ціль, чий шлях згаданий у тексті пункту активного плану (відкритий у BACKLOG: `[ ]`, `[~]`, `[!]`), пропускається;
- нічого поза коренем проєкту; жодне посилання (symlink, junction, reparse point) не розкривається:
  ні ціль-посилання, ні посилання всередині цілі не обходяться й не видаляються (відомий злам: видалення
  крізь junction знищило дані за ним). Видалення — лише `unlink` для звичайних файлів і `rmdir`
  для порожніх тек, жодного `rmtree`;
- файли під контролем git (`git ls-files`) і `.gitkeep` не чіпаються.
Стандартна бібліотека, без мережі.
"""

# ruff: noqa: S603, S607  # git — з PATH, аргументи не з вводу користувача

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

DEFAULT_TARGETS = (
    "dev/stand/.local",
    "dev/stand/screenshots",
    "dev/docs/ui/*/screenshots",
    ".ui_check",
)
KEEP_NAMES = {".gitkeep"}
SECTION_RE = re.compile(r"^## (NEW-\d+)\b", re.M)
OPEN_RE = re.compile(r"^- \[([ ~!])\] (NEW-\d+)\b", re.M)


def is_link(path: Path) -> bool:
    """Symlink, junction чи інша reparse-точка (Windows) — те, що не можна розкривати."""
    if path.is_symlink():
        return True
    try:
        st = os.lstat(path)
    except OSError:
        return True
    return bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def load_targets(root: Path) -> list[str]:
    cfg = root / "dev" / "tools" / "clean_shots.json"
    if cfg.is_file():
        data = json.loads(cfg.read_text(encoding="utf-8"))
        return [str(t) for t in data.get("targets", DEFAULT_TARGETS)]
    return list(DEFAULT_TARGETS)


def protected_text(root: Path) -> str:
    """Текст розділів відкритих пунктів активного плану (де шукаємо згадки шляхів)."""
    docs = root / "dev" / "docs"
    backlog = docs / "BACKLOG.md"
    if not backlog.is_file():
        return ""
    open_ids = {m.group(2) for m in OPEN_RE.finditer(backlog.read_text(encoding="utf-8"))}
    if not open_ids:
        return ""
    chunks: list[str] = []
    for plan in docs.glob("ПЛАН_*.md"):
        text = plan.read_text(encoding="utf-8")
        marks = list(SECTION_RE.finditer(text))
        for i, m in enumerate(marks):
            if m.group(1) in open_ids:
                end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
                chunks.append(text[m.start() : end])
    return "\n".join(chunks).replace("\\", "/")


def tracked_files(root: Path) -> set[str]:
    try:
        proc = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return set()
    if proc.returncode != 0:
        return set()
    return {p for p in proc.stdout.decode("utf-8", errors="replace").split("\0") if p}


def clean_dir_chain(root: Path, target: Path) -> bool:
    """Жодна ланка шляху від кореня до цілі не є посиланням."""
    cur = target
    while cur != root:
        if is_link(cur):
            return False
        cur = cur.parent
    return True


def find_targets(root: Path, patterns: list[str]) -> tuple[list[Path], list[str]]:
    found: list[Path] = []
    skipped: list[str] = []
    for pat in patterns:
        for path in sorted(root.glob(pat)):
            rel = path.relative_to(root).as_posix()
            if not path.is_dir():
                continue
            if not clean_dir_chain(root, path):
                skipped.append(f"{rel} — посилання на шляху, не чіпаю")
            elif not path.resolve().is_relative_to(root.resolve()):
                skipped.append(f"{rel} — поза коренем, не чіпаю")
            elif path not in found:
                found.append(path)
    return found, skipped


def scan(root: Path, target: Path, tracked: set[str]) -> tuple[list[tuple[Path, int]], list[Path], list[str]]:
    """Файли до видалення з розмірами, підтеки (глибші першими), пропущене."""
    files: list[tuple[Path, int]] = []
    dirs: list[Path] = []
    skipped: list[str] = []
    stack = [target]
    while stack:
        cur = stack.pop()
        try:
            entries = list(os.scandir(cur))
        except OSError as exc:
            skipped.append(f"{cur.relative_to(root).as_posix()} — {exc.strerror}")
            continue
        for entry in entries:
            path = Path(entry.path)
            rel = path.relative_to(root).as_posix()
            if is_link(path):
                skipped.append(f"{rel} — посилання, не чіпаю")
            elif entry.is_dir(follow_symlinks=False):
                dirs.append(path)
                stack.append(path)
            elif entry.is_file(follow_symlinks=False):
                if entry.name in KEEP_NAMES or rel in tracked:
                    skipped.append(f"{rel} — під git або .gitkeep")
                else:
                    files.append((path, entry.stat(follow_symlinks=False).st_size))
    dirs.sort(key=lambda p: len(p.parts), reverse=True)
    return files, dirs, skipped


def human(n: int) -> str:
    size = float(n)
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if size < 1024 or unit == "ГБ":
            return f"{size:.0f} {unit}" if unit == "Б" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} Б"


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--root", default=".", help="корінь проєкту (за замовчуванням поточна тека)")
    ap.add_argument("--apply", action="store_true", help="справді видалити (без нього лише перелік)")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    guard = protected_text(root)
    targets, skipped = find_targets(root, load_targets(root))
    tracked = tracked_files(root)
    total_files = total_bytes = removed = 0
    plan: list[tuple[list[tuple[Path, int]], list[Path]]] = []

    for target in targets:
        rel = target.relative_to(root).as_posix()
        if guard and rel in guard:
            skipped.append(f"{rel} — згадано в пункті активного плану")
            continue
        files, dirs, skip = scan(root, target, tracked)
        skipped.extend(skip)
        size = sum(s for _, s in files)
        total_files += len(files)
        total_bytes += size
        plan.append((files, dirs))
        print(f"{rel}: {len(files)} файлів, {human(size)}")

    for line in skipped[:20]:
        print(f"ПРОПУЩЕНО {line}")
    if len(skipped) > 20:
        print(f"ПРОПУЩЕНО … ще {len(skipped) - 20}")

    if not args.apply:
        print(f"РАЗОМ до видалення: {total_files} файлів, {human(total_bytes)}. Нічого не видалено (додай --apply).")
        return 0

    for files, dirs in plan:
        for path, _ in files:
            if is_link(path) or not path.resolve().is_relative_to(root):
                continue  # подвійний захист: файл міг стати посиланням після сканування
            try:
                path.unlink()
                removed += 1
            except OSError as exc:
                print(f"ПОМИЛКА {path.relative_to(root).as_posix()}: {exc.strerror}")
        for d in dirs:
            try:
                if not is_link(d):
                    d.rmdir()
            except OSError:
                pass  # не порожня (лишилось пропущене) — лишаємо
    print(f"ВИДАЛЕНО: {removed} файлів із {total_files}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
