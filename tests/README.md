# tests

Checks of the stack itself.

- **Put here:** `check_*.py`, a script that ends with exit code 0 or 1, and `test_*.py` for pytest. `run_tests.py` starts
  every file as a script, so end a pytest file with a call of `pytest.main`, as in `test_release.py`.
- **Do not put here:** tests of a project (they live in its own `tests/`), real tokens or personal data as samples.
- **Example:** `python tests/check_layout.py`.

`live_stack.py` is not among them: it starts the whole stack in Docker under a name of its own and removes it afterwards. Run it
after a change in `docker/` or `scripts/`.

`live_notifications.py` does the same for the notifications, with a fake Telegram. The tests of the api and of the service bot are next to
their code, in `api/tests/` and `bots/service_bot/tests/`, because they need packages of their own.

`live_backup.py` makes a backup of a stack with data, deletes that stack and builds it again from the copies. Run it after a change in
`backups/`, and after an update of PostgreSQL, MySQL or Redis.

`live_project.py` goes the whole way of one Django project by the commands of `docs/getting-started.md`: its database, address, notifications,
backup and restore. Run it after a change in that page, in the Django overlay or in `src/stack_cli/`.

Run what your change concerns, or everything:

```bash
python dev/tools/run_tests.py --changed
python dev/tools/run_tests.py --all
```

`--all` takes several minutes and needs the network. `--fast` leaves out the slow checks, listed in `dev/tools/run_tests.json`.

---

# tests (українською)

Перевірки самого стека.

- **Що сюди класти:** `check_*.py` — скрипт, що завершується кодом 0 або 1, і `test_*.py` для pytest. `run_tests.py`
  запускає кожен файл як скрипт, тож наприкінці файла pytest викличте `pytest.main`, як у `test_release.py`.
- **Чого не класти:** тести проєкту (вони в його власній теці `tests/`), справжні токени чи персональні дані як зразки.
- **Приклад:** `python tests/check_layout.py`.

`live_stack.py` до них не належить: він піднімає весь стек у Docker під власною назвою, а потім прибирає його. Запускайте після
змін у `docker/` чи `scripts/`.

`live_notifications.py` робить те саме для сповіщень, з фейковим Telegram. Тести api і службового бота лежать поруч із кодом, в
`api/tests/` і `bots/service_bot/tests/`: їм потрібні свої пакети.

`live_backup.py` робить бекап стека з даними, видаляє цей стек і відновлює його з копій. Запускайте після змін у `backups/` і після
оновлення PostgreSQL, MySQL чи Redis.

`live_project.py` проходить увесь шлях одного проєкту на Django за командами з `docs/getting-started.md`: база, адреса, сповіщення, бекап і
відновлення. Запускайте після змін у цій сторінці, в оверлеї Django чи в `src/stack_cli/`.

Запускайте те, чого стосується зміна, або все одразу: команди вище. `--all` триває кілька хвилин і потребує мережі. `--fast`
пропускає повільні перевірки, перелічені в `dev/tools/run_tests.json`.
