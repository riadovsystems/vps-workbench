# docker

The shared services of the server: web server, databases, cache, admin panels.

- **Put here:** the shared `compose.yml`, `.env.example`, and one directory of settings per service.
- **Do not put here:** the `docker-compose.yml` of a project (it lives in the project), the files of the databases (they go to `data/`).
- **Example:** `docker/nginx/conf.d/my_shop.conf`, the settings of one site; `scripts/stack.py site` makes it.

`docker/.env` holds the passwords; `scripts/stack.py init` makes it. Git ignores it; only `.env.example`, without passwords, is
committed.

In settings, write paths relative to the file, or take them from a variable: the stack must also start outside `/opt/stack`.

| Here | What it is |
|------|------------|
| `compose.yml`, `.env.example` | the services and their settings |
| `nginx/conf.d/`, `apache/sites/` | your sites, one file each |
| `nginx/examples/`, `apache/examples/` | samples these files are made from |
| `nginx/snippets/` | common parts of the sites |
| `php/`, `redis/`, `pgadmin/`, `fail2ban/` | settings of one service each |
| `host/` | rotation of logs and cron for the Linux host; `scripts/setup-host.sh` installs them |

What starts and how to begin: [Server](../docs/server.md).

---

# docker (українською)

Спільні сервіси сервера: вебсервер, бази даних, кеш, адмінки.

- **Що сюди класти:** спільний `compose.yml`, `.env.example` і по одній теці налаштувань на сервіс.
- **Чого не класти:** `docker-compose.yml` проєкту (він лежить у самому проєкті), файли баз даних (вони в `data/`).
- **Приклад:** `docker/nginx/conf.d/my_shop.conf` — налаштування одного сайту; його створює `scripts/stack.py site`.

У `docker/.env` лежать паролі; файл створює `scripts/stack.py init`. Git його ігнорує; комітиться лише `.env.example` без паролів.

Шляхи в налаштуваннях пишіть відносно файла або беріть зі змінної: стек має підійматися і не з `/opt/stack`.

| Тут | Що це |
|-----|-------|
| `compose.yml`, `.env.example` | сервіси та їхні налаштування |
| `nginx/conf.d/`, `apache/sites/` | ваші сайти, по файлу на кожен |
| `nginx/examples/`, `apache/examples/` | зразки, з яких робляться ці файли |
| `nginx/snippets/` | спільні частини сайтів |
| `php/`, `redis/`, `pgadmin/`, `fail2ban/` | налаштування окремих сервісів |
| `host/` | ротація логів і cron для самого Linux; їх ставить `scripts/setup-host.sh` |

Що запускається і з чого почати — [Сервер](../docs/server.uk.md).
