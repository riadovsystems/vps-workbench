"""Налаштування розробки — DEBUG=True, Postgres із локальних env-змінних."""

import os

from .base import *  # noqa: F401, F403

DEBUG = True

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-insecure-secret-key-do-not-use-in-production")

ALLOWED_HOSTS = ["*"]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("<PROJECT>_POSTGRES_DB", "webapp"),
        "USER": os.environ.get("<PROJECT>_POSTGRES_USER", "webapp_app"),
        "PASSWORD": os.environ.get("<PROJECT>_POSTGRES_PASSWORD", "webapp_password"),
        "HOST": os.environ.get("<PROJECT>_POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("<PROJECT>_POSTGRES_PORT", "5432"),
    }
}

EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
