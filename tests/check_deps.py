"""The pinned dependencies of this repository against their sources: PyPI and the tags on GitHub.

Fails (exit code 1) on:
- a pinned Python package with a known vulnerability, or a version withdrawn from PyPI;
- a GitHub Action whose commit is not the one its version tag points at.
A newer version is only listed: updating is a decision, not a failure.

    python tests/check_deps.py      # needs git and the network; the output is Markdown

Runs weekly, see .github/workflows/deps.yml; the packages of the api-spa browser part are checked there by `npm audit`.
Only direct, exactly pinned packages are looked at, not what they pull in.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIN = re.compile(r"^([A-Za-z0-9._-]+)(?:\[[^\]]*\])?==([^\s;#]+)", re.MULTILINE)
ACTION = re.compile(r"uses: ([\w-]+/[\w.-]+)@(\S+)(?: # (v[\d.]+))?")
TAG = re.compile(r"^(\w+)\trefs/tags/(v\d+(?:\.\d+)*)(?:\^\{\})?$", re.MULTILINE)
GITLEAKS = re.compile(r"GITLEAKS_VERSION: (\S+)")


def pins() -> dict[tuple[str, str], list[str]]:
    """(package, version) -> files that pin it."""
    found: dict[tuple[str, str], list[str]] = {}
    patterns = (
        "requirements*.txt",
        "api/requirements*.txt",
        "bots/service_bot/requirements*.txt",
        "dev/tools/*/requirements.txt",
        "dev/PROJECT_TEMPLATE/**/requirements/*.txt",
    )
    files = sorted({path for pattern in patterns for path in ROOT.glob(pattern)})
    texts = {path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8") for path in files}
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    texts["pyproject.toml"] = "\n".join(project["build-system"]["requires"])
    for rel, text in texts.items():
        for name, version in PIN.findall(text):
            found.setdefault((name, version), []).append(rel)
    return found


def pypi(path: str) -> dict:
    with urllib.request.urlopen(f"https://pypi.org/pypi/{path}/json", timeout=30) as answer:  # noqa: S310  # https only
        return json.load(answer)


def tags(repo: str) -> dict[str, str]:
    """Version tag -> commit. For an annotated tag git lists the commit after the tag itself, so it wins."""
    command = ["git", "ls-remote", "--tags", f"https://github.com/{repo}"]
    listed = subprocess.run(command, capture_output=True, text=True, check=True, timeout=60).stdout
    return {tag: commit for commit, tag in TAG.findall(listed)}


def newest(names: dict[str, str]) -> str:
    full = [tag for tag in names if tag.count(".") == 2]
    return max(full, key=lambda tag: tuple(map(int, tag[1:].split("."))))


def check_python() -> tuple[list[str], list[str]]:
    problems, newer = [], []
    for (name, version), files in sorted(pins().items()):
        where = f"{name} {version} ({', '.join(files)})"
        release = pypi(f"{name}/{version}")
        for found in release["vulnerabilities"]:
            if not found.get("withdrawn"):
                fixed = ", ".join(found["fixed_in"]) or "no version yet"
                problems.append(f"{where}: {found['id']}, fixed in {fixed}")
        if release["info"]["yanked"]:
            problems.append(f"{where}: withdrawn from PyPI")
        latest = pypi(name)["info"]["version"]
        if latest != version:
            newer.append(f"{where}: {latest}")
    return problems, newer


def check_actions() -> tuple[list[str], list[str]]:
    problems, newer = [], []
    texts = [path.read_text(encoding="utf-8") for path in sorted((ROOT / ".github/workflows").glob("*.yml"))]
    for repo, commit, tag in sorted({found for text in texts for found in ACTION.findall(text)}):
        known = tags(repo)
        if not tag or known.get(tag) != commit:
            problems.append(f"{repo}: {commit[:12]} is not the commit of {tag or 'a version in a comment'}")
        if tag != newest(known):
            newer.append(f"{repo} {tag}: {newest(known)}")
    for version in sorted({found for text in texts for found in GITLEAKS.findall(text)}):
        latest = newest(tags("gitleaks/gitleaks"))
        if latest != f"v{version}":
            newer.append(f"gitleaks v{version}: {latest}")
    return problems, newer


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    problems, newer = (left + right for left, right in zip(check_python(), check_actions(), strict=True))
    for title, rows in (("Problems", problems), ("Newer versions", newer)):
        print(f"## {title}\n")
        print("\n".join(f"- {row}" for row in rows) or "None.", end="\n\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
