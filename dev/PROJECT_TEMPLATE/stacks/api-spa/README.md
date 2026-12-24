# Оверлей API + SPA (FastAPI + Vite + Vue 3 + TypeScript)

Файли, що кладуться **поверх** `dev/PROJECT_TEMPLATE/skeleton/` для нового вебзастосунку з
багатим клієнтом (Telegram Mini App або звичайний SPA). Опис стека, коли його брати, і відомі
граблі — `dev/PROJECT_TEMPLATE/STACKS.md`, розділ «FastAPI + Vite + Vue 3 + TypeScript (SPA)».

## Що всередині

```text
stacks/api-spa/
  README.md              цей файл
  pyproject.toml         ЗАМІНЮЄ pyproject.toml кістяка (testpaths=["app"])
  app/                    FastAPI
    main.py               /api/health, /api/ping, роздає web/dist як статику
    config.py             pydantic-settings, обов'язкові секрети без дефолту
    tests/test_health.py
  requirements/           base.txt, development.txt, production.txt
  web/                    Vite + Vue 3 + TypeScript
    package.json, package-lock.json
    vite.config.ts         proxy /api → localhost:8000 у dev-режимі
    vitest.config.ts, tsconfig*.json, eslint.config.ts
    src/
      main.ts, App.vue
      router/index.ts      vue-router, один маршрут (приклад)
      stores/ui.ts          pinia: мова + тема (localStorage) + AVAILABLE_LANGUAGES
                              (список для перемикача, зібраний зі словників — назви мов
                              не хардкодяться в шаблоні, HomeView.vue лише рендерить список)
      stores/ping.ts         pinia: приклад round-trip до /api/ping
      locales/uk.ts          базова мова — еталонний список ключів, `languageName` —
                              назва мови ЇЇ ВЛАСНОЮ мовою (для перемикача)
      locales/en.ts          Record<keyof typeof uk, string> — типізовано,
                              тому забутий/зайвий ключ валить `vue-tsc` (build/type-check)
      styles/tokens.css       кольори лише токенами, світла/темна тема
      views/HomeView.vue
      __tests__/home.spec.ts
  docker/                 ЗАМІНЮЄ Dockerfile і docker-compose.yml кістяка
```

**Telegram Mini App — опційний шар, не тут.** Якщо проєкт справді Mini App, додати
`web/src/telegram/` (SDK-обгортку, читання `initData`) окремим кроком і підрозділом
власного README.

## Як застосувати оверлей

У клоні це робить одна команда: `python src/stack_cli/cli.py init sites/<project> --stack api-spa`. Вручну лишаються кроки
4–6. Нижче — усе покроково.

1. Скопіювати `skeleton/` у теку проєкту, потім вміст цього оверлею **поверх** тієї самої
   теки — `pyproject.toml`, `docker/Dockerfile`, `docker/docker-compose.yml` кістяка
   замінюються цілком. `README.md` оверлею не копіювати: він про оверлей, а не про проєкт.
2. Замінити `<project>` (слаг) і `<uid>` (вільний UID зі `stack/README.md`) в
   `docker/Dockerfile` і `docker/docker-compose.yml` — до підстановки
   `docker compose config --quiet` на плейсхолдерах закономірно падає (не помилка оверлею).
3. Прибрати `requirements.txt` кістяка (він для бота, тут — `requirements/*.txt`).
4. Замінити приклад профілю (мови/теми) — додати/прибрати файли `web/src/locales/<lang>.ts`
   за реальним профілем проєкту; кожен, крім базового (`uk.ts`), типізувати
   `Record<keyof typeof uk, string>`, як `en.ts`; кожен словник — з полем `languageName`
   (назва мови її власною мовою) — перемикач у `HomeView.vue` бере список звідти
   (`stores/ui.ts`, `AVAILABLE_LANGUAGES`), у шаблоні назв мов нема.
5. `app/main.py`, `web/src/views/HomeView.vue` — приклад; лишити для першого прогону
   перевірок, потім замінити реальними ендпоінтами й екранами.
6. Записати в «Специфіку проєкту» `dev/docs/WORKFLOW.md` команди перевірок (розділ нижче).

## Чого оверлей НЕ робить

- Не підіймає базу даних і не додає ORM/Alembic — застосунок без стану оверлею не потребує
  БД; якщо вона потрібна проєкту, це предметна область, не механізм стека (додається окремо).
- Не запускає Node у продакшн-образі: `docker/Dockerfile` двоетапний, `web/dist` збирається
  на `node:24.22.3-alpine` і копіюється у фінальний `python:3.15.3-slim-trixie` — Node там немає.
- Не тримає окремого сервера статики (Nginx у контейнері): FastAPI сам роздає `web/dist`
  (`StaticFiles(html=True)`) — простіше для оверлею, ніж другий процес.

## Команди перевірок (для «Специфіки проєкту» WORKFLOW.md)

```bash
python -m ruff check --fix . && python -m ruff format .
python -m pytest
cd web
npm ci
npm run lint
npm run type-check
npm run test
npm run build
```

Немає Node/npm у PATH локального середовища агента — збирати й перевіряти фронт у Docker,
а не пропускати перевірку мовчки:

```bash
docker run --rm -v "<абсолютний шлях до web>:/work" -w /work node:24.22.3-alpine \
  sh -c "npm ci && npm run lint && npm run type-check && npm run test && npm run build"
```

На Windows у Git Bash абсолютний шлях у `-v` конвертується самим Git Bash у щось невалідне —
запускати з `MSYS_NO_PATHCONV=1` перед `docker run` або з PowerShell.

## Приклад блоку «Профіль проєкту» для WORKFLOW.md

```markdown
### Профіль проєкту
- Тип: вебзастосунок
- Стек: api-spa-vue
- Мови інтерфейсу: uk (базова), en
- Теми: світла, темна (перемикач + системна)
- Ширини для перевірки UI: 390, 820, 1440
- Демо-дані для перевірки UI: —
- Знімки UI: —
```

## Перевірка повноти мов — типом TypeScript, без окремого скрипта

На відміну від Django-оверлею (`.po`/`.mo`, де нічого не типізує повноту), тут типізація
самого TypeScript робить перевірку: кожна не базова мова оголошується як
`Record<keyof typeof uk, string>`, і забутий або зайвий ключ — помилка `vue-tsc --build`
(`npm run type-check` / `npm run build`), а не мовчазний пропуск. Перевірено мутацією: видалення
ключа з `en.ts` валить `type-check` з точним ім'ям пропущеного ключа (`TS2741`).
