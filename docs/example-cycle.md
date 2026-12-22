# One cycle in detail

English | [Українська](example-cycle.uk.md)

One plan item from the queue to the commit, including a failed first attempt. The run is real: it was done in
`sites/demo_app` from the [quick start](../README.md#quick-start) and went the same way on Linux and Windows. A script went
through the steps, not a model, so the example shows how the parts work together, not how well an agent writes code.

## 1. The item is in the plan and in the queue

The plan is the file `dev/docs/ПЛАН_0001_вітання.md` ("plan 0001, greeting"). Its item has the heading
`## NEW-01. Функція вітання` ("a greeting function") and four parts:

| Part | Meaning |
|------|---------|
| Проблема | the problem: what is wrong or missing |
| Задача | the task: what to do |
| Файли | the files the item reads and changes |
| Критерій готовності | how to tell that it is done |

The queue, `dev/docs/BACKLOG.md`, has a line for the same item:

```text
- [ ] NEW-01. Функція вітання
```

`python tests/check_docs_process.py` compares the plan with the queue and now reports `пунктів у черзі — 1`: one item in the
queue.

## 2. The work

The item is marked `[~]`, in progress, in both files. Then come `greeting.py` with the function `greet(name)` and
`tests/test_greeting.py` with two cases: an ordinary name, and an empty name that must raise `ValueError`.

## 3. Closing the item

```bash
python dev/tools/finish_item.py NEW-01 --title "функція вітання" --changed "greet(name) у greeting.py." \
  --checks "tests/test_greeting.py." --risk "немає" --deploy "не потрібен" \
  --message "ПЛАН_0001 NEW-01: функція вітання" --check "python -m pytest -q tests/test_greeting.py"
```

| Option | What goes there |
|--------|-----------------|
| `--title`, `--changed`, `--checks`, `--risk` | text for the log entry: title, what changed, which checks, what risk remains |
| `--deploy` | required, in Ukrainian: `не потрібен` (not needed), `чекає` (waiting) or `виконано <РРРР-ММ-ДД>, <коміт>` (done, with the date and commit) |
| `--message` | the commit message |
| `--check` | the command that must pass; can be given several times |

### First attempt: the check fails

The function does not handle an empty name yet:

```text
FAIL NEW-01: стан-файли й коміт не чіпано (1 збій(ів))
  - перевірка `python -m pytest -q tests/test_greeting.py` (код 1)
    ...
    E       Failed: DID NOT RAISE ValueError
```

The first line says: state files and commit untouched, one failure. The item stays in progress, there is no commit, and the
exit code is 1.

### Second attempt: closed

After the fix, the same command prints:

```text
OK NEW-01: закрито
  ruff: 2 файл(ів) чисто
  ok: python -m pytest -q tests/test_greeting.py
  [x] у ПЛАН_0001_вітання.md і BACKLOG, запис у PROGRESS
  коміт 984460f (5 файл(ів)), без push
```

Line by line: the item is closed; Ruff found nothing in two files; the check passed; the item is marked `[x]` in the plan and
in the queue, and the log has an entry; there is a commit of five files, not pushed.

## With an agent

Steps 2 and 3 are Claude Code's work. It takes the item on "візьми наступний пункт" ("take the next item") or from `/loop`.
You read the result and decide whether to push.
