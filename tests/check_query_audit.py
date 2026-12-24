"""Статичний скан запитів `dev/tools/audit/query_audit.py`.

Фікстури `tests/fixtures/query_audit/`:
- `bad_*.py` — кожен рядок із міткою `# expect: <правило>` скан має зловити рівно цим правилом, а рядки без мітки —
  не чіпати; кожне правило скану має хоча б один такий приклад;
- `good.py` — правильні варіанти (select_related/prefetch_related, pipeline, MGET, set з `ex`, set + expire, SCAN,
  `exists()`, `dict.get` у циклі, docstring із SQL, `# query-audit: ignore`) — нуль знахідок.

На тимчасовому стеку (`bots/*`, `libs/*`, `sites/*`, без git):
- тести, міграції й vendored-код (`.venv`, `site-packages`, `node_modules`) пропускаються за замовчуванням,
  `--include-tests` / `--include-vendored` їх вмикають; `bots/`, `libs/`, `sites/` не скануються вдруге
  як частина кореня;
- файл із синтаксичною помилкою — «не розібрано», скан не падає; `--only`, `--rule`, `--md` працюють.

Запуск: python tests/check_query_audit.py
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "dev" / "tools" / "audit" / "query_audit.py"
FIXTURES = ROOT / "tests" / "fixtures" / "query_audit"
EXPECT_RE = re.compile(r"#\s*expect:\s*([a-z\-]+)")

errors: list[str] = []


def expect(ok: bool, message: str) -> None:
    if not ok:
        errors.append(message)


def load_tool():
    spec = importlib.util.spec_from_file_location("query_audit", TOOL)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["query_audit"] = mod
    spec.loader.exec_module(mod)
    return mod


def read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def check_fixtures(qa) -> None:
    covered: set[str] = set()
    bad = sorted(FIXTURES.glob("bad_*.py"))
    expect(len(bad) >= 2, f"фікстур bad_*.py має бути ≥ 2, є {len(bad)}")
    for path in bad:
        text = read(path)
        want = {(i, m.group(1)) for i, line in enumerate(text.splitlines(), 1) if (m := EXPECT_RE.search(line))}
        unknown = {r for _, r in want} - set(qa.RULES)
        expect(not unknown, f"{path.name}: невідомі правила в мітках: {sorted(unknown)}")
        got = {(f.line, f.rule) for f in qa.scan_source("fx", path.name, text, set(qa.RULES))}
        for line, rule in sorted(want - got):
            errors.append(f"{path.name}:{line}: правило {rule} не спрацювало")
        for line, rule in sorted(got - want):
            errors.append(f"{path.name}:{line}: зайва знахідка {rule}")
        covered |= {r for _, r in want}
    missing = set(qa.RULES) - covered
    expect(not missing, f"правила без зіпсованого прикладу у фікстурах: {sorted(missing)}")

    good = FIXTURES / "good.py"
    found = qa.scan_source("fx", good.name, read(good), set(qa.RULES))
    for f in found:
        errors.append(f"good.py:{f.line}: хибна знахідка {f.rule} — {f.fragment}")

    # --rule: лише вибрані правила.
    text = read(FIXTURES / "bad_db_redis.py")
    only = {f.rule for f in qa.scan_source("fx", "bad_db_redis.py", text, {"loop-redis"})}
    expect(only == {"loop-redis"}, f"фільтр правил: очікував лише loop-redis, є {sorted(only)}")


def build_tree(base: Path, bad: str) -> None:
    files = {
        "dev/tool.py": bad,
        "tests/test_stack.py": bad,
        "bots/alpha/app/handlers.py": bad,
        "bots/alpha/tests/test_handlers.py": bad,
        "bots/alpha/app/migrations/0001_initial.py": bad,
        "bots/alpha/.venv/lib/site-packages/redis_lib.py": bad,
        "bots/alpha/broken.py": "def broken(:\n    pass\n",
        "sites/beta/web/views.py": bad,
        "sites/beta/node_modules/pkg/x.py": bad,
        "sites/beta/conftest.py": bad,
        "libs/kit/kit.py": bad,
    }
    for rel, text in files.items():
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))


def check_tree(qa) -> None:
    bad = read(FIXTURES / "bad_db_redis.py")
    per_file = len(qa.scan_source("fx", "x.py", bad, set(qa.RULES)))
    expect(per_file > 5, f"bad_db_redis.py дає замало знахідок: {per_file}")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        build_tree(base, bad)
        rules = set(qa.RULES)
        projects = qa.default_projects(base)
        names = sorted(p.relative_to(base).as_posix() for p in projects if p != base)
        expect(names == ["bots/alpha", "libs/kit", "sites/beta"], f"проєкти: {names}")

        res = qa.scan_projects(base, projects, rules)
        files = {f"{f.project}/{f.file}" for f in res.findings}
        want = {"stack/dev/tool.py", "bots/alpha/app/handlers.py", "sites/beta/web/views.py", "libs/kit/kit.py"}
        expect(files == want, f"за замовчуванням: файли зі знахідками {sorted(files)}, очікував {sorted(want)}")
        expect(len(res.findings) == 4 * per_file, f"знахідок {len(res.findings)}, очікував {4 * per_file}")
        expect(res.unparsed == ["bots/alpha/broken.py"], f"не розібрано: {res.unparsed}")
        expect(res.skipped["tests"] == 4 and res.skipped["vendored"] == 2, f"пропущено: {dict(res.skipped)}")

        res = qa.scan_projects(base, projects, rules, include_tests=True)
        files = {f"{f.project}/{f.file}" for f in res.findings}
        extra = {"stack/tests/test_stack.py", "bots/alpha/tests/test_handlers.py", "sites/beta/conftest.py"}
        extra.add("bots/alpha/app/migrations/0001_initial.py")
        expect(files == want | extra, f"--include-tests: {sorted(files)}")

        res = qa.scan_projects(base, projects, rules, include_vendored=True)
        files = {f"{f.project}/{f.file}" for f in res.findings}
        extra = {"bots/alpha/.venv/lib/site-packages/redis_lib.py", "sites/beta/node_modules/pkg/x.py"}
        expect(files == want | extra, f"--include-vendored: {sorted(files)}")

        md = base / "out.md"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = qa.main(["--root", tmp, "--only", "bots/alpha", "--rule", "loop-redis", "--md", str(md)])
        out = buf.getvalue()
        expect(code == 0, f"main --only: код {code}")
        lines = [ln for ln in out.splitlines() if "\t" in ln]
        expect(
            bool(lines)
            and all(ln.startswith("bots/alpha\tapp/handlers.py:") and "\tloop-redis\t" in ln for ln in lines),
            f"--only/--rule: рядки знахідок {lines}",
        )
        report = md.read_bytes().decode("utf-8") if md.is_file() else ""
        for part in ("# Статичний скан запитів", "## За правилами", "## bots/alpha", "`loop-redis`", "broken.py"):
            expect(part in report, f"Markdown-звіт без «{part}»")

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = qa.main(["--root", tmp, "--only", "bots/missing"])
        expect(code == 2 and "FAIL" in buf.getvalue(), "неіснуючий проєкт у --only має давати код 2")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    qa = load_tool()
    check_fixtures(qa)
    check_tree(qa)
    if errors:
        print(f"FAIL check_query_audit: {len(errors)}")
        for e in errors:
            print(f"  - {e}")
        return 1
    print(f"OK   check_query_audit: {len(qa.RULES)} правил на фікстурах, good.py чисто, винятки тестів/vendored")
    return 0


if __name__ == "__main__":
    sys.exit(main())
