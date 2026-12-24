"""Перевірка відповідності стандарту «приватність і команди».

Розкладається з кістяка `stack` цілим файлом (`dev/PROJECT_TEMPLATE/sync_skeleton.py`) і в проєкті руками
не правиться. Контракт — `dev/docs/PRIVACY_STANDARD.md`, розділ 10; машинна копія — `privacy_standard.json`
(ключ `manifest`).

У середовищі проєкту (його `.venv`, змінні для імпорту коду) викликає **адаптер** `tests/privacy_adapter.py`
(проєктний файл: читає меню бота, парсер `privacy`, строки з конфігурації), будує фактичний маніфест і
звіряє його:

- зі стандартом: назви й порядок команд, описи дослівно, `/language` ⇔ мов > 1, жодної видаленої
  команди, повний набір підкоманд і прапорців `privacy`, строки, копія `privacy_kit.py` = `dev/docs`; меню лише в
  приватних чатах, TTL стану діалогу, змінні стандарту з префіксом проєкту = поле «Префікс змінних»;
- з комітнутим `dev/docs/privacy_manifest.json`: маніфест відстає від коду — червоне (`--write` оновлює).

Клас проєкту вказано — у `dev/docs/PRIVACY_REQUESTS.md` не може лишитися незаповнених полів `[FILL: …]`.

Проєкт ще не приведено (поле «Приватність» у профілі порожнє, маніфесту немає, адаптера немає або він —
незаймана заготовка) — перевірка це
пише й виходить з кодом 0, щоб повні прогони `tests/check_*.py` не червоніли до пункту проєкту; `--strict` —
код 1.

Запуск:

    python tests/check_privacy_standard.py             # звірити
    python tests/check_privacy_standard.py --write     # записати фактичний маніфест
    python tests/check_privacy_standard.py --strict    # «ще не приведено» — теж червоне
    python tests/check_privacy_standard.py --traceback # трасування помилки адаптера

Якщо в проєкті є `.venv`, а скрипт запущено іншим інтерпретатором (напр. системним `python`), він сам
перезапускається під `.venv` проєкту: адаптер імпортує код проєкту, і без його залежностей (Django, argon2…)
перевірка червоніла б не через стандарт, а через середовище.

Коди виходу: 0 — відповідає (або ще не приведено без `--strict`); 1 — розбіжності.
"""

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import traceback
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, TextIO

ROOT = Path(__file__).resolve().parents[1]
STANDARD = "dev/docs/privacy_standard.json"
KIT = "dev/docs/privacy_kit.py"
REQUESTS = "dev/docs/PRIVACY_REQUESTS.md"
WORKFLOW = "dev/docs/WORKFLOW.md"
PROFILE_HEADING = "### Профіль проєкту"
PROFILE_KEY = "Приватність"
PREFIX_KEY = "Префікс змінних"
UNFILLED = ("", "...", "…")
NOT_USED = "—"
# Перший рядок незайманої заготовки адаптера з кістяка: доки він є, проєкт адаптера ще не писав.
ADAPTER_DRAFT = "ЗАГОТОВКА з кістяка"
# Незаповнене поле документа. Приклад у зворотних лапках — не поле; розірваний маркер (без двокрапки) — теж поле.
CODE_SPAN = re.compile(r"`[^`\n]*`")
FILL_FIELD = re.compile(r"\bFILL\b")
MAX_DIFF_PATHS = 10
# Інтерпретатори `.venv` проєкту (Windows, Linux) і змінна, що не дає перезапуску зациклитись.
VENV_PYTHONS = (".venv/Scripts/python.exe", ".venv/bin/python")
REEXEC_ENV = "CHECK_PRIVACY_STANDARD_IN_VENV"


class AdapterError(Exception):
    """Адаптер не завантажився або функція не повернула придатне значення (причина — у `__cause__`)."""


# ── Файли й профіль ─────────────────────────────────────────────────────────────────────────────────


def normalized(path: Path) -> str:
    """Текст файла без BOM і з переносом `\\n` — для порівняння копій незалежно від чекауту."""

    return path.read_bytes().decode("utf-8").removeprefix("﻿").replace("\r\n", "\n")


def read_profile_field(workflow: str, field: str) -> tuple[str | None, str]:
    """Сире значення поля профілю → (значення або None, пояснення, чому None)."""

    lines = workflow.splitlines()
    starts = [index for index, line in enumerate(lines) if line.strip() == PROFILE_HEADING]
    if len(starts) != 1:
        return None, f"у {WORKFLOW} немає розділу «Профіль проєкту»"
    for line in lines[starts[0] + 1 :]:
        if line.startswith("#"):
            break
        key, sep, value = line.removeprefix("- ").partition(":")
        if line.startswith("- ") and sep and key == field:
            return value.strip(), ""
    return None, f"у профілі ({WORKFLOW}) немає поля «{field}»"


def read_profile_class(workflow: str, standard: dict[str, Any]) -> tuple[str | None, str, str]:
    """Поле «Приватність» профілю → (ключ класу або None, стан, пояснення).

    Стан: `ok`; `absent` — поля немає або воно не заповнене (`...`); `invalid` — значення не з розділу 1.
    Значення — рівно одне з `classes.*.profile_value`; дозволено пояснення після нього (` (…)` чи ` — …`).
    """

    raw, why = read_profile_field(workflow, PROFILE_KEY)
    if raw is None:
        return None, "absent", why
    if raw in UNFILLED:
        return None, "absent", f"поле «{PROFILE_KEY}» профілю не заповнене"
    for key, spec in standard["classes"].items():
        value = spec["profile_value"]
        if raw == value or raw.startswith((f"{value} (", f"{value} —")):
            return key, "ok", value
    allowed = " | ".join(spec["profile_value"] for spec in standard["classes"].values())
    return None, "invalid", f"поле «{PROFILE_KEY}» = «{raw}» — має бути одне з: {allowed}"


def read_profile_prefix(workflow: str, standard: dict[str, Any]) -> tuple[str | None, str, str]:
    """Поле «Префікс змінних» профілю (розділ 12) → (префікс або None, стан, пояснення).

    Стан: `ok`; `none` — `—` (змінних стандарту немає); `absent` — поля немає або не заповнене; `invalid` — не
    за `env.prefix_pattern`. Дозволено пояснення після значення (` (…)` чи ` — …`).
    """

    field = standard.get("env", {}).get("profile_field", PREFIX_KEY)
    raw, why = read_profile_field(workflow, field)
    if raw is None:
        return None, "absent", why
    value = re.split(r" \(| — ", raw, maxsplit=1)[0].strip().strip("`")
    if value in UNFILLED:
        return None, "absent", f"поле «{field}» профілю не заповнене"
    if value == NOT_USED:
        return None, "none", f"поле «{field}» = «—»"
    pattern = standard.get("env", {}).get("prefix_pattern", r"^[A-Z][A-Z0-9]*(_[A-Z0-9]+)*$")
    if not re.match(pattern, value):
        return None, "invalid", f"поле «{field}» = «{raw}» — великі латинські літери й цифри, слова через _"
    return value, "ok", value


def prefix_errors(standard: dict[str, Any], class_key: str | None, state: str, message: str) -> list[str]:
    """Поле «Префікс змінних» обов'язкове в класах із ключем `env` (розділ 12); в інших — `—` або немає."""

    needs_env = "env" in standard["manifest"].get("keys_by_class", {}).get(class_key, [])
    if needs_env and state != "ok":
        return [f"{message} — у класі «{class_label(standard, class_key)}» потрібен префікс змінних (розділ 12)"]
    if state == "invalid":
        return [message]
    return []


def class_label(standard: dict[str, Any], class_key: str | None) -> str:
    if class_key in standard["classes"]:
        return standard["classes"][class_key]["profile_value"]
    return str(class_key)


# ── Звірка маніфесту зі стандартом ─────────────────────────────────────────────────────────────────


def expected_commands(standard: dict[str, Any], class_key: str | None, languages: int) -> list[str]:
    """Спільні команди в порядку розділу 2.1 для класу й кількості мов (без продуктових)."""

    commands = standard["commands"]
    skip = set()
    if languages <= 1:
        skip |= set(commands["only_if_more_than_one_language"])
    if class_key in commands["data_commands_omitted_for_classes"]:
        skip |= set(commands["data_commands"])
    return [name for name in commands["order"] if name not in skip]


def _pairs(entries: Any) -> list[tuple[str, str]] | None:
    if not isinstance(entries, list):
        return None
    pairs = []
    for entry in entries:
        if not isinstance(entry, list | tuple) or len(entry) != 2:
            return None
        name, description = entry
        if not isinstance(name, str) or not isinstance(description, str):
            return None
        pairs.append((name, description))
    return pairs


def check_bot(bot: Any, standard: dict[str, Any], class_key: str | None) -> list[str]:
    """Мови й меню бота проти розділу 2. `bot` — `None`, якщо в проєкті немає Telegram-бота."""

    if bot is None:
        return []
    if not isinstance(bot, dict):
        return ["bot — об'єкт {languages, menu} або null (бота немає)"]
    languages = bot.get("languages")
    menu = bot.get("menu")
    if not isinstance(languages, list) or not languages or not all(isinstance(code, str) for code in languages):
        return ["bot.languages — непорожній список кодів мов, базова перша"]
    errors: list[str] = []
    if len(set(languages)) != len(languages):
        errors.append("bot.languages — мови повторюються")
    for code in languages:
        if code not in standard["languages"]:
            errors.append(f"мови «{code}» немає в стандарті (розділ 2.2) — спершу описи в кістяку stack")
    if not isinstance(menu, dict):
        return [*errors, "bot.menu — об'єкт мова → список пар [команда, опис]"]
    missing = [code for code in languages if code not in menu]
    extra = [code for code in menu if code not in languages]
    if missing:
        errors.append(f"меню немає для мов бота: {', '.join(missing)}")
    if extra:
        errors.append(f"меню для мов, яких у bot.languages немає: {', '.join(extra)}")

    commands = standard["commands"]
    common = set(commands["order"])
    removed = set(commands["removed"])
    limits = commands["telegram_limits"]
    name_ok = re.compile(limits["name_pattern"])
    expected = expected_commands(standard, class_key, len(languages))
    anchor = commands["product_commands_after"]
    products_by_language: dict[str, list[str]] = {}
    for code in languages:
        if code not in menu:
            continue
        where = f"меню [{code}]"
        pairs = _pairs(menu[code])
        if pairs is None:
            errors.append(f"{where}: має бути список пар [команда, опис]")
            continue
        names = [name for name, _ in pairs]
        repeated = sorted({name for name in names if names.count(name) > 1})
        if repeated:
            errors.append(f"{where}: команди повторюються: /{', /'.join(repeated)}")
        for name, description in pairs:
            if name in removed:
                errors.append(f"{where}: /{name} — стара команда; видаляється разом з обробником, без синоніма")
            elif not name_ok.match(name):
                errors.append(f"{where}: «{name}» — назва не за обмеженнями Telegram ({limits['name_pattern']})")
            if not limits["description_min"] <= len(description) <= limits["description_max"]:
                errors.append(f"{where}: /{name} — опис {len(description)} символів, Telegram дозволяє 1–256")
        has_language = "language" in names
        if len(languages) > 1 and not has_language:
            errors.append(f"{where}: немає /language, а мов у бота {len(languages)}")
        if len(languages) <= 1 and has_language:
            errors.append(f"{where}: /language при одній мові бота — прибрати")
        if class_key in commands["data_commands_omitted_for_classes"]:
            for name in commands["data_commands"]:
                if name in names:
                    errors.append(f"{where}: /{name} — у класі «{class_label(standard, class_key)}» не публікується")
        for name in expected:
            if name not in names and name != "language":
                errors.append(f"{where}: немає /{name}")
        products = [name for name in names if name not in common and name not in removed]
        products_by_language[code] = products
        present = [name for name in names if name not in removed]
        if anchor in expected:
            at = expected.index(anchor) + 1
            want = [*expected[:at], *products, *expected[at:]]
        else:
            want = [*products, *expected]
        if set(present) == set(want) and present != want:
            errors.append(f"{where}: порядок /{' /'.join(present)} — за стандартом /{' /'.join(want)}")
        descriptions = standard["descriptions"].get(code, {})
        for name, description in pairs:
            if name in common and name in descriptions and description != descriptions[name]:
                errors.append(f"{where}: /{name} — опис «{description}», стандарт — «{descriptions[name]}»")
    if len({tuple(sorted(products)) for products in products_by_language.values()}) > 1:
        listed = "; ".join(f"{code}: /{' /'.join(p) or '—'}" for code, p in products_by_language.items())
        errors.append(f"продуктові команди різні в мовах — {listed}")
    return errors + check_bot_chats(bot, standard)


def check_bot_chats(bot: dict[str, Any], standard: dict[str, Any]) -> list[str]:
    """Області меню й команди в групах (розділ 2.1, 2.3): спільні команди — лише в приватних чатах."""

    keys = standard["manifest"].get("bot_keys")
    if not keys:
        return []
    errors = [f"bot: поле «{key}» не з контракту" for key in bot if key not in keys]
    menu_rules = standard["menu"]
    scopes = bot.get("menu_scopes")
    if "menu_scopes" not in bot:
        errors.append("bot: немає menu_scopes — області меню з коду публікації (bot_chats(), розділ 10.1)")
    elif not isinstance(scopes, list) or not all(isinstance(scope, str) for scope in scopes):
        errors.append("bot.menu_scopes — список назв областей меню")
    else:
        allowed = menu_rules.get("allowed_scopes", [])
        forbidden = menu_rules.get("forbidden_scopes", [])
        for scope in scopes:
            if scope in forbidden:
                errors.append(
                    f"bot.menu_scopes: «{scope}» — меню видно в групах; лише {', '.join(allowed)} (розділ 2.3)"
                )
            elif scope not in allowed:
                errors.append(f"bot.menu_scopes: «{scope}» — не з menu.allowed_scopes ({', '.join(allowed)})")
        if "all_private_chats" in allowed and "all_private_chats" not in scopes:
            errors.append("bot.menu_scopes: немає all_private_chats — меню публікується в приватних чатах (2.3)")
    group = bot.get("group_commands")
    if "group_commands" not in bot:
        errors.append("bot: немає group_commands — команди, на які бот відповідає в групах (bot_chats(), 10.1)")
    elif not isinstance(group, list) or not all(isinstance(name, str) for name in group):
        errors.append("bot.group_commands — список назв команд без «/»")
    elif standard["commands"].get("private_chats_only"):
        common = set(standard["commands"]["order"]) | set(standard["commands"]["removed"])
        for name in group:
            if name in common:
                errors.append(f"bot.group_commands: /{name} — спільна команда лише в приватних чатах (розділ 2.1)")
    return errors


def check_privacy_tool(tool: Any, standard: dict[str, Any], class_key: str | None) -> list[str]:
    """Підкоманди, прапорці й шлях копії кіта проти розділу 7."""

    spec = standard["privacy_tool"]
    if tool is None:
        if class_key in standard["manifest"]["privacy_tool_required_for"]:
            label = class_label(standard, class_key)
            return [f"немає privacy_tool — інструмент `privacy` обов'язковий у класі «{label}» (розділ 7)"]
        return []
    if not isinstance(tool, dict):
        return ["privacy_tool — об'єкт {subcommands, kit_path} або null"]
    errors: list[str] = []
    subcommands = tool.get("subcommands")
    if not isinstance(subcommands, dict):
        errors.append("privacy_tool.subcommands — об'єкт підкоманда → список прапорців")
        subcommands = {}
    missing = [name for name in spec["subcommands"] if name not in subcommands]
    extra = [name for name in subcommands if name not in spec["subcommands"]]
    if missing:
        errors.append(f"privacy: немає підкоманд {', '.join(missing)} (розділ 7.2)")
    if extra:
        errors.append(f"privacy: підкоманди не з контракту — {', '.join(extra)}")
    for name in spec["subcommands"]:
        flags = subcommands.get(name)
        if flags is None:
            continue
        if not isinstance(flags, list) or not all(isinstance(flag, str) for flag in flags):
            errors.append(f"privacy {name}: прапорці — список рядків")
            continue
        base = spec["base_flags"][name]
        for flag in base:
            if flag not in flags:
                errors.append(f"privacy {name}: немає {flag} (розділ 7.2)")
        for flag in flags:
            if flag in base:
                continue
            entry = spec["extra_flags"].get(flag)
            if entry is None:
                errors.append(f"privacy {name}: {flag} — не з контракту й не зі словника (розділ 7.3)")
            elif name not in entry["subcommands"]:
                allowed = ", ".join(entry["subcommands"])
                errors.append(f"privacy {name}: {flag} — у словнику лише для {allowed}")
    kit_path = tool.get("kit_path")
    if not isinstance(kit_path, str) or not kit_path.strip():
        errors.append("privacy_tool.kit_path — не задано шлях копії privacy_kit.py (розділ 7.9)")
    else:
        posix = kit_path.replace("\\", "/")
        not_under = spec["invocation"]["not_under"]
        if posix.startswith("/") or ":" in posix or ".." in posix.split("/") or not posix.endswith(".py"):
            errors.append(f"privacy_tool.kit_path «{kit_path}» — відносний шлях .py у межах проєкту")
        elif posix.startswith(not_under):
            errors.append(
                f"privacy_tool.kit_path «{kit_path}» — під {not_under}: копія — у пакеті коду, що йде в образ"
            )
    return errors


def _same(value: Any, want: Any) -> bool:
    if isinstance(value, list) and isinstance(want, list):
        try:
            return sorted(value) == sorted(want)
        except TypeError:
            return value == want
    return value == want


def _days_alternative_errors(key: str, value: dict[str, Any], spec: dict[str, Any]) -> list[str]:
    """Строк правилом дати замінено числом днів (`manifest.retention_days_alternative`): `{"rule": "days",
    "days": N}`, N не менше `min_days_equivalent` (розділ 5)."""

    minimum = spec["min_days_equivalent"]
    days = value.get("days")
    errors = [f"retention.{key}: поле «{field}» не з контракту" for field in value if field not in ("rule", "days")]
    if isinstance(days, bool) or not isinstance(days, int) or days < minimum:
        errors.append(f"retention.{key}.days = {days!r} — у днях не менше {minimum} (розділ 5)")
    return errors


def _delegation_errors(key: str, value: dict[str, Any], standard: dict[str, Any], class_key: str | None) -> list[str]:
    """Строк звітовано формою делегування (`manifest.delegation`, розділ 5) замість чисел: лише для
    `retention.inactivity`, лише в класі «власний сервіс», з непорожньою причиною. Сервіс, що сам видаляє
    хоч частину реєстру (`lifecycle_owner = "service"`), додає `self_delete_fields` разом і дослівно з
    розділу 5 — попередження 30/7 лишаються обов'язковими для тієї частини."""

    rules = standard["manifest"]["delegation"]
    errors: list[str] = []
    if key not in rules["allowed_for"]:
        errors.append(f"retention.{key}: делегування дозволене лише для {', '.join(rules['allowed_for'])} (розділ 5)")
    if class_key not in rules["allowed_for_classes"]:
        allowed = ", ".join(class_label(standard, item) for item in rules["allowed_for_classes"])
        errors.append(f"retention.{key}: делегування дозволене лише в класі «{allowed}» (розділ 5)")
    allowed_values = rules["delegated_to_values"]
    delegated_to = value.get("delegated_to")
    if delegated_to not in allowed_values:
        errors.append(f"retention.{key}.delegated_to = {delegated_to!r} — дозволено лише {allowed_values}")
    reason = value.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        errors.append(f"retention.{key}: делегування — обов'язкова непорожня «reason» (розділ 5)")
    evidence = value.get("evidence")
    if not isinstance(evidence, str) or not evidence.strip():
        errors.append(f"retention.{key}: делегування — обов'язкова непорожня «evidence» (розділ 5)")
    self_fields = rules["self_delete_fields"]
    known = {"delegated_to", "reason", "evidence", *self_fields}
    extra = sorted(field for field in value if field not in known)
    if extra:
        errors.append(f"retention.{key}: поле(я) {', '.join(extra)} не з контракту делегування (розділ 5)")
    present = [field for field in self_fields if field in value]
    if present and set(present) != set(self_fields):
        missing = sorted(set(self_fields) - set(present))
        errors.append(f"retention.{key}: самовидалення делегуванням вимагає разом {self_fields}, немає {missing}")
    elif present:
        table = standard["retention"]
        for field in self_fields:
            want = table[key].get(field)
            if not _same(value.get(field), want):
                errors.append(f"retention.{key}.{field} = {value.get(field)!r}, стандарт — {want!r}")
    return errors


def check_retention(
    retention: Any,
    standard: dict[str, Any],
    class_key: str | None,
    slug: str | None = None,
    *,
    has_bot: bool = False,
    site_sends: bool = False,
) -> tuple[list[str], list[str]]:
    """Строки проти розділу 5 → (помилки, примітки «не застосовується»).

    `has_bot` — у маніфесті є бот (обов'язковий `dialog_state`); `site_sends` — форма сайту надсилає заявки
    пересилачем у бот власника (тоді `form_requests` — 12 місяців, а не «не застосовується»; розділ 11)."""

    if not isinstance(retention, dict):
        return ["retention — об'єкт ключ строку → значення"], []
    rules = standard["manifest"]
    fields = rules["retention_fields"]
    table = standard["retention"]
    free_text = rules.get("retention_free_text_fields", {})
    allowed = set(rules["not_applicable"]["allowed_for"])
    only_not_applicable = set() if site_sends else set(rules["not_applicable"].get("only_form_for", []))
    must_have_values = set(rules["not_applicable"].get("only_form_for", [])) if site_sends else set()
    forbidden = set(rules.get("retention_forbidden", {}).get(class_key, [])) if class_key else set()
    days_alternative = rules.get("retention_days_alternative", {})
    required = list(rules["retention_required"].get(class_key, [])) if class_key else []
    if slug:
        required += [key for key in fields if slug in (table.get(key) or {}).get("projects", [])]
    if has_bot:
        required += [key for key in rules.get("retention_required_with_bot", []) if key not in required]
    errors: list[str] = []
    notes: list[str] = []
    for key in required:
        if key not in retention:
            errors.append(f"retention: немає «{key}» (розділ 5)")
    for key, value in retention.items():
        if key not in fields:
            errors.append(f"retention: «{key}» — такого строку в стандарті немає")
            continue
        if key in forbidden:
            label = class_label(standard, class_key)
            errors.append(f"retention.{key} — у класі «{label}» акаунтів немає, у маніфест не пишеться (розд. 11)")
            continue
        if not isinstance(value, dict):
            errors.append(f'retention.{key} — об\'єкт полів або {{"not_applicable": "<причина>"}}')
            continue
        if key in only_not_applicable and "not_applicable" not in value:
            errors.append(
                f"retention.{key}: жодна форма нічого не надсилає — лише "
                f'{{"not_applicable": "<причина>"}} (розд. 5, 11)'
            )
            continue
        if key in must_have_values and "not_applicable" in value:
            want = {field: table[key].get(field) for field in fields[key]}
            errors.append(
                f"retention.{key}: форма надсилає заявки в бот власника — строк {want} замість «не застосовується» "
                "(розділ 5, 11)"
            )
            continue
        if "not_applicable" in value:
            reason = value["not_applicable"]
            if key not in allowed:
                errors.append(f"retention.{key}: «не застосовується» не можна — строк обов'язковий (розділ 5)")
            elif not isinstance(reason, str) or not reason.strip() or len(value) != 1:
                errors.append(f"retention.{key}: «не застосовується» — лише з непорожньою причиною й без інших полів")
            else:
                notes.append(f"{key} не застосовується: {reason.strip()}")
            continue
        if "delegated_to" in value:
            errors += _delegation_errors(key, value, standard, class_key)
            continue
        if key in days_alternative and value.get("rule") == "days":
            errors += _days_alternative_errors(key, value, table[key])
            continue
        for field in fields[key]:
            want = table[key].get(field)
            if field in free_text.get(key, []):
                text = value.get(field)
                if not isinstance(text, str) or not text.strip():
                    errors.append(
                        f"retention.{key}: немає «{field}» — непорожній опис, де в коді чи конфігурації це задано "
                        "(розділ 5, 10.3)"
                    )
                continue
            if field not in value:
                errors.append(f"retention.{key}: немає поля «{field}» (стандарт — {want!r})")
            elif not _same(value[field], want):
                errors.append(f"retention.{key}.{field} = {value[field]!r}, стандарт — {want!r}")
        for field in value:
            if field not in fields[key]:
                errors.append(f"retention.{key}: поле «{field}» не з контракту")
    return errors, notes


def check_site(site: Any, standard: dict[str, Any]) -> list[str]:
    """Форми, аналітика й мови сайту без акаунтів проти розділу 11 (ключ `site`)."""

    rules = standard["manifest"]["site"]
    if not isinstance(site, dict):
        return [f"site — об'єкт {{{', '.join(rules['keys'])}}} (розділ 11)"]
    errors: list[str] = []
    missing = [key for key in rules["keys"] if key not in site]
    extra = [key for key in site if key not in rules["keys"]]
    if missing:
        errors.append(f"site: немає {', '.join(missing)} (розділ 11)")
    if extra:
        errors.append(f"site: поля не з контракту — {', '.join(extra)}")
    languages = site.get("languages")
    if "languages" in site and (
        not isinstance(languages, list)
        or not languages
        or not all(isinstance(code, str) and code for code in languages)
        or len(set(languages)) != len(languages)
    ):
        errors.append("site.languages — непорожній список різних кодів мов сайту, базова перша")

    def entries(name: str, fields: list[str], optional: tuple[str, ...] = ()) -> list[dict[str, Any]]:
        value = site.get(name)
        if name not in site:
            return []
        if not isinstance(value, list):
            errors.append(f"site.{name} — список об'єктів {{{', '.join(fields)}}}")
            return []
        good = []
        for entry in value:
            if not isinstance(entry, dict) or not set(fields) <= set(entry) <= {*fields, *optional}:
                listed = ", ".join(fields) + (f" (і за потреби {', '.join(optional)})" if optional else "")
                errors.append(f"site.{name}: {entry!r} — рівно поля {listed}")
            elif not isinstance(entry["id"], str) or not entry["id"].strip():
                errors.append(f"site.{name}: id — непорожній рядок")
            else:
                good.append(entry)
        ids = [entry["id"] for entry in good]
        if len(set(ids)) != len(ids):
            errors.append(f"site.{name}: id повторюються")
        return good

    deliveries = rules.get("form_delivery_values", [])
    optional = tuple(rules.get("form_optional_fields", []))
    for form in entries("forms", rules["form_fields"], optional):
        delivery = form.get("delivery")
        if form["endpoint"] is None:
            if delivery is not None:
                errors.append(f"site.forms «{form['id']}»: delivery без endpoint — форма нічого не надсилає")
        elif delivery not in deliveries:
            errors.append(
                f"site.forms «{form['id']}» надсилає дані ({form['endpoint']}) без механізму строку — у класі "
                f"«сайт без акаунтів» лише endpoint null або пересилач без зберігання з delivery {deliveries} "
                "(12 місяців таймером Telegram у чаті власника); бекенд, що зберігає, — окремий проєкт свого класу "
                "(розділ 11)"
            )
    allowed = rules["analytics_consent_values"]
    for item in entries("analytics", rules["analytics_fields"]):
        if item["consent"] not in allowed:
            errors.append(
                f"site.analytics «{item['id']}»: consent {item['consent']!r} — дозволено лише {allowed}: "
                "скрипт постачальника — тільки після згоди (розділ 11)"
            )
    return errors


def check_env(
    env: Any,
    standard: dict[str, Any],
    class_key: str | None,
    *,
    profile_prefix: str | None = None,
    slug: str | None = None,
) -> list[str]:
    """Назви змінних стандарту проти розділу 12: префікс проєкту, `<prefix>_<назва>`, обов'язкові ролі, пари.

    `profile_prefix` — поле «Префікс змінних» профілю (None — не звіряти); `slug` — звірити з таблицею 12.2."""

    rules = standard.get("env")
    if not rules:
        return []
    if not isinstance(env, dict) or set(env) != {"prefix", "names"}:
        return ['env — об\'єкт {"prefix": "<ПРЕФІКС>", "names": {роль: назва або null}} (розділ 12)']
    errors: list[str] = []
    prefix = env["prefix"]
    if not isinstance(prefix, str) or not re.match(rules["prefix_pattern"], prefix):
        errors.append(f"env.prefix {prefix!r} — великі латинські літери й цифри, слова через _ (розділ 12)")
        prefix = None
    if prefix and profile_prefix is not None and prefix != profile_prefix:
        errors.append(f"env.prefix «{prefix}» ≠ полю «{rules['profile_field']}» профілю («{profile_prefix}»)")
    expected = rules.get("projects", {}).get(slug, {}).get("prefix") if slug else None
    if prefix and expected and prefix != expected:
        errors.append(f"env.prefix «{prefix}» — у стандарті для {slug} префікс «{expected}» (таблиця 12.2)")
    names = env["names"]
    if not isinstance(names, dict):
        return [*errors, "env.names — об'єкт роль → назва змінної або null"]
    known = rules["names"]
    removed = rules.get("removed_roles", {})
    for role, name in names.items():
        if role in removed:
            successor = f" — тепер «{removed[role]}»" if removed[role] else ""
            decision = rules.get("removed_decision")
            errors.append(f"env.names: роль «{role}» прибрана зі стандарту{successor} — {decision}, розділ 6, 12")
            continue
        if role not in known:
            errors.append(f"env.names: роль «{role}» не зі стандарту ({', '.join(known)}) — дописати в кістяк stack")
            continue
        if name is None:
            continue
        want = f"{prefix}_{known[role]}" if prefix else None
        if not isinstance(name, str) or (want and name != want):
            errors.append(
                f"env.names.{role} = {name!r} — змінна без префікса проєкту чи не за стандартом; має бути {want!r}"
                " (розділ 12)"
            )
    for role in rules.get("required_by_class", {}).get(class_key, []):
        if names.get(role) is None:
            errors.append(f"env.names.{role}: обов'язкова в класі «{class_label(standard, class_key)}» (розділ 12)")
    for group in rules.get("together", []):
        present = [role for role in group if names.get(role) is not None]
        if present and len(present) != len(group):
            errors.append(f"env.names: {', '.join(group)} — разом або жодна (розділ 6, 12)")
    for role, needs in rules.get("requires", []):
        if names.get(role) is not None and names.get(needs) is None:
            errors.append(f"env.names.{role} без {needs} — лише разом (розділ 6, 12)")
    return errors


def form_sends(manifest: dict[str, Any]) -> bool:
    """Хоч одна форма сайту має адресу (`site.forms[].endpoint` ≠ null)."""

    site = manifest.get("site")
    forms = site.get("forms") if isinstance(site, dict) else None
    return isinstance(forms, list) and any(isinstance(form, dict) and form.get("endpoint") for form in forms)


def check_manifest(
    manifest: Any,
    standard: dict[str, Any],
    *,
    profile_class: str | None = None,
    profile_prefix: str | None = None,
    slug: str | None = None,
) -> tuple[list[str], list[str]]:
    """Маніфест проти стандарту → (помилки, примітки). `slug` — назва проєкту в списку розкладки (зведення);
    `profile_prefix` — поле «Префікс змінних» профілю (звіряється з `env.prefix`)."""

    if not isinstance(manifest, dict):
        return ["маніфест — не JSON-об'єкт"], []
    rules = standard["manifest"]
    errors: list[str] = []
    if manifest.get("schema") != rules["schema"]:
        errors.append(f"schema маніфесту {manifest.get('schema')!r}, стандарт чекає {rules['schema']}")
    class_key = manifest.get("class")
    by_class = rules.get("keys_by_class", {})
    class_keys = list(by_class.get(class_key, [])) if class_key in standard["classes"] else []
    expected = [*rules["keys"], *class_keys]
    missing = [key for key in expected if key not in manifest]
    extra = [key for key in manifest if key not in expected]
    if missing:
        errors.append(f"у маніфесті немає ключів {', '.join(missing)}")
    for key in extra:
        owners = [class_label(standard, owner) for owner, keys in by_class.items() if key in keys]
        if owners:
            errors.append(f"у маніфесті ключ «{key}» — лише для класу «{', '.join(owners)}»")
        else:
            errors.append(f"у маніфесті ключі не з контракту: {key}")
    if class_key not in standard["classes"]:
        errors.append(f"class «{class_key}» — не ключ класу ({', '.join(standard['classes'])})")
        class_key = None
    elif profile_class is not None and class_key != profile_class:
        errors.append(f"class «{class_key}» ≠ полю «{PROFILE_KEY}» профілю («{class_label(standard, profile_class)}»)")
    if slug and class_key:
        for other, spec in standard["classes"].items():
            if other == class_key:
                continue
            if slug in spec.get("projects", []):
                errors.append(f"стандарт відносить {slug} до класу «{spec['profile_value']}» (розділ 1)")
            if slug in spec.get("provisional_projects", []):
                label = spec["profile_value"]
                errors.append(f"стандарт попередньо відносить {slug} до «{label}» — клас оновлюється в кістяку stack")
    null_only = [key for key, classes in rules.get("must_be_null", {}).items() if class_key in classes]
    for key in null_only:
        if manifest.get(key) is not None:
            label = class_label(standard, class_key)
            errors.append(
                f"{key} — у класі «{label}» лише null: ні бота, ні інструмента privacy; бот чи бекенд поруч — "
                "окремий проєкт свого класу (розділ 11)"
            )
    if "bot" not in null_only:
        errors += check_bot(manifest.get("bot"), standard, class_key)
    if "privacy_tool" not in null_only:
        errors += check_privacy_tool(manifest.get("privacy_tool"), standard, class_key)
    retention_errors, notes = check_retention(
        manifest.get("retention"),
        standard,
        class_key,
        slug,
        has_bot=isinstance(manifest.get("bot"), dict),
        site_sends="site" in class_keys and form_sends(manifest),
    )
    if "site" in class_keys and "site" in manifest:
        errors += check_site(manifest["site"], standard)
    if "env" in class_keys and "env" in manifest:
        errors += check_env(manifest["env"], standard, class_key, profile_prefix=profile_prefix, slug=slug)
    return errors + retention_errors, notes


def check_kit_copy(root: Path, tool: Any, reference: Path, label: str) -> list[str]:
    """Копія `privacy_kit.py` за `privacy_tool.kit_path` = еталон (`dev/docs` проєкту чи кістяк stack)."""

    if not isinstance(tool, dict) or not isinstance(tool.get("kit_path"), str):
        return []
    kit_path = tool["kit_path"].replace("\\", "/")
    copy = (root / kit_path).resolve()
    if not copy.is_relative_to(root.resolve()):
        return []
    if not copy.is_file():
        return [f"копії кіта {kit_path} немає (розділ 7.9)"]
    if not reference.is_file():
        return [f"немає еталона {label}"]
    if normalized(copy) != normalized(reference):
        return [f"{kit_path} ≠ {label} — скопіювати байт у байт тим самим комітом (розділ 7.9)"]
    return []


# ── Фактичний маніфест через адаптер ───────────────────────────────────────────────────────────────


def unfilled_fields(root: Path) -> list[str]:
    """Поля `[FILL: …]`, що лишились у `PRIVACY_REQUESTS.md` проєкту."""

    path = root / REQUESTS
    if not path.is_file():
        return []
    lines = normalized(path).split("\n")
    rows = [str(number) for number, line in enumerate(lines, 1) if FILL_FIELD.search(CODE_SPAN.sub("", line))]
    if not rows:
        return []
    shown = ", ".join(rows[:MAX_DIFF_PATHS]) + (" …" if len(rows) > MAX_DIFF_PATHS else "")
    return [f"{REQUESTS}: незаповнені поля [FILL: …] — рядки {shown}"]


def adapter_is_draft(path: Path) -> bool:
    """Адаптера немає або це незаймана заготовка з кістяка."""

    return not path.is_file() or ADAPTER_DRAFT in normalized(path).split("\n", 1)[0]


def load_adapter(path: Path, root: Path) -> Any:
    """Імпорт адаптера проєкту; корінь проєкту — у `sys.path`, щоб адаптер імпортував код проєкту."""

    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    spec = importlib.util.spec_from_file_location("privacy_adapter", path)
    if spec is None or spec.loader is None:
        raise AdapterError(f"{path.name} не завантажується як модуль Python")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as error:  # noqa: BLE001 — будь-який збій імпорту = зрозуміле повідомлення, не трасування
        raise AdapterError(f"імпорт {path.name}: {type(error).__name__}: {error}") from error
    return module


def _call(adapter: Any, name: str) -> Any:
    function: Callable[[], Any] | None = getattr(adapter, name, None)
    if not callable(function):
        raise AdapterError(f"немає функції {name}() (розділ 10.1)")
    try:
        return function()
    except NotImplementedError as error:
        raise AdapterError(f"{name}() — ще заготовка (NotImplementedError): заповнити за розділом 10.1") from error
    except Exception as error:  # noqa: BLE001 — збій адаптера показується повідомленням, трасування — з --traceback
        raise AdapterError(f"{name}(): {type(error).__name__}: {error}") from error


def flags_from_parser(parser: argparse.ArgumentParser) -> dict[str, list[str]]:
    """Підкоманди → довгі прапорці (без `--help`) з парсера `privacy` (зокрема `CommandParser` Django)."""

    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return {
                name: sorted(
                    {
                        option
                        for child in sub._actions
                        for option in child.option_strings
                        if option.startswith("--") and option != "--help"
                    }
                )
                for name, sub in action.choices.items()
            }
    raise AdapterError("privacy_cli(): у парсері немає підкоманд")


def _ordered(mapping: dict[str, Any], order: Iterable[str]) -> dict[str, Any]:
    order = list(order)
    keys = [key for key in order if key in mapping] + [key for key in mapping if key not in order]
    return {key: mapping[key] for key in keys}


def build_manifest(adapter: Any, class_key: str | None, standard: dict[str, Any]) -> dict[str, Any]:
    """Фактичний маніфест з функцій адаптера (розділ 10.1); клас — з поля «Приватність» профілю."""

    languages = _call(adapter, "bot_languages")
    menu = _call(adapter, "bot_menu")
    if languages is None and menu is None:
        bot = None
    else:
        if not isinstance(languages, list | tuple) or not isinstance(menu, dict):
            raise AdapterError("bot_languages() — список мов, bot_menu() — словник мова → пари; обидва або None")
        try:
            menu_out = {
                str(code): [[str(name), str(description)] for name, description in entries]
                for code, entries in menu.items()
            }
        except (TypeError, ValueError) as error:
            raise AdapterError("bot_menu() — словник мова → список пар (команда, опис)") from error
        bot = {"languages": [str(code) for code in languages], "menu": _ordered(menu_out, map(str, languages))}
        # Функції лише для бота (розділ 10.1): області меню й команди в групах — з коду публікації й обробників.
        for name in standard["manifest"].get("adapter_functions_with_bot", []):
            chats = _call(adapter, name)
            if not isinstance(chats, dict):
                raise AdapterError(f"{name}() — словник {{menu_scopes: [...], group_commands: [...]}}")
            bot.update({str(key): value for key, value in chats.items()})

    cli = _call(adapter, "privacy_cli")
    if cli is None:
        tool = None
    else:
        if isinstance(cli, argparse.ArgumentParser):
            subcommands = flags_from_parser(cli)
        elif isinstance(cli, dict):
            subcommands = {str(name): sorted(map(str, flags)) for name, flags in cli.items()}
        else:
            raise AdapterError("privacy_cli() — парсер argparse, словник підкоманда → прапорці або None")
        kit_path = _call(adapter, "privacy_kit_path")
        tool = {
            "subcommands": _ordered(subcommands, standard["privacy_tool"]["subcommands"]),
            "kit_path": None if kit_path is None else str(kit_path).replace("\\", "/"),
        }

    retention = _call(adapter, "retention")
    if not isinstance(retention, dict):
        raise AdapterError("retention() — словник ключ строку → значення")
    manifest = {
        "schema": standard["manifest"]["schema"],
        "class": class_key,
        "bot": bot,
        "privacy_tool": tool,
        "retention": _ordered(retention, standard["manifest"]["retention_fields"]),
    }
    # Ключі й функції адаптера лише для класу (розділ 10.1, 11): в інших класах не викликаються.
    for name in standard["manifest"].get("adapter_functions_by_class", {}).get(class_key, []):
        manifest[name] = _call(adapter, name)
    try:
        return json.loads(json.dumps(manifest, ensure_ascii=False))
    except (TypeError, ValueError) as error:
        raise AdapterError(f"значення адаптера не серіалізуються в JSON: {error}") from error


def dump_manifest(manifest: dict[str, Any]) -> str:
    return json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"


def manifest_diff(old: Any, new: Any, path: str = "") -> list[str]:
    """Шляхи, де комітнутий маніфест розходиться з фактичним (для повідомлення «відстає від коду»)."""

    if isinstance(old, dict) and isinstance(new, dict):
        found: list[str] = []
        for key in list(old) + [key for key in new if key not in old]:
            if old.get(key, ...) != new.get(key, ...):
                found += manifest_diff(old.get(key), new.get(key), f"{path}.{key}" if path else str(key))
        return found
    return [] if old == new else [path or "(весь маніфест)"]


# ── Запуск ──────────────────────────────────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None, *, root: Path | None = None, out: TextIO | None = None) -> int:
    out = out or sys.stdout
    if out is sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Відповідність проєкту стандарту «приватність і команди».")
    parser.add_argument("--write", action="store_true", help="записати фактичний маніфест у dev/docs")
    parser.add_argument("--strict", action="store_true", help="«ще не приведено» — теж червоне (код 1)")
    parser.add_argument("--traceback", action="store_true", help="показати трасування помилки адаптера")
    args = parser.parse_args(argv)
    root = root or ROOT

    standard_path = root / STANDARD
    if not standard_path.is_file():
        print(f"FAIL немає {STANDARD} — розкласти кістяк stack (sync_skeleton.py)", file=out)
        return 1
    standard = json.loads(standard_path.read_text(encoding="utf-8"))
    rules = standard.get("manifest")
    if not isinstance(rules, dict):
        print(f"FAIL у {STANDARD} немає ключа manifest — розкласти свіжий кістяк stack", file=out)
        return 1
    manifest_path = root / rules["path"]
    adapter_path = root / rules["adapter"]
    workflow = root / WORKFLOW
    text = workflow.read_text(encoding="utf-8") if workflow.is_file() else ""
    class_key, state, message = read_profile_class(text, standard)
    prefix, prefix_state, prefix_message = read_profile_prefix(text, standard)

    if state == "absent" and adapter_is_draft(adapter_path) and not manifest_path.is_file():
        head = "FAIL" if args.strict else "ПРОПУСК"
        print(
            f"{head} check_privacy_standard: ще не приведено до стандарту — порожнє поле «{PROFILE_KEY}», немає "
            f"заповненого {rules['adapter']} і {rules['path']} (dev/docs/PRIVACY_STANDARD.md, розділ 10)",
            file=out,
        )
        return 1 if args.strict else 0

    errors: list[str] = []
    notes: list[str] = []
    if state != "ok":
        errors.append(message)
    else:
        errors += unfilled_fields(root)
    errors += prefix_errors(standard, class_key, prefix_state, prefix_message)
    actual = None
    if not adapter_path.is_file():
        errors.append(
            f"немає адаптера {rules['adapter']} — заготовка в кістяку stack (skeleton/tests/privacy_adapter.py), "
            "контракт — PRIVACY_STANDARD.md, розділ 10.1"
        )
    else:
        try:
            actual = build_manifest(load_adapter(adapter_path, root), class_key, standard)
        except AdapterError as error:
            errors.append(f"адаптер: {error}")
            if args.traceback and error.__cause__ is not None:
                traceback.print_exception(error.__cause__, file=out)

    if actual is not None:
        found, notes = check_manifest(actual, standard, profile_class=class_key, profile_prefix=prefix)
        if state != "ok":
            found = [item for item in found if not item.startswith("class ")]
        errors += found
        errors += check_kit_copy(root, actual.get("privacy_tool"), root / KIT, KIT)
        if args.write:
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest_path.write_text(dump_manifest(actual), encoding="utf-8", newline="\n")
            print(f"Записано {rules['path']} — закомітити разом зі зміною коду.", file=out)
        elif not manifest_path.is_file():
            errors.append(f"немає {rules['path']} — записати: py tests/check_privacy_standard.py --write")
        else:
            try:
                committed = json.loads(manifest_path.read_text(encoding="utf-8"))
            except ValueError as error:
                committed = None
                errors.append(f"{rules['path']} — не JSON ({error})")
            if committed is not None and committed != actual:
                paths = manifest_diff(committed, actual)
                shown = ", ".join(paths[:MAX_DIFF_PATHS]) + (" …" if len(paths) > MAX_DIFF_PATHS else "")
                errors.append(
                    f"{rules['path']} відстає від коду ({shown}) — оновити: py tests/check_privacy_standard.py "
                    "--write і закомітити разом із кодом"
                )

    for note in notes:
        print(f"ПРИМІТКА {note}", file=out)
    if errors:
        for error in errors:
            print(f"FAIL {error}", file=out)
        return 1
    print(
        f"OK   check_privacy_standard: клас «{class_label(standard, class_key)}», маніфест = код = стандарт",
        file=out,
    )
    return 0


def project_python(root: Path) -> Path | None:
    """Інтерпретатор `.venv` проєкту, якщо скрипт запущено не з нього; інакше None."""

    for rel in VENV_PYTHONS:
        candidate = root / rel
        if candidate.is_file():
            return None if Path(sys.prefix).resolve() == candidate.parents[1].resolve() else candidate
    return None


def run_in_project_venv() -> int | None:
    """Перезапуск під `.venv` проєкту (код виходу) або None — лишаємось у поточному інтерпретаторі."""

    python = None if os.environ.get(REEXEC_ENV) else project_python(ROOT)
    if python is None:
        return None
    try:
        completed = subprocess.run(  # noqa: S603 — інтерпретатор `.venv` проєкту і цей самий скрипт
            [str(python), str(Path(__file__).resolve()), *sys.argv[1:]],
            env={**os.environ, REEXEC_ENV: "1"},
            check=False,
        )
    except OSError:
        return None  # зламаний `.venv` — перевірка йде в поточному інтерпретаторі й покаже причину сама
    return completed.returncode


if __name__ == "__main__":
    code = run_in_project_venv()
    sys.exit(main() if code is None else code)
