# Оверлей Django + шаблони + htmx

Файли, що кладуться **поверх** `dev/PROJECT_TEMPLATE/skeleton/` для нового Django-сайту.
Опис стека, коли його брати, і відомі граблі — `dev/PROJECT_TEMPLATE/STACKS.md`, розділ
«Django + шаблони + htmx».

## Що всередині

```text
stacks/django/
  README.md              цей файл
  pyproject.toml         ЗАМІНЮЄ pyproject.toml кістяка (інший select Ruff, + pytest-django)
  manage.py
  webapp/                пакет налаштувань Django — ПЕРЕЙМЕНУВАТИ на <project>
    settings/
      base.py             спільні налаштування + профіль (мови, теми — приклад значень)
      development.py      DEBUG=True, Postgres з локальних env
      production.py       суворий захист, обов'язкові секрети з os.environ[...]
      test.py             SQLite in-memory (доки немає СУБД-специфічних міграцій)
    urls.py, wsgi.py
  apps/home/              приклад застосунку: сторінка + одна htmx-точка
    tests/                pytest: сторінка в кожній мові профілю, htmx-фрагмент, set_language
  templates/
    base.html              мова (перемикач), тема (токени + перемикач), htmx з CDN
    home/index.html, home/_fragment.html
  locale/
    uk/LC_MESSAGES/django.po   базова мова — еталонний список ключів
    en/LC_MESSAGES/django.po   переклад, звіряється з базовим
  static/                 порожня (свій CSS/JS проєкту)
  env.example             змінні `DJANGO_*` для production — у кінець `.env.example`
  requirements/           base.txt, development.txt, production.txt
  docker/                 ЗАМІНЮЄ Dockerfile і docker-compose.yml кістяка
  dev/
    check_locale_completeness.py   перевірка повноти .po (мови профілю)
    ui_shots.py                    знімки головної: ширина × тема × мова (Playwright)
```

## Як застосувати оверлей

У клоні це робить одна команда: `python src/stack_cli/cli.py init sites/<project> --stack django`. Вручну лишаються кроки
4, 6 і 7. Нижче — усе покроково.

1. Скопіювати `skeleton/` у теку проєкту (`dev/PROJECT_TEMPLATE/README.md`, крок 1–2).
2. Скопіювати вміст цього оверлею **поверх** тієї самої теки, замінюючи
   `pyproject.toml`, `docker/Dockerfile`, `docker/docker-compose.yml` кістяка цілком
   (не зливати руками — оверлей навмисно інший). `requirements.txt` кістяка видалити: тут `requirements/*.txt`.
   `README.md` оверлею не копіювати — він про оверлей; `env.example` дописати в кінець `.env.example`;
   `static/gitkeep` перейменувати на `.gitkeep`.
3. Перейменувати пакет `webapp/` на технічний слаг проєкту й замінити **кожне** літеральне
   входження `webapp` на слаг **одною командою**, а не переліком файлів руками (перелік застарів
   би при першій же правці оверлею — саме так сухий прогін знайшов пропущені
   `dev/check_locale_completeness.py`, `webapp/settings/development.py` і `locale/*/django.po`,
   яких не було в попередньому переліку):

   ```bash
   PROJECT=<project>   # технічний слаг, напр. my_site
   mv webapp "$PROJECT"
   grep -rIl 'webapp' . | grep -v '\.git/' | xargs sed -i "s/webapp/$PROJECT/g"
   grep -rIn 'webapp' . --exclude-dir=.git   # текстові файли — має бути ПОРОЖНЬО
   ```

   `-I` (велика) в обох `grep` — пропускати бінарні файли: `locale/*/django.mo` текстова
   заміна не зачіпає і не повинна зачіпати (формат `.mo` бінарний, правка байтів на іншу
   довжину рядка ламає його). Тому контрольний `grep` теж з `-I` — інакше він завжди
   знаходитиме `webapp` в заголовку `.mo` (`Project-Id-Version`) і «ПОРОЖНЬО» ніколи не
   настане. Цей залишок — очікуваний і тимчасовий: наступний `manage.py compilemessages`
   (обов'язковий крок при будь-якій зміні текстів, розділ «Чого оверлей НЕ робить» нижче)
   перекомпілює `.mo` заново з уже виправленого `.po`, і стара назва зникає й звідти.
   Якщо контрольний `grep -I` усе-таки щось друкує — перелік місць у цьому оверлеї застарів
   знову, і пропущене місце треба виправити тут, а не тільки в конкретному проєкті.
4. Замінити приклад профілю (мови/теми/ширини) у `<project>/settings/base.py` і в
   `dev/ui_shots.py` (`LANGUAGES`, `THEMES`, `WIDTHS`) на реальний профіль проєкту з
   `dev/docs/WORKFLOW.md`.
5. Замінити плейсхолдери `<project>`, `<PROJECT>`, `<uid>` тими самими значеннями, що в кістяку: база читається з
   `<PROJECT>_POSTGRES_*`, як у `.env.example`.
6. `apps/home` — приклад; лишити для першого прогону перевірок, потім видалити або
   перейменувати разом із першою реальною сторінкою проєкту.
7. Записати в «Специфіку проєкту» `dev/docs/WORKFLOW.md` команди перевірок (розділ нижче).

## Чого оверлей НЕ робить

- Не запускає `collectstatic` автоматично при білді чи старті контейнера (навмисно —
  STACKS.md, «Відомі граблі»). Після кожного релізу зі зміненою статикою —
  `docker compose run --rm <project>-app python manage.py collectstatic --noinput`.
- Не роздає `/static/` і `/media/`: у production їх віддає Nginx стека з `data/<project>/static` і `data/<project>/media`
  (рядок у томах nginx і `location` у vhost). Без цього адмінка відкривається без стилів.
- Не запускає міграції сам: після першого запуску й після кожної нової міграції —
  `docker compose run --rm <project>-app python manage.py migrate`.
- Не ставить систему авторизації/ролей понад стандартний `django.contrib.auth` — це
  предметна область проєкту, не механізм стека.
- Не компілює `.mo` під час білда образу (gettext у ньому немає) — `.po` і `.mo`
  комітяться разом, компілювати руками (`manage.py compilemessages`, вимагає GNU
  gettext / `msgfmt` локально) при кожній зміні текстів. Немає GNU gettext локально
  (Windows без окремого встановлення) — тимчасовий шлях: `pip install polib`, потім
  `polib.pofile("locale/<lang>/LC_MESSAGES/django.po").save_as_mofile(...)` на кожну
  мову; це дало робочий `.mo` для сухого прогону (перевірено: без нього
  сторінка мовчки лишається базовою мовою — `msgstr` не читається, а не падає з
  помилкою, тож регрес легко не помітити).

## Команди перевірок (для «Специфіки проєкту» WORKFLOW.md)

```bash
python -m ruff check --fix . && python -m ruff format .
python -m pytest
python manage.py check
python manage.py makemigrations --check --dry-run
python dev/check_locale_completeness.py
# Візуальний доказ UI-правки (сервер уже піднятий: python manage.py runserver):
python dev/ui_shots.py --base-url http://127.0.0.1:8000/
```

## Приклад блоку «Профіль проєкту» для WORKFLOW.md

```markdown
### Профіль проєкту
- Тип: сайт
- Стек: django-htmx
- Мови інтерфейсу: uk (базова), en
- Теми: світла, темна (перемикач + системна)
- Ширини для перевірки UI: 390, 820, 1440
- Демо-дані для перевірки UI: —
- Знімки UI: python dev/ui_shots.py --base-url http://127.0.0.1:8000/
```

## Дублювання скрипта повноти перекладу

`dev/check_locale_completeness.py` живе в оверлеї, а не в кістяку (`skeleton/dev/`), бо
залежить від конкретного пакета `django`, якого в решті проєктів стека (боти) немає.
Якщо кістяк колись отримає спільний профіль-лінтер, звірити,
що він не дублює цю перевірку, а розширює її.
