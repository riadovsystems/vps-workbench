"""Налаштування production — суворий захист, конфігурація через змінні середовища.

Обов'язкові змінні лишаються без дефолту (``os.environ[...]``), щоб забутий секрет
падав на старті, а не працював мовчки зі слабким значенням.
"""

import os

from .base import *  # noqa: F401, F403

SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]

DEBUG = False

ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(",")

CSRF_TRUSTED_ORIGINS = [o for o in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["<PROJECT>_POSTGRES_DB"],
        "USER": os.environ["<PROJECT>_POSTGRES_USER"],
        "PASSWORD": os.environ["<PROJECT>_POSTGRES_PASSWORD"],
        "HOST": os.environ.get("<PROJECT>_POSTGRES_HOST", "postgres"),
        "PORT": os.environ.get("<PROJECT>_POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
    }
}

# TLS завершується на Nginx стека.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
LANGUAGE_COOKIE_SECURE = True
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
