"""The auditors use only what is in this repository, and only read.

- every file, script, option and command named in an agent, in its rule or in docs/auditors*.md exists;
- an agent has no tool to edit files, writes only its own report and says what to do without a clone of the stack;
- the scripts work on a small made-up stack in a temporary directory and change nothing in it;
- the reports stay out of git.

    python tests/check_auditors.py      # needs git, no network

Exit code: 0 or 1.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "dev/maintenance/rules"
AGENTS = sorted((ROOT / ".claude/agents").glob("*-auditor.md"))
DOCS = [ROOT / "docs/auditors.md", ROOT / "docs/auditors.uk.md"]
TOOLS = "Read, Grep, Glob, Bash, PowerShell, Write"
SCRIPTS = {"cleanup_scan", "db_stats", "deps_audit", "docs_drift", "query_audit", "security_scan", "web_check"}
# A path from the root of the stack. `<...>` and `*` are left for the reader to fill in.
FILE = re.compile(r"(?<![\w/.-])((?:\.claude|dev|docker|docs|tests)/[\w./<>*-]*[\w>*/])")
COMMAND = re.compile(r"^\s*python (dev/tools/audit/\w+\.py .*)$", re.MULTILINE)
ENV = {**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
# Paths that a user of the stack has or makes, not this repository.
MADE = ("dev/maintenance/reports/", "docker/nginx/conf.d/", "docker/nginx/", "docker/compose.yml", "docker/.env")

errors: list[str] = []


def expect(ok: bool, message: str) -> None:
    if not ok:
        errors.append(message)


def run(args: list[str], cwd: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, *args], cwd=cwd, env=ENV, capture_output=True, encoding="utf-8", errors="replace", timeout=300
    )


def tracked() -> set[str]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    return {rel for rel in listed.split("\0") if rel and (ROOT / rel).is_file()}


def check_names(files: set[str]) -> None:
    named: set[str] = set()
    for page in [*AGENTS, *RULES.glob("*.md"), *DOCS]:
        text = page.read_text(encoding="utf-8")
        for rel in FILE.findall(text):
            named.add(rel)
            if rel.startswith(MADE) or "<" in rel or "*" in rel:
                continue
            exists = rel in files or any(name.startswith(rel.rstrip("/") + "/") for name in files)
            expect(exists, f"{page.name}: no such file: {rel}")
        for command in COMMAND.findall(text):
            script, *args = shlex.split(command, posix=True)
            subcommand = [arg for arg in args[:1] if re.fullmatch("[a-z]+", arg)]
            shown = run([script, *subcommand, "--help"]).stdout
            expect(bool(shown), f"{page.name}: {script} {subcommand} does not start")
            for option in (arg for arg in args if arg.startswith("--")):
                expect(option in shown, f"{page.name}: {script} has no {option}")
    scripts = {Path(rel).stem for rel in named if rel.startswith("dev/tools/audit/") and rel.endswith(".py")}
    expect(scripts == SCRIPTS, f"scripts named: {sorted(scripts)}, expected {sorted(SCRIPTS)}")
    here = {path.stem for path in (ROOT / "dev/tools/audit").glob("*.py")}
    expect(here == SCRIPTS, f"dev/tools/audit/ has {sorted(here)}")


def check_agents() -> None:
    expect(len(AGENTS) == 5, f"auditors: {[path.name for path in AGENTS]}")
    for path in AGENTS:
        text = path.read_text(encoding="utf-8")
        name = path.stem
        expect(f"\nname: {name}\n" in text, f"{name}: the name differs from the file")
        expect(f"\ntools: {TOOLS}\n" in text, f"{name}: the tools must be: {TOOLS}")
        rule = f"dev/maintenance/rules/{name.removesuffix('-auditor').upper()}_AUDIT.md"
        expect(rule in text and (ROOT / rule).is_file(), f"{name}: does not name {rule}")
        report = re.search(r"Write — лише для файлів `(dev/maintenance/reports/\w+_<дата>\*\.md)`", text)
        expect(report is not None, f"{name}: does not say which report it writes")
        expect("https://github.com/riadovsystems/vps-workbench" in text, f"{name}: nothing about a missing clone")
        for page in DOCS:
            shown = page.read_text(encoding="utf-8")
            expect(f"`{name}`" in shown, f"{page.name}: does not name {name}")


def git(repo: Path, *args: str) -> str:
    command = ["git", "-c", "user.name=test", "-c", "user.email=test@example.com", *args]
    return subprocess.run(command, cwd=repo, capture_output=True, check=True).stdout.decode("utf-8")


def make_stack(root: Path) -> list[Path]:
    """A stack with two projects; each one has something to find."""
    files = {
        "dev/docs/BACKLOG.md": "# BACKLOG\n\n## Відкриті питання\n\n- [x] **Закрите питання 2026-01-10.**\n",
        "docker/nginx/conf.d/shop.conf": "server {\n    listen 80;\n    server_name shop.example.com;\n}\n",
        "bots/news_bot/bot.py": "import redis\n\nr = redis.Redis()\n\n\ndef users():\n    return r.keys('user:*')\n",
        "sites/shop/app.py": "def names(cursor, ids):\n    for pk in ids:\n        cursor.execute('SELECT 1', (pk,))\n",
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    (root / ".gitignore").write_text("/bots/*\n/sites/*\n", encoding="utf-8")
    repos = [root, root / "bots/news_bot", root / "sites/shop"]
    for repo in repos:
        git(repo, "init", "-q", "-b", "main")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "Start")
    (root / "sites/shop/draft.py").write_text("x = 1\n", encoding="utf-8")
    return repos


def check_run() -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        root, out = Path(folder).resolve() / "my stack", Path(folder).resolve() / "out"
        root.mkdir()
        out.mkdir()
        repos = make_stack(root)
        before = [git(repo, "status", "--porcelain") + git(repo, "rev-parse", "HEAD") for repo in repos]
        tool = str(ROOT / "dev/tools/audit") + os.sep

        def report(name: str, args: list[str], *parts: str) -> None:
            md = out / f"{name}.md"
            proc = run([tool + args[0], *args[1:], "--md", str(md)], root)
            expect(proc.returncode == 0, f"{name}: exit code {proc.returncode}: {(proc.stdout + proc.stderr)[-500:]}")
            text = md.read_text(encoding="utf-8") if md.is_file() else ""
            for part in parts:
                expect(part in text, f"{name}: the report has no «{part}»")

        report("queries", ["query_audit.py", "--root", str(root)], "bot.py:7", "redis-keys", "app.py:3", "loop-db")
        docs = ["docs_drift.py", "report", "--root", str(root), "--no-fetch"]
        report("docs", docs, "| sites/shop | 0 змінених і 1 нових", "вирішене питання", "прод — ні")
        scan = ["security_scan.py", "--tools-dir", str(out / "none"), "scan", "--root", str(root)]
        report("security", scan, "| bots/news_bot |", "| sites/shop |", "security_scan.py install")

        listed = run([tool + "web_check.py", "--list", "--conf-dir", str(root / "docker/nginx/conf.d")], root).stdout
        expect(listed.startswith("shop.example.com"), f"web_check --list: {listed}")
        for name in ("cleanup_scan", "docs_drift", "db_stats"):
            script = out / f"{name}.sh"
            proc = run([f"{tool}{name}.py", "script", "--stack", "/srv/my stack/", "--out", str(script)], root)
            raw = script.read_bytes() if script.is_file() else b""
            ready = (
                raw.startswith(b"#!/bin/") and b"\r" not in raw and b"/srv/my stack" in raw and b"@STACK@" not in raw
            )
            expect(proc.returncode == 0 and ready, f"{name} script: {proc.stderr[-500:]}")
            answer = out / f"{name}.out"
            answer.write_text("NOW\t1797500000\nHOST\tserver\nDF\t100\t50\t50\nEND\n", encoding="utf-8")
            extra = ["--root", str(root), "--no-fetch"] if name == "docs_drift" else []
            report(f"{name}_server", [f"{name}.py", "report", str(answer), *extra], "server")
        after = [git(repo, "status", "--porcelain") + git(repo, "rev-parse", "HEAD") for repo in repos]
        expect(before == after, "the scripts changed the stack")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    files = tracked()
    check_names(files)
    check_agents()
    check_run()
    ignored = ["git", "check-ignore", "-q", "dev/maintenance/reports/security_2026-01-31.md"]
    expect(subprocess.run(ignored, cwd=ROOT).returncode == 0, "a report would get into git")
    for error in errors:
        print(f"FAIL {error}")
    print(f"{'FAIL' if errors else 'OK'}: auditors {len(AGENTS)}, scripts {len(SCRIPTS)}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
