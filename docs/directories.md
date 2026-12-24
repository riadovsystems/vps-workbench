# What goes where

English | [Українська](directories.uk.md)

The root of the repository has the same directories as the working server. All of them are there from the start, even the empty
ones, and each has a `README.md` with an example.

## Where to put it

| You have | Directory | In git of the stack |
|----------|-----------|---------------------|
| a site, a web app or an API of a product | `sites/` | no, it has its own repository |
| a bot | `bots/` | no, it has its own repository |
| a library for several projects | `libs/` | no, it has its own repository |
| the internal API of the stack, for example for notifications | `api/` | yes |
| settings of shared services: Nginx, databases, Redis | `docker/` | yes, without `.env` |
| a command to run on the server | `scripts/` | yes |
| scripts that make backups | `backups/` | yes |
| the backups themselves | `backups/` | no |
| database files, uploads, certificates | `data/` | no |
| logs | `logs/` | no |
| a project you have stopped but may need again | `frozen/` | the description and the checksum, not the archive |
| a check of the stack itself | `tests/` | yes |
| a development tool, a plan, a decision, a shared rule | `dev/` | yes |

"No" means that `.gitignore` hides it: you will not commit it by accident, and a clone will not contain it. Such things need a
[backup](backup.md) or a remote repository of their own.

Four more directories belong to the workbench itself: `docs/` (these pages), `src/` (the command line), `skills/` and `hooks/` (the
Claude Code plugin). You need them only to change it.

## Secrets

Passwords and tokens go only to `.env` files. Git ignores `.env` in every directory; `.env.example`, without values, is
committed.

## Where the stack lives

The usual place on a server is `/opt/stack`:

```bash
git clone https://github.com/riadovsystems/vps-workbench /opt/stack
```

Another directory or a laptop works too. The scripts find the root from their own location. The Compose files of projects take it
from the variable `STACK_ROOT` and use `/opt/stack` if it is not set:

```bash
STACK_ROOT="$PWD" docker compose -f sites/my_shop/docker/docker-compose.yml up -d
```

In PowerShell set it first: `$env:STACK_ROOT = "$PWD"`.

## The working documents of the stack

`CLAUDE.md` in the root and `dev/docs/` are for work on the server itself: its queue, plans, log and decisions. They start empty
and are yours to fill in. Every project has the same set of its own. `dev/docs/legal/` has
[templates of documents about personal data](personal-data.md); git does not see the filled-in copies, `dev/docs/legal/own/`.

The shared rules in them come from the template, `dev/PROJECT_TEMPLATE/skeleton/`. Change a rule there, then distribute it to
the root and to all your projects at once:

```bash
python dev/PROJECT_TEMPLATE/sync_skeleton.py --write
```

To update only the root, add `--project stack`. What concerns only your server goes to «Специфіка проєкту» in
`dev/docs/WORKFLOW.md`: the script leaves that section alone.

## Keeping a project in the repository of the stack

Usually a project has its own repository. If a small service belongs to the server itself, open it in `.gitignore`, right under
`!/bots/README.md`:

```text
!/bots/my_bot/
```

The service bot of the stack, `bots/service_bot/`, is kept this way. The `.env` of such a project stays ignored. For `sites/` and `libs/` it works the same way.

## If something is missing from `git status`

Ask git which rule hides the file:

```bash
git check-ignore -v sites/my_shop
```
