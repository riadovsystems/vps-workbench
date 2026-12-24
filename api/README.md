# api

The internal API of the stack. Your sites, bots and scripts send notifications to it, and it hands them to the service bot:
[Notifications](../docs/notifications.md).

- **Put here:** the code and tests of this one service. A new part goes next to `app/notify/` and gets its line in `app/main.py`.
- **Do not put here:** the API of a product (that is a project of its own, in `sites/`), tokens and passwords (they go to `.env`).
- **Example:** `examples/notify.py`, a file to copy into your project; `examples/notify.sh`, the same with curl.

`python3 bots/service_bot/manage.py` makes `api/.env` and changes it. Tests: `python -m pip install -r requirements-dev.txt`, then
`python -m pytest`, both in this directory.

---

# api (українською)

Внутрішній API стека. Ваші сайти, боти й скрипти надсилають йому сповіщення, а він передає їх службовому боту:
[Сповіщення](../docs/notifications.uk.md).

- **Що сюди класти:** код і тести цього одного сервісу. Нова частина стає поруч з `app/notify/` і отримує рядок в `app/main.py`.
- **Чого не класти:** API продукту (це окремий проєкт у `sites/`), токени й паролі (їм місце в `.env`).
- **Приклад:** `examples/notify.py` — файл, який копіюють у свій проєкт; `examples/notify.sh` — те саме через curl.

`api/.env` створює і змінює `python3 bots/service_bot/manage.py`. Тести: `python -m pip install -r requirements-dev.txt`, потім
`python -m pytest`, обидві команди в цій теці.
