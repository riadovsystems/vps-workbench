# service_bot

A bot that writes only to you: errors of your services, results of backups, messages from Claude, and who has stopped answering. The
repository has no bot of its own: you give it the token of yours.

```bash
python3 bots/service_bot/manage.py setup        # asks for the token, finds your account
python3 scripts/stack.py up
```

**Everything else is in [Notifications](../../docs/notifications.md):** how to add a source, change icons and words, what to add.

| Here | What it is |
|------|------------|
| `manage.py` | settings: your bot, who may send, leads on and off |
| `bot/` | the bot and the monitor, two processes from one image |
| `monitor/targets.example.toml` | which services the monitor watches |
| `tests/` | tests with a fake Telegram; nothing goes to the real one |

Tests: `python -m pip install -r requirements-dev.txt`, then `python -m pytest`, both in this directory.

Unlike your own bots, this one is a part of the stack and is in its git. `.env` and `monitor/targets.toml` stay out of it.

---

# service_bot (українською)

Бот, який пише лише вам: помилки сервісів, підсумки бекапів, повідомлення від Claude і хто перестав відповідати. Свого бота в
репозиторії немає: ви даєте токен вашого.

```bash
python3 bots/service_bot/manage.py setup --language uk        # питає токен, знаходить ваш акаунт
python3 scripts/stack.py up
```

**Усе інше — у [Сповіщеннях](../../docs/notifications.uk.md):** як додати джерело, поміняти іконки й слова, що можна дописати.

| Тут | Що це |
|-----|-------|
| `manage.py` | налаштування: ваш бот, хто може надсилати, вмикання й вимикання заявок |
| `bot/` | бот і монітор, два процеси з одного образу |
| `monitor/targets.example.toml` | за якими сервісами стежить монітор |
| `tests/` | тести з фейковим Telegram; у справжній нічого не йде |

Тести: `python -m pip install -r requirements-dev.txt`, потім `python -m pytest`, обидві команди в цій теці.

На відміну від ваших ботів, цей — частина стека й лежить у його git. `.env` і `monitor/targets.toml` туди не потрапляють.
