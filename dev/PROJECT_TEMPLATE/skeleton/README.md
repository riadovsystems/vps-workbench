# <project> — <одне речення про те, що це>

<Абзац: що робить проєкт, для кого, де живе (домен, Telegram-нік тощо).>

Джерела істини: цей файл (опис і запуск), `CLAUDE.md` (вхід для агента),
`dev/docs/WORKFLOW.md` (правила роботи), `dev/docs/BACKLOG.md` + `dev/docs/PROGRESS.md`
(стан робіт), `dev/docs/DECISIONS.md` (чому саме так). Карта теки документації —
`dev/docs/README.md`.

---

## Структура

```text
<project>/
  README.md              цей файл
  CLAUDE.md              вхід для агента (тонкий; правила — у dev/docs/WORKFLOW.md)
  .env.example           усі змінні з коментарями; .env у git не потрапляє
  pyproject.toml         конфіг Ruff (форматер + лінт)
  requirements.txt       залежності рантайму, пін по версії
  docker/
    Dockerfile           образ проєкту
    docker-compose.yml   сервіси деплою; мережа shared_net — external
  dev/
    docs/                процес: WORKFLOW, BACKLOG, PROGRESS, DECISIONS, плани, архів
    tools/               разові команди (міграції даних, реєстрації, разові скрипти)
  tests/                 вузькі перевірки (`python tests/check_*.py`)
  <код проєкту>
```

## Запуск локально

```bash
cp .env.example .env        # заповнити секрети
python -m pip install -r requirements.txt
python <точка входу>
```

## Запуск у Docker

Основа стека має вже працювати (Postgres, Redis, Nginx у мережі `shared_net`):

```bash
docker compose -f /opt/stack/docker/compose.yml up -d
docker compose -f /opt/stack/<шлях до проєкту>/docker/docker-compose.yml up -d
```

Портів на хост проєкт не публікує — увесь зовнішній трафік іде через Nginx стека.

## Перевірки

```bash
python -m pip install ruff pytest   # інструменти розробки, у requirements.txt їх немає
python -m ruff check --fix .
python -m ruff format .
python tests/check_docs_process.py
```

Ruff обов'язковий після кожної правки — спершу лінт з автовиправленням (він же сортує імпорти),
потім форматер (`dev/docs/WORKFLOW.md`).

## Змінні оточення

Повний перелік із коментарями — у `.env.example`. Ключові:

| Група | Змінні |
|-------|--------|
| Застосунок | `APP_NAME`, `APP_TITLE` |
| ... | ... |

`.env` не комітиться і не потрапляє в образ (`.gitignore`, `.dockerignore`).
Дефолти значень живуть у коді (`config.py`), а не в compose — щоб не було двох джерел правди.

## Деплой

Код на VPS доставляється `git pull` під read-only deploy-ключем. Push із сервера навмисно неможливий.
