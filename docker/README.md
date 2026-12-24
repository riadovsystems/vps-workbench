# docker

The shared services of the server: web server, databases, cache, admin panels.

- **Put here:** the shared `compose.yml`, `.env.example`, and one directory of settings per service.
- **Do not put here:** the `docker-compose.yml` of a project (it lives in the project), the files of the databases (they go to `data/`).
- **Example:** `docker/compose.yml`, `docker/nginx/conf.d/my_shop.conf`.

`docker/.env` holds the passwords. Git ignores it; only `.env.example`, without values, is committed.

In settings, write paths relative to the file, or take them from a variable: the stack must also start outside `/opt/stack`.

The directory has no settings yet.

---

# docker (українською)

Спільні сервіси сервера: вебсервер, бази даних, кеш, адмінки.

- **Що сюди класти:** спільний `compose.yml`, `.env.example` і по одній теці налаштувань на сервіс.
- **Чого не класти:** `docker-compose.yml` проєкту (він лежить у самому проєкті), файли баз даних (вони в `data/`).
- **Приклад:** `docker/compose.yml`, `docker/nginx/conf.d/my_shop.conf`.

У `docker/.env` лежать паролі. Git його ігнорує; комітиться лише `.env.example` без значень.

Шляхи в налаштуваннях пишіть відносно файла або беріть зі змінної: стек має підійматися і не з `/opt/stack`.

Налаштувань у теці ще немає.
