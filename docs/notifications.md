# Notifications

English | [Українська](notifications.uk.md)

Errors of your services, results of backups and messages from Claude come to your Telegram, each to its own topic. It is a bot of your
own: you make it in @BotFather, and it writes only to you.

```text
your services, scripts ──token of a source──> api ──inner token──> service_bot ──> Telegram: Logs, Backups, Claude
                                                             service_bot_monitor ──> Telegram: Logs
```

Only the bot knows the token of Telegram. A service knows only its own token, so it cannot sign as another one, and you can turn it
off alone.

## Connect your bot

You need a working stack ([Server](server.md), steps 1 to 3) and a phone or computer with Telegram.

1. In Telegram, open [@BotFather](https://t.me/BotFather), send `/newbot` and choose a name. It answers with a token.
2. On the server, in the directory of the stack:

   ```bash
   python3 bots/service_bot/manage.py setup
   ```

   Paste the token; it stays invisible. Then open the link that the command shows and press Start: this is how the bot learns that you
   are its owner. For messages in Ukrainian add `--language uk`.
3. Start it:

   ```bash
   python3 scripts/stack.py up
   ```

In a minute the bot makes the topics "Logs", "Backups" and "Claude". Send it `/start` to see that it is alive.

The token goes only to `bots/service_bot/.env`, a file that only you can read. The command does not print it or pass it to other
programs as an argument. If it leaks, get a new one in @BotFather and run `setup --new-token`.

**If there are no topics.** `setup` turns them on by itself. If Telegram does not let it, everything comes to one chat, and the bot
tells you what to turn on in @BotFather. After that it makes the topics itself.

## Add a source

One command for each service that will send:

```bash
python3 bots/service_bot/manage.py add-source my_shop --env sites/my_shop/.env
python3 scripts/stack.py up
```

The first line makes a token and writes `NOTIFY_URL` and `NOTIFY_TOKEN` to the `.env` of the service. The second one tells the api about it.
Restart the service itself too, so that it reads its `.env` again.

| Option | When |
|--------|------|
| `--kind backup` | the source also writes to "Backups" |
| `--kind claude` | the source also writes to "Claude" |
| `--on-host` | the program runs on the server itself, not in a container: cron, a backup script |
| `--new-token` | replace the token; the old one stops working after `stack.py up` |

`manage.py sources` shows who may send, `manage.py remove-source my_shop` turns one off.

## Send from your service

### Python

Copy [`api/examples/notify.py`](../api/examples/notify.py) into the project. It is one file without dependencies. All the errors of the program:

```python
import logging
import notify

logging.getLogger().addHandler(notify.Handler())
```

Or one message:

```python
notify.send("log", level="ERROR", message="The payment page does not open", module="payments")
```

### From a terminal, cron or a script

```bash
python3 api/examples/notify.py --env .env log ERROR "The payment page does not open"
python3 api/examples/notify.py --env backups/.env backup ok "done in 4 min" --details "databases: 3"
python3 api/examples/notify.py --env .env claude "The report is ready" --file report.pdf
```

Exit code 1 means that it was not sent. The address `http://api:8000` opens only from containers: a source for these commands needs
`--on-host`.

### curl

```bash
set -a; . sites/my_shop/.env; set +a
printf 'X-Notify-Token: %s\n' "$NOTIFY_TOKEN" | curl -sS -H @- -H 'Content-Type: application/json' \
    --data-binary '{"level": "ERROR", "message": "The payment page does not open"}' "$NOTIFY_URL/notify/log"
```

The token goes through the input of curl because other users of the server can see its arguments. The same as a script that also takes care
of quotes in the text: [`api/examples/notify.sh`](../api/examples/notify.sh).

### Claude Code

Add a source with `--kind claude --on-host --env .env` and ask Claude to send you the result with `api/examples/notify.py`.
It works for a session on the server. For one on your computer, the api has to be open from outside, see below.

## What the api takes

`POST` to `NOTIFY_URL` plus the path. The token goes in `X-Notify-Token` or in `Authorization: Bearer`.

| Path | Fields |
|------|--------|
| `/notify/log` | `level`: `WARNING`, `ERROR` or `CRITICAL`; `message` up to 4000 characters; optional `module` up to 120 and `details` up to 20,000 |
| `/notify/backup` | `status`: `ok`, `warning` or `error`; `message`; optional `details` |
| `/notify/claude` | a form, not JSON: `text` up to 40,000; `file`, up to 10 of 50 MB each; `caption`, one for each file, up to 1024; `format`: `text` or `html`; `as_document` |

| Answer | What it means |
|--------|---------------|
| 200 | delivered. `"suppressed": true`: the same message has just been sent, this one was only counted |
| 401, 403 | the token is not known; this source may not write there |
| 413, 422 | a file is too big; the fields are wrong, the answer says which ones |
| 429 | too many requests: to "Claude", 60 in 10 minutes |
| 502, 503 | the bot or Telegram did not take the message; the bot is not set up |

Good to know:

- The same error in a loop does not flood you: within 5 minutes only the first message comes, and the next one says how many were held back.
- Nothing is stored for later. If Telegram does not answer, the message is lost, so keep the usual log of the program as well.
- Do not send names, addresses or passwords in logs: they would stay in the chat.

## The monitor

`service_bot_monitor` asks the services once a minute whether they are alive. After three failures in a row you get one message, and one more
when the service is back. It is a separate process and writes to Telegram directly, so it also notices that the bot or the api has stopped.
It cannot tell you that the whole server is off: for that you need something outside the server.

It starts with the api, the bot, PostgreSQL and Redis. Your own list:

```bash
cp bots/service_bot/monitor/targets.example.toml bots/service_bot/monitor/targets.toml
# edit targets.toml: one block [[target]] for each service
docker compose -f docker/compose.yml restart service_bot_monitor
```

The example explains every field. Git does not see your list. A mistake in it comes to "Logs".

## Leads from a form of a site

Off by default. The form of a site sends a lead, and it comes to the topic "Leads":

```bash
python3 bots/service_bot/manage.py leads on my_shop
python3 scripts/stack.py up
```

In the settings of the site, `docker/nginx/conf.d/my_shop.conf`, inside `server { }`:

```nginx
location = /api/lead {
    set $upstream http://api:8000/notify/lead/my_shop;
    include snippets/proxy.conf;
}
```

Then `python3 scripts/stack.py up`, and the page sends JSON to `/api/lead`: `contact` and `task` are required, `name`, `lang` and `page` are not.
There is no token, because everybody can see the code of a page. Instead there is a limit: 5 leads from one address in 10 minutes and 30 from a
site in an hour.

A lead is personal data. The stack does not store it, but it stays in your chat; say so in the privacy policy of the site.

## Open the api from outside

You need this only for a sender that is not on the server. Make a site for it:

```bash
python3 scripts/stack.py site notify notify.example.com --type proxy --to http://api:8000
```

The rest is as for any site, with https; see [Server](server.md). Without a token the api takes only leads, and only for the sites you have
named. The sender needs `NOTIFY_URL=https://notify.example.com`.

## Change it to your taste

| What | Where |
|------|-------|
| the icon of a topic | in Telegram, by hand: the bot does not change it back. For topics made later: `TOPIC_ICONS` in `bots/service_bot/bot/emojis.py` |
| emoji in messages | `EMOJI` in the same file |
| custom (premium) emoji | send them to the bot, it answers with their ids; put the ids into `EMOJI`. It works if the account that owns the bot has Telegram Premium |
| the words | `bots/service_bot/bot/texts.py`, English and Ukrainian |
| how a message looks | `bots/service_bot/bot/formats.py` |

There are no custom emoji in this repository: the pictures belong to those who drew them.

After a change in the code, `python3 scripts/stack.py up` builds the bot again.

What you can add:

- **a topic and a kind of events:** the name in `texts.py`, the key in `topics.py`, a method in `delivery.py`, a route in `server.py` and in
  `api/app/notify/router.py`;
- **a menu of a topic:** a function in `menus.py`. The command `/menu` in "Logs" already shows who has sent something;
- **work on a schedule,** for example a report every morning: `Jobs.every` in `jobs.py`, started from `main.py`;
- **a command:** `handlers.py`. Keep `func=owner` in it, or the bot will answer strangers.

## If something is wrong

| What you see | What to do |
|--------------|-----------|
| nothing comes | `docker compose -f docker/compose.yml logs --tail 50 api service_bot` |
| 409 in the log of the bot | another program reads the same bot. One bot, one place: make a second one for tests |
| `setup` says that another program is reading the messages | the same, or this bot is running: stop it with `docker compose -f docker/compose.yml stop service_bot` |
| the bot stopped after an update of your own Bot API server | the library needs a server with Bot API 10.5 or newer |

## What has been checked

On 2026-12-24, on Windows 11 with Docker Desktop, by `python tests/live_notifications.py`, with a fake Telegram: the whole way from `setup` to
a message in its topic, a wrong token, a stopped service and a stopped bot, topics turned off, a lead through Nginx, no secrets in the logs.

**Not checked:** the real Telegram, so also whether it lets `setup` turn topics on; custom emoji; the api behind Cloudflare.
The check passed in GitHub Actions on 2026-12-24.
