"""Згенерована карта проєкту: `dev/docs/MAP.md` до 150 рядків.

Агенти щоразу шукають, де що лежить; написана вручну карта швидко застаріє, тож її генерує скрипт:
теки (глибина до 2), точки входу, ключові модулі з першим рядком docstring чи коментаря.
Виключено: `.git`, `.venv`, `node_modules`, збірки (`dist`, `build`, `.next`…), кеші, медіа та будь-які
приховані теки. Список не вичерпний: переповнення обрізається рядком «… ще N».

    python dev/tools/gen_map.py              # записати dev/docs/MAP.md
    python dev/tools/gen_map.py --check      # попередити, якщо карта застаріла (код виходу завжди 0)
    python dev/tools/gen_map.py --out X.md   # інший файл (напр., тимчасовий, щоб не чіпати проєкт)
    python dev/tools/gen_map.py --root ТЕКА  # корінь проєкту (за замовчуванням поточна тека)

Застарілість: у MAP.md лежить відбиток структури тек і точок входу (`structure=…`). Якщо поточний
відбиток інший або карти немає — `--check` друкує `warning:` і виходить з кодом 0 (це підказка, не збій).
Стандартна бібліотека, без мережі.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import os
import re
import sys
from pathlib import Path

MAX_LINES = 150
OUT_REL = Path("dev") / "docs" / "MAP.md"
DIR_DEPTH = 2  # теки в розділі «Теки»
ENTRY_DEPTH = 3  # точки входу шукаємо не глибше
MAX_DIRS = 55
MAX_ENTRIES = 25
DESC_LEN = 90
READ_BYTES = 4096

EXCLUDE_DIRS = {
    "node_modules",
    "venv",
    "env",
    "__pycache__",
    "dist",
    "build",
    "out",
    "target",
    "staticfiles",
    "coverage",
    "site-packages",
    "vendor",
    "bower_components",
    "htmlcov",
    "migrations",
    "media",
    "uploads",
    "storage",
    "logs",
    "tmp",
    "temp",
    "backups",
    "worktrees",
}
MEDIA_EXT = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".bmp",
    ".tiff",
    ".psd",
    ".mp4",
    ".mov",
    ".mkv",
    ".avi",
    ".webm",
    ".mp3",
    ".wav",
    ".ogg",
    ".m4a",
    ".flac",
    ".pdf",
    ".zip",
    ".gz",
    ".tar",
    ".7z",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".eot",
    ".lock",
    ".log",
    ".map",
    ".pyc",
    ".sqlite",
    ".db",
}
CODE_EXT = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".sh", ".go", ".php"}
ENTRY_NAMES = {
    "main.py",
    "app.py",
    "bot.py",
    "manage.py",
    "wsgi.py",
    "asgi.py",
    "__main__.py",
    "run.py",
    "server.py",
    "index.js",
    "server.js",
    "main.ts",
    "index.ts",
    "main.js",
    "app.js",
    "docker-compose.yml",
    "compose.yaml",
    "docker-compose.yaml",
    "compose.yml",
    "Dockerfile",
    "package.json",
    "pyproject.toml",
    "Makefile",
}
SKIP_MODULE_NAMES = {"__init__.py", "conftest.py", "setup.py"}
SKIP_MODULE_DIRS = {"tests", "test", "__tests__", "spec"}
SKIP_MODULE_PREFIX = ("test_", "check_")
STAMP = re.compile(r"structure=([0-9a-f]{12})")


def excluded_dir(name: str) -> bool:
    return name.startswith(".") or name in EXCLUDE_DIRS or name.endswith(".egg-info")


def walk(root: Path, skip: Path | None = None):
    """Файли проєкту (шлях від кореня з `/`) без виключених тек і медіа; `skip` — сам файл карти."""
    files: list[str] = []
    for cur, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not excluded_dir(d))
        rel = Path(cur).relative_to(root).as_posix()
        for name in sorted(names):
            if Path(name).suffix.lower() in MEDIA_EXT or name.startswith("."):
                continue
            if skip is not None and (Path(cur) / name).resolve() == skip:
                continue
            files.append(name if rel == "." else f"{rel}/{name}")
    return files


def dir_counts(files: list[str]) -> dict[str, int]:
    """Теки глибини до DIR_DEPTH -> кількість файлів усередині (рекурсивно)."""
    counts: dict[str, int] = {}
    for f in files:
        parts = f.split("/")[:-1]
        for depth in range(1, min(len(parts), DIR_DEPTH) + 1):
            key = "/".join(parts[:depth])
            counts[key] = counts.get(key, 0) + 1
    return counts


def entry_points(files: list[str]) -> list[str]:
    found = [f for f in files if f.rsplit("/", 1)[-1] in ENTRY_NAMES and f.count("/") < ENTRY_DEPTH]
    return sorted(found, key=lambda f: (f.count("/"), f))


def fingerprint(counts: dict[str, int], entries: list[str]) -> str:
    """Відбиток структури: самі теки й точки входу (кількість файлів не враховується)."""
    data = "\n".join(sorted(counts) + ["--"] + entries)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()[:12]


def first_line(path: Path) -> str:
    """Перший змістовний рядок docstring або коментаря на початку файла; порожньо, якщо немає."""
    try:
        text = path.read_bytes()[:READ_BYTES].decode("utf-8", errors="ignore")
    except OSError:
        return ""
    if path.suffix == ".py":
        try:
            doc = ast.get_docstring(ast.parse(text))
        except SyntaxError:  # обрізано на READ_BYTES посеред коду — пробуємо коментар
            doc = None
        if doc:
            return clean(doc.strip().splitlines()[0])
    for raw in text.splitlines()[:25]:
        line = raw.strip().lstrip("﻿")
        if not line or line.startswith(("#!", "<?php")) or re.match(r"#\s*(-\*-|ruff|noqa|type:|pylint|mypy)", line):
            continue
        m = re.match(r"(?:#+|//+|/\*+|\*)\s*(.+?)(?:\*/)?$", line)
        if m:
            if desc := clean(m.group(1)):
                return desc
            continue  # рядок-розділювач — читаємо далі
        if line.startswith(('"""', "'''")):
            return clean(line.strip("\"' "))
        break
    return ""


def clean(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip().strip("`")
    if not re.search(r"\w", s):  # рядок-розділювач («=====»), а не опис
        return ""
    return s if len(s) <= DESC_LEN else s[: DESC_LEN - 1].rstrip() + "…"


def key_modules(root: Path, files: list[str], skip: set[str]) -> list[tuple[str, str]]:
    cands: list[tuple[int, int, str, str]] = []
    for f in files:
        p = Path(f)
        if p.suffix not in CODE_EXT or f in skip or p.name in SKIP_MODULE_NAMES:
            continue
        if p.name.startswith(SKIP_MODULE_PREFIX) or SKIP_MODULE_DIRS & set(p.parts[:-1]):
            continue
        desc = first_line(root / f)
        if desc:
            size = (root / f).stat().st_size
            cands.append((f.count("/"), -size, f, desc))
    cands.sort()
    return [(f, d) for _, _, f, d in cands]


def entry_line(root: Path, entry: str) -> str:
    desc = first_line(root / entry) if Path(entry).suffix in CODE_EXT else ""
    return f"- `{entry}`" + (f" — {desc}" if desc else "")


def capped(lines: list[str], limit: int) -> list[str]:
    if len(lines) <= limit:
        return lines
    return [*lines[: limit - 1], f"- … ще {len(lines) - limit + 1}"]


def build(root: Path, out: Path) -> str:
    files = walk(root, out.resolve())
    counts = dir_counts(files)
    entries = entry_points(files)
    stamp = fingerprint(counts, entries)

    dirs = sorted(counts) if len(counts) <= MAX_DIRS else sorted(k for k in counts if "/" not in k)
    dir_lines = capped([f"- `{d}/` — {counts[d]}" for d in dirs], MAX_DIRS)
    entry_lines = capped(
        [
            f"- `{e}`" + (f" — {d}" if (d := first_line(root / e)) and Path(e).suffix in CODE_EXT else "")
            for e in entries
        ],
        MAX_ENTRIES,
    )

    head = [
        f"# MAP — {root.name}",
        "",
        f"<!-- gen_map.py structure={stamp}; не правити руками: python dev/tools/gen_map.py -->",
        "Згенерована карта: дивитись перед широким пошуком. Числа в «Теках» — кількість файлів усередині.",
        "",
        "## Теки",
        *dir_lines,
        "",
        "## Точки входу",
        *(entry_lines or ["- (не знайдено)"]),
        "",
        "## Ключові модулі",
    ]
    budget = MAX_LINES - len(head) - 1  # -1: запас на кінцевий рядок
    mods = key_modules(root, files, set(entries))
    mod_lines = capped([f"- `{f}` — {d}" for f, d in mods], max(budget, 1)) if mods else ["- (немає описаних)"]
    return "\n".join([*head, *mod_lines[: max(budget, 1)]]) + "\n"


def check(root: Path, out: Path) -> str | None:
    """Текст попередження, якщо карта відсутня чи застаріла; None, якщо актуальна."""
    if not out.is_file():
        return f"карти {out.as_posix()} немає — створити: python dev/tools/gen_map.py"
    files = walk(root, out.resolve())
    m = STAMP.search(out.read_text(encoding="utf-8", errors="replace"))
    if not m:
        return "у карті немає відбитка структури — перегенерувати: python dev/tools/gen_map.py"
    if m.group(1) != fingerprint(dir_counts(files), entry_points(files)):
        return "карта старіша за структуру тек — оновити: python dev/tools/gen_map.py"
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Згенерувати dev/docs/MAP.md (до 150 рядків) або перевірити актуальність.")
    ap.add_argument("--root", default=".", help="корінь проєкту (за замовчуванням поточна тека)")
    ap.add_argument("--out", help="файл карти (за замовчуванням dev/docs/MAP.md у корені)")
    ap.add_argument("--check", action="store_true", help="лише перевірити; застаріла карта = warning, код 0")
    args = ap.parse_args()
    root = Path(args.root).resolve()
    out = Path(args.out) if args.out else root / OUT_REL
    if args.check:
        warn = check(root, out)
        print(f"warning: {warn}" if warn else "MAP.md актуальна")
        return 0
    text = build(root, out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8", newline="\n")
    print(f"{out}: {len(text.splitlines())} рядків")
    return 0


if __name__ == "__main__":
    sys.exit(main())
