# bots

Your bots. Each one is a directory with a git repository of its own; this repository does not see it.

- **Put here:** one directory per bot. Create it with `python src/stack_cli/cli.py init bots/my_bot`.
- **Do not put here:** loose files, or two bots in one directory. Code that several bots share goes to `libs/`.
- **Example:** `bots/my_bot/`, with its own `.git`, `.env` and `docker/docker-compose.yml`.

`service_bot/` is not yours but a part of the stack: it sends you notifications, see its `README.md`.

Git ignores everything here except this file and `service_bot/`. Commit a bot in its own directory and give it its own remote: a copy of the stack
does not contain it.

---

# bots (українською)

Ваші боти. Кожен — тека з власним git-репозиторієм; цей репозиторій її не бачить.

- **Що сюди класти:** по одній теці на бота. Створити: `python src/stack_cli/cli.py init bots/my_bot`.
- **Чого не класти:** окремі файли поза теками, двох ботів в одну теку. Код, спільний для кількох ботів, — у `libs/`.
- **Приклад:** `bots/my_bot/` зі своїми `.git`, `.env` і `docker/docker-compose.yml`.

`service_bot/` — не ваш бот, а частина стека: він надсилає вам сповіщення, про нього — в його `README.md`.

Git ігнорує тут усе, крім цього файла й `service_bot/`. Комітьте бота в його власній теці й дайте йому свій віддалений репозиторій: у копії стека
його немає.
