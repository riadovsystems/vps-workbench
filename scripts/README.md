# scripts

Commands that you run on the server by hand: prepare it, start and stop the stack, add a site or a database.

- **Put here:** scripts that concern the whole server.
- **Do not put here:** scripts of one project (they live in the project), development tools (they go to `dev/tools/`), passwords.
- **Example:** `python3 scripts/stack.py up`.

A script finds the root of the stack from its own location, not from a fixed path.

| Script | What it does |
|--------|--------------|
| `stack.py` | everything about the services: passwords, start and stop, sites, certificates, databases, backups. `stack.py --help` lists the commands |
| `setup-ubuntu.sh` | prepares a clean Ubuntu server: Docker, a user, a firewall, SSH with a key |
| `setup-host.sh` | rotation of logs, renewal of certificates, backups at night and `loadwatch` on a Linux server |
| `loadwatch/` | records the load of every container; shows who was busy at a given minute |

Step by step: [Server](../docs/server.md).

---

# scripts (українською)

Команди, які ви запускаєте на сервері руками: підготувати його, підняти й зупинити стек, додати сайт або базу.

- **Що сюди класти:** скрипти, що стосуються всього сервера.
- **Чого не класти:** скрипти одного проєкту (вони лежать у проєкті), інструменти розробки (вони в `dev/tools/`), паролі.
- **Приклад:** `python3 scripts/stack.py up`.

Скрипт знаходить корінь стека за власним розташуванням, а не за сталим шляхом.

| Скрипт | Що робить |
|--------|-----------|
| `stack.py` | усе про сервіси: паролі, запуск і зупинка, сайти, сертифікати, бази, бекап. Перелік команд — `stack.py --help` |
| `setup-ubuntu.sh` | готує чистий сервер з Ubuntu: Docker, користувач, фаєрвол, SSH за ключем |
| `setup-host.sh` | ротація логів, оновлення сертифікатів, нічний бекап і `loadwatch` на сервері з Linux |
| `loadwatch/` | записує навантаження кожного контейнера; показує, хто був зайнятий у певну хвилину |

Крок за кроком — [Сервер](../docs/server.uk.md).
