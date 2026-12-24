"""Перевірка планувальної документації: файли на місці й не розходяться між собою.

Ця перевірка приїхала з шаблону (`stack/dev/PROJECT_TEMPLATE`) і не залежить від того,
що саме робить проєкт. Ловить рівно ті розходження, які накопичуються непомітно:

- зник один зі стан-файлів або шаблонів;
- BACKLOG посилається на план, якого немає;
- у BACKLOG є пункти `NEW-NN`, а активного плану не вказано (або навпаки);
- статус пункту в BACKLOG не збігається зі статусом того самого пункту в плані
  (типовий наслідок «закрив у плані, забув у черзі» або видалення закритого рядка);
- платформні файли агентів перестали вести на спільний WORKFLOW;
- у `WORKFLOW.md` немає «Профілю проєкту», бракує його ключа або ключ не заповнено (`...`) —
  без профілю спільні правила про мови, теми й ширини не знають, що перевіряти;
- спільний блок між маркерами `<!-- SKELETON:BEGIN/END … -->` або цілий процесний файл
  змінено руками в обхід розкладки (див. `check_skeleton_drift`).

Запуск: python tests/check_docs_process.py
"""

from __future__ import annotations

import hashlib
import itertools
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "dev" / "docs"
# Хеші останньої розкладки кістяка; пише `stack/dev/PROJECT_TEMPLATE/sync_skeleton.py --write`.
SKELETON_HASHES = "dev/docs/.skeleton.sha256"
MARKER_PREFIX = "<!-- SKELETON:"

REQUIRED = (
    DOCS / "README.md",
    DOCS / "WORKFLOW.md",
    DOCS / "NEW_PLAN.md",
    DOCS / "BACKLOG.md",
    DOCS / "PROGRESS.md",
    DOCS / "DECISIONS.md",
    DOCS / "templates" / "PLAN.md",
    DOCS / "templates" / "BACKLOG_BLOCK.md",
    DOCS / "archive" / "PROGRESS_ARCHIVE.md",
    ROOT / "README.md",
    ROOT / "CLAUDE.md",
)

# Пункт у черзі або в плані: `- [ ] NEW-01. ...` / `## NEW-01. Назва `[x]``.
BACKLOG_ITEM_RE = re.compile(r"^- \[([ x~!])\] (NEW-\d+)\.", re.MULTILINE)
PLAN_ITEM_RE = re.compile(r"^## (NEW-\d+)\..*?(?:`\[([ x~!])\]`)?\s*$", re.MULTILINE)
# Посилання на файл активного плану: `dev/docs/ПЛАН_0001_тема.md` у зворотних лапках.
PLAN_REF_RE = re.compile(r"`(dev/docs/ПЛАН_\d[^`]*\.md)`")

# «Профіль проєкту» на початку «Специфіки проєкту» WORKFLOW.md: ключі фіксовані, їх читають
# спільні правила `dev/docs/rules/UI.md`. `—` — допустиме значення, `...` — ні.
PROFILE_HEADING = "### Профіль проєкту"
PROFILE_KEYS = (
    "Тип",
    "Стек",
    "Мови інтерфейсу",
    "Теми",
    "Ширини для перевірки UI",
    "Демо-дані для перевірки UI",
    "Знімки UI",
)


def check_profile(workflow: str) -> list[str]:
    """Профіль є, усі ключі на місці й заповнені. Повертає список помилок."""
    lines = workflow.splitlines()
    starts = [i for i, line in enumerate(lines) if line.strip() == PROFILE_HEADING]
    if len(starts) != 1:
        return [f"WORKFLOW.md: розділ «{PROFILE_HEADING[4:]}» має бути рівно один, знайдено {len(starts)}"]
    values: dict[str, str] = {}
    for line in lines[starts[0] + 1 :]:
        if line.startswith("#"):
            break
        key, sep, value = line.removeprefix("- ").partition(":")
        if line.startswith("- ") and sep and key in PROFILE_KEYS:
            values[key] = value.strip()
    errors = []
    for key in PROFILE_KEYS:
        if key not in values:
            errors.append(f"WORKFLOW.md: у профілі проєкту немає ключа «{key}»")
        elif values[key] in ("", "...", "…"):
            errors.append(f"WORKFLOW.md: у профілі проєкту не заповнено «{key}» (`—`, якщо не застосовується)")
    return errors


def check_rules_table(root: Path) -> list[str]:
    """Кожен файл із `dev/docs/rules/` згаданий у WORKFLOW.md (таблиця «Які правила читати»).

    Файл правил, якого немає в таблиці, ніхто не прочитає: оркестратор вписує в завдання лише те,
    що бачить у таблиці. Немає теки `rules/` — перевіряти нічого.
    """
    rules = root / "dev" / "docs" / "rules"
    if not rules.is_dir():
        return []
    workflow = (root / "dev" / "docs" / "WORKFLOW.md").read_text(encoding="utf-8")
    return [
        f"WORKFLOW.md: файл dev/docs/rules/{path.name} не згаданий у таблиці «Які правила читати»"
        for path in sorted(rules.glob("*.md"))
        if f"dev/docs/rules/{path.name}" not in workflow
    ]


def skeleton_blocks(lines: list[str], where: str) -> dict[str, tuple[int, int]]:
    """Блоки між маркерами: ім'я → (рядок BEGIN, рядок END). Та сама логіка, що
    `find_blocks` у `stack/dev/PROJECT_TEMPLATE/sync_skeleton.py` (звіряє
    `stack/tests/check_sync_skeleton.py`): маркер — точний рядок, без регулярок; кожен рівно
    один раз, BEGIN перед END, без перетинів. Порушення — ValueError з іменем файла.
    """
    begins: dict[str, list[int]] = {}
    ends: dict[str, list[int]] = {}
    for idx, line in enumerate(lines):
        if not line.strip().startswith(MARKER_PREFIX):
            continue
        parts = line.split(" ")
        if not (
            len(parts) == 4
            and parts[0] == "<!--"
            and parts[1] in ("SKELETON:BEGIN", "SKELETON:END")
            and parts[2] != ""
            and parts[3] == "-->"
        ):
            raise ValueError(f"{where}:{idx + 1}: рядок схожий на маркер, але не є ним: {line!r}")
        (begins if parts[1] == "SKELETON:BEGIN" else ends).setdefault(parts[2], []).append(idx)
    blocks: dict[str, tuple[int, int]] = {}
    for name in sorted(set(begins) | set(ends)):
        b, e = begins.get(name, []), ends.get(name, [])
        if len(b) != 1 or len(e) != 1 or b[0] > e[0]:
            raise ValueError(f"{where}: блок «{name}» — маркери не парні або END раніше за BEGIN")
        blocks[name] = (b[0], e[0])
    for (_, prev_end), (next_begin, _) in itertools.pairwise(sorted(blocks.values())):
        if next_begin < prev_end:
            raise ValueError(f"{where}: блоки SKELETON перетинаються або вкладені")
    return blocks


def check_skeleton_drift(root: Path) -> tuple[list[str], str]:
    """Спільний блок або цілий процесний файл правили руками в обхід розкладки?

    Що ловить: текст між маркерами `<!-- SKELETON:BEGIN/END <ім'я> -->` (або цілий файл,
    що розкладається з кістяка) відрізняється від того, що востаннє розклав
    `sync_skeleton.py --write` — його хеші лежать у `dev/docs/.skeleton.sha256`. Така правка
    тихо зникне на наступній розкладці; спільне правило міняється в кістяку `stack`, а
    проєктне уточнення пишеться в «Специфіку проєкту» поза маркерами.

    Чого НЕ ловить: відставання проєкту від кістяка — кістяка в проєкті немає, тож знати про
    його нові правки проєкт не може; це показує `sync_skeleton.py` без прапорця в `stack`.
    Правки поза маркерами («Специфіка проєкту», вступ) перевірку не чіпають.

    Файла хешів немає — проєкт ще не проходив розкладку: перевірка не падає, але пише це
    в підсумок, щоб пропуск не виглядав як «дрейфу немає».
    """
    hashes = root / SKELETON_HASHES
    if not hashes.is_file():
        return [], f"дрейф не перевірявся: немає {SKELETON_HASHES} (розкладки ще не було)"
    errors: list[str] = []
    checked = 0
    for number, raw in enumerate(hashes.read_text(encoding="utf-8-sig").splitlines(), start=1):
        row = raw.strip()
        if not row or row.startswith("#"):
            continue
        expected, sep, label = row.partition("  ")
        if not sep or len(expected) != 64:
            errors.append(f"{SKELETON_HASHES}:{number}: рядок не у форматі `<sha256>  <файл[#блок]>`")
            continue
        rel, _, block = label.partition("#")
        path = root / rel
        if not path.is_file():
            errors.append(f"{rel}: файла немає, а {SKELETON_HASHES} його очікує")
            continue
        text = path.read_bytes().decode("utf-8").removeprefix("﻿").replace("\r\n", "\n")
        if block:
            lines = text.split("\n")
            try:
                blocks = skeleton_blocks(lines, rel)
            except ValueError as exc:
                errors.append(str(exc))
                continue
            if block not in blocks:
                errors.append(f"{rel}: немає маркерів блоку «{block}»")
                continue
            begin, end = blocks[block]
            text = "\n".join(lines[begin + 1 : end])
        checked += 1
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != expected:
            errors.append(
                f"{label}: спільне змінено в обхід розкладки — правити в кістяку stack і розкладати "
                "sync_skeleton.py, проєктне — у «Специфіку проєкту»"
            )
    return errors, f"спільних блоків і файлів звірено з розкладкою — {checked}"


def main() -> int:
    errors: list[str] = []

    for path in REQUIRED:
        if not path.is_file():
            errors.append(f"немає {path.relative_to(ROOT).as_posix()}")
    if errors:
        for err in errors:
            print(f"FAIL {err}")
        return 1

    backlog = (DOCS / "BACKLOG.md").read_text(encoding="utf-8")
    progress = (DOCS / "PROGRESS.md").read_text(encoding="utf-8")
    workflow = (DOCS / "WORKFLOW.md").read_text(encoding="utf-8")
    docs_index = (DOCS / "README.md").read_text(encoding="utf-8")

    # Стан-файли ведуть одне на одного: агент у чистому контексті має дійти від будь-якого.
    if "dev/docs/WORKFLOW.md" not in backlog:
        errors.append("BACKLOG.md не посилається на WORKFLOW.md")
    if "dev/docs/archive/PROGRESS_ARCHIVE.md" not in progress:
        errors.append("PROGRESS.md не посилається на архів журналу")
    for needle in ("WORKFLOW.md", "NEW_PLAN.md", "BACKLOG.md", "templates/PLAN.md"):
        if needle not in docs_index:
            errors.append(f"карта dev/docs/README.md не згадує {needle}")
    if "dev/docs/WORKFLOW.md" not in (ROOT / "CLAUDE.md").read_text(encoding="utf-8"):
        errors.append("CLAUDE.md не веде на спільний WORKFLOW")
    # Поле «Файли»: обов'язкове в шаблоні й інструкції; старі плани без нього проходять.
    for name in ("templates/PLAN.md", "NEW_PLAN.md"):
        if "Файли" not in (DOCS / name).read_text(encoding="utf-8"):
            errors.append(f"{name} не описує поле «Файли» пункту плану")
    if "поля «Файли»" not in workflow:
        errors.append("WORKFLOW.md не каже читати файли з поля «Файли» одним ходом")

    # WORKFLOW лишається єдиним джерелом правди про цикл.
    if "## Статуси пунктів" not in workflow:
        errors.append("WORKFLOW.md не визначає статуси пунктів")
    errors.extend(check_profile(workflow))
    errors.extend(check_rules_table(ROOT))

    # Активний план: 0 або 1. Якщо є — файл існує, а статуси збігаються з чергою.
    refs = PLAN_REF_RE.findall(backlog)
    backlog_items = {item: status for status, item in BACKLOG_ITEM_RE.findall(backlog)}

    if not refs:
        if backlog_items:
            errors.append("у BACKLOG є пункти NEW-NN, але активний план не вказаний")
    else:
        if len(set(refs)) > 1:
            errors.append(f"у BACKLOG більше одного активного плану: {sorted(set(refs))}")
        if not backlog_items:
            errors.append("блок активного плану в BACKLOG без пунктів NEW-NN")
        for rel in set(refs):
            plan_path = ROOT / rel
            if not plan_path.is_file():
                errors.append(f"активний план не існує: {rel}")
                continue
            plan_text = plan_path.read_text(encoding="utf-8")
            plan_items = {item: (status or " ") for item, status in PLAN_ITEM_RE.findall(plan_text)}
            for item, status in sorted(backlog_items.items()):
                if item not in plan_items:
                    errors.append(f"{item} є в BACKLOG, але не в плані {rel}")
                elif plan_items[item] != status:
                    errors.append(
                        f"{item}: у BACKLOG `[{status}]`, у плані `[{plan_items[item]}]` — статуси розійшлись"
                    )
            for item in sorted(plan_items):
                if item not in backlog_items:
                    errors.append(f"{item} є в плані {rel}, але зник із BACKLOG — рядок не видаляти до архівації")

    drift_errors, drift_summary = check_skeleton_drift(ROOT)
    errors.extend(drift_errors)

    if errors:
        for err in errors:
            print(f"FAIL {err}")
        return 1
    print(f"OK   check_docs_process: стан-файли на місці, пунктів у черзі — {len(backlog_items)}; {drift_summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
