# Getting started

English | [Українська](getting-started.uk.md)

The commands are in the [README](../README.md#quick-start). This page explains what they do and what comes next.

## What the commands do

**Preparation.** `requirements-dev.txt` installs two packages, `pytest` and `ruff`.

**Step 1, copying the skeleton.** `skeleton/` is a ready project root. Six files in it are stored without the leading dot,
because a real `.gitignore` inside `dev/` would act on the stack repository itself. The loop puts the dots back.

**Step 2, placeholders.** The commands replace these:

| Placeholder | Meaning | In the quick start |
|-------------|---------|--------------------|
| `<project>` | technical name: directory, containers, user | `demo_app` |
| `<PROJECT>` | the same name in capitals, the prefix of environment variables | `DEMO_APP` |
| `<Назва>` | public name that users see | `Demo` |
| `<uid>` | UID of the container user, unique within your stack | `10005` |
| `РРРР-ММ-ДД` | a date (the Ukrainian for YYYY-MM-DD) | today |

For your own project, change `demo_app`, `DEMO_APP`, `Demo` and `10005` in the commands. Use lowercase Latin letters, digits
and `_` in the technical name. The second `sed` puts a dash into every empty field of the project profile; a dash means
"does not apply".

**Step 3, shared rules.** Step 2 also changes text inside the shared rules, where `РРРР-ММ-ДД` and `<...>` are part of the
rule itself. `sync_skeleton.py --write` puts that text back and saves the hashes in `dev/docs/.skeleton.sha256`. So the
order matters: first the placeholders, then the shared rules. Placeholders that remain in the shared rules after step 3 are
normal.

`sync_projects.json` is the list of projects that receive the shared rules. The `echo` command overwrites it, so for a
second project add a line to `projects` by hand instead.

**Step 4, checks.** `check_docs_process.py` checks the process files. `run_tests.py --all` runs all six checks of the project;
it took 29 seconds on Linux and 53 seconds on Windows. The check of `ui_check.py` reports SKIP if Playwright with Chromium is
not installed.

## What to fill in next

1. **Project profile** in `dev/docs/WORKFLOW.md`, section «Профіль проєкту»: type, stack, interface languages, themes,
   screen widths, demo data, screenshots. The shared rules read these values. Leave a dash where something does not apply,
   and do not rename the keys: `check_docs_process.py` looks for them.
2. **Project rules** in the same file, section «Правила проєкту»: extra checks, limits that are easy to break by accident,
   outside contracts.
3. **`README.md`** of the project: what it is, how to run it.
4. **`.env.example`**: the variables your project really uses.
5. **UID**: add a row to the table in the [README](../README.md) of your clone.

In your clone, commit the UID row and `sync_projects.json` separately: the project is a repository of its own.

Do not edit the text between the `<!-- SKELETON:BEGIN ... -->` and `<!-- SKELETON:END ... -->` markers inside a project. It is
shared, and `check_docs_process.py` fails if it was changed by hand.

## The first plan

Give Claude Code a rough list of what you want:

```text
Прочитай `dev/docs/NEW_PLAN.md` і зроби план із цього списку:
...
```

In English: "Read `NEW_PLAN.md` and make a plan from this list". By that instruction the agent creates a plan file with items
`NEW-01`, `NEW-02` and so on, and adds them to the queue. Then you can go in two ways:

- **One item at a time.** Ask for the next item, "візьми наступний пункт". The agent does one item and stops. Start the next
  one in a new session.
- **`/loop`.** The prompt is ready at the end of every plan and in the project's `CLAUDE.md`. The main session hands each item
  to a separate agent with a fresh context and moves on until the plan is finished, something blocks it, or your confirmation
  is needed. The rules expect the main session to run on Opus: run `/model opus` first, otherwise the agent is told to remind
  you and stop.

What closing an item looks like: [One cycle in detail](example-cycle.md).

## Adding an overlay

An overlay is a set of files that goes on top of the skeleton and brings minimal working code:

- `dev/PROJECT_TEMPLATE/stacks/django/`: Django, templates, htmx;
- `dev/PROJECT_TEMPLATE/stacks/api-spa/`: FastAPI, Vite, Vue 3, TypeScript.

The steps are in each overlay's `README.md` (in Ukrainian). When to choose which stack is in
`dev/PROJECT_TEMPLATE/STACKS.md`.

To look at a finished sample first, deploy one into an empty directory. For Django:

```bash
python -m pip install -r dev/PROJECT_TEMPLATE/stacks/django/requirements/development.txt
python tests/check_deploy.py --stack django --keep DIR
```

Replace `DIR` with your path. The script creates a small copy of the stack there with the project `sites/demo_app` and runs
its checks. For the other overlay, use `api-spa` instead of `django` in both commands.

## Changing a rule in all projects

1. Change the rule in `dev/PROJECT_TEMPLATE/skeleton/`, not in a project.
2. See the difference. Nothing is written yet:

   ```bash
   python dev/PROJECT_TEMPLATE/sync_skeleton.py
   ```

3. Write it to every project listed in `sync_projects.json`:

   ```bash
   python dev/PROJECT_TEMPLATE/sync_skeleton.py --write
   ```

4. Run `python tests/check_docs_process.py` in each project and commit there. The script does not commit or push.

## Optional helpers for Claude Code

Neither is switched on by default.

- **Status line** (`dev/tools/claude_setup/statusline.py` in a project) shows how large the session's context is. How to
  install it is written at the top of the script.
- **Context guard** (`dev/tools/claude_setup/context_guard.py` in the stack) warns before an expensive turn: when the context
  is over 300,000 tokens, or after a pause of more than 60 minutes with a context over 100,000. Sending the message again lets
  it through. It is a `UserPromptSubmit` hook; how to add hooks is in the
  [Claude Code documentation](https://code.claude.com/docs/en/hooks.md).

## Checking the stack itself

```bash
python tests/check_deploy.py
python -m pip install -r dev/PROJECT_TEMPLATE/stacks/django/requirements/development.txt
python tests/check_deploy.py --stack django
```

The script deploys a sample project into a temporary directory and runs its checks. `--stack api-spa` works the same way with
its own `requirements/development.txt`.

## If a check fails

| Message | What it means |
|---------|---------------|
| `у профілі проєкту не заповнено «...»` | A profile field is still `...`. Fill it in or put a dash. |
| `спільне змінено в обхід розкладки` | Shared text was edited inside the project. Make the change in the skeleton and run `sync_skeleton.py --write`. |
| `дрейф не перевірявся` | Not a failure, but the shared rules were not compared: `sync_skeleton.py --write` has not been run for this project. Check that it is listed in `sync_projects.json`. |
| `статуси розійшлись` | The item has different statuses in the plan and in the queue. Make them the same. |
