# Getting started

English | [Українська](getting-started.uk.md)

The commands are in the [README](../README.md#quick-start). This page explains what they do and what comes next.

## What the commands do

**`init demo_app`** creates the directory `demo_app` and does this:

1. Copies the skeleton. Six files in it are stored without the leading dot, because a real `.gitignore` inside `dev/` would act
   on the repository of the template itself; the project gets them with the dot.
2. Replaces the placeholders:

   | Placeholder | Meaning | Value |
   |-------------|---------|-------|
   | `<project>` | technical name: directory, containers, user | the name of the directory, `demo_app` |
   | `<PROJECT>` | the same name in capitals, the prefix of environment variables | `DEMO_APP` |
   | `<Назва>` | public name that users see | `--title "My shop"`; without it, the technical name |
   | `<uid>` | UID of the container user, unique on your server | `--uid 10006`; without it, `10005` |
   | `РРРР-ММ-ДД` | a date (the Ukrainian for YYYY-MM-DD) | today |

   The name of the directory must be lowercase Latin letters, digits and `_`, starting with a letter.
3. Puts a dash into every empty field of the project profile; a dash means "does not apply". Two fields stay `...`: «Приватність» (privacy)
   and «Префікс змінних» (prefix of variables). You answer those yourself.
4. Saves the hashes of the shared rules in `dev/docs/.skeleton.sha256`. By them the project knows whether someone edited the
   shared text. Placeholders inside the shared rules are part of their text and stay as they are.
5. Runs `git init`. The commit is yours.

In a clone, for a project in `sites/` or `bots/`, `init` takes the template from the clone and also adds the project to
`dev/PROJECT_TEMPLATE/sync_projects.json`, the list of projects that `sync_skeleton.py` updates.

**The checks.** `check_docs_process.py` checks the process files. `run_tests.py --all` runs all eight checks of the project; it
took from half a minute to a minute and a quarter. The check of `ui_check.py` reports SKIP if Playwright with Chromium is not
installed.

**Without uv** any tool that installs a Python package from git will do, for example
`python -m pip install git+https://github.com/riadovsystems/vps-workbench`. Then the command is just `vps-workbench init demo_app`.

## What to fill in next

1. **Project profile** in `dev/docs/WORKFLOW.md`, section «Профіль проєкту»: type, stack, interface languages, themes,
   screen widths, demo data, screenshots. The shared rules read these values. Leave a dash where something does not apply,
   and do not rename the keys: `check_docs_process.py` looks for them.
2. **Privacy.** In the profile, «Приватність» is one of `власний сервіс` (your own service), `система клієнта` (a client's system),
   `без даних людей` (no data about people), `сайт без акаунтів` (a site without accounts); «Префікс змінних» is for example `DEMO_APP`.
   Then fill in `dev/docs/PRIVACY_REQUESTS.md`: from that moment `check_privacy_standard.py` fails while something is missing. What the
   words "controller" and "processor" mean: [Personal data](personal-data.md).
3. **Project rules** in the same file, section «Правила проєкту»: extra checks, limits that are easy to break by accident,
   outside contracts.
4. **`README.md`** of the project: what it is, how to run it.
5. **`.env.example`**: the variables your project really uses.
6. **UID**, if you use a clone: add a row to the table in its [README](../README.md).

In your clone, commit the UID row and `sync_projects.json` separately: the project is a repository of its own.

Do not edit the text between the `<!-- SKELETON:BEGIN ... -->` and `<!-- SKELETON:END ... -->` markers inside a project. It is
shared, and `check_docs_process.py` fails if it was changed by hand.

## Updating a project

`sync` compares the shared rules of a project with the template: the text between the markers and the files that are shared as
a whole. Run it in the project or name its directory at the end of the command.

```bash
uvx --from git+https://github.com/riadovsystems/vps-workbench vps-workbench sync --check
uvx --from git+https://github.com/riadovsystems/vps-workbench vps-workbench sync --write
```

- `--check` prints the differences and writes nothing. The exit code is 1 if there are any, so it also works in CI.
- `--write` updates the shared rules and the hashes. Everything outside the markers, your code and your state files stay as they
  are. Run the project's checks afterwards and commit; `sync` does neither.
- If you edited the shared text, `--write` names the place and writes nothing at all. Move your rule to «Правила проєкту» in
  `dev/docs/WORKFLOW.md`, or add `--force` to overwrite the edit.
- The address above means the latest commit. To stay on a release, add its tag from the releases page after an `@`. If the
  package is installed with `pip`, install it again with `--force-reinstall` to get a newer template.
- For a project in `sites/` or `bots/` of a clone, the template of that clone is used: update the clone first.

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

`init` does not add an overlay. Create the project in your clone, then follow the overlay's `README.md` (in Ukrainian); copying
the skeleton, which it starts with, is already done. The overlay's files have the same placeholders: give them the same values.
When to choose which stack is in `dev/PROJECT_TEMPLATE/STACKS.md`.

To look at a finished sample first, deploy one into an empty directory. For Django:

```bash
python -m pip install -r dev/PROJECT_TEMPLATE/stacks/django/requirements/development.txt
python tests/check_deploy.py --stack django --keep DIR
```

Replace `DIR` with your path. The script creates a small copy of the stack there with the project `sites/demo_app` and runs
its checks. For the other overlay, use `api-spa` instead of `django` in both commands.

## Changing a rule in all projects of a clone

1. Change the rule in `dev/PROJECT_TEMPLATE/skeleton/`, not in a project.
2. See the difference. Nothing is written yet:

   ```bash
   python dev/PROJECT_TEMPLATE/sync_skeleton.py
   ```

3. Write it to the root of the stack and to every project listed in `sync_projects.json`. Unlike `sync`, this script overwrites manual edits of the shared
   text; step 2 names them at the end:

   ```bash
   python dev/PROJECT_TEMPLATE/sync_skeleton.py --write
   ```

4. Run `python tests/check_docs_process.py` in the root and in each project, and commit there. The script does not commit or push.

## Optional helpers for Claude Code

Neither is switched on by default.

- **Status line** (`dev/tools/claude_setup/statusline.py` in a project) shows how large the session's context is. How to
  install it is written at the top of the script.
- **Context guard** (`dev/tools/claude_setup/context_guard.py` in the stack) warns before an expensive turn: when the context
  is over 300,000 tokens, or after a pause of more than 60 minutes with a context over 100,000. Sending the message again lets
  it through. It is a `UserPromptSubmit` hook, and the [Claude Code plugin](plugin.md) switches it on.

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
| `спільне змінено в обхід розкладки` | Shared text was edited inside the project. Move the change to «Правила проєкту», then run `sync --write --force`. In a clone you can change the skeleton instead. |
| `дрейф не перевірявся` | Not a failure, but the shared rules were not compared: `dev/docs/.skeleton.sha256` is missing. Look at `sync --check`, then run `sync --write --force`. |
| `статуси розійшлись` | The item has different statuses in the plan and in the queue. Make them the same. |
