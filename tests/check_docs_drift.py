"""docs_drift (сканер розбіжностей документи ↔ код ↔ GitHub ↔ прод) на фікстурах — без сервера, Docker і мережі.

- вивід сервера: правки повз git 🔴, коміти лише на проді 🔴, відставання від origin 🟡, образ старший за код 🟡,
  неслідковані файли ℹ️; тека стека — з виводу скрипта;
- документи: «Кроки деплою» з комітом у HEAD на сервері, ✅-блок, `[~]` старше 3 днів, план із усіма `[x]` не в archive,
  вирішене питання у «Відкритих питаннях», заявлений коміт прод ≠ HEAD («на сервері `…`»);
- локальні репо: тимчасові git-репо (bare origin) — dirty, ahead, behind;
- скрипт збору лише читає: нема rm/mv/fetch/pull/checkout/build/restart і перенаправлень у файли;
- у звіті немає токенів і credentials з URL.

Запуск: python tests/check_docs_drift.py
"""

# ruff: noqa: E501 — довгі лише тексти звіту українською й рядки bash/шаблонів

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests/fixtures"
spec = importlib.util.spec_from_file_location("docs_drift", ROOT / "dev/tools/audit/docs_drift.py")
dd = importlib.util.module_from_spec(spec)
sys.modules["docs_drift"] = dd
spec.loader.exec_module(dd)

errors: list[str] = []


def expect(ok: bool, message: str) -> None:
    if not ok:
        errors.append(message)


def has(findings: list, level: str, project: str, *needles: str) -> bool:
    return any(f.level == level and f.project == project and all(n in f.what for n in needles) for f in findings)


# ---------------------------------------------------------------- прод (вивід скрипта)
vps = dd.parse_vps((FIX / "docs_drift_vps.txt").read_text(encoding="utf-8"))
expect(vps.ended and vps.host == "vps-test" and not vps.errors, f"розбір виводу із сервера: {vps.errors}")
pf = dd.vps_findings(vps)
INFO = vars(dd)["INFO"]  # `dd` з крапкою перевірка публікації читає як домен
expect(has(pf, dd.RED, "bots/foo_bot", "правки повз git", "app/main.py"), "нема 🔴 правок повз git")
expect(has(pf, dd.RED, "bots/news_bot", "1 комітів, яких нема в origin/main"), "нема 🔴 комітів лише на проді")
expect(has(pf, dd.YELLOW, "bots/foo_bot", "відстає від origin/main на 3"), "нема 🟡 behind")
expect(has(pf, INFO, "bots/foo_bot", "неслідкованих", ".env.pre-new05"), "нема ℹ️ неслідкованих")
expect(has(pf, dd.YELLOW, "bots/foo_bot", "`foo_bot`", "образ старший"), "нема 🟡 образ старший за код")
expect(not any("foo_db" in f.what or "foo_fresh" in f.what for f in pf), "образ із реєстру/свіжий не має потрапляти")
expect(has(pf, INFO, "stack", "`api`"), "для stack образ — лише ℹ️")
expect(not has(pf, dd.RED, "stack"), "stack без правок не має 🔴")

# ---------------------------------------------------------------- документи
root = FIX / "docs_drift_root"


def stub_age(path: Path, line: int) -> float | None:
    return 5.0 if "NEW-03" in path.read_text(encoding="utf-8").splitlines()[line - 1] else 1.0


names = ["stack", "bots/foo_bot"]
foo = dd.doc_findings("bots/foo_bot", root / "bots/foo_bot", vps, names, age_of=stub_age)
expect(
    has(foo, dd.YELLOW, "bots/foo_bot", "Крок A", "`c0ffee2`", "уже в HEAD"), "нема 🟡 «Кроки деплою» з комітом у HEAD"
)
expect(not any("Крок B" in f.what for f in foo), "крок із комітом не на сервері не має флагуватись")
expect(has(foo, dd.YELLOW, "bots/foo_bot", "Крок C", "позначено ✅"), "нема 🟡 ✅-блоку в «Кроках деплою»")
expect(has(foo, dd.YELLOW, "bots/foo_bot", "NEW-03", "`[~]` висить 5"), "нема 🟡 `[~]` > 3 днів")
expect(not any("NEW-04" in f.what for f in foo), "свіже `[~]` не має флагуватись")
expect(has(foo, dd.YELLOW, "bots/foo_bot", "вирішене питання", "2026-12-10"), "нема 🟡 вирішеного питання")
expect(not any("Питання 2" in f.what for f in foo), "відкрите питання не має флагуватись")
expect(has(foo, dd.YELLOW, "bots/foo_bot", "ПЛАН_0001", "усі 1 пунктів"), "нема 🟡 плану з усіма [x]")

stack = dd.doc_findings("stack", root, vps, names, age_of=stub_age)
expect(has(stack, dd.YELLOW, "stack", "ПЛАН_0001", "усі 2 пунктів"), "stack: план 0001 усі [x]")
expect(not any("ПЛАН_2" in f.what and "усі" in f.what for f in stack), "stack: план 0002 ще не закритий")
expect(has(stack, INFO, "stack", "ПЛАН_9_orphan.md", "нема блоку"), "stack: план без блоку")
expect(
    has(stack, dd.YELLOW, "stack", "на сервері `1a2b3c4`", "bots/foo_bot", "+2 комітів"),
    "нема 🟡 «на сервері X», а там уже Y (застарілий коміт)",
)
expect(has(stack, INFO, "stack", "питання/рішення з датою"), "нема ℹ️ питання з датою на ручний розбір")
expect(has(stack, dd.YELLOW, "stack", "Крок: foo_bot", "`0123456`"), "stack: крок-абзац `**…**` із комітом у HEAD")

# без сервера документи теж розбираються (без перевірок за комітами)
no_vps = dd.doc_findings("bots/foo_bot", root / "bots/foo_bot", None, names, age_of=stub_age)
expect(
    not any("уже в HEAD" in f.what for f in no_vps) and any("Крок C" in f.what for f in no_vps),
    "без сервера: лише ✅ і дати",
)

# ---------------------------------------------------------------- render і маскування
report = dd.render(pf + foo + stack, "2026-12-17", "vps-test", prod=True)
expect(report.startswith("# Звірка") and "🔴" in report and "🟡" in report and "ℹ️" in report, "render без рівнів")
expect("| Проєкт | Що не так | Що зробити |" in report, "render без таблиці")
dirty = dd.mask(
    "origin https://user:"
    + "s3cret"
    + "@github.com/x/y.git ghp_"
    + "abcdefghijklmnop1234 TOKEN=abc123 sk-"
    + "abcdefghijklmnopqrstu"
)
expect(
    "s3cret" not in dirty and "ghp_abc" not in dirty and "abc123" not in dirty and "sk-abcdef" not in dirty,
    f"маскування: {dirty}",
)

# ---------------------------------------------------------------- скрипт збору лише читає
script = dd.build_script()
body = [ln for ln in script.splitlines() if not ln.lstrip().startswith("#")]
code = re.sub(r"2?>\s*/dev/null|<<<|/\^    build:/", "", "\n".join(body))  # `build:` — шаблон awk, не команда
bad = re.findall(
    r"\b(?:rm|mv|cp|fetch|pull|checkout|reset|restart|stop|kill|exec|run|build|tee|chmod|chown|ssh|curl)\b", code
)
expect(not bad, f"скрипт збору має не лише читання: {bad}")
expect(not re.search(r">>?\s*[^\s&]", code), "скрипт збору перенаправляє вивід у файл")
expect(
    "GIT_OPTIONAL_LOCKS=0" in script and "origin/main" in script and "remote" not in code,
    "скрипт: без блокувань і без remote",
)
expect("S='/srv/x'" in dd.build_script("/srv/x"), "--stack не діє")
expect("END" in script and "{{" in script and "__NON_CODE__" not in script, "скрипт зібрано некоректно")

# ---------------------------------------------------------------- локальні репо (тимчасові git)


def run(cwd: Path, *args: str) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, env=env)  # noqa: S603, S607


with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    origin = base / "origin.git"
    origin.mkdir()
    run(origin, "init", "--bare", "-b", "main")
    repo = base / "stack" / "bots" / "bar_bot"
    repo.parent.mkdir(parents=True)
    run(repo.parent, "clone", str(origin), "bar_bot")
    (repo / "a.txt").write_text("1", encoding="utf-8")
    run(repo, "add", "a.txt")
    run(repo, "commit", "-m", "one")
    run(repo, "branch", "-M", "main")
    run(repo, "push", "-u", "origin", "main")
    other = base / "other"
    run(base, "clone", str(origin), "other")
    (other / "b.txt").write_text("2", encoding="utf-8")
    run(other, "add", "b.txt")
    run(other, "commit", "-m", "remote")
    run(other, "push", "origin", "main")
    (repo / "c.txt").write_text("3", encoding="utf-8")
    run(repo, "add", "c.txt")
    run(repo, "commit", "-m", "local")
    (repo / "a.txt").write_text("changed", encoding="utf-8")
    (repo / "new.txt").write_text("new", encoding="utf-8")
    found = dd.discover(base / "stack")
    expect([n for n, _ in found] == ["bots/bar_bot"], f"discover: {found}")
    nf = dd.local_findings("bots/bar_bot", repo, fetch=False)
    expect(not has(nf, dd.YELLOW, "bots/bar_bot", "відстає"), "без fetch behind не видно")
    lf = dd.local_findings("bots/bar_bot", repo, fetch=True)
    expect(
        has(lf, dd.YELLOW, "bots/bar_bot", "1 змінених і 1 нових", "a.txt"), f"нема 🟡 dirty: {[f.what for f in lf]}"
    )
    expect(has(lf, dd.YELLOW, "bots/bar_bot", "1 комітів без push"), "нема 🟡 ahead")
    expect(has(lf, dd.YELLOW, "bots/bar_bot", "відстає", "на 1 комітів"), "нема 🟡 behind після fetch")
    expect(not any(f.level == INFO and "fetch" in f.what for f in lf), "fetch не мав падати")

# ---------------------------------------------------------------- «Прод ≠ git»

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    docs_rec = root / "bots" / "rec_bot" / "dev" / "docs"
    docs_rec.mkdir(parents=True)
    (docs_rec / "BACKLOG.md").write_text(
        "# B\n\n## Прод ≠ git\n\n<!-- дата — що — де — чому — як повернути -->\n\n"
        "- 2026-12-17 — прод на deploy-гілці — сервер — свідомо — `git checkout main`\n\n## Кроки деплою\n\nНемає.\n",
        encoding="utf-8",
    )
    docs_none = root / "bots" / "none_bot" / "dev" / "docs"
    docs_none.mkdir(parents=True)
    (docs_none / "BACKLOG.md").write_text(
        "# B\n\n## Прод ≠ git\n\n<!-- підказка -->\n\nНемає.\n\n## Кроки деплою\n\n- запис поза розділом\n",
        encoding="utf-8",
    )
    expect(bool(dd.prod_git_records(docs_rec.parents[1])), "запис «Прод ≠ git» не прочитано")
    expect(
        not dd.prod_git_records(docs_none.parents[1]), "порожній розділ (підказка, «Немає») не має рахуватись записом"
    )
    red = [
        dd.Finding(dd.RED, "bots/rec_bot", "прод: 2 комітів, яких нема в origin/main", "x"),
        dd.Finding(dd.RED, "bots/none_bot", "прод: 2 комітів, яких нема в origin/main", "x"),
        dd.Finding(dd.RED, "bots/rec_bot", "інше 🔴 не про прод", "x"),
    ]
    out = dd.downgrade_recorded(red, {"bots/rec_bot"})
    expect(has(out, INFO, "bots/rec_bot", "Прод ≠ git"), "із записом має бути ℹ️, не сховано")
    expect(has(out, dd.RED, "bots/none_bot", "комітів"), "без запису лишається 🔴")
    expect(has(out, dd.RED, "bots/rec_bot", "інше"), "🔴 не про прод не знижується")

if errors:
    print("FAIL")
    for e in errors:
        print(" -", e)
    sys.exit(1)
print("OK: docs_drift — прод, документи, локальні репо, маскування, скрипт лише читає")
