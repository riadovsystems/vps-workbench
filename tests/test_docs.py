"""The pages name only what exists, and both languages say the same.

- a link leads to a file of this repository, and its anchor to a heading there;
- a page in English and the same page in Ukrainian have the same sections, tables, code and links;
- a file named in the pages exists, and stack.py, manage.py and seo.py understand the commands written there;
- every check is started by CI.

    python -m pytest -q tests/test_docs.py      # needs git, no network
"""

from __future__ import annotations

import contextlib
import io
import re
import shlex
import subprocess
import sys
from functools import cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for directory in ("scripts", "bots/service_bot", "dev/tools/seo", "src"):
    sys.path.insert(0, str(ROOT / directory))
import manage  # noqa: E402
import seo  # noqa: E402
import stack  # noqa: E402

TEMPLATE = "dev/PROJECT_TEMPLATE/"
OWN = "https://github.com/riadovsystems/vps-workbench"
FENCE = re.compile(r"^( *)```(\w*)\n(.*?)^\1```$", re.MULTILINE | re.DOTALL)
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)\)")
HEADING = re.compile(r"^(#{1,6}) (.+?)\s*$", re.MULTILINE)
CODE = re.compile(r"`([^`\n]+)`")
# A path from the root of the stack, whole in its backticks
NAMED = re.compile(r"(?:\.claude|\.github|api|backups|bots|dev|docker|docs|scripts|skills|src|tests)/[\w./-]+")
# What appears only on the machine of the reader
MADE = re.compile(
    r".*\.env|bots/(?!service_bot/).*|sites/.*|dev/tools/(my_report/|seo/sites\.txt)|dev/docs/legal/own/.*"
    r"|dev/PROJECT_TEMPLATE/sync_projects\.json|docker/(nginx/conf\.d|apache/sites)/my_\w+\.conf|docker/docker-compose\.yml"
    r"|bots/service_bot/monitor/targets\.toml|backups/((db|files|mirror|state|temp)/.*|rclone\.conf)"
    r"|dev/docs/(ПЛАН_0001_вітання\.md|MAP\.md|\.skeleton\.sha256)|tests/test_greeting\.py"
)
PYTHON = re.compile(r"(?:^|[\s\"`])python3? ((?:[\w.-]+/)+[\w-]+\.py)", re.MULTILINE)


@cache
def tracked() -> tuple[str, ...]:
    command = ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    listed = subprocess.run(command, cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8")
    return tuple(sorted(rel for rel in listed.split("\0") if rel and (ROOT / rel).is_file()))


@cache
def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


PAGES = [rel for rel in tracked() if rel.endswith(".md") and not rel.startswith("tests/fixtures/")]
# In the template a path is a path in a project, not here
STACK_PAGES = [rel for rel in PAGES if not rel.startswith((TEMPLATE, "dev/docs/", ".claude/"))]
PAIRS = [(rel, rel.replace(".md", ".uk.md")) for rel in PAGES if rel.replace(".md", ".uk.md") in PAGES]


def exists(rel: str) -> bool:
    return rel in tracked() or any(name.startswith(rel.rstrip("/") + "/") for name in tracked())


def anchors(text: str) -> set[str]:
    """The way GitHub makes them: small letters, no punctuation, a dash for every space, a number for a repeat."""
    found: dict[str, int] = {}
    result = set()
    for _, title in HEADING.findall(FENCE.sub("", text)):
        plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", title).lower()
        slug = re.sub(r"[^\w\- ]", "", plain).replace(" ", "-")
        count = found.get(slug, 0)
        found[slug] = count + 1
        result.add(f"{slug}-{count}" if count else slug)
    return result


def links(rel: str) -> list[str]:
    return LINK.findall(CODE.sub("", FENCE.sub("", read(rel))))


@pytest.mark.parametrize("rel", PAGES)
def test_links(rel):
    broken = []
    for link in links(rel):
        if link.startswith(f"{OWN}/blob/main/"):
            target, _, anchor = link.removeprefix(f"{OWN}/blob/main/").partition("#")
        elif "://" in link or link.startswith("mailto:"):
            continue
        else:
            path, _, anchor = link.partition("#")
            full = (ROOT / rel).parent.joinpath(path).resolve() if path else ROOT / rel
            target = full.relative_to(ROOT).as_posix() if full.is_relative_to(ROOT) else f"outside: {path}"
        if not exists(target) or (anchor and anchor not in anchors(read(target))):
            broken.append(link)
    assert not broken


def shape(rel: str) -> dict:
    text = read(rel)
    body = FENCE.sub("", text)
    return {
        "headings": [len(marks) for marks, _ in HEADING.findall(body)],
        "code blocks": [language for _, language, _ in FENCE.findall(text)],
        "table rows": len(re.findall(r"^\s*\|", body, re.MULTILINE)),
        "steps": re.findall(r"^\s*(\d+)\. ", body, re.MULTILINE),
        "links": sorted(link.partition("#")[0].replace(".uk.md", ".md") for link in links(rel)),
    }


def without_uids(found: dict) -> dict:
    """The table of UIDs is only in README.md; README.uk.md has a link to it instead."""
    return {"headings": found["headings"], "code blocks": found["code blocks"], "links": set(found["links"])}


@pytest.mark.parametrize(("english", "ukrainian"), PAIRS)
def test_both_languages(english, ukrainian):
    first, second = shape(english), shape(ukrainian)
    if english == "README.md":
        first, second = without_uids(first), without_uids(second)
        second["links"].discard("README.md")
        first["links"].discard("README.md")
    assert first == second


def test_every_page_has_both_languages():
    pages = [rel for rel in tracked() if re.fullmatch(r"docs/[^/]+\.md|(README|CONTRIBUTING|SECURITY)(\.uk)?\.md", rel)]
    single = [rel for rel in pages if rel.removesuffix(".uk.md").removesuffix(".md") + ".uk.md" not in pages]
    assert len(pages) > 20
    assert not single


@pytest.mark.parametrize("rel", STACK_PAGES)
def test_named_files_exist(rel):
    text = read(rel)
    named = {name for name in CODE.findall(FENCE.sub("", text)) if NAMED.fullmatch(name)} | set(PYTHON.findall(text))
    here = Path(rel).parent.as_posix() + "/"
    places = ("", here, f"{TEMPLATE}skeleton/")
    missing = [name for name in named if not (MADE.fullmatch(name) or any(exists(at + name) for at in places))]
    assert not sorted(missing)


def commands(script: str) -> list[tuple[str, str]]:
    found = []
    for rel in STACK_PAGES:
        text = read(rel)
        lines = [line for _, _, block in FENCE.findall(text) for line in block.splitlines()]
        for line in [*lines, *CODE.findall(FENCE.sub("", text))]:
            if line == "manage.py check" or "python manage.py " in line:  # of Django
                continue
            if match := re.search(rf"(?:^|[\s/]){re.escape(script)} ([^\"|#]+)", line):
                found.append((rel, match[1].strip()))
    return found


PARSERS = {"stack.py": stack.parser, "manage.py": manage.parser, "seo.py": seo.build_parser}
SAMPLES = {"age1...": "age1" + "q" * 58, "NAME": "my_shop", "НАЗВА": "my_shop", "DOMAIN": "example.com"}
SAMPLES |= {"ДОМЕН": "example.com", "...": "x"}


@pytest.mark.parametrize("script", PARSERS)
def test_commands_are_understood(script):
    wrong = []
    for rel, line in commands(script):
        args = [SAMPLES.get(arg, arg) for arg in shlex.split(line)]
        out = io.StringIO()
        try:
            with contextlib.redirect_stderr(out), contextlib.redirect_stdout(out):
                PARSERS[script]().parse_args(args)
        except SystemExit as stop:
            # `stack.py db` in a sentence is the name of a command, not a line to copy
            if stop.code and not (len(args) == 1 and "are required" in out.getvalue()):
                wrong.append(f"{rel}: {script} {line}\n{out.getvalue()}")
    assert commands(script)
    assert not wrong, "\n".join(wrong)


def test_ci_starts_every_check():
    workflows = "\n".join(read(rel) for rel in tracked() if rel.startswith(".github/workflows/"))
    assert "pytest -q tests\n" in workflows  # all of test_*.py
    missing = []
    for path in sorted([*ROOT.glob("tests/check_*.py"), *ROOT.glob("tests/live_*.py")]):
        copy = ROOT / TEMPLATE / "skeleton/tests" / path.name
        in_sample = copy.is_file() and copy.read_bytes() == path.read_bytes()  # check_deploy.py starts it in a project
        if f"tests/{path.name}" not in workflows and not in_sample:
            missing.append(path.name)
    assert not missing


if __name__ == "__main__":
    sys.exit(pytest.main(["-q", __file__]))
