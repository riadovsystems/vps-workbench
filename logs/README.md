# logs

Logs of the services and projects.

- **Put here:** nothing by hand. A service writes to its own directory, set as a volume in its Compose file.
- **Do not put here:** reports and notes, or anything you want to keep: logs can be deleted at any time.
- **Example:** `logs/nginx/access.log`, `logs/my_bot/bot.log`.

Git ignores everything here except this file.

---

# logs (українською)

Журнали роботи сервісів і проєктів.

- **Що сюди класти:** руками — нічого. Кожен сервіс пише у власну теку, вказану як том у його файлі Compose.
- **Чого не класти:** звіти, нотатки й усе, що хочете зберегти: логи можна видалити будь-коли.
- **Приклад:** `logs/nginx/access.log`, `logs/my_bot/bot.log`.

Git ігнорує тут усе, крім цього файла.
