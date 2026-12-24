# api

The internal API of the stack: a small service that your sites, bots and scripts call, for example to send you a notification.

- **Put here:** the code, the `Dockerfile` and the tests of that one service.
- **Do not put here:** the API of a product (that is a project of its own, in `sites/`), tokens and passwords (they go to `.env`).
- **Example:** `api/app/main.py`, `api/Dockerfile`, `api/tests/`.

The directory has no code yet.

---

# api (українською)

Внутрішній API стека: невеликий сервіс, до якого звертаються ваші сайти, боти й скрипти, наприклад щоб надіслати вам сповіщення.

- **Що сюди класти:** код, `Dockerfile` і тести цього одного сервісу.
- **Чого не класти:** API продукту (це окремий проєкт у `sites/`), токени й паролі (їм місце в `.env`).
- **Приклад:** `api/app/main.py`, `api/Dockerfile`, `api/tests/`.

Коду в теці ще немає.
