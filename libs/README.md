# libs

Your own libraries that several projects use. Each one is a directory with a git repository of its own.

- **Put here:** code that at least two projects need, as an installable package.
- **Do not put here:** packages from PyPI or npm (list them in the project's dependencies), code that one project uses.
- **Example:** `libs/my_payments/`, with its own `.git` and `pyproject.toml`.

Git ignores everything here except this file.

---

# libs (українською)

Ваші власні бібліотеки, які потрібні кільком проєктам. Кожна — тека з власним git-репозиторієм.

- **Що сюди класти:** код, потрібний щонайменше двом проєктам, у вигляді пакета, який можна встановити.
- **Чого не класти:** пакети з PyPI чи npm (їх вказують у залежностях проєкту), код, який потрібен одному проєкту.
- **Приклад:** `libs/my_payments/` зі своїми `.git` і `pyproject.toml`.

Git ігнорує тут усе, крім цього файла.
