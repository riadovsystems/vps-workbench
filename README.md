# vps-workbench

English | [Українська](README.uk.md)

A project template and a set of working rules for building projects with Claude Code one plan item at a time. The plan
lives in a file, each item is done in a fresh context, checked, logged and committed. Pushing, deploying and deleting
stay with you.

> **Before you start:** the rules, templates, script messages and code comments are in Ukrainian, and the scripts look
> for Ukrainian headings and words in the files. If you do not read Ukrainian, working with the files will be
> inconvenient. The [skeleton map](docs/skeleton-map.md) explains in English what each file is for and which words must
> stay as they are.

## What it is

There are two ways to use it:

- **One command, no clone.** `init` creates a project in any directory, and `sync` later brings it the shared rules of a
  newer version. This is the [quick start](#quick-start).
- **A clone, for several projects.** You keep a clone of this repository, called "the stack", and create the projects inside
  it. There you can change the shared rules for all of them, use the overlays and let Claude Code set a project up.

```text
vps-workbench/             your clone, "the stack"; on a server usually /opt/stack
  sites/<name>/           your projects: sites, web apps, APIs
  bots/<name>/            your projects: bots; service_bot, which writes to you, is a part of the stack
  libs/<name>/            your libraries for several projects
  api/                    the internal API of the stack
  docker/                 settings of the shared services
  scripts/                commands for the server
  backups/                backup scripts; the copies stay out of git
  data/  logs/            what the services write; stays out of git
  frozen/                 projects you have stopped
  tests/                  checks of the stack
  dev/PROJECT_TEMPLATE/   the template: skeleton, overlays, the script that updates shared rules
  dev/docs/               the queue, plans, log and decisions of the stack itself
```

All the directories are there from the start, and each has a `README.md` that says what to put in it. The whole
picture: [What goes where](docs/directories.md).

Two things work already: [Search Console, GA4 and page speed](docs/seo.md) for your sites, with read-only access to Google, and five
[auditors](docs/auditors.md), agents that check the stack and its projects and only write a report.

The server is ready to start: Nginx, PostgreSQL and Redis, and if you want them, Apache with PHP, MySQL, admin panels, fail2ban and a
Cloudflare Tunnel. From a clean VPS to a working site: [Server](docs/server.md).

After you give it your public key, the server makes an encrypted copy of its databases, files and settings every night. One command
puts back one database or the whole server: [Backup and restore](docs/backup.md).

Errors of your services, results of backups and messages from Claude can come to your Telegram, through a bot of your own. A monitor
tells you when a service stops answering: [Notifications](docs/notifications.md).

For personal data there are templates: a register, an agreement with a client, a privacy policy, terms. They are drafts to show to a lawyer,
not legal advice. The page also says how to answer a person's request and what to do about a breach: [Personal data](docs/personal-data.md).

Every project is a git repository of its own; the stack ignores what is in `sites/`, `bots/` and `libs/`.

A new project starts with everything the agent needs to work step by step:

- **Rules and state files.** The work cycle, the queue, the log, the decisions and the plan template are Markdown files in
  the project. A new session reads them instead of relying on an old conversation.
- **One command to close an item.** `finish_item.py` runs Ruff and your checks, marks the item as done, writes the log
  entry and commits. If a check fails, it does not mark the item, write the log or commit.
- **Checks of the process itself.** `check_docs_process.py` fails when the plan and the queue disagree, or when someone
  edited the shared rules by hand.
- **Two Claude Code agents.** `executor` does exactly one plan item; `texts` writes texts for publication.
- **An optional Claude Code plugin.** It brings the same two agents, the auditors, a skill that starts a project and a hook that warns
  before an expensive turn. How to install it: [Claude Code plugin](docs/plugin.md).
- **Two overlays with starter code.** `django` (Django, templates, htmx) and `api-spa` (FastAPI, Vite, Vue 3, TypeScript).
- **Shared rules that can be updated.** `sync --check` shows how a project differs from the template, `sync --write` updates
  the shared part. It leaves the project's own part alone and does not overwrite your edits unless you tell it to. In a clone,
  `sync_skeleton.py` does the same for all your projects at once.

## Who it is for

A person who runs one or several projects with Claude Code and wants the same order of work in each of them.

## Requirements

- Python: checked with 3.12 and 3.15. The scripts use only the standard library; the checks need `ruff` and `pytest`.
- Git.
- [uv](https://docs.astral.sh/uv/) for the quick start. In a clone you can do without it.
- Claude Code for the agent's work. The scripts and checks run without it.
- Optional: Node 24 (the browser part of `api-spa`), Docker (the server, deployment), Playwright with Chromium (the layout check
  `ui_check.py`).

## Quick start

These commands create a project called `demo_app` in the current directory and run its checks. They take about two minutes.

```bash
uvx --from git+https://github.com/riadovsystems/vps-workbench vps-workbench init demo_app
cd demo_app
git add -A
git commit -m "Project from the template"
python -m pip install pytest ruff
python tests/check_docs_process.py
python dev/tools/run_tests.py --all
```

The last two commands should end with these lines:

```text
OK   check_docs_process: ... звірено з розкладкою — 31
OK тести (--all): 8 з 8
```

You now have a project with rules, an empty queue and passing checks. There is no application code in it yet: the skeleton
has none, and starter code comes only with the overlays.

What `init` does, how to add an overlay and what to fill in next: [Getting started](docs/getting-started.md).

### Update the shared rules

In the project, look at what has changed in the template since:

```bash
uvx --from git+https://github.com/riadovsystems/vps-workbench vps-workbench sync --check
```

If you agree, run the same command with `--write` instead of `--check`, then run the checks and commit.

### In a clone

```bash
git clone https://github.com/riadovsystems/vps-workbench
cd vps-workbench
python -m pip install -r requirements-dev.txt
python src/stack_cli/cli.py init sites/demo_app
```

The project uses the template of your clone, with your changes to the rules. The rest is the same as above, from `git add`.

### Or let Claude Code set it up

Open Claude Code in the root of your clone and describe what you want:

```text
Прочитай `dev/PROJECT_TEMPLATE/NEW_START.md` і створи проєкт: <що хочу>
```

In English: "Read `NEW_START.md` and create a project: <what I want>". By these instructions the agent suggests a stack,
asks about the choices that are expensive to change later, creates the project and gets its checks to pass. This is the
main way described in the template, but it has not yet been tried with a live model from this public repository.

## One cycle

This is a real run in `sites/demo_app`. A script went through the steps, not a model, so it shows how the parts work
together, not how well an agent writes code.

1. The plan `dev/docs/ПЛАН_0001_вітання.md` has an item `NEW-01`, "a greeting function". The same item is in the queue,
   `dev/docs/BACKLOG.md`.
2. The item is marked `[~]`, in progress. The function goes to `greeting.py`, its tests to `tests/test_greeting.py`.
3. One command closes the item:

```bash
python dev/tools/finish_item.py NEW-01 --title "функція вітання" --changed "greet(name) у greeting.py." \
  --checks "tests/test_greeting.py." --risk "немає" --deploy "не потрібен" \
  --message "ПЛАН_0001 NEW-01: функція вітання" --check "python -m pytest -q tests/test_greeting.py"
```

```text
OK NEW-01: закрито
  ruff: 2 файл(ів) чисто
  ok: python -m pytest -q tests/test_greeting.py
  [x] у ПЛАН_0001_вітання.md і BACKLOG, запис у PROGRESS
  коміт 984460f (5 файл(ів)), без push
```

The item is closed in the plan and in the queue, the log has a new entry, and the commit is made without a push.

In daily work Claude Code does steps 2 and 3. Ask it to take the next item ("візьми наступний пункт"), or start `/loop`
with the prompt from the project's `CLAUDE.md`, and it goes through the queue item by item.

The same run with a failed first attempt: [One cycle in detail](docs/example-cycle.md).

## What has been checked

Checked locally on a clean clone on 2026-12-22, before the first push. The steps are the same as in
`.github/workflows/ci.yml`.

| Step | Windows 11 | Linux (container) |
|------|------------|-------------------|
| Ruff on the whole repository: lint and format | OK (Python 3.15) | OK (3.12, 3.15) |
| A sample project from the skeleton: its 8 checks, Ruff | OK (3.15) | OK (3.12, 3.15) |
| A sample with `django`: the same, plus pytest, `manage.py check`, migrations, complete translations | OK (3.15) | OK (3.15) |
| A sample with `api-spa`: the same, plus pytest | OK (3.15) | OK (3.15) |
| The browser part of `api-spa`: ESLint, types, 3 tests, build | not run | OK (Node 24.22.3) |
| The command line from a wheel: `init`, the project's 8 checks, `sync` of an outdated and of an edited file | OK (3.15) | OK (3.12, 3.15) |
| The quick start, the update and the clone commands above, as written | OK (3.15, PowerShell) | OK (3.15) |
| Secret scan of the whole history, gitleaks 8.30.1 | OK | OK |

The three rows about a sample and the row about the command line were repeated on 2026-12-24, after the checks of privacy were added; that time
`django` on Linux only and `api-spa` on Windows only.

The repository was not on GitHub yet, so the commands with its address ran against a local git copy in its place.

For both overlays the Docker image builds and `docker compose config` passes.

The server was checked separately: [what has been checked](docs/server.md#what-has-been-checked). So were the notifications:
[what has been checked](docs/notifications.md#what-has-been-checked), and the backups: [what has been checked](docs/backup.md#what-has-been-checked).

The Claude Code plugin was checked separately: [what has been checked](docs/plugin.md#what-has-been-checked).

The checks were tested too: a broken rule in the skeleton makes `check_deploy.py` fail, and a token in a file deleted long
ago makes gitleaks fail.

**Not checked:**

- the templates of documents about personal data: no lawyer has reviewed them;
- the commands with the GitHub address against GitHub itself;
- the workflows on GitHub Actions: the checks, the weekly look at the dependencies and the release;
- macOS;
- Python 3.13 and 3.14;
- starting a project through `NEW_START.md` with a live model;
- installing the plugin from GitHub itself, and its agents and skill with a live model;
- running the containers of a sample project;
- the layout check in a clean environment: without Chromium its test reports SKIP;
- agents other than Claude Code.

## What you can change

- **How many agents run at once.** The default is at most two. It was chosen for the $100 Claude plan with two or three conversations open at a time.
  If you have a higher limit or a single conversation, raise it; if you hit the limit quickly, lower it. The rule is the paragraph «Ліміт» in
  `dev/docs/rules/ORCHESTRATOR.md`. Change it in the template of your clone (`dev/PROJECT_TEMPLATE/skeleton/`) and distribute it with `sync_skeleton.py`: the
  check treats an edit made directly in a project as an error.
- **`/loop` and parallel branches** are optional. You can do one item per conversation and close each one yourself.
- **The plugin** is optional: the rules and scripts work without it.

## Limits

- **A project needs the shared services.** Its `docker-compose.yml` expects the network `shared_net` with Postgres, Redis
  and Nginx, so start [the server](docs/server.md) first.
- **Five stacks are described, two have code.** `STACKS.md` also covers React, Telegram bots and static sites, but only as
  descriptions.
- **The rules are instructions, not a lock.** The agent is told not to push, deploy or delete production data without your
  confirmation. The skeleton does not set any Claude Code permissions that would enforce it.

## Other agents

Developed and tested with Claude Code. The rules, plans and scripts are plain Markdown and Python, so they should work with
other agents too, but this has not been tested.

- Rename `CLAUDE.md` to the file your agent reads, for example `AGENTS.md`.
- `sync_skeleton.py` and `check_docs_process.py` expect the name `CLAUDE.md`, so they need a change after the renaming. That
  change has not been tested either.
- Subagents, `/loop`, hooks, skills and plugins are for Claude Code only. This repository uses all of them.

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
- [Personal data](docs/personal-data.md): controller or processor, templates of documents, a request, a breach
- [What it is built for](docs/built-for.md): Cloudflare, SSH keys, mail, a laptop or a server, and what to use instead
- [Getting started](docs/getting-started.md): what the commands do, overlays, updating shared rules
- [One cycle in detail](docs/example-cycle.md)
- [Skeleton map](docs/skeleton-map.md): what each file is for, with a glossary of the Ukrainian words
- [Claude Code plugin](docs/plugin.md): what it brings, how to install and update it
- [Auditors](docs/auditors.md): when to call which one and where the report is
- [Contributing](CONTRIBUTING.md), [Security](SECURITY.md), [Changelog](CHANGELOG.md)

## License

[MIT](LICENSE)
