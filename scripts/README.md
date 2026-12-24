# scripts

Commands that you run on the server by hand: prepare it, start and stop the stack, add a site or a database.

- **Put here:** scripts that concern the whole server.
- **Do not put here:** scripts of one project (they live in the project), development tools (they go to `dev/tools/`), passwords.
- **Example:** `scripts/up.sh`, `scripts/down.sh`.

A script finds the root of the stack from its own location, not from a fixed path. The directory has no scripts yet.

---

# scripts (українською)

Команди, які ви запускаєте на сервері руками: підготувати його, підняти й зупинити стек, додати сайт або базу.

- **Що сюди класти:** скрипти, що стосуються всього сервера.
- **Чого не класти:** скрипти одного проєкту (вони лежать у проєкті), інструменти розробки (вони в `dev/tools/`), паролі.
- **Приклад:** `scripts/up.sh`, `scripts/down.sh`.

Скрипт знаходить корінь стека за власним розташуванням, а не за сталим шляхом. Скриптів у теці ще немає.
