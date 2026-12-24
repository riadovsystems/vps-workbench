# Як долучитися

[English](CONTRIBUTING.md) | Українська

## Що приймаємо

Це робочий шаблон: супровідник розробляє його насамперед для власної фірми й ділиться ним, бо він може стати в пригоді іншим.
Надсилати pull request можна, але приймаємо лише зміни, корисні для цієї роботи. Навіть добру ідею можуть відхилити, а строків
розгляду ми не обіцяємо.

Якщо зміна більша за дрібну правку, спершу відкрийте issue й опишіть ідею, щоб не витрачати час на те, чого не приймуть.
Потрібно щось інше — зробіть форк: [ліцензія MIT](LICENSE) це дозволяє.

## Два види файлів

- **Генеровані: `dev/PROJECT_TEMPLATE/` і `dev/tools/claude_setup/`.** Їх беруть із приватного джерела, і тут напряму не правлять.
  Pull request зі зміною в них усе одно можна відкрити: супровідник перенесе правку в джерело, і вона повернеться з наступним
  оновленням.

  Спільні правила в корені — копії з цього шаблону: текст між маркерами `SKELETON` у `CLAUDE.md` і `dev/docs/WORKFLOW.md` та
  файли, перелічені в `dev/docs/.skeleton.sha256`. Міняйте шаблон, а не копію.
- **Усе інше** живе в цьому репозиторії. Зміни — звичайним pull request.

Чергу, журнал і рішення в `dev/docs/` лишайте порожніми: вони для власника клону.

Деякі українські слова в `dev/` шукають скрипти. Перш ніж міняти заголовок, перевірте
[список слів, які не можна міняти](docs/skeleton-map.uk.md#слова-які-не-можна-міняти).

## Перед pull request

Один раз поставте інструменти:

```bash
python -m pip install -r requirements-dev.txt
```

Додайте свої файли через `git add`: `check_layout.py`, `check_deploy.py` і `check_cli.py` копіюють лише ті, які git уже відстежує. Потім запустіть:

```bash
python -m ruff check .
python -m ruff format --check .
python tests/check_release.py
python tests/check_layout.py
python tests/check_docs_process.py
python -m pytest -q tests
python tests/check_plugin.py
python tests/check_deploy.py
python tests/check_cli.py
```

Для `check_cli.py` потрібна мережа, а для його частини про `uvx` — uv.

Якщо змінили оверлей, перевірте і його. Для Django:

```bash
python -m pip install -r dev/PROJECT_TEMPLATE/stacks/django/requirements/development.txt
python tests/check_deploy.py --stack django
```

Для `api-spa` підставте його назву в обидві команди. Перевірки фронтенду перелічено в
`dev/PROJECT_TEMPLATE/stacks/api-spa/README.md`.

## Плагін

[Плагін Claude Code](docs/plugin.uk.md) — це сам репозиторій: `.claude-plugin/plugin.json` вказує на агентів у кістяку, а
`hooks/hooks.json` — на скрипт у `dev/tools/`. Не копіюйте їх. `check_plugin.py` падає, якщо агента кістяка немає в маніфесті
або він має другу копію.

Зміна в агентах, скілі чи хуку доходить до користувачів лише з новою `version` у `.claude-plugin/plugin.json`. Її піднімає
супровідник для релізу; у pull request залиште як є.

## Версії й релізи

У пакета й плагіна одна версія: `version` у `pyproject.toml` і в `.claude-plugin/plugin.json`. У pull request опишіть зміну в
`CHANGELOG.md` під `## Unreleased`, вище за релізи (журнал ведеться англійською).

Для релізу супровідник піднімає обидві версії й перетворює `## Unreleased` на `## 1.2.3 - 2026-01-31`. Тег `v1.2.3` на цьому
коміті запускає `.github/workflows/release.yml`: він звіряє тег, обидві версії й `CHANGELOG.md`, проганяє всі перевірки й лише
тоді створює GitHub Release із wheel. Та сама звірка до тегу:

```bash
python tests/check_release.py --tag v1.2.3
```

`.github/workflows/deps.yml` раз на тиждень шукає вразливості й новіші версії закріплених залежностей. Сам він нічого не міняє.
Для пакетів Python і GitHub Actions те саме можна запустити руками: `python tests/check_deps.py`.

## Коміти й тексти

- Повідомлення комітів у цьому репозиторії — англійською. Шаблон радить українську, але це для проєктів, створених із нього.
- Файли README, ця сторінка, політика безпеки й `docs/` є двома мовами. Змінили одну версію — змініть і другу або напишіть у
  pull request, що потрібен переклад.

## Вразливості

Не відкривайте публічний issue. Дивіться [Безпека](SECURITY.uk.md).
