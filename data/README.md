# data

What the running services keep on disk: database files, uploaded files, certificates.

- **Put here:** nothing by hand. A service writes to its own directory, set as a volume in its Compose file.
- **Do not put here:** code, settings, backups. Do not copy the files of a running database: make a dump.
- **Example:** `data/postgres/`, `data/my_shop/storage/`.

Git ignores everything here except this file. If you delete a directory here, the data is gone.

---

# data (українською)

Те, що сервіси зберігають на диску під час роботи: файли баз даних, завантажені файли, сертифікати.

- **Що сюди класти:** руками — нічого. Кожен сервіс пише у власну теку, вказану як том у його файлі Compose.
- **Чого не класти:** код, налаштування, резервні копії. Файли працюючої бази не копіюйте — робіть дамп.
- **Приклад:** `data/postgres/`, `data/my_shop/storage/`.

Git ігнорує тут усе, крім цього файла. Видалили тут теку — дані втрачено.
