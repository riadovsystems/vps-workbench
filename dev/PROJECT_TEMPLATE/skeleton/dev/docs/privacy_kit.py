"""Еталонний код контракту `privacy`.

Розкладається з кістяка `stack` цілим файлом у `dev/docs/privacy_kit.py` кожного проєкту й руками там
не правиться. `dev/` в образ Docker зазвичай не потрапляє, тому проєкт **копіює цей файл байт у байт** у
свій пакет коду (`core/privacy_kit.py`, `app/privacy_kit.py`, `services/privacy_kit.py`…) і імпортує
звідти; шлях копії — `dev/docs/PRIVACY_REQUESTS.md` і `privacy_tool.kit_path` маніфесту проєкту, а
збіг копії з розкладеним файлом звіряє перевірка стандарту. Потрібна зміна —
лише в кістяку `stack` з повторною розкладкою, і проєкт оновлює копію.

Тут лише стандартна бібліотека й нічого про базу: схеми журналів, черга й запити — код проєкту
(Django, SQLAlchemy, asyncpg, MySQL), а цей модуль дає однакові для всіх частини:

- контракт CLI: підкоманди, базові прапорці, словник додаткових прапорців зі спільними назвами,
  довідка українською, перевірка аргументів до будь-яких змін, коди виходу, формат виводу плану;
- HMAC ідентифікатора людини для журналу видалень, читання копії журналу й правило replay;
- ряд повторів довговічної черги видалень і троттлінг dev-сповіщення (раз на добу на запит);
- dev-сповіщення — через api стека (`POST /notify/log` → службовий бот, гілка «Logs»):
  транспорт `NotifySender`, черги — `DevNotifier`, логи WARNING+ — `NotifyLogHandler`;
  надсилання ніколи не кидає виняток: збій не блокує чергу й не зупиняє застосунок;
- надсилання в Telegram Bot API через `urllib` (`TelegramSender`: адмін-канал системи клієнта, повідомлення
  людині) — так само без винятків; `deliver` розрізняє 429 (`retry_after`), 403 (бот заблокований), інші 4xx і
  тимчасові збої;
- розсилка багатьом людям у межах лімітів Telegram (розділ 13): `BroadcastThrottle` (≤ 25/с
  рівномірно, 1 с на чат, 3 с на групу), `broadcast` — пачками, стан «надіслано/ні» в БД проєкту, пауза на 429,
  403 — без повторів, у лог — лише лічильники;
- назви змінних середовища стандарту з префіксом проєкту (`env_name`: `<PREFIX>_PRIVACY_HMAC_SECRET`,
  `<PREFIX>_NOTIFY_TOKEN`, `<PREFIX>_PRIVACY_ACTOR`…). Старих назв без префікса кіт не
  читає.

Повний контракт — `dev/docs/PRIVACY_STANDARD.md`, розділи 7 і 12; машинна копія — `privacy_standard.json`.
"""

import argparse
import datetime as dt
import getpass
import hashlib
import hmac
import json
import logging
import os
import queue
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NoReturn, Self, TextIO

KIT_VERSION = 4
TOOL_NAME = "privacy"
log = logging.getLogger("privacy_kit")
# Збої самого `notify` пишуться сюди; `NotifyLogHandler` ці записи не пересилає (інакше — нескінченне коло).
notify_log = logging.getLogger("privacy_kit.notify")

# ── Змінні середовища стандарту (розділ 12) ─────────────────────────────────────────────────────────
# Повна назва — `<PREFIX>_<назва>`; `<PREFIX>` — поле «Префікс змінних» профілю проєкту. Старих назв без
# префікса кіт не читає (без синонімів).
ENV_NAMES: dict[str, str] = {
    "privacy_hmac_secret": "PRIVACY_HMAC_SECRET",
    "privacy_actor": "PRIVACY_ACTOR",
    "notify_token": "NOTIFY_TOKEN",
    "notify_url": "NOTIFY_URL",
    "privacy_operator": "PRIVACY_OPERATOR",
    "privacy_contact": "PRIVACY_CONTACT",
    "privacy_journal_dir": "PRIVACY_JOURNAL_DIR",
    "privacy_export_dir": "PRIVACY_EXPORT_DIR",
    "log_dir": "LOG_DIR",
}
_PREFIX = re.compile(r"^[A-Z][A-Z0-9]*(_[A-Z0-9]+)*$")

# ── Коди виходу ──────────────────────────────────────────────────────────────────────────────────────
# 0 — готово, план, «уже чисто» або «не знайдено» (нічого міняти — не помилка; видно з заголовка);
# 1 — непередбачена помилка (трасування Python): нічого не гарантовано, розібратися, а не повторювати;
# 2 — відмова без змін (бракує `--request`, неправильні аргументи, правило проєкту); argparse — теж 2;
# 3 — зовнішній збій (база, Telegram, Drive, сервіс оплат): повторити тією самою командою.
EXIT_OK = 0
EXIT_UNEXPECTED = 1
EXIT_REFUSED = 2
EXIT_FAILED = 3

# ── Строки (стандарт, розділ 5) ─────────────────────────────────────────────────────────────────────
DELETION_JOURNAL_DAYS = 730
REQUEST_JOURNAL_DAYS = 730
QUEUE_DAYS = 30
TEMPORARY_DAYS = 30

# ── Довговічна черга видалень ────────────────────────────────────────────────────────────────────────
# Затримка після N-ї невдачі (1 хв → 5 хв → 15 хв → 1 год → 3 год → 6 год), далі кожні 6 год без кінця.
RETRY_DELAYS_SEC: tuple[int, ...] = (60, 300, 900, 3600, 3 * 3600, 6 * 3600)
# Dev-сповіщення: запит у черзі довше доби — і не частіше разу на добу на той самий запит.
ALERT_AFTER = dt.timedelta(hours=24)
ALERT_EVERY = dt.timedelta(hours=24)

# ── Канал dev-сповіщень: api стека (стандарт, розділ 6) ───────────────────────────────
# Адреса api в мережі стека; інша — у `<PREFIX>_NOTIFY_URL`.
NOTIFY_URL_DEFAULT = "http://api:8000/notify/log"
NOTIFY_LEVELS: tuple[str, ...] = ("WARNING", "ERROR", "CRITICAL")
# Ліміти полів тіла (api відповідає 422 на довше) — кіт обрізає сам.
NOTIFY_LIMITS: dict[str, int] = {"message": 4000, "module": 120, "details": 20000}
# Cloudflare перед api відповідає 403 на User-Agent `Python-urllib` — кіт завжди шле свій.
NOTIFY_USER_AGENT = f"stack-notify/{KIT_VERSION}"
NOTIFY_TIMEOUT_SEC = 10.0
# Сповіщення черг (застрягле видалення, збій очищення) — рівень ERROR; логи — WARNING і вище.
ALERT_LEVEL = "ERROR"

# ── Розсилка в Telegram (стандарт, розділ 13) ─────────────────────────────────────────
# Ліміти Telegram звірено 2026-11-08 (Bot API 10.3): FAQ «My bot is hitting limits» — ~1 повідомлення на секунду в
# один чат, 20 на хвилину в групу, ~30 на секунду загалом; перевищення — 429 з `parameters.retry_after`.
TELEGRAM_CHAT_PER_SEC = 1
TELEGRAM_GROUP_PER_MIN = 20
TELEGRAM_BULK_PER_SEC = 30
# Стек шле повільніше за межу й рівномірно: інтервал 1/25 с між будь-якими двома повідомленнями.
BROADCAST_RATE_PER_SEC = 25
CHAT_MIN_INTERVAL_SEC = 1.0 / TELEGRAM_CHAT_PER_SEC
GROUP_MIN_INTERVAL_SEC = 60.0 / TELEGRAM_GROUP_PER_MIN
BROADCAST_BATCH_SIZE = 100
# Спроб на одного адресата (429 і тимчасові збої); далі — `failed`.
BROADCAST_MAX_ATTEMPTS = 5
# Пауза після тимчасового збою (мережа, 5xx): 1, 2, 4… с, не більше цього.
BROADCAST_TRANSIENT_PAUSE_MAX_SEC = 30.0
# Стан адресата в БД проєкту: `pending` → `sending` → `sent` / `blocked` / `failed`; `sending`, що лишився після
# падіння процесу, на старті стає `unknown` і повторно не надсилається (без дублів).
BROADCAST_STATUSES: tuple[str, ...] = ("pending", "sending", "sent", "blocked", "failed", "unknown")
BROADCAST_INTERRUPTED = "unknown"

# ── Журнал запитів (схема — стандарт, розділ 7.6) ───────────────────────────────────────────────────
REQUEST_PREFIX = "R-"
NEW_REQUEST = "new"
REQUEST_ACTIONS = ("my_data", "delete_account", "other")
REQUEST_SOURCES = ("bot", "operator")
REQUEST_STATUSES = ("waiting_operator", "queued", "done", "done_partial", "refused", "failed")
RUN_RESULTS = ("plan", "done", "already_clean", "not_found", "refused", "failed")

# ── Підкоманди й прапорці ───────────────────────────────────────────────────────────────────────────
SUBCOMMANDS: tuple[str, ...] = ("find", "export", "erase", "status", "journal", "replay", "purge")
SUBCOMMAND_HELP: dict[str, str] = {
    "find": "знайти людину й показати, які її дані є (нічого не змінює)",
    "export": "копія всіх даних людини в теку --out (лише з --request)",
    "erase": "план видалення; з --apply --request — виконати",
    "status": "черга видалень і заявки, що чекають оператора; з --request — одна заявка",
    "journal": "журнал видалень (HMAC, дата, обсяг) як JSON Lines — копія поза базою",
    "replay": "повтор видалень після відновлення бази з резервної копії",
    "purge": "прибрати дані, чий строк минув (черги, тимчасові дані, журнали старші за строк)",
}
BASE_FLAGS: dict[str, tuple[str, ...]] = {
    "find": ("--tg-id", "--phone", "--request", "--actor"),
    "export": ("--tg-id", "--phone", "--request", "--out", "--actor"),
    "erase": ("--tg-id", "--phone", "--request", "--apply", "--actor"),
    "status": ("--request", "--actor"),
    "journal": ("--out", "--actor"),
    "replay": ("--journal", "--request", "--apply", "--actor"),
    "purge": ("--request", "--apply", "--actor"),
}
# Прапорець → (допомога, параметри argparse).
FLAG_SPECS: dict[str, tuple[str, dict[str, Any]]] = {
    "--tg-id": ("Telegram ID людини", {"type": int, "metavar": "ID"}),
    "--phone": ("телефон людини (цифри з кодом країни; пробіли й + не заважають)", {"metavar": "ТЕЛЕФОН"}),
    "--request": (
        "номер запиту з журналу запитів (R-<число>) або new — завести новий; обов'язковий з --apply і export",
        {"metavar": "НОМЕР"},
    ),
    "--out": ("тека для результату (створюється, якщо немає)", {"type": Path, "metavar": "ТЕКА"}),
    "--apply": ("виконати; без нього — лише план, нічого не змінюється", {"action": "store_true"}),
    "--actor": (
        "хто запускає: логін оператора (за замовчуванням — <ПРЕФІКС>_PRIVACY_ACTOR або користувач системи)",
        {"metavar": "ЛОГІН"},
    ),
    "--journal": (
        "файл JSON Lines від `privacy journal` (свіжіший за відновлену базу)",
        {"type": Path, "metavar": "ФАЙЛ"},
    ),
}
# Словник додаткових прапорців зі спільними назвами: прапорець → (допомога, параметри, підкоманди).
# Проєкт бере лише звідси; бракує назви — дописати в кістяк `stack`, а не вигадувати в проєкті.
EXTRA_FLAGS: dict[str, tuple[str, dict[str, Any], tuple[str, ...]]] = {
    "--record": (
        "внутрішній запис проєкту ТИП:ID (типи — PRIVACY_REQUESTS.md проєкту); можна кілька разів",
        {"action": "append", "default": [], "metavar": "ТИП:ID"},
        ("find", "export", "erase"),
    ),
    "--name": ("ім'я чи @нік — кандидати лише для оператора", {"metavar": "ТЕКСТ"}, ("find",)),
    "--role": (
        "роль людини в системі: клієнт чи працівник",
        {"choices": ("client", "worker")},
        ("find", "export", "erase"),
    ),
    "--delete-media": (
        "видалити й медіа людини (фото, звіти, публікації); у системі клієнта без нього медіа лишається",
        {"action": "store_true"},
        ("erase",),
    ),
    "--keep-media": ("лишити медіа людини (рішення оператора: гарантія, спір)", {"action": "store_true"}, ("erase",)),
    "--forfeit-balance": (
        "людина знає, що залишок балансу (бали, кошти) згорає з видаленням",
        {"action": "store_true"},
        ("erase",),
    ),
    "--close-access": ("закрити людині доступ (бот, кабінет) цим самим запитом", {"action": "store_true"}, ("erase",)),
    "--confirm-mixed": (
        "різні імена чи номери в записах звірено з людиною",
        {"action": "store_true"},
        ("export", "erase"),
    ),
    "--drive-root": ("тека Google Drive, де шукати й видаляти копії", {"metavar": "ID"}, ("find", "erase")),
    "--media-dir": ("тека з файлами медіа, якщо змонтована", {"type": Path, "metavar": "ТЕКА"}, ("export", "erase")),
    "--refuse": (
        "відмовити в заявці з кодом причини (латиниця, напр. accounting_retained); людині — шаблон «Відмова»",
        {"metavar": "КОД"},
        ("export", "erase"),
    ),
    "--legacy-sha256": (
        "файл старих SHA-256-відбитків із журналу оператора (рядок: hex дата), до спливу 730 днів",
        {"type": Path, "metavar": "ФАЙЛ"},
        ("replay",),
    ),
    "--snapshot-at": ("дата резервної копії, з якої відновлено базу (ISO 8601)", {"metavar": "ДАТА"}, ("replay",)),
    "--isolated": (
        "підтвердити, що база відновлена ізольовано й сервіс закритий",
        {"action": "store_true"},
        ("replay",),
    ),
}

# ── Вивід плану ──────────────────────────────────────────────────────────────────────────────────────
# Дія кроку → мітка у виводі (порядок — порядок підсумку).
PLAN_ACTIONS: dict[str, str] = {
    "erase": "видалити",
    "minimize": "знеособити",
    "retain": "зберегти",
    "manual": "вручну",
}
# Стан → (заголовок, код виходу).
STATES: dict[str, tuple[str, int]] = {
    "plan": ("ПЛАН — нічого не змінено (виконати: --apply --request <номер>)", EXIT_OK),
    "done": ("ВИКОНАНО", EXIT_OK),
    "already_clean": ("УЖЕ ЧИСТО — змінювати нічого", EXIT_OK),
    "not_found": ("НЕ ЗНАЙДЕНО — даних цієї людини немає, нічого не змінено", EXIT_OK),
    "refused": ("ВІДМОВА", EXIT_REFUSED),
    "failed": ("ЗБІЙ", EXIT_FAILED),
}

_IDENT = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_REQUEST = re.compile(r"^R-([1-9][0-9]{0,17})$")
_ACTOR = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_SECRET_MIN = 32
_TELEGRAM_TEXT_MAX = 4096


class Refused(Exception):
    """Відмова без змін (код виходу 2): `code` — латинський ідентифікатор для журналу запитів."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


class ExternalFailure(Exception):
    """Зовнішній збій (код виходу 3): дію відкочено або її можна довиконати тією самою командою."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


# ── Розбір аргументів ────────────────────────────────────────────────────────────────────────────────

_ARGPARSE_UK = (
    ("the following arguments are required:", "бракує обов'язкових аргументів:"),
    ("unrecognized arguments:", "невідомі аргументи:"),
    ("invalid choice:", "неприпустиме значення:"),
    ("choose from", "можна"),
    ("expected one argument", "потрібне одне значення"),
    ("invalid int value:", "не ціле число:"),
    ("not allowed with argument", "не можна разом з"),
    ("argument ", "аргумент "),
)


class UkHelpFormatter(argparse.HelpFormatter):
    """Довідка українською: заголовок «використання:» замість «usage:»."""

    def add_usage(self, usage, actions, groups, prefix=None):
        return super().add_usage(usage, actions, groups, prefix if prefix is not None else "використання: ")


class UkArgumentParser(argparse.ArgumentParser):
    """`ArgumentParser` з українськими заголовками, `-h` і повідомленнями про помилку (код 2)."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("formatter_class", UkHelpFormatter)
        kwargs["add_help"] = False
        super().__init__(*args, **kwargs)
        _localize(self)

    def error(self, message: str) -> NoReturn:
        for english, ukrainian in _ARGPARSE_UK:
            message = message.replace(english, ukrainian)
        self.print_usage(sys.stderr)
        self.exit(EXIT_REFUSED, f"{self.prog}: помилка: {message}\n")


def _localize(parser: argparse.ArgumentParser) -> None:
    parser._positionals.title = "аргументи"
    parser._optionals.title = "параметри"
    if not any("-h" in action.option_strings for action in parser._actions):
        parser.add_argument("-h", "--help", action="help", help="показати цю довідку й вийти")


def add_privacy_arguments(
    parser: argparse.ArgumentParser,
    *,
    extra: Mapping[str, Sequence[str]] | None = None,
    subcommands: Sequence[str] = SUBCOMMANDS,
) -> dict[str, argparse.ArgumentParser]:
    """Додати до `parser` (звичайного чи `CommandParser` Django) підкоманди й прапорці контракту.

    `extra` — підкоманда → додаткові прапорці зі словника `EXTRA_FLAGS`. Назва не зі словника або
    прапорець не для цієї підкоманди — `ValueError` ще до розбору. Повертає підкоманда → її парсер.
    """

    extra = dict(extra or {})
    for name, flags in extra.items():
        if name not in SUBCOMMANDS:
            raise ValueError(f"невідома підкоманда {name!r}; контракт: {', '.join(SUBCOMMANDS)}")
        for flag in flags:
            if flag not in EXTRA_FLAGS:
                raise ValueError(f"прапорця {flag} немає в словнику стандарту (EXTRA_FLAGS) — дописати в кістяк stack")
            if name not in EXTRA_FLAGS[flag][2]:
                raise ValueError(f"прапорець {flag} не для підкоманди {name}")
    unknown = [name for name in subcommands if name not in SUBCOMMANDS]
    if unknown:
        raise ValueError(f"невідомі підкоманди: {', '.join(unknown)}")
    _localize(parser)
    sub = parser.add_subparsers(dest="command", title="підкоманди", metavar="ПІДКОМАНДА")
    sub.required = True
    parsers: dict[str, argparse.ArgumentParser] = {}
    for name in subcommands:
        child = sub.add_parser(
            name,
            help=SUBCOMMAND_HELP[name],
            description=SUBCOMMAND_HELP[name],
            formatter_class=UkHelpFormatter,
            add_help=False,
        )
        _localize(child)
        for flag in BASE_FLAGS[name]:
            help_text, kwargs = FLAG_SPECS[flag]
            child.add_argument(flag, help=help_text, **kwargs)
        for flag in extra.get(name, ()):
            help_text, kwargs, _ = EXTRA_FLAGS[flag]
            child.add_argument(flag, help=help_text, **dict(kwargs))
        parsers[name] = child
    return parsers


def build_parser(prog: str, *, description: str = "", extra: Mapping[str, Sequence[str]] | None = None):
    """Окремий парсер `privacy` (не Django): `python -m <пакет>.privacy …`."""

    parser = UkArgumentParser(prog=prog, description=description or "Запити людини щодо її даних (стандарт стека).")
    add_privacy_arguments(parser, extra=extra)
    return parser


def normalize_phone(raw: str) -> str:
    """Лише цифри з кодом країни (E.164 без «+»): 7–15 цифр, інакше `Refused`."""

    digits = re.sub(r"\D", "", raw or "")
    if not 7 <= len(digits) <= 15:
        raise Refused("bad_phone", "телефон — 7–15 цифр із кодом країни")
    return digits


def parse_request(value: str | None) -> int | None:
    """`R-<число>` → число; `new` або `None` → `None`. Інший вигляд — `Refused` (у номері не буває даних людини)."""

    if value is None or value == NEW_REQUEST:
        return None
    match = _REQUEST.match(value.strip())
    if not match:
        raise Refused("bad_request", f"номер запиту — {REQUEST_PREFIX}<число> з журналу запитів або {NEW_REQUEST}")
    return int(match.group(1))


def format_request(request_id: int) -> str:
    return f"{REQUEST_PREFIX}{int(request_id)}"


def env_name(prefix: str, role: str) -> str:
    """Повна назва змінної стандарту: `env_name("MY_SHOP", "privacy_hmac_secret")` → `MY_SHOP_PRIVACY_HMAC_SECRET`.

    `prefix` — поле «Префікс змінних» профілю (великі латинські літери, цифри, `_` між словами); `role` — ключ
    `ENV_NAMES`. Інше — `ValueError` ще до читання оточення.
    """

    if not isinstance(prefix, str) or not _PREFIX.match(prefix):
        raise ValueError(f"префікс змінних {prefix!r} — великі латинські літери й цифри, слова через _ (MY_SHOP)")
    if role not in ENV_NAMES:
        raise ValueError(f"змінної {role!r} немає в стандарті (ENV_NAMES) — дописати в кістяк stack")
    return f"{prefix}_{ENV_NAMES[role]}"


def resolve_actor(args: argparse.Namespace, *, env_prefix: str | None = None) -> str:
    """Хто запускає: `--actor`, `<env_prefix>_PRIVACY_ACTOR` або користувач системи; лише латиниця/цифри/._-
    (це логін, не дані заявника). Без `env_prefix` змінна оточення не читається (старої назви без префікса немає)."""

    from_env = os.environ.get(env_name(env_prefix, "privacy_actor")) if env_prefix else None
    actor = getattr(args, "actor", None) or from_env or getpass.getuser()
    if not _ACTOR.match(actor):
        raise Refused("bad_actor", "--actor — логін оператора: латиниця, цифри, . _ -")
    return actor


def validate(args: argparse.Namespace, *, env_prefix: str | None = None) -> None:
    """Перевірка до будь-яких змін; порушення — `Refused` (код виходу 2)."""

    command = args.command
    request = getattr(args, "request", None)
    parse_request(request)
    if getattr(args, "apply", False) and not request:
        raise Refused("no_request", "--apply лише з --request — запит має бути в журналі запитів")
    if command == "export" and not request:
        raise Refused("no_request", "export лише з --request — запит має бути в журналі запитів")
    if command == "export" and not getattr(args, "out", None):
        raise Refused("no_out", "export потребує --out <тека>")
    if command in ("find", "export", "erase"):
        subject = [getattr(args, name, None) for name in ("tg_id", "phone", "record", "name")]
        if not any(subject) and not request:
            raise Refused("no_subject", "задати --tg-id, --phone, --record, --name або заявку --request")
    if getattr(args, "tg_id", None) is not None and args.tg_id <= 0:
        raise Refused("bad_tg_id", "--tg-id — додатне число")
    if getattr(args, "phone", None):
        normalize_phone(args.phone)
    for record in getattr(args, "record", None) or ():
        kind, sep, ident = record.partition(":")
        if not sep or not _IDENT.match(kind) or not ident.strip():
            raise Refused("bad_record", "--record — ТИП:ID, тип латиницею (employee, order…)")
    if getattr(args, "delete_media", False) and getattr(args, "keep_media", False):
        raise Refused("conflicting_flags", "--delete-media і --keep-media разом не можна")
    refuse = getattr(args, "refuse", None)
    if refuse is not None:
        if not _IDENT.match(refuse):
            raise Refused("bad_reason", "--refuse — код латиницею (accounting_retained, not_identified…)")
        if not request:
            raise Refused("no_request", "--refuse лише з --request заявки")
    if command == "replay" and not getattr(args, "journal", None) and not getattr(args, "legacy_sha256", None):
        raise Refused("no_journal", "replay потребує --journal <файл> (або --legacy-sha256 <файл>)")
    resolve_actor(args, env_prefix=env_prefix)


# ── Вивід і запуск ───────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Step:
    """Рядок плану: дія, категорія (таблиця чи вид даних — без значень), кількість, підстава для «зберегти»."""

    action: str
    category: str
    count: int
    basis: str = ""


@dataclass
class Outcome:
    """Результат підкоманди. `steps` і `warnings` — без персональних даних (внутрішні ID записів можна)."""

    state: str
    steps: list[Step] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    request: str | None = None
    code: str | None = None
    detail: str = ""
    lines: list[str] = field(default_factory=list)


def counts(steps: Iterable[Step]) -> dict[str, int]:
    """Лічильники для журналу запитів: дія → сума (`{"erase": 3, "retain": 1, …}`), без категорій і значень."""

    total = dict.fromkeys(PLAN_ACTIONS, 0)
    for step in steps:
        total[step.action] = total.get(step.action, 0) + int(step.count)
    return total


def render(outcome: Outcome) -> str:
    """Формат виводу (стандарт, розділ 7.4): заголовок стану, номер запиту, кроки, увага, підсумок."""

    if outcome.state not in STATES:
        raise ValueError(f"невідомий стан {outcome.state!r}")
    head = STATES[outcome.state][0]
    if outcome.code:
        head += f" ({outcome.code})"
    if outcome.detail:
        head += f": {outcome.detail}"
    if outcome.state == "refused":
        head += ". Нічого не змінено."
    elif outcome.state == "failed":
        head += ". Повторити тією самою командою."
    lines = [head]
    if outcome.request:
        lines.append(f"запит: {outcome.request}")
    for step in outcome.steps:
        if step.action not in PLAN_ACTIONS:
            raise ValueError(f"невідома дія кроку {step.action!r}")
        line = f"- [{PLAN_ACTIONS[step.action]}] {step.category}: {step.count}"
        if step.basis:
            line += f" — підстава: {step.basis}"
        lines.append(line)
    lines.extend(f"УВАГА: {warning}" for warning in outcome.warnings)
    lines.extend(outcome.lines)
    if outcome.steps:
        total = counts(outcome.steps)
        lines.append("разом: " + ", ".join(f"{label} {total[action]}" for action, label in PLAN_ACTIONS.items()))
    return "\n".join(lines)


def exit_code(outcome: Outcome) -> int:
    return STATES[outcome.state][1]


@dataclass(frozen=True)
class RunContext:
    """Що бачить обробник підкоманди: `request_id` — `None`, коли запиту немає."""

    command: str
    apply: bool
    actor: str
    request_id: int | None
    started_at: dt.datetime


def run_record(context: RunContext, outcome: Outcome, finished_at: dt.datetime) -> dict[str, Any]:
    """Рядок журналу запусків (стандарт, розділ 7.6) — лише дозволені поля, без персональних даних."""

    result = outcome.state if outcome.state in RUN_RESULTS else "failed"
    reason = outcome.code if outcome.code and _IDENT.match(outcome.code) else None
    return {
        "request_id": context.request_id,
        "subcommand": context.command,
        "applied": context.apply,
        "actor": context.actor,
        "started_at": context.started_at,
        "finished_at": finished_at,
        "result": result,
        "exit_code": exit_code(outcome),
        "counts": counts(outcome.steps),
        "reason_code": reason,
    }


Handler = Callable[[argparse.Namespace, RunContext], Outcome]


def dispatch(
    args: argparse.Namespace,
    handlers: Mapping[str, Handler],
    *,
    out: TextIO | None = None,
    create_request: Callable[[str], int] | None = None,
    on_run: Callable[[dict[str, Any]], None] | None = None,
    clock: Callable[[], dt.datetime] | None = None,
    env_prefix: str | None = None,
) -> int:
    """Перевірити аргументи, викликати обробник, надрукувати результат, повернути код виходу.

    - `env_prefix` — «Префікс змінних» проєкту: оператор за замовчуванням — `<env_prefix>_PRIVACY_ACTOR`.
    - Перевірка (`validate`) іде до обробника: відмова — код 2, обробник не викликається.
    - `--request new` — `create_request(підкоманда)` заводить рядок журналу запитів і повертає його id.
    - `on_run(рядок)` — запис у журнал запусків для кожного запуску з номером запиту (схема — `run_record`);
      його збій після дії — код 3: дія ідемпотентна, повтор тією самою командою допише журнал.
    - `Refused` → 2, `ExternalFailure` → 3; решта винятків летить далі (код 1, трасування).
    """

    out = out or sys.stdout
    clock = clock or (lambda: dt.datetime.now(dt.UTC))
    started = clock()
    context: RunContext | None = None
    try:
        validate(args, env_prefix=env_prefix)
        actor = resolve_actor(args, env_prefix=env_prefix)
        request_text = getattr(args, "request", None)
        request_id = parse_request(request_text)
        if request_text == NEW_REQUEST:
            if create_request is None:
                raise Refused("new_request_unsupported", "цей проєкт не заводить запитів з інструмента")
            request_id = create_request(args.command)
            print(f"Заведено запит {format_request(request_id)}", file=out)
        handler = handlers.get(args.command)
        if handler is None:
            raise Refused("not_supported", f"підкоманда {args.command} у цьому проєкті не має обробника")
        context = RunContext(args.command, bool(getattr(args, "apply", False)), actor, request_id, started)
        outcome = handler(args, context)
    except Refused as refused:
        outcome = Outcome("refused", code=refused.code, detail=refused.detail)
    except ExternalFailure as failure:
        outcome = Outcome("failed", code=failure.code, detail=failure.detail)
    if outcome.request is None and context is not None and context.request_id is not None:
        outcome.request = format_request(context.request_id)
    print(render(outcome), file=out)
    code = exit_code(outcome)
    if on_run is not None and context is not None and context.request_id is not None:
        try:
            on_run(run_record(context, outcome, clock()))
        except Exception as error:  # noqa: BLE001 — журнал не записано: повтор команди допише
            print(f"ЗБІЙ (request_journal): {type(error).__name__}. Повторити тією самою командою.", file=out)
            return EXIT_FAILED
    return code


def run_cli(
    argv: Sequence[str] | None,
    handlers: Mapping[str, Handler],
    *,
    prog: str,
    extra: Mapping[str, Sequence[str]] | None = None,
    out: TextIO | None = None,
    create_request: Callable[[str], int] | None = None,
    on_run: Callable[[dict[str, Any]], None] | None = None,
    clock: Callable[[], dt.datetime] | None = None,
    env_prefix: str | None = None,
) -> int:
    """`build_parser` + `dispatch`: точка входу `python -m <пакет>.privacy`."""

    parser = build_parser(prog, extra=extra)
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return int(stop.code or 0)
    return dispatch(
        args, handlers, out=out, create_request=create_request, on_run=on_run, clock=clock, env_prefix=env_prefix
    )


# ── HMAC і журнал видалень ───────────────────────────────────────────────────────────────────────────


def subject_hmac(secret: str, value: object, *, kind: str | None = None) -> str:
    """HMAC-SHA256 секретом проєкту від ідентифікатора людини, hex (64 символи) — ключ журналу видалень.

    Повідомлення: `str(value)` без `kind` (Telegram ID) або `"<kind>:<value>"` (`phone` — нормалізований телефон, тип запису
    `--record`). Секрет — зі змінної `<PREFIX>_PRIVACY_HMAC_SECRET`
    (`env_name(prefix, "privacy_hmac_secret")`), ≥ 32 символи, у базі його немає; втрата секрету робить старі
    записи непорівнюваними.
    """

    if not secret or len(secret) < _SECRET_MIN:
        raise ValueError(f"секрет HMAC порожній або коротший за {_SECRET_MIN} символи")
    message = str(value) if kind is None else f"{kind}:{value}"
    return hmac.new(secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()


def legacy_sha256(message: str) -> str:
    """Старий відбиток: SHA-256 без секрету від рядка проєкту (`my_shop:tg:<id>`…).

    Перевести його в HMAC неможливо (вихідного ID після видалення немає), тому старі відбитки живуть у
    журналі оператора до спливу 730 днів і звіряються з відновленою базою тим самим рядком проєкту.
    """

    return hashlib.sha256(message.encode("utf-8")).hexdigest()


def _utc(value: str) -> dt.datetime:
    moment = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=dt.UTC)


def stamp(moment: dt.datetime) -> str:
    return moment.astimezone(dt.UTC).isoformat().replace("+00:00", "Z")


def journal_line(key_hmac: str, deleted_at: dt.datetime, *, initiator: str, scope: str) -> str:
    """Рядок копії журналу видалень (JSON Lines): HMAC, дата, ініціатор, обсяг — без ID людини."""

    if not _HEX64.match(key_hmac):
        raise ValueError("key_hmac — 64 малі шістнадцяткові символи")
    entry = {"key_hmac": key_hmac, "deleted_at": stamp(deleted_at), "initiator": initiator, "scope": scope}
    return json.dumps(entry, ensure_ascii=False, sort_keys=True)


def read_journal(path: Path) -> list[dict[str, Any]]:
    """Прочитати копію журналу видалень; рядок без коректного HMAC чи дати — `Refused` (нічого не змінено)."""

    entries: list[dict[str, Any]] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
            key = str(entry.get("key_hmac") or entry.get("tg_id_hmac") or "")
            moment = _utc(str(entry["deleted_at"]))
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise Refused("bad_journal", f"рядок {number}: не запис журналу ({type(error).__name__})") from error
        if not _HEX64.match(key):
            raise Refused("bad_journal", f"рядок {number}: key_hmac — не 64 hex")
        entries.append({**entry, "key_hmac": key, "deleted_at": moment})
    return entries


def read_legacy(path: Path, now: dt.datetime) -> list[dict[str, Any]]:
    """Старі SHA-256-відбитки з журналу оператора (`hex дата` на рядок), молодші за 730 днів; старші — пропуск."""

    entries: list[dict[str, Any]] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        parts = line.split()
        if not parts or parts[0].startswith("#"):
            continue
        if len(parts) != 2 or not _HEX64.match(parts[0].lower()):
            raise Refused("bad_journal", f"рядок {number}: очікується «hex дата»")
        try:
            moment = _utc(parts[1])
        except ValueError as error:
            raise Refused("bad_journal", f"рядок {number}: дата не ISO 8601") from error
        if now - moment <= dt.timedelta(days=DELETION_JOURNAL_DAYS):
            entries.append({"key_sha256": parts[0].lower(), "deleted_at": moment})
    return entries


def replay_matches(
    entries: Iterable[Mapping[str, Any]],
    candidates: Iterable[tuple[Any, str, dt.datetime]],
    *,
    key: str = "key_hmac",
) -> list[tuple[Any, dt.datetime]]:
    """Правило replay: запис відновленої бази `(id, ключ, created_at)` видаляється знову, якщо його ключ є в
    журналі й запис створено не пізніше видалення (людина, що повернулась пізніше, — не чіпається).
    Повертає `(id, дата видалення з журналу)`; дата йде в `requested_at` повтору.
    """

    deleted: dict[str, dt.datetime] = {}
    for entry in entries:
        moment = entry["deleted_at"]
        deleted[entry[key]] = max(moment, deleted.get(entry[key], moment))
    found = []
    for record_id, record_key, created_at in candidates:
        moment = deleted.get(record_key)
        if moment is not None and created_at <= moment:
            found.append((record_id, moment))
    return found


def expired_before(now: dt.datetime, days: int) -> dt.datetime:
    """Межа для `purge`: рядки, старші за неї, прибираються (журнали — 730, черги й тимчасові — 30 днів)."""

    return now - dt.timedelta(days=days)


# ── Черга видалень і dev-сповіщення ──────────────────────────────────────────────────────────────────


def retry_delay(attempts: int) -> dt.timedelta:
    """Затримка після `attempts`-ї невдачі (1 → 1 хв … 6 і далі → 6 год)."""

    if attempts < 1:
        raise ValueError("attempts — від 1")
    return dt.timedelta(seconds=RETRY_DELAYS_SEC[min(attempts, len(RETRY_DELAYS_SEC)) - 1])


def should_alert(requested_at: dt.datetime, last_alert_at: dt.datetime | None, now: dt.datetime) -> bool:
    """Час слати dev-сповіщення про цей запит: у черзі ≥ доби й попереднє (успішне) — ≥ доби тому."""

    if now - requested_at < ALERT_AFTER:
        return False
    return last_alert_at is None or now - last_alert_at >= ALERT_EVERY


def _code(value: str | None) -> str:
    return value if value and _IDENT.match(value) else "unknown"


def deletion_stuck_text(
    project: str,
    *,
    queue: str,
    request_id: int,
    attempts: int,
    requested_at: dt.datetime,
    last_error: str | None,
    now: dt.datetime,
) -> str:
    """Текст dev-сповіщення «видалення не виконується понад добу» — лише проєкт, черга, номер рядка, лічильники
    й код помилки; Telegram ID, імен і текстів помилок сервісів тут не буває."""

    hours = int((now - requested_at).total_seconds() // 3600)
    return (
        f"privacy · {project}: видалення не виконується понад добу\n"
        f"черга {queue}, запит #{int(request_id)}: {hours} год у черзі, спроб {int(attempts)}, "
        f"остання помилка {_code(last_error)}\n"
        f"стан: {TOOL_NAME} status"
    )


def cleanup_failed_text(project: str, *, task_id: int, status: str, last_error: str | None) -> str:
    """Текст dev-сповіщення про задачу очищення у `failed`/`expired` — без даних людини."""

    return f"privacy · {project}: задача очищення #{int(task_id)} — {_code(status)}, помилка {_code(last_error)}"


Urlopen = Callable[..., Any]


@dataclass(frozen=True)
class SendResult:
    """Підсумок одного `sendMessage` (розділ 13): `status` — `sent`; `flood` (429, чекати `retry_after` с);
    `blocked` (403: бот заблокований, акаунт видалено, бота вилучено з чату — не повторювати); `failed` (інші 4xx —
    не повторювати); `error` (мережа, тайм-аут, 5xx, незрозуміла відповідь — можна повторити). `error_code` —
    латиницею (`http_429`, `URLError`…), без тексту відповіді Telegram і без даних людини."""

    status: str
    error_code: str = ""
    retry_after: float | None = None

    @property
    def ok(self) -> bool:
        return self.status == "sent"


def _retry_after(body: Any, headers: Any) -> float:
    """Скільки чекати після 429: `parameters.retry_after` тіла, інакше заголовок `Retry-After`, інакше 1 с."""

    parameters = body.get("parameters") if isinstance(body, dict) else None
    value = parameters.get("retry_after") if isinstance(parameters, dict) else None
    if value is None and headers is not None:
        value = headers.get("Retry-After")
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return 1.0
    return seconds if seconds > 0 else 1.0


def _classify(code: int | None, body: Any, headers: Any = None) -> SendResult:
    if code == 429:
        return SendResult("flood", "http_429", _retry_after(body, headers))
    if code == 403:
        return SendResult("blocked", "http_403")
    if isinstance(code, int) and 400 <= code < 500:
        return SendResult("failed", f"http_{code}")
    return SendResult("error", f"http_{code}" if isinstance(code, int) else "bad_response")


class TelegramSender:
    """`sendMessage` Telegram Bot API через `urllib` — адмін-канал системи клієнта (заявки, розділ 7.8) і
    повідомлення людині; dev-сповіщення сюди не йдуть (вони — `NotifySender`). `send` ніколи не кидає виняток:
    збій — `False` і WARNING без токена й тексту; черга й обробники продовжують роботу. `deliver` — те саме, але
    повертає `SendResult` і нічого не пише в лог (для розсилки, розділ 13: там у лог ідуть лише лічильники)."""

    def __init__(
        self,
        token: str,
        *,
        api_base: str = "https://api.telegram.org",
        timeout: float = 10.0,
        urlopen: Urlopen | None = None,
    ) -> None:
        if not token:
            raise ValueError("порожній токен бота")
        if not api_base.startswith(("https://", "http://127.0.0.1", "http://localhost")):
            raise ValueError("api_base — лише https (або локальний фейк)")
        self._token = token
        self._api_base = api_base.rstrip("/")
        self._timeout = timeout
        self._urlopen = urlopen or urllib.request.urlopen

    def deliver(self, chat_id: int | str, text: str, *, parse_mode: str | None = None) -> SendResult:
        """Надіслати й класифікувати відповідь; ніколи не кидає виняток і нічого не пише в лог."""

        message: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text[:_TELEGRAM_TEXT_MAX],
            "disable_web_page_preview": True,
        }
        if parse_mode:
            message["parse_mode"] = parse_mode
        request = urllib.request.Request(  # noqa: S310 — схему перевірено в __init__
            f"{self._api_base}/bot{self._token}/sendMessage",
            data=json.dumps(message, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with self._urlopen(request, timeout=self._timeout) as response:
                payload = json.loads(response.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as error:
            try:
                body = json.loads(error.read().decode("utf-8") or "{}")
            except Exception:  # noqa: BLE001 — тіло помилки не JSON: класифікуємо за кодом HTTP
                body = None
            return _classify(error.code, body, error.headers)
        except Exception as error:  # noqa: BLE001 — будь-який збій мережі чи відповіді не блокує чергу
            return SendResult("error", type(error).__name__)
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            code = payload.get("error_code") if isinstance(payload, dict) else None
            return _classify(code if isinstance(code, int) else None, payload)
        return SendResult("sent")

    def send(self, chat_id: int | str, text: str, *, parse_mode: str | None = None) -> bool:
        result = self.deliver(chat_id, text, parse_mode=parse_mode)
        if not result.ok:
            log.warning("Telegram-повідомлення не надіслано: %s", result.error_code)
        return result.ok


# ── Розсилка (стандарт, розділ 13) ───────────────────────────────────────────────────────────────────


def is_group_chat(chat_id: int | str) -> bool:
    """Група, супергрупа чи канал: від'ємний ID або `@username`; приватний чат — додатний ID."""

    return str(chat_id).strip().startswith(("-", "@"))


class BroadcastThrottle:
    """Рівномірний темп розсилки: між будь-якими двома повідомленнями — щонайменше `1/rate_per_sec` с (за
    замовчуванням 25/с, межа Telegram ~30/с), у той самий приватний чат — щонайменше 1 с, у ту саму групу — 3 с
    (20 на хвилину). `pause(seconds)` — 429: наступне повідомлення не раніше ніж через `retry_after`. Годинник і сон
    підставляються (тести)."""

    _PRUNE_AT = 10_000

    def __init__(
        self,
        rate_per_sec: float = BROADCAST_RATE_PER_SEC,
        *,
        chat_interval: float = CHAT_MIN_INTERVAL_SEC,
        group_interval: float = GROUP_MIN_INTERVAL_SEC,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not 0 < rate_per_sec <= TELEGRAM_BULK_PER_SEC:
            raise ValueError(f"rate_per_sec — від 0 до {TELEGRAM_BULK_PER_SEC} (межа Telegram)")
        if chat_interval < CHAT_MIN_INTERVAL_SEC or group_interval < GROUP_MIN_INTERVAL_SEC:
            raise ValueError("інтервал на чат чи групу коротший за межу Telegram")
        self._gap = 1.0 / rate_per_sec
        self._chat_gap = chat_interval
        self._group_gap = group_interval
        self._clock = clock
        self._sleep = sleep
        self._next_any = float("-inf")
        self._next_chat: dict[str, float] = {}

    def wait(self, chat_id: int | str) -> float:
        """Дочекатися слоту для цього чату й зайняти його; повертає, скільки секунд чекали."""

        key = str(chat_id)
        now = self._clock()
        due = max(now, self._next_any, self._next_chat.get(key, now))
        if due > now:
            self._sleep(due - now)
        at = max(due, self._clock())
        self._next_any = at + self._gap
        self._next_chat[key] = at + (self._group_gap if is_group_chat(chat_id) else self._chat_gap)
        if len(self._next_chat) > self._PRUNE_AT:
            self._next_chat = {chat: moment for chat, moment in self._next_chat.items() if moment > at}
        return due - now

    def pause(self, seconds: float) -> None:
        """Нічого не надсилати щонайменше `seconds` с від цієї миті (429 — `retry_after`, тимчасовий збій)."""

        self._next_any = max(self._next_any, self._clock() + max(0.0, float(seconds)))


@dataclass(frozen=True)
class Recipient:
    """Адресат розсилки: `key` — ключ рядка в БД проєкту (розсилка + людина), `chat_id`, готовий текст мовою
    людини."""

    key: Any
    chat_id: int | str
    text: str


@dataclass
class BroadcastStats:
    """Лічильники розсилки — єдине, що потрапляє в лог (без Telegram ID, імен і текстів)."""

    sent: int = 0
    blocked: int = 0
    failed: int = 0
    flood_waits: int = 0
    batches: int = 0
    stopped: bool = False


Claim = Callable[[int], Sequence[Recipient]]
Mark = Callable[[Any, str, str | None], None]


def _deliver_one(
    sender: Any,
    throttle: BroadcastThrottle,
    item: Recipient,
    parse_mode: str | None,
    attempts: int,
    stats: BroadcastStats,
) -> tuple[str, str | None]:
    result = SendResult("error", "not_sent")
    for attempt in range(1, attempts + 1):
        throttle.wait(item.chat_id)
        result = sender.deliver(item.chat_id, item.text, parse_mode=parse_mode)
        if result.status == "sent":
            return "sent", None
        if result.status in ("blocked", "failed"):
            return result.status, result.error_code
        if result.status == "flood":
            stats.flood_waits += 1
            throttle.pause(result.retry_after or 1.0)
        else:
            throttle.pause(min(2.0 ** (attempt - 1), BROADCAST_TRANSIENT_PAUSE_MAX_SEC))
    return "failed", result.error_code or "unknown"


def broadcast(
    sender: Any,
    claim: Claim,
    mark: Mark,
    *,
    name: str = "broadcast",
    throttle: BroadcastThrottle | None = None,
    batch_size: int = BROADCAST_BATCH_SIZE,
    parse_mode: str | None = "HTML",
    max_attempts: int = BROADCAST_MAX_ATTEMPTS,
    should_stop: Callable[[], bool] | None = None,
) -> BroadcastStats:
    """Розіслати все, що чекає, пачками в межах лімітів Telegram (розділ 13).

    База — код проєкту, кіт про неї нічого не знає:

    - `claim(n)` — атомарно перевести до `n` рядків `pending` у `sending` і повернути їх `Recipient`; порожньо —
      розсилку закінчено. Ключ рядка унікальний (розсилка + людина), тож двічі той самий адресат не потрапить.
    - `mark(key, status, error_code)` — записати `sent` (разом із часом — доказ «кому й коли», розділ 4),
      `blocked`, `failed` з кодом або `pending` (повернути незроблене, коли `should_stop()` — напр. SIGTERM).
    - На старті процесу, **до** виклику: рядки `sending` (процес упав між Telegram і `mark`) → `unknown`; вони
      повторно не надсилаються — без дублів (`BROADCAST_INTERRUPTED`).

    `sender` — `TelegramSender` (або будь-що з `deliver(chat_id, text, *, parse_mode)` → `SendResult`). 429 —
    пауза всієї розсилки на `retry_after` і той самий адресат ще раз; 403 — `blocked` без повторів; інші 4xx —
    `failed` без повторів; мережа й 5xx — повтор з паузою; понад `max_attempts` спроб — `failed`. У лог — лише
    лічильники (`name` — назва розсилки латиницею, без даних людей)."""

    if batch_size < 1 or max_attempts < 1:
        raise ValueError("batch_size і max_attempts — від 1")
    throttle = throttle or BroadcastThrottle()
    stats = BroadcastStats()
    while True:
        if should_stop and should_stop():
            stats.stopped = True
            break
        batch = list(claim(batch_size))
        if not batch:
            break
        stats.batches += 1
        for index, item in enumerate(batch):
            if should_stop and should_stop():
                for rest in batch[index:]:
                    mark(rest.key, "pending", None)
                stats.stopped = True
                break
            status, code = _deliver_one(sender, throttle, item, parse_mode, max_attempts, stats)
            mark(item.key, status, code)
            setattr(stats, status, getattr(stats, status) + 1)
        if stats.stopped:
            break
    log.info(
        "розсилка %s: надіслано %d, заблоковано %d, збоїв %d, пауз 429 %d, пачок %d%s",
        _code(name),
        stats.sent,
        stats.blocked,
        stats.failed,
        stats.flood_waits,
        stats.batches,
        " — зупинено, решта чекає" if stats.stopped else "",
    )
    return stats


def parse_chat_ids(raw: str | Iterable[Any] | None) -> set[str]:
    """`"1, 2;3"` чи ітерабельне → множина рядків (порівняння чатів без різниці int/str)."""

    if raw is None:
        return set()
    items = re.split(r"[\s,;]+", raw) if isinstance(raw, str) else [str(item) for item in raw]
    return {item.strip() for item in items if item and str(item).strip()}


_NOTIFY_HTTP_HINTS = {
    401: "токен джерела невідомий api (NOTIFY_SOURCE_TOKENS)",
    403: "доступ заборонено (Cloudflare: User-Agent?)",
    422: "тіло не за контрактом",
    502: "бот чи Telegram недоступні",
    503: "notify в api не налаштовано",
}
# Без проксі: `http://api:8000` живе в мережі стека, а системний проксі (змінні оточення, реєстр Windows) лише
# заважав би.
_NOTIFY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class NotifySender:
    """`POST /notify/log` api стека: JSON
    `{level, message, module, details}`, заголовок `X-Notify-Token`, власний User-Agent (Cloudflare відповідає 403
    на `Python-urllib`). Назву джерела дає токен, у тілі її немає.

    `send` ніколи не кидає виняток: збій (HTTP 401/422/502/503, мережа, тайм-аут, зіпсована відповідь) — `False`
    і WARNING у логер `privacy_kit.notify` без токена й тексту; повтору немає (лог — не черга)."""

    def __init__(
        self,
        url: str,
        token: str,
        *,
        user_agent: str = NOTIFY_USER_AGENT,
        timeout: float = NOTIFY_TIMEOUT_SEC,
        urlopen: Urlopen | None = None,
    ) -> None:
        if not token or not token.strip():
            raise ValueError("порожній токен notify")
        parts = urllib.parse.urlsplit(url or "")
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError("адреса notify — http(s)://хост/шлях (за замовчуванням NOTIFY_URL_DEFAULT)")
        agent = (user_agent or "").strip()
        if not agent or agent.lower().startswith("python-urllib"):
            raise ValueError("User-Agent notify — власний, не Python-urllib (Cloudflare відповідає 403)")
        self.url = url
        self._token = token.strip()
        self.user_agent = agent
        self._timeout = timeout
        self._urlopen = urlopen or _NOTIFY_OPENER.open

    def send(self, level: str, message: str, *, module: str = "", details: str = "") -> bool:
        level = str(level or "").strip().upper()
        if level not in NOTIFY_LEVELS:
            notify_log.warning("notify: запис не надіслано: рівень %r не з %s", level, "/".join(NOTIFY_LEVELS))
            return False
        text = str(message or "")
        if not text.strip():
            notify_log.warning("notify: запис не надіслано: порожній текст")
            return False
        body = {"level": level, "message": text[: NOTIFY_LIMITS["message"]]}
        if module:
            body["module"] = str(module)[: NOTIFY_LIMITS["module"]]
        if details:
            body["details"] = str(details)[: NOTIFY_LIMITS["details"]]
        request = urllib.request.Request(  # noqa: S310 — схему перевірено в __init__
            self.url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-Notify-Token": self._token,
                "User-Agent": self.user_agent,
            },
            method="POST",
        )
        try:
            with self._urlopen(request, timeout=self._timeout) as response:
                payload = json.loads(response.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as error:
            hint = _NOTIFY_HTTP_HINTS.get(error.code, "")
            notify_log.warning("notify: запис не надіслано: HTTP %s %s", error.code, hint)
            return False
        except Exception as error:  # noqa: BLE001 — будь-який збій мережі чи відповіді не зупиняє застосунок
            notify_log.warning("notify: запис не надіслано: %s", type(error).__name__)
            return False
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            notify_log.warning("notify: запис не надіслано: відповідь без ok=true")
            return False
        return True


_DISABLED_WARNED: set[str] = set()


def notify_sender_from_env(
    environ: Mapping[str, str] | None = None,
    *,
    prefix: str,
    urlopen: Urlopen | None = None,
    user_agent: str = NOTIFY_USER_AGENT,
    timeout: float = NOTIFY_TIMEOUT_SEC,
) -> NotifySender | None:
    """`NotifySender` з `<prefix>_NOTIFY_TOKEN` і `<prefix>_NOTIFY_URL` (порожня — `NOTIFY_URL_DEFAULT`).

    Порожній токен — `None`: dev-сповіщення вимкнено, WARNING один раз на процес для префікса. `prefix` — поле
    «Префікс змінних» профілю; назв без префікса кіт не читає (старих `<PREFIX>_DEV_BOT_TOKEN`/`_DEV_CHAT_ID` теж)."""

    env = os.environ if environ is None else environ
    token = (env.get(env_name(prefix, "notify_token")) or "").strip()
    url = (env.get(env_name(prefix, "notify_url")) or "").strip() or NOTIFY_URL_DEFAULT
    if not token:
        if prefix not in _DISABLED_WARNED:
            _DISABLED_WARNED.add(prefix)
            notify_log.warning("dev-сповіщення вимкнено: порожня %s", env_name(prefix, "notify_token"))
        return None
    return NotifySender(url, token, user_agent=user_agent, timeout=timeout, urlopen=urlopen)


@dataclass
class DevNotifier:
    """Dev-сповіщення черг (застрягле видалення, збій очищення) у «Logs» через `notify` — рівень ERROR, `module` —
    черга (за замовчуванням `privacy`), текст без персональних даних (`deletion_stuck_text`, `cleanup_failed_text`)."""

    sender: NotifySender
    module: str = TOOL_NAME
    level: str = ALERT_LEVEL

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        *,
        prefix: str,
        module: str = TOOL_NAME,
        urlopen: Urlopen | None = None,
        user_agent: str = NOTIFY_USER_AGENT,
        timeout: float = NOTIFY_TIMEOUT_SEC,
    ) -> Self | None:
        """`None`, якщо `<prefix>_NOTIFY_TOKEN` порожній (сповіщення вимкнено, WARNING на старті); адреса —
        `<prefix>_NOTIFY_URL` або `NOTIFY_URL_DEFAULT`."""

        sender = notify_sender_from_env(environ, prefix=prefix, urlopen=urlopen, user_agent=user_agent, timeout=timeout)
        return None if sender is None else cls(sender, module=module)

    def send(self, text: str, *, module: str | None = None) -> bool:
        return self.sender.send(self.level, text, module=module or self.module)


_STOP = object()


class NotifyLogHandler(logging.Handler):
    """Обробник логів WARNING і вище → `notify` (гілка «Logs»): `module` — ім'я логера, `details` — трасування.

    Надсилає фоновий потік з обмеженою чергою (`queue_size`; переповнення — запис відкидається, `dropped` + 1), тож
    логування не чекає мережі. Записи з власного потоку й логера `privacy_kit.notify` (збої самого `notify`) не
    пересилаються — нескінченного кола немає. Без відправника (порожній `<PREFIX>_NOTIFY_TOKEN`) обробник нічого не
    робить. Персональних даних у тексті логів не бути — це відповідальність проєкту (фільтр `addFilter`).

    Два способи створити: `NotifyLogHandler(sender)` або `NotifyLogHandler(prefix="MY_SHOP")` — з оточення
    (зручно для `logging.config.dictConfig` / Django `LOGGING`: `"class": "<пакет>.privacy_kit.NotifyLogHandler",
    "prefix": "MY_SHOP"`)."""

    def __init__(
        self,
        sender: NotifySender | None = None,
        *,
        prefix: str | None = None,
        environ: Mapping[str, str] | None = None,
        level: int | str = logging.WARNING,
        queue_size: int = 200,
        flush_timeout: float | None = None,
        urlopen: Urlopen | None = None,
        user_agent: str = NOTIFY_USER_AGENT,
        timeout: float = NOTIFY_TIMEOUT_SEC,
    ) -> None:
        super().__init__(level)
        if sender is None and prefix is not None:
            sender = notify_sender_from_env(
                environ, prefix=prefix, urlopen=urlopen, user_agent=user_agent, timeout=timeout
            )
        self.sender = sender
        self.queue_size = queue_size
        self.flush_timeout = timeout + 1.0 if flush_timeout is None else flush_timeout
        self.dropped = 0
        self._queue: queue.Queue = queue.Queue(maxsize=queue_size)
        self._worker: threading.Thread | None = None
        self._worker_ident: int | None = None
        self._pid = os.getpid()
        self._start_lock = threading.Lock()

    @staticmethod
    def _level(levelno: int) -> str:
        if levelno >= logging.CRITICAL:
            return "CRITICAL"
        return "ERROR" if levelno >= logging.ERROR else "WARNING"

    def _ensure_worker(self) -> None:
        with self._start_lock:
            if self._pid != os.getpid():  # після fork потік батька в дитини не живе — нова черга й потік
                self._pid = os.getpid()
                self._queue = queue.Queue(maxsize=self.queue_size)
                self._worker = None
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._run, name="privacy_kit.notify", daemon=True)
                self._worker.start()
                self._worker_ident = self._worker.ident

    def _run(self) -> None:
        work = self._queue
        while True:
            item = work.get()
            try:
                if item is _STOP:
                    return
                if self.sender is not None:
                    self.sender.send(item["level"], item["message"], module=item["module"], details=item["details"])
            except Exception:  # noqa: BLE001, S110 — фоновий потік не має падати; send сам не кидає
                pass
            finally:
                work.task_done()

    def emit(self, record: logging.LogRecord) -> None:
        if self.sender is None or record.levelno < logging.WARNING:
            return
        if record.name == notify_log.name or record.name.startswith(notify_log.name + "."):
            return
        if self._worker_ident is not None and record.thread == self._worker_ident:
            return
        try:
            message = record.getMessage()
            if not message.strip():
                return
            details = ""
            if record.exc_info:
                details = logging.Formatter().formatException(record.exc_info)
            elif record.exc_text:
                details = record.exc_text
            if record.stack_info:
                details = f"{details}\n{record.stack_info}" if details else record.stack_info
            item = {"level": self._level(record.levelno), "message": message, "module": record.name, "details": details}
            self._ensure_worker()
            self._queue.put_nowait(item)
        except queue.Full:
            self.dropped += 1
        except Exception:  # noqa: BLE001 — стандартна поведінка logging: збій обробника не ламає застосунок
            self.handleError(record)

    def flush(self) -> None:
        """Дочекатися, доки черга спорожніє (не довше `flush_timeout` с) — напр. перед виходом процесу."""

        worker, work = self._worker, self._queue
        if worker is None or not worker.is_alive():
            return
        end = time.monotonic() + self.flush_timeout
        with work.all_tasks_done:
            while work.unfinished_tasks:
                left = end - time.monotonic()
                if left <= 0:
                    break
                work.all_tasks_done.wait(left)

    def close(self) -> None:
        worker = self._worker
        if worker is not None and worker.is_alive():
            self.flush()
            try:
                self._queue.put_nowait(_STOP)
            except queue.Full:
                pass
            worker.join(timeout=1.0)
        self._worker = None
        super().close()


def alert_if_due(
    notifier: DevNotifier | None,
    text: str,
    *,
    requested_at: dt.datetime,
    last_alert_at: dt.datetime | None,
    now: dt.datetime,
    module: str | None = None,
) -> dt.datetime | None:
    """Надіслати dev-сповіщення, якщо час (`should_alert`). Повертає нове значення `dev_alert_at` рядка черги:
    `now` після успіху, інакше попереднє (збій надсилання не рахується — наступна спроба черги повторить).
    `module` — назва черги для поля `module` notify (без нього — `DevNotifier.module`). Не кидає виняток."""

    if notifier is None or not should_alert(requested_at, last_alert_at, now):
        return last_alert_at
    sent = notifier.send(text) if module is None else notifier.send(text, module=module)
    return now if sent else last_alert_at
