# vps-workbench

English | [Українська](README.uk.md)

A ready environment for building and running your own projects: a server in Docker, encrypted backups, notifications in your Telegram,
working documents, agents for Claude Code and templates of new projects. You clone it, one command makes the passwords, another one starts
the server. It is made for one person with one server and several sites and bots.

> **Language.** The pages in `docs/` and the commands for the server are in English. The working rules, the project templates and the messages
> of the development scripts are in Ukrainian, and the scripts look for Ukrainian words in the files. The [skeleton map](docs/skeleton-map.md)
> explains in English what each file is for. If you do not read Ukrainian, that part will be inconvenient.

## What is inside

| Part | What it does | When it works |
|------|--------------|---------------|
| [Server](docs/server.md) | Nginx, PostgreSQL and Redis; commands that add a site, a certificate, a database with its own user | always |
| [More services](docs/server.md#what-starts) | Apache with PHP, MySQL, phpMyAdmin, pgAdmin, fail2ban, Cloudflare Tunnel | you name it in the settings |
| [Backups](docs/backup.md) | an encrypted copy of databases, files and settings every night; one command puts back a database or the whole server | after you give your public key |
| [Notifications](docs/notifications.md) | errors, results of backups, messages from Claude and "the service does not answer", in topics of your own bot | after you connect a bot |
| [Working documents](docs/skeleton-map.md) | a queue, plans, a log, decisions and rules, for the server and for every project; one command checks, records and commits a finished item | always |
| [Project template](docs/getting-started.md) | a new project with the same documents and checks; starter code for Django and for FastAPI with Vue | always; the code by choice |
| [Agents](docs/auditors.md) | `executor` does one item of a plan, `texts` writes for publication, five auditors look for problems and only write a report | when you call them |
| [Claude Code plugin](docs/plugin.md) | the same agents, a skill that starts a project, a warning before an expensive turn | after you install it |
| [Statistics of sites](docs/seo.md) | Search Console, GA4 and page speed, read only | after you sign in to Google |
| [Personal data](docs/personal-data.md) | templates of a register, an agreement, a policy and terms; what to do on a request or a breach. Drafts for a lawyer, not legal advice | after you fill them in |

Your sites, bots and libraries live in `sites/`, `bots/` and `libs/`. Each one is a git repository of its own, and this one does not see it.
Every directory has a `README.md` that says what to put there: [What goes where](docs/directories.md).

## Quick start

### On a server

You need a server with Ubuntu 24.04 or newer and an SSH key. Log in as the provider tells you and prepare it:

```bash
sudo apt-get update && sudo apt-get install -y git
sudo git clone https://github.com/riadovsystems/vps-workbench /opt/stack
sudo bash /opt/stack/scripts/setup-ubuntu.sh
```

Log in again as the new user, `ssh stack@YOUR_SERVER`, and start the stack:

```bash
sudo chown -R stack:stack /opt/stack
cd /opt/stack
python3 scripts/stack.py init
sudo bash scripts/setup-host.sh
python3 scripts/stack.py up
```

What each command does, how to turn off logins with a password and how to add the first site with https: [Server](docs/server.md). Right
after that, turn on the [backup](docs/backup.md).

### On a laptop

You need Git, Python 3.12 or newer and Docker Desktop. On Windows write `python` instead of `python3`:

```bash
git clone https://github.com/riadovsystems/vps-workbench
cd vps-workbench
python3 scripts/stack.py init --local
python3 scripts/stack.py up
python3 scripts/stack.py site demo demo.localhost
```

Open `http://demo.localhost:8080`: this is the first page of your site, `sites/demo/public/index.html`. To stop everything:
`python3 scripts/stack.py down`; the data stays.

## Start a project

In the clone; Docker is not needed for this:

```bash
python -m pip install -r requirements-dev.txt
python src/stack_cli/cli.py init sites/demo_app
cd sites/demo_app
git add -A
git commit -m "Project from the template"
python dev/tools/run_tests.py --all
```

The last line should be `OK тести (--all): 8 з 8`: all eight checks have passed. The project has rules, an empty queue and checks, but no code
of an application yet: for that add `--stack django` or `--stack api-spa` to `init`.

Or open Claude Code in the root of the clone and describe what you want:

```text
Прочитай `dev/PROJECT_TEMPLATE/NEW_START.md` і створи проєкт: <що хочу>
```

In English: "Read `NEW_START.md` and create a project: <what I want>". The agent suggests a stack, asks about the choices that are expensive
to change later, creates the project and gets its checks to pass.

What to fill in, starter code, a database and an address for the project, a project without a clone of this repository:
[Getting started](docs/getting-started.md).

## How the work goes

You give Claude Code a list of what you want, and it makes a plan of separate items. Each item is done in a fresh context, checked, written
to the log and committed. Pushing, deploying and deleting stay with you. One item from the queue to the commit, with a failed first attempt:
[One cycle in detail](docs/example-cycle.md).

The rules are instructions, not a lock: the agent is told not to push, deploy or delete production data without your confirmation, but no
Claude Code permissions enforce it.

## What has been checked

| Part | How | Details |
|------|-----|---------|
| Server | 2026-12-24, on Windows 11 with Docker Desktop and in containers with Ubuntu 24.04 and 26.04 | [Server](docs/server.md#what-has-been-checked) |
| Backups | 2026-12-24, on Windows 11 and Linux: the stack was deleted and restored from the copies | [Backup](docs/backup.md#what-has-been-checked) |
| Notifications | 2026-12-24, on Windows 11, with a fake Telegram | [Notifications](docs/notifications.md#what-has-been-checked) |
| Project template, command line | 2026-12-22 and 2026-12-24, on Windows 11 and Linux | [Getting started](docs/getting-started.md#what-has-been-checked) |
| The way of a Django project: database, address, notification, backup, restore | 2026-12-24, on Windows 11 and Linux, with a fake Telegram | [Getting started](docs/getting-started.md#what-has-been-checked) |
| Plugin | 2026-12-22, on Windows 11 and Linux, with a stand-in for the model | [Plugin](docs/plugin.md#what-has-been-checked) |
| Auditors, statistics | their tests on made-up data | [Auditors](docs/auditors.md#what-has-been-checked), [Statistics](docs/seo.md#what-has-been-checked) |

**Not checked:** a real VPS, Cloudflare, Telegram, Google and a cloud for backups; the commands with the GitHub address against GitHub itself, and
its workflows; macOS and ARM; starting a project, the auditors and the plugin with a live model; agents other than Claude Code. No lawyer has
reviewed the templates of documents about personal data.

## Container UIDs («UID контейнерів»)

Each project's container runs as its own user, and the UID must be unique within your stack. Keep the list here, in your
clone: take the largest number plus one, give it to `init` as `--uid` and add a row. The agent looks for this table by its Ukrainian name when it
creates a project, so keep the name in the heading.

| UID | Користувач (user) | Проєкт (project) |
|-----|-------------------|------------------|
| 10001 | `service_bot` | `bots/service_bot`, a part of the stack |
| 10002 | `api` | `api`, a part of the stack |
| 10005 | `demo_app` | `sites/demo_app`, the sample from the commands above |

## Documents

- [What goes where](docs/directories.md): the directories of the stack
- [Server](docs/server.md): from a clean VPS to a working site, databases, https
- [Backup and restore](docs/backup.md): the key, a copy outside the server, how to put it back
- [Notifications](docs/notifications.md): your bot in Telegram, how to send to it, the monitor of services
- [How the stack is protected](docs/security.md): the server, encryption, Cloudflare, YubiKey, the limits of the agents, and what the stack does not do
- [What it is built for](docs/built-for.md): Cloudflare, SSH keys, mail, Claude Code, and what to use instead
- [Getting started](docs/getting-started.md): a project from the first command to its address, updating shared rules
- [One cycle in detail](docs/example-cycle.md): an item from the queue to the commit
- [Skeleton map](docs/skeleton-map.md): what each file is for, with a glossary of the Ukrainian words
- [Auditors](docs/auditors.md): when to call which one and where the report is
- [Claude Code plugin](docs/plugin.md): what it brings, how to install and update it
- [Search Console, GA4 and page speed](docs/seo.md): how to connect them and what they show
- [Personal data](docs/personal-data.md): controller or processor, templates of documents, a request, a breach
- [Contributing](CONTRIBUTING.md), [Security](SECURITY.md), [Changelog](CHANGELOG.md)

## License

[MIT](LICENSE)
