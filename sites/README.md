# sites

Your sites, web apps and APIs. Each one is a directory with a git repository of its own; this repository does not see it.

- **Put here:** one directory per project. Create it with `python src/stack_cli/cli.py init sites/my_shop`.
- **Do not put here:** loose files, Nginx settings of a site (they go to `docker/`), uploaded files (they go to `data/`).
- **Example:** `sites/my_shop/`, with its own `.git`, `.env` and `docker/docker-compose.yml`.

Git ignores everything here except this file. Commit a project in its own directory and give it its own remote: a copy of the
stack does not contain it.

---

# sites (українською)

Ваші сайти, вебзастосунки й API. Кожен — тека з власним git-репозиторієм; цей репозиторій її не бачить.

- **Що сюди класти:** по одній теці на проєкт. Створити: `python src/stack_cli/cli.py init sites/my_shop`.
- **Чого не класти:** окремі файли поза теками, налаштування Nginx для сайту (вони в `docker/`), завантажені файли (вони в `data/`).
- **Приклад:** `sites/my_shop/` зі своїми `.git`, `.env` і `docker/docker-compose.yml`.

Git ігнорує тут усе, крім цього файла. Комітьте проєкт у його власній теці й дайте йому свій віддалений репозиторій: у копії стека
його немає.
