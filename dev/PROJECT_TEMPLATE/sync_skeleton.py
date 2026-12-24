"""Розкладка спільних процесних правил із кістяка по проєктах стека.

Два види розкладки:

- **блоки між маркерами** (`MARKED_FILES`): текст між рядками
  `<!-- SKELETON:BEGIN <ім'я> -->` і `<!-- SKELETON:END <ім'я> -->` береться з кістяка й
  підставляється в той самий блок проєкту; усе поза маркерами (вступ, «Специфіка проєкту»)
  лишається недоторканим;
- **цілі файли** (`WHOLE_FILES`): процесні файли, у яких проєкт не має власної частини,
  копіюються з кістяка цілком; відсутній у проєкті файл створюється. Виняток — `SKIP_FILES`: шлях,
  зайнятий у цілі власним файлом.

Список проєктів і власні доповнення — у `sync_projects.json` поруч (зразок — `sync_projects.example.json`).

За замовчуванням нічого не пише: друкує уніфікований диф і перелік проєктів, де щось
розійшлося. Запис — лише з `--write`. Не комітить і не пушить: коміт робиться в кожному
репозиторії окремо (`sites/*` і `bots/*` — окремі репозиторії).

Разом із розкладкою пишеться `dev/docs/.skeleton.sha256` проєкту — хеші щойно розкладених
блоків і цілих файлів. За ним `tests/check_docs_process.py` проєкту ловить правку спільного
блоку руками в обхід розкладки. Відставання проєкту від кістяка показує лише цей скрипт.

Маркер шукається як рядок, що **дорівнює** маркеру (без регулярок): кожен маркер має бути
в файлі рівно один раз, BEGIN перед END, блоки не перетинаються, набір блоків збігається з
кістяком. Будь-яке порушення — помилка з іменем файла, і тоді не пишеться нічого, навіть у
справні проєкти. Порівняння йде на нормалізованому тексті (перенос `\\n`); файл записується
з тим самим переносом рядка, що був у ньому до правки.

За цим самим файлом скрипт називає правлене в проєкті руками, перш ніж `--write` його затре. З `keep_edits=True`
(так викликає CLI публічного репо) `run` у цьому разі не пише нічого.

Запуск (стандартна бібліотека, без мережі):

    python dev/PROJECT_TEMPLATE/sync_skeleton.py                  # показати диф
    python dev/PROJECT_TEMPLATE/sync_skeleton.py --write          # записати
    python dev/PROJECT_TEMPLATE/sync_skeleton.py --project sites/<project>
    python dev/PROJECT_TEMPLATE/sync_skeleton.py --root "C:/.../stack"

`--root` — тека, в якій лежать `sites/` і `bots/` (за замовчуванням — корінь репозиторію
`stack`, де лежить цей скрипт). Потрібен, коли скрипт запускається з копії дерева
(`git worktree`), у якій проєктів немає.

Коди виходу: 0 — розбіжностей немає або їх записано; 1 — є розбіжності (без `--write`);
2 — помилка розмітки або відсутній проєкт.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import itertools
import json
import sys
from dataclasses import dataclass
from pathlib import Path

TEMPLATE_DIR = Path(__file__).resolve().parent
SKELETON_DIR = TEMPLATE_DIR / "skeleton"
STACK_ROOT = TEMPLATE_DIR.parents[1]

# Проєкти під розкладкою й приватні доповнення до списків нижче — у конфігу поруч зі скриптом, а не в коді: список
# явний, а не маска, бо нова тека в `sites/` не має мовчки потрапляти під розкладку. Новий проєкт дописується туди
# кроком розгортання (див. `dev/PROJECT_TEMPLATE/README.md`), зразок — `sync_projects.example.json`. Ключі:
#   `projects` — тека проєкту → примітка;
#   `self` — ім'я репозиторію, у якому лежить кістяк, якщо він сам живе за цим процесом (порожнє — ні); без ключа —
#     `stack`, коли в його корені є `dev/docs/WORKFLOW.md`;
#   `whole_files_after` — цілий файл зі списку → власні цілі файли, що йдуть одразу за ним (порядок важливий: у ньому
#     записано хеші в `.skeleton.sha256` проєктів);
#   `skip_files` — ціль → цілі файли, яких у неї не кладемо (шлях зайнятий її власним файлом).
CONFIG_FILE = TEMPLATE_DIR / "sync_projects.json"
CONFIG: dict = json.loads(CONFIG_FILE.read_text(encoding="utf-8")) if CONFIG_FILE.is_file() else {}
PROJECTS: tuple[str, ...] = tuple(CONFIG.get("projects", {}))
STACK_NAME: str = CONFIG.get("self", "stack" if (STACK_ROOT / "dev/docs/WORKFLOW.md").is_file() else "")

# Файли зі спільними блоками між маркерами. `CLAUDE.md` — блоки `nuances` і `loop`: без розкладки їх
# копіювали руками, і в половині проєктів вони розійшлися з кістяком.
MARKED_FILES: tuple[str, ...] = ("dev/docs/WORKFLOW.md", "CLAUDE.md")
# Процесні файли без проєктної частини — розкладаються цілими. Проєктна специфіка до них
# пишеться в «Специфіку проєкту» `WORKFLOW.md`, інакше розкладка її затре.
BASE_WHOLE_FILES: tuple[str, ...] = (
    "dev/docs/NEW_PLAN.md",
    "dev/docs/NEW_UI.md",
    "dev/docs/templates/PLAN.md",
    "dev/docs/templates/BACKLOG_BLOCK.md",
    # Стандарт «приватність і команди»: текст, машинна копія, готовий код і їхні перевірки. Проєктне —
    # `PRIVACY_REQUESTS.md`, адаптер і маніфест — не розкладається.
    "dev/docs/PRIVACY_STANDARD.md",
    "dev/docs/privacy_standard.json",
    "dev/docs/privacy_kit.py",
    "tests/check_privacy_standard.py",
    "tests/check_privacy_broadcast.py",
    # Правила WORKFLOW за типом задачі: кожен файл має бути в таблиці «Які правила читати» кістяка WORKFLOW
    # (стереже `check_rules_table` у `tests/check_docs_process.py`).
    "dev/docs/rules/ORCHESTRATOR.md",
    "dev/docs/rules/PRIVACY.md",
    "dev/docs/rules/BUGFIX.md",
    "dev/docs/rules/DEPS.md",
    "dev/docs/rules/UI.md",
    # Закриття пункту одним викликом: скрипт і його перевірка на тимчасовому git-репо.
    "dev/tools/finish_item.py",
    "tests/check_finish_item.py",
    # Рівні тестів: `--changed`/`--all` за конфігом проєкту `dev/tools/run_tests.json`.
    "dev/tools/run_tests.py",
    "tests/check_run_tests.py",
    # Згенерована карта проєкту: `dev/docs/MAP.md` до 150 рядків, `--check` лише попереджає.
    "dev/tools/gen_map.py",
    "tests/check_gen_map.py",
    # Перевірка UI без картинок: конфіг проєкту — `dev/tools/ui_check.json`, не розкладається.
    "dev/tools/ui_check.py",
    "tests/check_ui_check.py",
    # Прибирання знімків: лише перелік, видалення з `--apply`; конфіг — `dev/tools/clean_shots.json`.
    "dev/tools/clean_shots.py",
    "tests/check_clean_shots.py",
    # Рядок стану з розміром контексту: джерело для копії в `~/.claude/`, токенів не витрачає.
    "dev/tools/claude_setup/statusline.py",
    # Агент текстів для публікації з `effort: high`: маршрут у `rules/ORCHESTRATOR.md`.
    ".claude/agents/texts.md",
    # Виконавець одного пункту з коротким списком інструментів: оркестратор `/loop` делегує йому пункт через
    # `subagent_type: executor`.
    ".claude/agents/executor.md",
)


def with_extras(base: tuple[str, ...], after: dict[str, list[str]]) -> tuple[str, ...]:
    """Список цілих файлів разом із власними з конфігу; невідоме місце вставки — помилка, а не пропуск."""
    unknown = sorted(set(after) - set(base))
    if unknown:
        raise SystemExit(f"{CONFIG_FILE.name}: whole_files_after — немає у списку файлів: {', '.join(unknown)}")
    return tuple(itertools.chain.from_iterable((rel, *after.get(rel, ())) for rel in base))


WHOLE_FILES: tuple[str, ...] = with_extras(BASE_WHOLE_FILES, CONFIG.get("whole_files_after", {}))
SKIP_FILES: dict[str, tuple[str, ...]] = {k: tuple(v) for k, v in CONFIG.get("skip_files", {}).items()}

MARKER_PREFIX = "<!-- SKELETON:"


# Хеші останньої розкладеної версії: по рядку на блок (`файл#блок`) і на цілий файл, у
# форматі `sha256sum`. Пише лише цей скрипт із `--write`; читає `tests/check_docs_process.py`
# проєкту, щоб зловити правку спільного блоку руками в обхід розкладки.
HASH_FILE = "dev/docs/.skeleton.sha256"
HASH_HEADER = (
    "# Хеші спільних блоків і цілих файлів кістяка stack на момент останньої розкладки.\n"
    "# Пише dev/PROJECT_TEMPLATE/sync_skeleton.py --write у stack; руками не правити.\n"
    "# Звіряє tests/check_docs_process.py: розбіжність = спільне правили в обхід розкладки.\n"
)


class MarkupError(Exception):
    """Розмітка маркерів зламана: розкладка в такий файл небезпечна."""


def digest(text: str) -> str:
    """SHA-256 нормалізованого тексту (перенос `\\n`, без BOM): однаковий на будь-якому чекауті."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def find_blocks(lines: list[str], where: str) -> dict[str, tuple[int, int]]:
    """Знайти блоки між маркерами: ім'я → (індекс рядка BEGIN, індекс рядка END).

    Маркер — рядок, що точно дорівнює `<!-- SKELETON:BEGIN|END <ім'я> -->`. Рядок, який
    починається як маркер, але не рівний йому (відступ, текст після, інше слово), — помилка,
    а не пропуск. Згадка маркера всередині тексту (у лапках посеред рядка) маркером не є.
    """
    begins: dict[str, list[int]] = {}
    ends: dict[str, list[int]] = {}
    for idx, line in enumerate(lines):
        if not line.strip().startswith(MARKER_PREFIX):
            continue
        parts = line.split(" ")
        ok = (
            len(parts) == 4
            and parts[0] == "<!--"
            and parts[1] in ("SKELETON:BEGIN", "SKELETON:END")
            and parts[2] != ""
            and parts[3] == "-->"
        )
        if not ok:
            raise MarkupError(f"{where}:{idx + 1}: рядок схожий на маркер, але не є ним: {line!r}")
        target = begins if parts[1] == "SKELETON:BEGIN" else ends
        target.setdefault(parts[2], []).append(idx)

    blocks: dict[str, tuple[int, int]] = {}
    for name in sorted(set(begins) | set(ends)):
        b, e = begins.get(name, []), ends.get(name, [])
        if len(b) != 1 or len(e) != 1:
            raise MarkupError(
                f"{where}: блок «{name}» — BEGIN {len(b)} раз(и), END {len(e)} раз(и); має бути рівно по одному"
            )
        if b[0] > e[0]:
            raise MarkupError(f"{where}: блок «{name}» — END стоїть раніше за BEGIN")
        blocks[name] = (b[0], e[0])

    spans = sorted(blocks.values())
    for (_, prev_end), (next_begin, _) in itertools.pairwise(spans):
        if next_begin < prev_end:
            raise MarkupError(f"{where}: блоки перетинаються або вкладені один в один")
    return blocks


@dataclass
class TextFile:
    """Текст файла, нормалізований до `\\n`, і те, як його записати назад тим самим."""

    lines: list[str]
    newline: str = "\n"
    bom: bool = False

    @classmethod
    def read(cls, path: Path) -> TextFile:
        raw = path.read_bytes().decode("utf-8")
        bom = raw.startswith("\ufeff")
        if bom:
            raw = raw[1:]
        newline = "\r\n" if "\r\n" in raw else "\n"
        text = raw.replace("\r\n", "\n")
        return cls(lines=text.split("\n"), newline=newline, bom=bom)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    def dump(self) -> bytes:
        body = self.newline.join(self.lines)
        return (("\ufeff" if self.bom else "") + body).encode("utf-8")


def splice_blocks(canon: list[str], canon_blocks: dict, target: list[str], target_blocks: dict) -> list[str]:
    """Замінити вміст кожного блоку цілі вмістом того самого блоку кістяка."""
    result = list(target)
    # З кінця до початку, щоб індекси ще не замінених блоків лишались дійсними.
    for name, (t_begin, t_end) in sorted(target_blocks.items(), key=lambda kv: kv[1][0], reverse=True):
        c_begin, c_end = canon_blocks[name]
        result[t_begin + 1 : t_end] = canon[c_begin + 1 : c_end]
    return result


@dataclass
class Change:
    project: str
    rel: str
    path: Path
    old_text: str | None  # None — файла ще немає
    new_file: TextFile


def shared_hashes(root: Path, marked: tuple, whole: tuple, where: str) -> dict[str, str]:
    """Спільне, як воно є в теці: `файл#блок` або цілий файл → хеш. Файла немає — немає й рядка."""
    rows: dict[str, str] = {}
    for rel in marked:
        current = TextFile.read(root / rel)
        blocks = find_blocks(current.lines, f"{where}/{rel}")
        for name, (begin, end) in sorted(blocks.items(), key=lambda kv: kv[1][0]):
            rows[f"{rel}#{name}"] = digest("\n".join(current.lines[begin + 1 : end]))
    for rel in whole:
        if (root / rel).is_file():
            rows[rel] = digest(TextFile.read(root / rel).text)
    return rows


def canonical_hashes(skeleton: Path, marked: tuple, whole: tuple) -> str:
    """Вміст `HASH_FILE`, яким він має бути одразу після розкладки."""
    rows = shared_hashes(skeleton, marked, whole, "кістяк")
    return HASH_HEADER + "".join(f"{value}  {key}\n" for key, value in rows.items())


def hand_edits(name: str, root: Path, skeleton: Path, marked: tuple, whole: tuple) -> list[str]:
    """Спільне, яке в проєкті відрізняється і від останньої розкладки, і від кістяка: розкладка затре чиюсь правку.

    Сюди ж — власний файл проєкту на шляху, який кістяк зайняв щойно. Без `HASH_FILE` звіряти немає з чим.
    """
    if not (root / HASH_FILE).is_file():
        return []
    rows = [line for line in TextFile.read(root / HASH_FILE).lines if line and not line.startswith("#")]
    last = {key: value for value, _, key in (row.partition("  ") for row in rows)}
    canon = shared_hashes(skeleton, marked, whole, "кістяк")
    current = shared_hashes(root, marked, whole, name)
    return [key for key, value in current.items() if value not in (last.get(key), canon.get(key))]


def plan_project(name: str, root: Path, skeleton: Path, marked: tuple, whole: tuple) -> list[Change]:
    """Порахувати зміни для одного проєкту (разом із файлом хешів). Нічого не пише."""
    changes: list[Change] = []
    for rel in marked:
        canon = TextFile.read(skeleton / rel)
        canon_blocks = find_blocks(canon.lines, f"кістяк/{rel}")
        if not canon_blocks:
            raise MarkupError(f"кістяк/{rel}: немає жодного блоку SKELETON")
        path = root / rel
        if not path.is_file():
            raise MarkupError(f"{name}/{rel}: файла немає — маркери ставляться руками")
        current = TextFile.read(path)
        blocks = find_blocks(current.lines, f"{name}/{rel}")
        missing = sorted(set(canon_blocks) - set(blocks))
        extra = sorted(set(blocks) - set(canon_blocks))
        if missing:
            raise MarkupError(f"{name}/{rel}: немає маркерів блоку(ів) {', '.join(missing)}")
        if extra:
            raise MarkupError(f"{name}/{rel}: блок(и) {', '.join(extra)}, яких немає в кістяку")
        new_lines = splice_blocks(canon.lines, canon_blocks, current.lines, blocks)
        if new_lines != current.lines:
            new_file = TextFile(lines=new_lines, newline=current.newline, bom=current.bom)
            changes.append(Change(name, rel, path, current.text, new_file))
    for rel in whole:
        canon = TextFile.read(skeleton / rel)
        path = root / rel
        if path.is_file():
            current = TextFile.read(path)
            if current.lines != canon.lines:
                new_file = TextFile(lines=list(canon.lines), newline=current.newline, bom=current.bom)
                changes.append(Change(name, rel, path, current.text, new_file))
        else:
            changes.append(Change(name, rel, path, None, TextFile(lines=list(canon.lines))))
    # Файл хешів описує останню розкладену версію; після запису проєкт = кістяк.
    expected = TextFile(lines=canonical_hashes(skeleton, marked, whole).split("\n"))
    hash_path = root / HASH_FILE
    if hash_path.is_file():
        current = TextFile.read(hash_path)
        if current.lines != expected.lines:
            changes.append(Change(name, HASH_FILE, hash_path, current.text, expected))
    else:
        changes.append(Change(name, HASH_FILE, hash_path, None, expected))
    return changes


def unified(change: Change) -> str:
    old = [] if change.old_text is None else change.old_text.split("\n")
    diff = difflib.unified_diff(
        old,
        change.new_file.lines,
        fromfile="/dev/null" if change.old_text is None else f"a/{change.project}/{change.rel}",
        tofile=f"b/{change.project}/{change.rel}",
        lineterm="",
    )
    return "\n".join(diff)


def run(
    targets: list[tuple[str, Path]],
    *,
    write: bool,
    skeleton: Path = SKELETON_DIR,
    marked: tuple[str, ...] = MARKED_FILES,
    whole: tuple[str, ...] = WHOLE_FILES,
    skip: dict[str, tuple[str, ...]] | None = None,
    keep_edits: bool = False,
    out=None,
) -> int:
    """Основна логіка; `targets` — пари (ім'я для звіту, корінь проєкту).

    `skip` — ім'я цілі → цілі файли, яких у неї не кладемо (за замовчуванням `SKIP_FILES`); їх немає й
    у її файлі хешів. `keep_edits` — не писати нічого, якщо запис затер би правку, зроблену в проєкті руками.
    """
    out = out or sys.stdout
    skip = SKIP_FILES if skip is None else skip
    errors: list[str] = []
    changes: list[Change] = []
    edits: list[str] = []
    for name, root in targets:
        if not root.is_dir():
            errors.append(f"{name}: немає теки проєкту {root}")
            continue
        own_whole = tuple(rel for rel in whole if rel not in skip.get(name, ()))
        try:
            changes.extend(plan_project(name, root, skeleton, marked, own_whole))
            edits.extend(f"{name}: {key}" for key in hand_edits(name, root, skeleton, marked, own_whole))
        except MarkupError as exc:
            errors.append(str(exc))

    if errors:
        for err in errors:
            print(f"ПОМИЛКА {err}", file=out)
        print("Нічого не записано: спершу полагодити розмітку.", file=out)
        return 2

    if not changes:
        print(f"Розбіжностей немає ({len(targets)} проєкт(ів)).", file=out)
        return 0

    for change in changes:
        print(unified(change), file=out)
    diverged = sorted({c.project for c in changes})
    print(file=out)
    print(f"Розійшлось у {len(diverged)} з {len(targets)} проєкт(ів):", file=out)
    for project in diverged:
        files = ", ".join(c.rel + (" (новий)" if c.old_text is None else "") for c in changes if c.project == project)
        print(f"  {project}: {files}", file=out)

    if edits:
        print("Змінено в проєкті після останньої розкладки — запис затре цю правку:", file=out)
        for edit in edits:
            print(f"  {edit}", file=out)

    if not write:
        print("Нічого не записано. Запис — з прапорцем --write.", file=out)
        return 1
    if edits and keep_edits:
        print("Нічого не записано: спершу перенести правку або дозволити її затерти.", file=out)
        return 1

    for change in changes:
        change.path.parent.mkdir(parents=True, exist_ok=True)
        change.path.write_bytes(change.new_file.dump())
    print(
        f"Записано файлів: {len(changes)}. Коміт — у кожному репозиторії окремо, без push.",
        file=out,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Розкладка спільних правил кістяка по проєктах.")
    parser.add_argument("--write", action="store_true", help="записати зміни (без нього — лише диф)")
    parser.add_argument(
        "--root",
        type=Path,
        default=STACK_ROOT,
        help="тека, де лежать sites/ і bots/ (за замовчуванням — корінь stack зі скриптом)",
    )
    parser.add_argument(
        "--project",
        action="append",
        default=[],
        help="лише цей проєкт зі списку (можна кілька разів)" + (f"; {STACK_NAME} — сам stack" if STACK_NAME else ""),
    )
    args = parser.parse_args(argv)

    known = tuple(name for name in (STACK_NAME, *PROJECTS) if name)
    if not known:
        print(f"ПОМИЛКА проєктів немає: створіть {CONFIG_FILE.name} за зразком sync_projects.example.json")
        return 2
    unknown = [p for p in args.project if p not in known]
    if unknown:
        print(f"ПОМИЛКА невідомі проєкти: {', '.join(unknown)}; у списку: {', '.join(known)}")
        return 2
    selected = args.project or list(known)
    targets = [(name, STACK_ROOT if name == STACK_NAME else args.root / name) for name in selected]
    return run(targets, write=args.write)


if __name__ == "__main__":
    sys.exit(main())
