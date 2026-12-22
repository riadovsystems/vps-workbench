# Оверлей Django: ЗАМІНЮЄ docker/Dockerfile кістяка (не накладається на нього).
# Один образ на весь деплой; роль контейнера задає command у docker-compose.yml.
FROM python:3.15.2-slim-trixie

WORKDIR /app

ARG TZ=Etc/UTC
ENV TZ=${TZ} \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DJANGO_SETTINGS_MODULE=webapp.settings.production

RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata libpq5 \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime \
    && echo $TZ > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd -g <uid> <project> \
    && useradd -u <uid> -g <uid> -m -s /usr/sbin/nologin <project>

# Спершу залежності — кешуються окремо від коду.
COPY requirements/base.txt requirements/production.txt ./requirements/
RUN pip install --no-cache-dir -r requirements/production.txt

# Далі — код проєкту.
COPY --chown=<project>:<project> manage.py ./
COPY --chown=<project>:<project> webapp ./webapp
COPY --chown=<project>:<project> apps ./apps
COPY --chown=<project>:<project> templates ./templates
COPY --chown=<project>:<project> static ./static
# .po І .mo обидва в git: gettext в образі немає,
# compilemessages під час складання НЕ запускається.
COPY --chown=<project>:<project> locale ./locale

RUN mkdir -p /app/staticfiles /app/mediafiles /app/logs \
    && chown -R <project>:<project> /app

USER <project>

EXPOSE 8000

# HEALTHCHECK-а немає навмисно: /health опитує один зовнішній монітор (STACKS.md, «Моніторинг»).

# `collectstatic` тут НАВМИСНО відсутній: перезбірка образу не оновлює статику
# сама (STACKS.md, розділ Django, «Відомі граблі»). Запускати окремою командою
# після деплою: `docker compose run --rm <project>-app python manage.py collectstatic --noinput`.
CMD ["gunicorn", "webapp.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--access-logfile", "-", "--error-logfile", "-"]
