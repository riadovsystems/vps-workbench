"""The Claude Code plugin of this repository is consistent and its hook runs.

The plugin is the repository itself (`"source": "./"`), so its agents and hook script are the files
under dev/, not copies.
Checked here:
- plugin.json and marketplace.json agree on the name, and the version is set in one place only;
- plugin.json lists every agent of the skeleton and every auditor, and there is no second copy in agents/;
- the hook command finds a working Python by any of its names and blocks an expensive turn, from a path with a space;
- the files the skill names exist;
- the settings snippet in docs/plugin.md and docs/plugin.uk.md matches the manifests;
- `claude plugin validate --strict`, if Claude Code is installed (otherwise SKIP). One warning is expected:
  the CLAUDE.md in the root is not loaded with the plugin. It is not meant to be: it is for work on the stack.

    python tests/check_plugin.py

Needs git; on Windows, Git Bash, where Claude Code runs such hooks. Exit code: 0 or 1.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENTS = "dev/PROJECT_TEMPLATE/skeleton/.claude/agents"
AUDITORS = ".claude/agents"
GUARD = "dev/tools/claude_setup/context_guard.py"
DOCS = ("docs/plugin.md", "docs/plugin.uk.md")
EXPECTED_WARNING = "CLAUDE.md at the plugin root is not loaded"
INTERPRETERS = ("python3", "python", "py")


def load(rel: str) -> dict:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def check_manifests(plugin: dict, market: dict) -> list[str]:
    problems = []
    entries = market["plugins"]
    if [entry["name"] for entry in entries] != [plugin["name"]] or entries[0]["source"] != "./":
        problems.append('marketplace.json: expected one entry with the name from plugin.json and the source "./"')
    if not re.fullmatch(r"\d+\.\d+\.\d+", plugin.get("version", "")):
        problems.append("plugin.json: version must look like 1.2.3")
    if any("version" in entry for entry in entries):
        problems.append("marketplace.json: the version belongs in plugin.json only")
    return problems


def check_agents(plugin: dict) -> list[str]:
    files = [*(ROOT / AGENTS).glob("*.md"), *(ROOT / AUDITORS).glob("*-auditor.md")]
    want = sorted(f"./{path.relative_to(ROOT).as_posix()}" for path in files)
    problems = [] if sorted(plugin["agents"]) == want else [f"plugin.json: agents must be {want}"]
    if (ROOT / "agents").exists():
        problems.append("agents/: a second copy of the agents; plugin.json points at the originals")
    return problems


def check_skills() -> list[str]:
    problems = []
    for skill in sorted((ROOT / "skills").glob("*/SKILL.md")):
        text = skill.read_text(encoding="utf-8")
        if f"\nname: {skill.parent.name}\n" not in text:
            problems.append(f"{skill.parent.name}: the name in SKILL.md differs from the directory")
        problems += [
            f"{skill.parent.name}: no such file: {rel}"
            for rel in re.findall(r"`(dev/[^`]+)`", text)
            if not (ROOT / rel).exists()
        ]
    return problems


def check_docs(plugin: dict, market: dict) -> list[str]:
    repo = plugin["repository"].removeprefix("https://github.com/")
    want = {
        "extraKnownMarketplaces": {market["name"]: {"source": {"source": "github", "repo": repo}}},
        "enabledPlugins": {f"{plugin['name']}@{market['name']}": True},
    }
    problems = []
    for rel in DOCS:
        blocks = re.findall(r"^```json\n(.*?)^```", (ROOT / rel).read_text(encoding="utf-8"), re.DOTALL | re.MULTILINE)
        if [json.loads(block) for block in blocks] != [want]:
            problems.append(f"{rel}: the settings snippet does not match the manifests")
    return problems


def shell() -> str:
    if os.name != "nt":
        return "sh"
    # Not `bash` from PATH: on Windows that can be the one from WSL.
    core = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True).stdout.strip()
    return str(Path(core).parents[2] / "bin/bash.exe")


def run_hook(command: str, tmp: Path, working: str, tokens: int) -> dict | None:
    """Run the hook with only `working` being a real Python. Returns its answer, None if it let the prompt through."""
    names = tmp / f"bin-{working}"
    names.mkdir(exist_ok=True)
    for name in INTERPRETERS:
        # 49 is what the Microsoft Store alias returns when Python is not installed.
        body = f'exec "{Path(sys.executable).as_posix()}" "$@"' if name == working else "exit 49"
        (names / name).write_bytes(f"#!/bin/sh\n{body}\n".encode())
        (names / name).chmod(0o755)
    transcript = tmp / "session.jsonl"
    message = {"id": "m1", "usage": {"input_tokens": tokens}}
    row = {"type": "assistant", "timestamp": datetime.now(UTC).isoformat(), "message": message}
    transcript.write_text(json.dumps(row) + "\n", encoding="utf-8")
    prompt = {
        "hook_event_name": "UserPromptSubmit",
        "session_id": "s",
        "transcript_path": str(transcript),
        "prompt": "hi",
    }
    env = {name: value for name, value in os.environ.items() if not name.startswith("CONTEXT_GUARD_")}
    env["PATH"] = str(names) + os.pathsep + env["PATH"]
    env["CONTEXT_GUARD_STATE_DIR"] = str(tmp / f"state-{working}-{tokens}")
    env["CLAUDE_PLUGIN_ROOT"] = (tmp / "plugin root").as_posix()
    proc = subprocess.run([shell(), "-c", command], input=json.dumps(prompt).encode(), env=env, capture_output=True)
    if proc.returncode:
        raise RuntimeError(f"exit code {proc.returncode}: {proc.stderr.decode('utf-8', 'replace').strip()}")
    return json.loads(proc.stdout) if proc.stdout.strip() else None


def check_hook() -> list[str]:
    groups = load("hooks/hooks.json")["hooks"]
    commands = [hook["command"] for group in groups["UserPromptSubmit"] for hook in group["hooks"]]
    if list(groups) != ["UserPromptSubmit"] or len(commands) != 1:
        return ["hooks.json: expected one UserPromptSubmit hook"]
    problems = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        tmp = Path(folder)
        target = tmp / "plugin root" / GUARD
        target.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / GUARD, target)
        for working in INTERPRETERS:
            try:
                large, small = (run_hook(commands[0], tmp, working, tokens) for tokens in (400_000, 1_000))
            except (RuntimeError, ValueError) as exc:
                problems.append(f"hook, only `{working}` works: {exc}")
                continue
            if not large or large.get("decision") != "block":
                problems.append(f"hook, only `{working}` works: an expensive turn was not blocked")
            if small is not None:
                problems.append(f"hook, only `{working}` works: a cheap turn was blocked")
    return problems


def check_cli() -> list[str]:
    claude = shutil.which("claude")
    if not claude:
        print("SKIP claude plugin validate: Claude Code is not installed")
        return []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as config:
        proc = subprocess.run(
            [claude, "plugin", "validate", "--strict", str(ROOT)],
            env={**os.environ, "CLAUDE_CONFIG_DIR": config},
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
    output = proc.stdout + proc.stderr
    found = re.findall(r"Found (\d+) (error|warning)", output)
    if proc.returncode == 0 or (found == [("1", "warning")] and EXPECTED_WARNING in output):
        return []
    return [f"claude plugin validate:\n{output}"]


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    plugin, market = load(".claude-plugin/plugin.json"), load(".claude-plugin/marketplace.json")
    problems = check_manifests(plugin, market) + check_agents(plugin) + check_skills() + check_docs(plugin, market)
    problems += check_hook() + check_cli()
    for problem in problems:
        print(f"FAIL {problem}")
    print(f"{'FAIL' if problems else 'OK'}: plugin {plugin['name']} {plugin['version']}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
