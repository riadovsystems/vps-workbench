# Skeleton map

English | [Українська](skeleton-map.uk.md)

The files listed here are in Ukrainian. This page says in English what each one is for and which words the scripts look for.

## In the stack: `dev/PROJECT_TEMPLATE/`

| File | What it is for |
|------|----------------|
| `NEW_START.md` | Instructions for the agent: from a free description to a new project with passing checks |
| `README.md` | The template in detail: manual setup, checklist, updating shared rules |
| `STACKS.md` | Five stacks: when to choose each, how to check it, known pitfalls |
| `skeleton/` | The root of a new project, copied as a whole |
| `stacks/django/`, `stacks/api-spa/` | Overlays with starter code for `init --stack`; each has a `README.md` about it |
| `sync_skeleton.py` | Shows how projects differ from the shared rules; with `--write`, updates them |
| `sync_projects.example.json` | An example of `sync_projects.json`, the list of your projects |

The stack itself works by the same rules: `CLAUDE.md`, `dev/docs/` and `dev/tools/` in its root are described below, under "In a
project". What the other directories are for: [What goes where](directories.md).

## In a project

### Work files

| File | What it is for |
|------|----------------|
| `CLAUDE.md` | Where Claude Code starts: what to read, the `/loop` prompt, notes about this project |
| `dev/docs/WORKFLOW.md` | The main rules: the work cycle, statuses, project profile, checks, what is forbidden |
| `dev/docs/BACKLOG.md` | The queue: all items of the active plan with their status, open questions, deployment steps |
| `dev/docs/PROGRESS.md` | The log of recent changes, 5 to 10 entries |
| `dev/docs/DECISIONS.md` | Decisions that are expensive to change, with the reasons and rejected options |
| `dev/docs/ПЛАН_*.md` | The active plan; there is one at most |
| `dev/docs/README.md` | A map of `dev/docs/` |
| `dev/docs/archive/` | Finished plans, old log entries, deployment history |

### Instructions for particular tasks

| File | When it is read |
|------|-----------------|
| `dev/docs/NEW_PLAN.md` | Turning a rough list into a plan |
| `dev/docs/NEW_UI.md` | Interface review or redesign, or a design based on another site; Figma is optional |
| `dev/docs/rules/ORCHESTRATOR.md` | `/loop`, parallel work in branches, which model takes which item, finishing a plan |
| `dev/docs/rules/BUGFIX.md` | Fixing a defect, or concluding that there is none |
| `dev/docs/rules/DEPS.md` | Adding or updating a dependency or a base Docker image |
| `dev/docs/rules/UI.md` | Changing texts, interface, languages, themes or widths |
| `dev/docs/rules/PRIVACY.md` | Commands of a bot, data about people, terms and policy, how long to keep things |
| `dev/docs/PRIVACY_STANDARD.md`, `privacy_standard.json` | The rules on privacy in full, for people and for the check |
| `dev/docs/PRIVACY_REQUESTS.md` | Yours to fill in: what data the project has and how it answers a request about it |
| `dev/docs/templates/` | Templates of a plan and of a queue block: copy them, do not edit them |

### Tools and agents

| File | What it does |
|------|--------------|
| `dev/tools/finish_item.py` | Closes an item: Ruff, checks, statuses, log entry, commit without a push |
| `dev/tools/run_tests.py` | Runs tests: `--changed` for changed files, `--fast` for all but the slow ones, `--all` for everything |
| `dev/tools/gen_map.py` | Writes a map of the project to `dev/docs/MAP.md` |
| `dev/tools/ui_check.py` | Looks for layout defects in Chromium and reports them as text, without screenshots |
| `dev/tools/clean_shots.py` | Cleans up old screenshots; deletes only with `--apply` |
| `dev/tools/claude_setup/statusline.py` | A Claude Code status line with the context size |
| `tests/check_docs_process.py` | Compares the plan with the queue and catches manual edits of shared rules |
| `dev/docs/privacy_kit.py` | Code to copy into the project: find, export and erase the data of a person, the journal of deletions, mailings |
| `tests/check_privacy_standard.py`, `tests/privacy_adapter.py` | Compare the project with the rules on privacy; the adapter tells the check where to look, you write it |
| `tests/check_privacy_broadcast.py` | Checks the mailing code from `privacy_kit.py` |
| `tests/check_*.py`, the other five | Check the tools listed above, except the status line |
| `.claude/agents/executor.md` | An agent that does exactly one plan item |
| `.claude/agents/texts.md` | An agent for texts to be published; set to the Opus model with high effort |

`docker/` has a `Dockerfile` and a `docker-compose.yml` to adapt, and `pyproject.toml` holds the Ruff settings.

## Statuses

| Mark | Meaning |
|------|---------|
| `[ ]` | not started |
| `[~]` | in progress |
| `[x]` | done and checked |
| `[!]` | blocked by a question to you |

A closed item stays in the queue with `[x]` until the whole plan goes to the archive.

## Words that must stay in Ukrainian

The scripts look for these words. If you translate or rename them, the checks stop working.

| In the files | Meaning | Where |
|--------------|---------|-------|
| `ПЛАН_0001_...md` | "plan 0001"; the start of a plan's file name | `dev/docs/` |
| `Файли` | files | `NEW_PLAN.md` and the plan template |
| `Статуси пунктів` | item statuses | `WORKFLOW.md` |
| `Профіль проєкту` | project profile | `WORKFLOW.md` |
| `Тип`, `Стек`, `Мови інтерфейсу`, `Теми` | type, stack, interface languages, themes | the profile |
| `Ширини для перевірки UI`, `Демо-дані для перевірки UI`, `Знімки UI` | widths for the layout check, demo data for it, screenshots | the profile |
| `Приватність`, `Префікс змінних` | privacy, prefix of variables | the profile |
| `не потрібен`, `чекає`, `виконано` | not needed, waiting, done | `--deploy` of `finish_item.py` |

Do not change the lines `<!-- SKELETON:BEGIN ... -->` and `<!-- SKELETON:END ... -->` either: they mark the shared text.
