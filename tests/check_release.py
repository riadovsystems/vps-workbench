"""One version everywhere: the package, the plugin, CHANGELOG.md and, for a release, the tag.

    python tests/check_release.py                  # any commit: package = plugin, and CHANGELOG.md fits them
    python tests/check_release.py --tag v0.1.0     # a release: the tag too, and its section in CHANGELOG.md is complete
    python tests/check_release.py --tag v0.1.0 --notes FILE     # and write that section to FILE

A release section of CHANGELOG.md is `## 0.1.0 - 2026-01-31`; what is not released yet goes above it, under
`## Unreleased`.
The release workflow runs this before anything else. Exit code: 0 or 1.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UNRELEASED = "Unreleased"
VERSION = re.compile(r"\d+\.\d+\.\d+")
RELEASED = re.compile(r"(\d+\.\d+\.\d+) - \d{4}-\d\d-\d\d")


def number(version: str) -> tuple[int, ...]:
    return tuple(map(int, version.split(".")))


def sections(changelog: str) -> list[tuple[str, str]]:
    """The second-level headings of CHANGELOG.md with their text, top to bottom."""
    found = re.findall(r"^## ([^\n]+)$(.*?)(?=^## |\Z)", changelog, flags=re.MULTILINE | re.DOTALL)
    return [(title.strip(), body.strip()) for title, body in found]


def notes(changelog: str, version: str) -> str:
    return next((body for title, body in sections(changelog) if title.startswith(f"{version} - ")), "")


def find_problems(package: str, plugin: str, changelog: str, tag: str = "") -> list[str]:
    if not VERSION.fullmatch(package):
        return [f"pyproject.toml: version must look like 1.2.3, not {package!r}"]
    problems = []
    if plugin != package:
        problems.append(f"the version is {package} in pyproject.toml and {plugin} in .claude-plugin/plugin.json")

    titles = [title for title, _ in sections(changelog)]
    pending = dict(sections(changelog)).get(UNRELEASED, "")
    releases = [match[1] for title in titles if (match := RELEASED.fullmatch(title))]
    odd = [title for title in titles if title != UNRELEASED and not RELEASED.fullmatch(title)]
    if odd:
        problems.append(f"CHANGELOG.md: expected `## 1.2.3 - 2026-01-31` or `## {UNRELEASED}`, found {odd}")
    if UNRELEASED in titles[1:]:
        problems.append(f"CHANGELOG.md: `## {UNRELEASED}` must be the first section")
    if [number(version) for version in releases] != sorted({number(version) for version in releases}, reverse=True):
        problems.append(f"CHANGELOG.md: the releases must go from the newest to the oldest, once each: {releases}")
    if releases and number(releases[0]) > number(package):
        problems.append(f"CHANGELOG.md already has {releases[0]}, but the version is still {package}")
    if package not in releases and not pending:
        problems.append(f"CHANGELOG.md says nothing about {package}: no section for it and nothing unreleased")

    if tag:
        if tag != f"v{package}":
            problems.append(f"the tag is {tag}, but the version is {package}: expected v{package}")
        if not notes(changelog, package):
            problems.append(f"CHANGELOG.md: no section `## {package} - <date>` with text in it")
        if pending:
            problems.append(f"CHANGELOG.md: `## {UNRELEASED}` still has text; move it to the section of {package}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compare the version of the package, the plugin, CHANGELOG.md and a tag."
    )
    parser.add_argument("--tag", default="", help="the tag of a release, v1.2.3")
    parser.add_argument("--notes", type=Path, metavar="FILE", help="write the release notes to FILE; needs --tag")
    args = parser.parse_args()
    if args.notes and not args.tag:
        parser.error("--notes needs --tag")

    package = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8")).get("version", "")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    problems = find_problems(package, plugin, changelog, args.tag)
    for problem in problems:
        print(f"FAIL {problem}")
    if problems:
        return 1
    if args.notes:
        args.notes.write_text(notes(changelog, package) + "\n", encoding="utf-8")
    print(f"OK: version {package}{f', tag {args.tag}' if args.tag else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
