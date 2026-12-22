# Як долучитися

[English](CONTRIBUTING.md) | Українська

## Два види файлів

- **Усе поза `dev/`** (файли README, `docs/`, `tests/`, CI) живе в цьому репозиторії. Зміни — звичайним pull request.
- **`dev/`** (шаблон, правила, інструменти) генерується з приватного джерела, і тут його напряму не правлять. Pull request зі
  зміною в `dev/` усе одно можна відкрити: супровідник перенесе правку в джерело, і вона повернеться з наступним оновленням.

Деякі українські слова в `dev/` шукають скрипти. Перш ніж міняти заголовок, перевірте
[список слів, які не можна міняти](docs/skeleton-map.uk.md#слова-які-не-можна-міняти).

## Перед pull request

Один раз поставте інструменти:

```bash
python -m pip install -r requirements-dev.txt
```

Додайте свої файли через `git add`: `check_deploy.py` копіює лише ті, які git уже відстежує. Потім запустіть:

```bash
python -m ruff check .
python -m ruff format --check .
python tests/check_deploy.py
```

Якщо змінили оверлей, перевірте і його. Для Django:

```bash
python -m pip install -r dev/PROJECT_TEMPLATE/stacks/django/requirements/development.txt
python tests/check_deploy.py --stack django
```

Для `api-spa` підставте його назву в обидві команди. Перевірки фронтенду перелічено в
`dev/PROJECT_TEMPLATE/stacks/api-spa/README.md`.

## Коміти й тексти

- Повідомлення комітів у цьому репозиторії — англійською. Шаблон радить українську, але це для проєктів, створених із нього.
- Файли README, ця сторінка, політика безпеки й `docs/` є двома мовами. Змінили одну версію — змініть і другу або напишіть у
  pull request, що потрібен переклад.

## Вразливості

Не відкривайте публічний issue. Дивіться [Безпека](SECURITY.uk.md).
