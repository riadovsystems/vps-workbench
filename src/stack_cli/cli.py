"""Create a project from the template and keep its shared rules up to date.

    vps-workbench init demo_app          # a new project in ./demo_app
    vps-workbench init demo_app --stack django    # the same with starter code
    vps-workbench sync --check           # in a project: what differs from the template; writes nothing
    vps-workbench sync --write           # update the shared rules; never overwrites a manual edit without --force

The template travels inside the package. A project that lives in a clone of the repository, in `sites/` or `bots/`, uses
the template of that clone instead: its owner may have changed the rules there. The root of the clone too. In a clone
nothing has to be installed:

    python src/stack_cli/cli.py init sites/demo_app

What is shared and how it is compared is decided by the template's own `sync_skeleton.py`; here are only the arguments.
Standard library only. Nothing is committed or pushed.

Exit codes: 0 - done, or no differences; 1 - there are differences (--check), or manual edits stopped --write;
2 - wrong arguments, or not a project from the template.
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
from datetime import date
from importlib import metadata
from pathlib import Path
from types import ModuleType

NAME = "vps-workbench"
HERE = Path(__file__).resolve().parent
IN_REPOSITORY = Path("dev/PROJECT_TEMPLATE")
GROUPS = ("sites", "bots")
# Stored without the dot: a real .gitignore inside dev/ would act on the repository of the template itself.
DOTTED = ("gitignore", "gitattributes", "dockerignore", "env.example", "dev/tools/gitkeep", "dev/docs/archive/gitkeep")
STACKS = ("django", "api-spa")
DJANGO_PACKAGE = "webapp"  # the package of settings in the overlay; in a project it has the name of the project
CACHES = ("__pycache__", ".pytest_cache", ".ruff_cache")
SLUG = re.compile(r"[a-z][a-z0-9_]*")


class CliError(Exception):
    """Nothing was done."""


def clone_of(project: Path) -> Path | None:
    """The clone of the repository in which this project lives, if it does. The clone itself counts too."""
    roots = [project, *([project.parent.parent] if project.parent.name in GROUPS else [])]
    return next((root for root in roots if (root / IN_REPOSITORY / "sync_skeleton.py").is_file()), None)


def find_template(clone: Path | None) -> Path:
    if clone:
        return clone / IN_REPOSITORY
    packaged = HERE / "template"
    return packaged if packaged.is_dir() else HERE.parents[1] / IN_REPOSITORY


def load_sync(template: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location("sync_skeleton", template / "sync_skeleton.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def copy_skeleton(template: Path, project: Path) -> None:
    ignore = shutil.ignore_patterns(*CACHES)
    shutil.copytree(template / "skeleton", project, dirs_exist_ok=True, ignore=ignore)
    for name in DOTTED:
        path = project / name
        path.rename(path.with_name(f".{path.name}"))


def copy_overlay(template: Path, project: Path, stack: str) -> None:
    """Starter code on top of the skeleton: what has the same name is replaced, `env.example` is added to the end."""
    source = template / "stacks" / stack
    # The README describes the overlay, not the project
    skip = shutil.ignore_patterns(*CACHES, "node_modules", "dist")
    ignore = lambda folder, names: {  # noqa: E731
        *skip(folder, names),
        *({"README.md", "env.example"} if Path(folder) == source else ()),
    }
    shutil.copytree(source, project, dirs_exist_ok=True, ignore=ignore)
    (project / "requirements.txt").unlink()  # the overlay has requirements/
    if (source / "env.example").is_file():
        example = project / ".env.example"
        example.write_bytes(example.read_bytes() + (source / "env.example").read_bytes())
    for path in [path for path in project.rglob("gitkeep") if path.is_file()]:
        path.rename(path.with_name(".gitkeep"))
    if (project / DJANGO_PACKAGE).is_dir():
        (project / DJANGO_PACKAGE).rename(project / project.name)


def fill(project: Path, values: dict[str, str]) -> None:
    """Replace the placeholders and put a dash, "does not apply", into every empty field of the project profile.

    The privacy class and the prefix of variables stay empty: "does not apply" would be an answer, and nobody gave it.

    It also touches the shared rules, where the same words are part of the text: sync puts them back."""
    for path in sorted(filter(Path.is_file, project.rglob("*"))):
        raw = path.read_bytes()
        if b"\0" in raw:
            continue
        text = raw.decode("utf-8")
        for old, new in values.items():
            text = text.replace(old, new)
        path.write_bytes(text.encode("utf-8"))
    workflow = project / "dev/docs/WORKFLOW.md"
    text = workflow.read_bytes().decode("utf-8")
    text = re.sub(r"^(- (?!Приватність|Префікс змінних)[^\n:]+): \.\.\.$", r"\1: —", text, flags=re.MULTILINE)
    workflow.write_bytes(text.encode("utf-8"))


def placeholders(slug: str, title: str, uid: int) -> dict[str, str]:
    today = date.today().isoformat()
    return {"<project>": slug, "<PROJECT>": slug.upper(), "<uid>": str(uid), "<Назва>": title, "РРРР-ММ-ДД": today}


def register(template: Path, name: str, title: str) -> None:
    """Add the project to the list of the clone, so that its sync_skeleton.py updates it with the others."""
    path = template / "sync_projects.json"
    config = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    config.setdefault("projects", {}).setdefault(name, title)
    path.write_bytes((json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def project_name(project: Path, clone: Path | None) -> str:
    if project == clone:
        return "stack"  # the name sync_skeleton.py gives to the repository of the template itself
    return project.relative_to(clone).as_posix() if clone else project.name


def init(project: Path, title: str, uid: int, stack: str = "") -> int:
    if not SLUG.fullmatch(project.name):
        raise CliError(f"{project.name}: name the directory with lowercase Latin letters, digits and _, a letter first")
    if project.exists() and (not project.is_dir() or any(project.iterdir())):
        raise CliError(f"{project}: already exists and is not empty")
    clone = clone_of(project)
    template, name = find_template(clone), project_name(project, clone)
    copy_skeleton(template, project)
    values = placeholders(project.name, title or project.name, uid)
    if stack:
        copy_overlay(template, project, stack)
        values[DJANGO_PACKAGE] = project.name
    fill(project, values)
    if clone:
        register(template, name, title or project.name)
    out = io.StringIO()
    if load_sync(template).run([(name, project)], write=True, out=out):
        raise CliError(f"the shared rules were not written:\n{out.getvalue()}")
    print(f"Created {project}")
    try:
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=project, check=True)
    except (OSError, subprocess.CalledProcessError):
        print("`git init -b main` did not work: run it in the project yourself, its checks need a repository")
    print(f"The container runs as UID {uid}: it must be unique on your server, --uid sets another one")
    if clone:
        print(f"Added to {IN_REPOSITORY.as_posix()}/sync_projects.json; add the UID to the table in the README")
    print("Next: commit the project, then fill in its profile in dev/docs/WORKFLOW.md")
    return 0


def sync(project: Path, *, write: bool, force: bool) -> int:
    clone = clone_of(project)
    template = find_template(clone)
    module = load_sync(template)
    if not (project / "dev/docs/WORKFLOW.md").is_file():
        raise CliError(f"{project}: not a project from the template, there is no dev/docs/WORKFLOW.md")
    if write and not force and not (project / module.HASH_FILE).is_file():
        raise CliError(
            f"{module.HASH_FILE} is missing, so manual edits cannot be told from old rules. "
            "Look at --check first, then use --write --force"
        )
    print(f"Template: {clone or f'{NAME} {version()}'}", flush=True)
    code = module.run([(project_name(project, clone), project)], write=write, keep_edits=not force)
    if code == 1 and write:
        print("Move your edit out of the shared text, or overwrite it with --write --force")
    return code


def version() -> str:
    try:
        return metadata.version(NAME)
    except metadata.PackageNotFoundError:
        return "(not installed)"


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog=NAME, description="Projects from the template: create and update.")
    parser.add_argument("--version", action="version", version=f"{NAME} {version()}")
    commands = parser.add_subparsers(dest="command", required=True)

    new = commands.add_parser("init", help="create a project")
    new.add_argument("path", type=Path, help="directory of the project, new or empty; its name is the technical name")
    new.add_argument("--title", default="", help="public name that users see; the technical name by default")
    new.add_argument("--uid", type=int, default=10005, help="UID of the container user (default: %(default)s)")
    new.add_argument("--stack", choices=STACKS, default="", help="starter code; without it only the skeleton")

    update = commands.add_parser("sync", help="compare the shared rules of a project with the template, or update them")
    update.add_argument("path", type=Path, nargs="?", default=Path(), help="directory of the project (default: here)")
    mode = update.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="show the differences and write nothing")
    mode.add_argument("--write", action="store_true", help="update the shared rules")
    update.add_argument("--force", action="store_true", help="with --write: overwrite manual edits too")

    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            return init(args.path.resolve(), args.title, args.uid, args.stack)
        return sync(args.path.resolve(), write=args.write, force=args.force)
    except CliError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
