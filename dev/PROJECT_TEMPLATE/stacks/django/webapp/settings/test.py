"""Налаштування тестів.

SQLite у пам'яті — швидкі локальні прогони без піднятого Postgres. Дозволено лише
доти, доки в проєкті немає СУБД-специфічних міграцій (STACKS.md, розділ Django):
з'явиться така міграція — перевести test.py на реальний Postgres, а не тихо
пропускати тест, що на ній падає.
"""

from .development import *  # noqa: F401, F403

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}
