"""Адаптер проєкту для перевірки стандарту «приватність і команди» — ЗАГОТОВКА з кістяка `stack`.

Проєктний файл: розкладка кістяка його не перезаписує, тож він заповнюється пунктом проєкту, що приводить
його до стандарту (контракт — `dev/docs/PRIVACY_STANDARD.md`, розділ 10.1). Його викликає
`tests/check_privacy_standard.py` у середовищі проєкту й будує з нього `dev/docs/privacy_manifest.json`.

Правило одне: **значення читаються з коду й конфігурації проєкту**, а не переписуються сюди руками —
інакше перевірка звірятиме стандарт сам із собою. Меню — з того самого каталогу, з якого бот його
публікує; парсер — той самий, що в інструменті `privacy`; строки — з констант і налаштувань.

Поки функція кидає `NotImplementedError`, перевірка пише «адаптер ще заготовка».

Клас «сайт без акаунтів» (розділ 11 стандарту) додає шосту функцію `site()` →
`{"languages": [...], "forms": [{"id", "endpoint"}], "analytics": [{"id", "consent"}]}` з конфігу й коду
сайту; `bot_*`, `privacy_*` тоді повертають `None`. В інших класах `site()` не потрібна й не викликається
(тож її можна видалити).

Класи «власний сервіс», «система клієнта», «без даних людей» додають `env()` — назви змінних стандарту з
префіксом проєкту (розділ 12); коли є бот — ще `bot_chats()` (області меню й команди в групах, розділ 2.1, 2.3).
У сайті без акаунтів ці дві не викликаються.
"""

from typing import Any


def bot_languages() -> list[str] | None:
    """Мови бота (коди з розділу 2.2 стандарту), базова — перша; `None` — у проєкті немає Telegram-бота.

    Приклад: `from bot.lang import LANGUAGES; return list(LANGUAGES)`.
    """

    raise NotImplementedError


def bot_menu() -> dict[str, list[tuple[str, str]]] | None:
    """Мова → упорядкований список пар `(команда без «/», опис)` — рівно те, що бот публікує в меню.

    Приклад: `from bot.commands import menu_for; return {code: menu_for(code) for code in bot_languages()}`.
    `None` — бота немає.
    """

    raise NotImplementedError


def bot_chats() -> dict[str, list[str]]:
    """Лише коли є бот: `{"menu_scopes": [...], "group_commands": [...]}` — області, у яких бот публікує меню
    (`all_private_chats`, за потреби `chat`; типова область і групові заборонені, розділ 2.3), і команди, на які
    бот відповідає в групах (лише функції, задумані для груп; спільних команд тут бути не може, розділ 2.1).

    Читати з того самого коду, що публікує меню й реєструє обробники, напр.
    `from bot.commands import MENU_SCOPES, GROUP_COMMANDS; return {"menu_scopes": list(MENU_SCOPES), ...}`.
    """

    raise NotImplementedError


def env() -> dict[str, Any]:
    """Назви змінних стандарту, які код справді читає (розділ 12): `{"prefix": "<ПРЕФІКС>", "names": {роль: назва
    або None}}`; ролі — `env.names` у `privacy_standard.json` (`privacy_hmac_secret`, `privacy_actor`,
    `notify_token`…); проєкт без dev-сповіщень лишає `notify_token` і `notify_url` порожніми (`None`).

    Приклад: `from app.privacy_kit import env_name; from app.config import ENV_PREFIX;
    return {"prefix": ENV_PREFIX, "names": {"privacy_hmac_secret": env_name(ENV_PREFIX, "privacy_hmac_secret")}}`
    — або з `validation_alias` налаштувань (pydantic), але не рядками, переписаними сюди руками.
    """

    raise NotImplementedError


def privacy_cli() -> Any:
    """Парсер `argparse` інструмента `privacy` або словник підкоманда → прапорці; `None` — інструмента немає.

    Приклади: `from app.privacy import build_parser; return build_parser()`; Django —
    `from apps.core.management.commands.privacy import Command; return Command().create_parser("manage.py", "privacy")`.
    """

    raise NotImplementedError


def privacy_kit_path() -> str | None:
    """Шлях копії `dev/docs/privacy_kit.py` від кореня проєкту (у пакеті коду, що йде в образ), напр.
    `app/privacy_kit.py`; `None` — інструмента немає."""

    raise NotImplementedError


def retention() -> dict[str, dict[str, Any]]:
    """Ключ строку (`manifest.retention_fields` у `privacy_standard.json`) → значення з конфігурації.

    Приклад: `{"inactivity": {"days": settings.INACTIVITY_DAYS, "warn_days_before": list(settings.WARN_DAYS)},
    "queues": {"not_applicable": "черг немає"}}` — «не застосовується» лише там, де стандарт дозволяє.
    `inactivity` у класі «власний сервіс», де життєвий цикл веде інший проєкт (прапор типу
    `lifecycle_owner`), — форма делегування `{"delegated_to": "project", "reason": "<чому>",
    "evidence": "<де в коді>"}`; сервіс, що сам видаляє хоч частину реєстру, додає туди ж `days` і
    `warn_days_before` зі значеннями розділу 5 (розділ 5, 10.3 стандарту). Коли є бот — ще `dialog_state`:
    `{"days": 30, "mechanism": "<де в конфігурації сховища задано TTL>"}` (розділ 5).
    """

    raise NotImplementedError
