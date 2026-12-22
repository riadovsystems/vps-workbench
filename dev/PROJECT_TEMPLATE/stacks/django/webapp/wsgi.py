"""WSGI-конфігурація для gunicorn (docker/Dockerfile, CMD)."""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "webapp.settings.production")

application = get_wsgi_application()
