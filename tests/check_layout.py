"""The directories of the stack are in git, and what must stay out of git stays out.

On a fresh clone of the tracked files, in a temporary directory:
- every directory of the stack has a tracked README.md in English and Ukrainian, and both maps in docs/ name it;
- no tracked file is under an ignore rule by mistake;
- a new project in bots/, sites/ or libs/, data, logs, dumps, archives and `.env` do not show up in `git status`,
  while a new settings file, script or `.env.example` does;
- one line in .gitignore is enough to keep one bot in this repository, and its `.env` still stays out;
- the shared rules and tests/check_docs_process.py in the root are the same as in the template.

    python tests/check_layout.py       # needs git

Exit code: 0 or 1.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

from check_deploy import ROOT, TEMPLATE, copy_repository, run

DIRECTORIES = ("api", "backups", "bots", "data", "dev", "docker", "frozen", "libs", "logs", "scripts", "sites", "tests")
MAPS = ("docs/directories.md", "docs/directories.uk.md")
HIDDEN = (
    "bots/my_bot/main.py",
    "bots/my_bot/.env",
    "sites/my_shop/README.md",
    "libs/my_lib/pyproject.toml",
    "data/postgres/PG_VERSION",
    "logs/nginx/access.log",
    "backups/db/shop.sql",
    "backups/files/shop.tar",
    "backups/mirror/data/my_shop/media/1.jpg.age",
    "backups/state/mirror.json",
    "backups/logs/cron.txt",
    "backups/rclone.conf",
    "backups/.env",
    "my-age-key.txt",
    "backups/temp/copy/.env",
    "frozen/old/old.tar.zst.age",
    "frozen/old/code/main.py",
    "shop.sql.gz",
    ".env",
    ".env.backup",
    "api/.env",
    "docker/.env",
    "docker/nginx/site.key",
    "dev/maintenance/reports/security_2026-01-31.md",
    "dev/docs/legal/own/COMPANY.md",
)
VISIBLE = (
    "api/app/my_part/router.py",
    "backups/backup.sh",
    "dev/tools/my_report/report.py",
    "scripts/.env.example",
    "docker/nginx/conf.d/my_shop.conf",
    "frozen/old/FROZEN.md",
    "frozen/old/old.tar.zst.age.sha256",
    "scripts/up.sh",
)


def git(repo: Path, *args: str) -> list[str]:
    command = ["git", "-C", str(repo), "-c", "user.name=test", "-c", "user.email=test@example.com", *args]
    listed = subprocess.run(command, capture_output=True, check=True).stdout.decode("utf-8")
    return [row for row in listed.split("\0") if row]


def new_files(repo: Path) -> set[str]:
    return set(git(repo, "ls-files", "-z", "--others", "--exclude-standard"))


def put(repo: Path, *files: str) -> None:
    for rel in files:
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text("x\n", encoding="utf-8")


def check_readmes(repo: Path) -> list[str]:
    problems = []
    maps = {rel: (repo / rel).read_text(encoding="utf-8") for rel in MAPS}
    for name in DIRECTORIES:
        readme = repo / name / "README.md"
        if not readme.is_file():
            problems.append(f"{name}/: no README.md in git")
            continue
        text = readme.read_text(encoding="utf-8")
        if not text.startswith(f"# {name}\n") or not re.search(rf"^# {name} \(українською\)$", text, re.MULTILINE):
            problems.append(f"{name}/README.md: expected `# {name}` and below it `# {name} (українською)`")
        problems += [f"{rel}: does not name {name}/" for rel, page in maps.items() if f"`{name}/`" not in page]
    return problems


def check_ignored(repo: Path) -> list[str]:
    problems = [f"{rel}: in git, but .gitignore hides it" for rel in git(repo, "ls-files", "-z", "-ci", "-X.gitignore")]
    put(repo, *HIDDEN, *VISIBLE)
    (repo / "sites/with_git").mkdir()
    git(repo / "sites/with_git", "init", "-q")
    seen = new_files(repo)
    problems += [f"{rel}: would get into git" for rel in sorted(seen - set(VISIBLE))]
    problems += [f"{rel}: hidden from git by mistake" for rel in sorted(set(VISIBLE) - seen)]

    rules = repo / ".gitignore"
    rules.write_text(
        rules.read_text(encoding="utf-8").replace("!/bots/README.md\n", "!/bots/README.md\n!/bots/my_bot/\n"),
        encoding="utf-8",
    )
    opened = new_files(repo) - seen
    if opened != {"bots/my_bot/main.py"}:
        problems.append(f"an exception for bots/my_bot/ must show main.py and nothing else, shows {sorted(opened)}")
    return problems


def check_rules(repo: Path) -> list[str]:
    proc = run([str(repo / TEMPLATE / "sync_skeleton.py"), "--project", "stack"], repo)
    problems = [f"the shared rules in the root:\n{(proc.stdout + proc.stderr)[-1500:]}"] if proc.returncode else []
    # sync_skeleton.py leaves this one alone: a project may extend it. The stack has nothing to add.
    rel = "tests/check_docs_process.py"
    if (repo / rel).read_bytes() != (repo / TEMPLATE / "skeleton" / rel).read_bytes():
        problems.append(f"{rel}: differs from {TEMPLATE.as_posix()}/skeleton/{rel}, copy it from there")
    return problems


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        repo = Path(folder).resolve() / "stack"
        copy_repository(repo)
        git(repo, "init", "-q")
        git(repo, "add", "-A", "-f")
        git(repo, "commit", "-q", "-m", "Copy")
        problems = check_readmes(repo) + check_rules(repo) + check_ignored(repo)
    for problem in problems:
        print(f"FAIL {problem}")
    print(f"{'FAIL' if problems else 'OK'}: directories of the stack in {ROOT.name}, {len(DIRECTORIES)}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
