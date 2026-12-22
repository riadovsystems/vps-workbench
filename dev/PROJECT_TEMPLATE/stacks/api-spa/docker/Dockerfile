# Оверлей API + SPA: ЗАМІНЮЄ docker/Dockerfile кістяка. Двоетапна збірка:
# node:24.22.3-alpine збирає web/dist, python:3.15.2-slim-trixie роздає API й готову статику
# — Node у фінальному образі немає.

FROM node:24.22.3-alpine AS web-build
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ .
RUN npm run build

FROM python:3.15.2-slim-trixie

WORKDIR /app

ARG TZ=Etc/UTC
ENV TZ=${TZ} \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime \
    && echo $TZ > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd -g <uid> <project> \
    && useradd -u <uid> -g <uid> -m -s /usr/sbin/nologin <project>

COPY requirements/base.txt requirements/production.txt ./requirements/
RUN pip install --no-cache-dir -r requirements/production.txt

COPY --chown=<project>:<project> app ./app
COPY --from=web-build --chown=<project>:<project> /web/dist ./web/dist

USER <project>

EXPOSE 8000

# HEALTHCHECK-а немає навмисно: /health опитує один зовнішній монітор (STACKS.md, «Моніторинг»).

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
