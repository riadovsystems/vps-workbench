"""The command line, installed the way a user gets it, creates a working project and keeps its rules up to date.

Works on a temporary git copy of the tracked files of this repository:
- the wheel carries the whole skeleton and the overlays, and nothing else of the template;
- installed into an empty virtual environment, `init` creates a project whose own tests/ are green;
- after the template moved on, `sync --check` names the outdated file and writes nothing, `sync --write` updates it and
  leaves the part of the project alone;
- `sync --write` does not overwrite a manual edit of the shared text without --force;
- in a clone the template of the clone is used, in sites/ and in its root, and its sync_skeleton.py knows them all;
- `uvx --from git+...` creates a project and picks up a newer commit (SKIP without uv).

    python tests/check_cli.py       # needs git, requirements-dev.txt and the network, for the build backend

Exit code: 0 or 1.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

from check_deploy import ENV, ROOT, TEMPLATE, copy_repository

NAME = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["name"]
RULES = "dev/docs/rules/BUGFIX.md"
WORKFLOW = "dev/docs/WORKFLOW.md"
problems: list[str] = []


def check(ok: bool, message: str) -> None:
    if not ok:
        problems.append(message)
        print(f"FAIL {message}")


def run(args: list, cwd: Path, *, code: int = 0) -> str:
    """Run a command, expect this exit code, return everything it printed."""
    proc = subprocess.run(
        [str(arg) for arg in args], cwd=cwd, env=ENV, capture_output=True, encoding="utf-8", errors="replace"
    )
    output = proc.stdout + proc.stderr
    shown = " ".join(Path(arg).name if Path(arg).is_absolute() else str(arg) for arg in args)
    print(f"  {'ok  ' if proc.returncode == code else 'FAIL'} {shown}", flush=True)
    check(proc.returncode == code, f"{shown}: exit code {proc.returncode}, expected {code}\n{output[-2000:]}")
    return output


def commit(repo: Path, message: str) -> None:
    author = ["-c", "user.name=test", "-c", "user.email=test@example.com"]
    run(["git", "add", "-A"], repo)
    run(["git", *author, "commit", "-q", "-m", message], repo)


def snapshot(folder: Path) -> dict[str, bytes]:
    files = (path for path in folder.rglob("*") if path.is_file() and ".git" not in path.relative_to(folder).parts)
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in files}


def append(path: Path, text: str) -> None:
    path.write_bytes(path.read_bytes() + text.encode("utf-8"))


def check_wheel(repo: Path, wheel: Path) -> None:
    prefix = "stack_cli/template/"
    with zipfile.ZipFile(wheel) as archive:
        packed = {name.removeprefix(prefix): archive.read(name) for name in archive.namelist() if prefix in name}
    parts = ("skeleton", "stacks")
    want = {f"{part}/{rel}": raw for part in parts for rel, raw in snapshot(repo / TEMPLATE / part).items()}
    want["sync_skeleton.py"] = (repo / TEMPLATE / "sync_skeleton.py").read_bytes()
    differ = sorted(rel for rel in {*want, *packed} if want.get(rel) != packed.get(rel))
    check(not differ, f"the template in the wheel differs from the repository: {differ}")


def check_project(project: Path) -> None:
    output = run([sys.executable, "tests/check_docs_process.py"], project)
    check("звірено з розкладкою" in output, f"the shared rules were not compared: {output}")
    run([sys.executable, "dev/tools/run_tests.py", "--all"], project)


def check_sync(command: Path, project: Path, template: Path) -> None:
    """`template` is the installed one: changing it is what a newer package does."""
    append(project / WORKFLOW, "\n- Our own rule.\n")
    run([command, "sync", "--check"], project)

    append(template / "skeleton" / RULES, "\nA new shared rule.\n")
    before = snapshot(project)
    output = run([command, "sync", "--check"], project, code=1)
    check(RULES in output and "+A new shared rule." in output, f"--check does not name the outdated file: {output}")
    check(snapshot(project) == before, "--check wrote something")
    output = run([command, "sync", "--write"], project)
    after = snapshot(project)
    check(after[RULES].endswith(b"A new shared rule.\n"), "--write did not update the outdated file")
    changed = {rel for rel in {*before, *after} if before.get(rel) != after.get(rel)}
    check(changed == {RULES, "dev/docs/.skeleton.sha256"}, f"--write changed something else: {changed}")
    run([command, "sync", "--check"], project)
    run([sys.executable, "tests/check_docs_process.py"], project)

    append(project / RULES, "Edited by hand.\n")
    before = snapshot(project)
    output = run([command, "sync", "--write"], project, code=1)
    check(f": {RULES}\n" in output, f"the manual edit is not named: {output}")
    check(snapshot(project) == before, "a manual edit was overwritten without --force")
    run([command, "sync", "--write", "--force"], project)
    check(snapshot(project) == after, "--force did not bring the shared rules back")

    (project / "dev/docs/.skeleton.sha256").unlink()
    run([command, "sync", "--write"], project, code=2)


def check_refusals(command: Path, work: Path) -> None:
    before = snapshot(work)
    run([command, "init", "demo_app"], work, code=2)
    run([command, "init", "Bad-Name"], work, code=2)
    run([command, "sync", "--check"], work, code=2)
    run([command, "sync"], work, code=2)
    check(snapshot(work) == before and not (work / "Bad-Name").exists(), "a refused command left something behind")


def check_clone(command: Path, clone: Path) -> None:
    """The rules of the clone win over the packaged ones, and both ways to run the command do the same."""
    append(clone / TEMPLATE / "skeleton" / RULES, "\nThe rule of this clone.\n")
    run([command, "init", "sites/first"], clone)
    run([sys.executable, "src/stack_cli/cli.py", "init", "bots/second", "--title", "Second", "--uid", "10006"], clone)
    for name in ("sites/first", "bots/second"):
        text = (clone / name / RULES).read_text(encoding="utf-8")
        check(text.endswith("The rule of this clone.\n"), f"{name}: not the template of the clone")
        run([command, "sync", "--check", name], clone)
    check("10006" in (clone / "bots/second/docker/Dockerfile").read_text(encoding="utf-8"), "--uid was not used")
    output = run([sys.executable, TEMPLATE / "sync_skeleton.py"], clone, code=1)
    check("\n  stack: " in output and "1 з 3 " in output, f"expected 3, only the root old: {output}")
    run([command, "sync", "--write"], clone)
    check((clone / RULES).read_bytes() == (clone / TEMPLATE / "skeleton" / RULES).read_bytes(), "the root is still old")
    run([sys.executable, TEMPLATE / "sync_skeleton.py"], clone)
    run([sys.executable, "tests/check_docs_process.py"], clone)


def check_uvx(repo: Path, work: Path) -> None:
    uvx = shutil.which("uvx")
    if not uvx:
        print("SKIP uvx: uv is not installed")
        return
    command = [uvx, "--from", f"git+{repo.as_uri()}", NAME]
    run([*command, "init", "from_git"], work)
    run([*command, "sync", "--check", "from_git"], work)
    append(repo / TEMPLATE / "skeleton" / RULES, "\nA newer commit.\n")
    commit(repo, "Newer")
    output = run([*command, "sync", "--check", "from_git"], work, code=1)
    check("+A newer commit." in output, f"uvx did not pick up the newer commit: {output}")
    run([*command, "sync", "--write", "from_git"], work)
    run([sys.executable, "tests/check_docs_process.py"], work / "from_git")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        tmp = Path(folder).resolve()
        repo, work, env = tmp / "repo", tmp / "my work", tmp / "env"
        work.mkdir()
        copy_repository(repo)
        run(["git", "init", "-q", "-b", "main"], repo)
        commit(repo, "Copy")
        run([sys.executable, "-m", "pip", "wheel", "-q", "--no-deps", "-w", tmp / "dist", repo], tmp)
        wheel = next((tmp / "dist").glob("*.whl"))
        check_wheel(repo, wheel)
        run([sys.executable, "-m", "venv", "--without-pip", env], tmp)
        python, command = (
            ("Scripts/python.exe", f"Scripts/{NAME}.exe") if os.name == "nt" else ("bin/python", f"bin/{NAME}")
        )
        run([sys.executable, "-m", "pip", "--python", env / python, "install", "-q", "--no-index", wheel], tmp)
        run([env / command, "init", "demo_app"], work)
        check_project(work / "demo_app")
        for stack, code in (("django", "with_code/settings/base.py"), ("api-spa", "app/main.py")):
            run([env / command, "init", f"{stack}/with_code", "--stack", stack], work)
            check((work / stack / "with_code" / code).is_file(), f"--stack {stack}: no {code}")
        check_refusals(env / command, work)
        template = next(env.rglob("stack_cli/template"))
        check_sync(env / command, work / "demo_app", template)
        check_uvx(repo, work)
        check_clone(env / command, repo)
    print(f"{'FAIL' if problems else 'OK'}: {NAME} {wheel.name.split('-')[1]}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
