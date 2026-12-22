"""A project deployed from the template works: its own checks and Ruff are green.

Copies the tracked files of this repository to a temporary directory and deploys a sample project there with the code
behind `init` (src/stack_cli/cli.py), putting the overlay of the stack on top of the skeleton before the placeholders
are replaced. Then runs sync_skeleton.py, every tests/check_*.py of the sample, Ruff, and the tests of the overlay.

    python tests/check_deploy.py                    # the skeleton alone; needs git and requirements-dev.txt
    python tests/check_deploy.py --stack django     # with an overlay; needs the overlay requirements/development.txt
    python tests/check_deploy.py --keep DIR         # deploy into DIR (empty or missing) and leave it there

The web/ part of the api-spa overlay is Node: see its README.md. Exit code: 0 or 1.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from stack_cli import cli  # noqa: E402

TEMPLATE = Path("dev/PROJECT_TEMPLATE")
ENV = {**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
OVERLAY_COMMANDS = {
    "": [],
    "django": [
        ["-m", "pytest", "-q"],
        ["manage.py", "check", "--settings", "{slug}.settings.test"],
        ["manage.py", "makemigrations", "--check", "--dry-run", "--settings", "{slug}.settings.test"],
        ["dev/check_locale_completeness.py"],
    ],
    "api-spa": [["-m", "pytest", "-q"]],
}


def run(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, *args], cwd=cwd, env=ENV, capture_output=True, encoding="utf-8", errors="replace"
    )


def copy_repository(target: Path) -> None:
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    for rel in filter(None, listed.decode("utf-8").split("\0")):
        if not (ROOT / rel).is_file():
            continue
        (target / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, target / rel)


def apply_overlay(root: Path, project: Path, stack: str) -> None:
    ignore = shutil.ignore_patterns("node_modules", "dist", "__pycache__", ".pytest_cache", ".ruff_cache")
    shutil.copytree(root / TEMPLATE / "stacks" / stack, project, dirs_exist_ok=True, ignore=ignore)
    # The README of an overlay describes the overlay, not the project.
    shutil.copyfile(root / TEMPLATE / "skeleton/README.md", project / "README.md")
    (project / "requirements.txt").unlink()  # replaced by requirements/
    if stack == "django":
        (project / "webapp").rename(project / project.name)
        (project / "static/gitkeep").rename(project / "static/.gitkeep")


def deploy(root: Path, slug: str, stack: str) -> Path:
    project = root / "sites" / slug
    cli.copy_skeleton(root / TEMPLATE, project)
    if stack:
        apply_overlay(root, project, stack)
    values = cli.placeholders(slug, "Demo", 10005)
    if stack == "django":
        values["webapp"] = slug
    cli.fill(project, values)
    cli.register(root / TEMPLATE, f"sites/{slug}", "sample")
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    return project


def check(root: Path, project: Path, stack: str) -> list[str]:
    sync = str(root / TEMPLATE / "sync_skeleton.py")
    commands = [(root, [sync, "--write"]), (root, [sync])]
    tests = sorted((project / "tests").glob("check_*.py"))
    commands += [(project, [str(path)]) for path in tests]
    commands += [(project, ["-m", "ruff", "check", "."]), (project, ["-m", "ruff", "format", "--check", "."])]
    commands += [(project, [arg.format(slug=project.name) for arg in args]) for args in OVERLAY_COMMANDS[stack]]
    problems = [] if tests else ["the sample has no tests/check_*.py"]
    for cwd, args in commands:
        proc = run(args, cwd)
        name = " ".join(Path(arg).name if Path(arg).is_absolute() else arg for arg in args)
        output = (proc.stdout + proc.stderr).strip()
        print(f"{'ok  ' if proc.returncode == 0 else 'FAIL'} {name}{' (skipped)' if output.startswith('SKIP') else ''}")
        if proc.returncode:
            problems.append(f"{name}: exit code {proc.returncode}\n{output[-2000:]}")
        # Without the hashes from sync_skeleton.py this check passes but compares nothing.
        elif name == "check_docs_process.py" and "звірено з розкладкою" not in output:
            problems.append(f"{name}: the shared rules were not compared\n{output}")
    for path in filter(Path.is_file, (project / "docker").iterdir()):
        if re.search("<(?:project|PROJECT|uid)>", path.read_text(encoding="utf-8")):
            problems.append(f"docker/{path.name}: a placeholder is left")
    return problems


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Deploy a sample project from the template and run its checks.")
    parser.add_argument("--stack", choices=[name for name in OVERLAY_COMMANDS if name], default="", help="overlay")
    parser.add_argument("--keep", type=Path, metavar="DIR", help="deploy into DIR and leave it there")
    args = parser.parse_args()
    if args.keep and args.keep.exists() and any(args.keep.iterdir()):
        parser.error("DIR must be empty")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root = args.keep.resolve() if args.keep else Path(tmp).resolve() / "stack"
        copy_repository(root)
        project = deploy(root, "demo_app", args.stack)
        problems = check(root, project, args.stack)
    for problem in problems:
        print(f"\nFAIL {problem}")
    print(f"\n{'FAIL' if problems else 'OK'}: sample project, stack: {args.stack or 'none'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
