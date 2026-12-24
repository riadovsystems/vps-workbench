"""Сканер розбіжностей «документи ↔ код ↔ GitHub ↔ прод». Лише читає.

Правило й порядок роботи — dev/maintenance/rules/DOCS_AUDIT.md.

    python dev/tools/audit/docs_drift.py script [--stack /opt/stack] --out docs-drift.sh
        Друкує bash для сервера: лише `git rev-parse|status|log|rev-list` (з GIT_OPTIONAL_LOCKS=0), `docker ps|inspect`,
        `date`. БЕЗ `git fetch` — порівняння з уже наявним `origin/main`. URL remote не друкується.
    python dev/tools/audit/docs_drift.py report [<вивід скрипта>] [--root <стек>] [--md <файл>] [--no-fetch]
        Локальні репо (сам стек, `bots/*`, `sites/*`, `libs/*` з `.git`): незакомічене, ahead/behind після `git fetch`
        (читає лише remote; `--no-fetch` вимикає); документи (BACKLOG.md); прод — якщо дано вивід скрипта.

Рівні: 🔴 небезпека втрати або прод ≠ git; 🟡 розбіжність, яку треба виправити; ℹ️ для ручного розбору.
"""

# ruff: noqa: E501 — довгі лише тексти звіту українською й рядки bash/шаблонів

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

STACK_VPS = "/opt/stack"
GROUPS = ("bots", "sites", "libs")
STALE_PROGRESS_DAYS = 3
HASHES_PER_REPO = 4000
# Шляхи, що не є кодом для контейнера (зміни в них не вимагають перезбирання образу).
NON_CODE = (":!dev", ":!*.md", ":!tests", ":!docs", ":!.claude", ":!.github")

RED, YELLOW, INFO = "🔴", "🟡", "ℹ️"
LEVEL_TITLES = {
    RED: "🔴 Небезпека втрати або прод ≠ git",
    YELLOW: "🟡 Розбіжність — виправити",
    INFO: "ℹ️ Для ручного розбору",
}


@dataclass
class Finding:
    level: str
    project: str
    what: str
    todo: str


# ---------------------------------------------------------------- маскування

_MASKS = (
    (re.compile(r"(://)[^/@\s]+@"), r"\1***@"),
    (re.compile(r"\b(?:ghp|gho|ghs|github_pat)_[A-Za-z0-9_]{10,}"), "***"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), "***"),
    (re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}"), "***"),
    (re.compile(r"(?i)\b(password|passwd|token|secret|api[_-]?key)\s*[=:]\s*\S+"), r"\1=***"),
)


def mask(text: str) -> str:
    """Токени й credentials у URL не потрапляють у звіт."""
    for rx, repl in _MASKS:
        text = rx.sub(repl, text)
    return text


# ---------------------------------------------------------------- VPS-скрипт

# Звичайний (не f-) рядок: фігурні дужки — це шаблони Go в `docker inspect`.
VPS_SCRIPT = r"""#!/bin/bash
# Згенеровано dev/tools/audit/docs_drift.py script. ЛИШЕ ЧИТАННЯ: git rev-parse/status/log/rev-list, docker ps/inspect.
# Без git fetch: порівняння з уже наявним origin/main. URL remote не друкується.
export LC_ALL=C GIT_OPTIONAL_LOCKS=0 GIT_TERMINAL_PROMPT=0
S='@STACK@'
g() { timeout 60 git -c safe.directory='*' "$@"; }
printf 'NOW\t%s\n' "$(date +%s)"
printf 'HOST\t%s\n' "$(hostname)"
printf 'STACK\t%s\n' "$S"
for r in "$S" "$S"/bots/* "$S"/sites/* "$S"/libs/*; do
  [ -d "$r/.git" ] || continue
  printf 'REPO\t%s\n' "$r"
  head=$(g -C "$r" rev-parse HEAD 2>/dev/null) || { printf 'ERR\t%s\tнема HEAD\n' "$r"; continue; }
  printf 'HEAD\t%s\t%s\t%s\t%s\n' "$r" "$head" "$(g -C "$r" log -1 --format=%ct 2>/dev/null)" \
    "$(g -C "$r" rev-parse --abbrev-ref HEAD 2>/dev/null)"
  g -C "$r" status --porcelain 2>/dev/null | head -40 | while IFS= read -r l; do printf 'ST\t%s\t%s\n' "$r" "$l"; done
  ab=$(g -C "$r" rev-list --left-right --count HEAD...origin/main 2>/dev/null) \
    && printf 'AB\t%s\t%s\n' "$r" "$ab" || printf 'NOORIGIN\t%s\n' "$r"
  printf 'HASHES\t%s\t%s\n' "$r" "$(g -C "$r" rev-list --abbrev-commit --abbrev=7 -n 4000 HEAD 2>/dev/null | tr '\n' ' ')"
done
if command -v docker >/dev/null 2>&1; then
  for c in $(timeout 60 docker ps -q); do
    info=$(timeout 30 docker inspect -f '{{.Name}}|{{.Image}}|{{index .Config.Labels "com.docker.compose.project.working_dir"}}|{{index .Config.Labels "com.docker.compose.project.config_files"}}|{{index .Config.Labels "com.docker.compose.service"}}' "$c" 2>/dev/null)
    IFS='|' read -r name img wd cfs svc <<< "$info"
    [ -n "$wd" ] && [ -d "$wd" ] || continue
    ic=$(timeout 30 docker image inspect -f '{{.Created}}' "$img" 2>/dev/null) || continue
    ts=$(date -d "$ic" +%s 2>/dev/null) || continue
    built=0
    for cf in ${cfs//,/ }; do
      [ -f "$cf" ] || continue
      b=$(awk -v s="$svc" '/^  [A-Za-z0-9_.-]+:/ {cur=$1; sub(":", "", cur)} cur==s && /^    build:/ {f=1} END {print f+0}' "$cf")
      [ "$b" = 1 ] && built=1
    done
    top=$(g -C "$wd" rev-parse --show-toplevel 2>/dev/null) || continue
    if [ "$top" = "$S" ]; then last=$(g -C "$wd" log -1 --format=%ct -- . __NON_CODE__ 2>/dev/null)
    else last=$(g -C "$top" log -1 --format=%ct -- . __NON_CODE__ 2>/dev/null); fi
    printf 'CTR\t%s\t%s\t%s\t%s\t%s\n' "$top" "${name#/}" "$ts" "$built" "$last"
  done
fi
printf 'END\n'
"""


def build_script(stack: str = STACK_VPS) -> str:
    return VPS_SCRIPT.replace("@STACK@", stack).replace("__NON_CODE__", " ".join(f"'{p}'" for p in NON_CODE))


@dataclass
class VpsRepo:
    path: str
    head: str = ""
    commit_time: int = 0
    branch: str = ""
    status: list[str] = field(default_factory=list)
    ahead: int | None = None
    behind: int | None = None
    no_origin: bool = False
    hashes: list[str] = field(default_factory=list)  # від HEAD назад


@dataclass
class VpsCtr:
    repo: str
    name: str
    image_created: int
    built: bool
    last_code: int | None


@dataclass
class Vps:
    now: int = 0
    host: str = ""
    repos: dict[str, VpsRepo] = field(default_factory=dict)
    ctrs: list[VpsCtr] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    ended: bool = False
    stack: str = STACK_VPS


def parse_vps(text: str) -> Vps:
    vps = Vps()
    for raw in text.splitlines():
        parts = raw.rstrip("\r").split("\t")
        tag = parts[0]
        try:
            if tag == "NOW":
                vps.now = int(parts[1])
            elif tag == "HOST":
                vps.host = parts[1]
            elif tag == "STACK":
                vps.stack = parts[1]
            elif tag == "REPO":
                vps.repos[parts[1]] = VpsRepo(parts[1])
            elif tag == "HEAD":
                r = vps.repos[parts[1]]
                r.head, r.commit_time, r.branch = parts[2], int(parts[3] or 0), parts[4] if len(parts) > 4 else ""
            elif tag == "ST":
                vps.repos[parts[1]].status.append("\t".join(parts[2:]))
            elif tag == "AB":
                r = vps.repos[parts[1]]
                r.ahead, r.behind = int(parts[2]), int(parts[3])
            elif tag == "NOORIGIN":
                vps.repos[parts[1]].no_origin = True
            elif tag == "HASHES":
                vps.repos[parts[1]].hashes = parts[2].split()
            elif tag == "CTR":
                last = int(parts[5]) if len(parts) > 5 and parts[5].strip() else None
                vps.ctrs.append(VpsCtr(parts[1], parts[2], int(parts[3]), parts[4] == "1", last))
            elif tag == "ERR":
                vps.errors.append(" ".join(parts[1:]))
            elif tag == "END":
                vps.ended = True
        except (ValueError, IndexError, KeyError):
            vps.errors.append(f"не розібрано: {raw[:100]}")
    return vps


def vps_name(path: str, stack: str = STACK_VPS) -> str:
    """Шлях на сервері → ім'я проєкту (`stack`, `bots/x`, `sites/y`)."""
    return path.removeprefix(stack).strip("/") or "stack"


def vps_findings(vps: Vps) -> list[Finding]:
    out: list[Finding] = []
    for r in vps.repos.values():
        name = vps_name(r.path, vps.stack)
        tracked = [s for s in r.status if not s.startswith("??")]
        untracked = [s for s in r.status if s.startswith("??")]
        if tracked:
            files = ", ".join(s.split(None, 1)[-1] for s in tracked[:5])
            out.append(Finding(RED, name, f"прод: правки повз git у {len(tracked)} файлах ({files})",
                               "звірити з git: перенести правку в репо (коміт) або відкотити; деплой їх перетре"))  # fmt: skip
        if untracked:
            files = ", ".join(s.split(None, 1)[-1] for s in untracked[:5])
            out.append(Finding(INFO, name, f"прод: {len(untracked)} неслідкованих файлів ({files})",
                               "переконатись, що це дані/сліди, а не код повз git; зайве — у `.gitignore` або `backups/temp/`"))  # fmt: skip
        if r.ahead:
            out.append(Finding(RED, name, f"прод: {r.ahead} комітів, яких нема в origin/main",
                               "коміти лише на сервері — перенести в репо (push із сервера за згодою власника) або з'ясувати, звідки вони"))  # fmt: skip
        if r.behind:
            out.append(Finding(YELLOW, name, f"прод відстає від origin/main на {r.behind} комітів",
                               "деплой не зроблено: якщо навмисно — лишити в «Кроках деплою»; якщо ні — `git pull --ff-only` за згодою власника"))  # fmt: skip
        if r.no_origin:
            out.append(Finding(INFO, name, "прод: нема `origin/main` (нема remote або іншої назви гілки)",
                               "перевірити remote репо на сервері"))  # fmt: skip
        if r.branch and r.branch not in ("main", "HEAD"):
            out.append(Finding(INFO, name, f"прод на гілці `{r.branch}`, а не `main`", "підтвердити, що це навмисно"))
    for c in vps.ctrs:
        if not c.built or c.last_code is None or c.image_created >= c.last_code:
            continue  # образ із реєстру (нема `build:` у compose) або зібраний після останньої зміни коду
        days = (c.last_code - c.image_created) / 86400
        lvl = INFO if c.repo == vps.stack else YELLOW  # для stack міряється лише тека compose — наближено
        out.append(Finding(lvl, vps_name(c.repo, vps.stack), f"контейнер `{c.name}`: образ старший за останній коміт коду на {days:.1f} дн",
                           "код у репо новіший за образ — можливо, не перезібрано (коміт міг не стосуватись цього образу): перевірити, за потреби перезібрати за згодою власника"))  # fmt: skip
    if not vps.ended:
        out.append(Finding(INFO, "—", "вивід сервера обірвано (нема END)", "повторити прогін скрипта"))
    for e in vps.errors:
        out.append(Finding(INFO, "—", f"сервер: {e[:120]}", "розібрати вручну"))
    return out


# ---------------------------------------------------------------- локальні репо


def discover(root: Path) -> list[tuple[str, Path]]:
    """`stack`, `bots/*`, `sites/*`, `libs/*` із текою `.git` (воркдерева з файлом `.git` і тека без git — пропуск)."""
    found = [("stack", root)] if (root / ".git").is_dir() else []
    for group in GROUPS:
        base = root / group
        if base.is_dir():
            found += [(f"{group}/{p.name}", p) for p in sorted(base.iterdir()) if (p / ".git").is_dir()]
    return found


def git(path: Path, *args: str, timeout: int = 60) -> str | None:
    env = {"GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
    try:
        p = subprocess.run(  # noqa: S603
            ["git", "-c", "core.quotepath=off", "-c", "credential.interactive=never", "-C", str(path), *args],  # noqa: S607
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
            env={**os.environ, **env},
        )  # fmt: skip
    except (subprocess.TimeoutExpired, OSError):
        return None
    return p.stdout if p.returncode == 0 else None


def local_findings(name: str, path: Path, fetch: bool) -> list[Finding]:
    out: list[Finding] = []
    if fetch and git(path, "fetch", "--quiet", "origin", timeout=90) is None:
        out.append(Finding(INFO, name, "`git fetch` не вдався (мережа, права або нема remote)", "порівняння з origin може бути застарілим"))  # fmt: skip
    branch = (git(path, "rev-parse", "--abbrev-ref", "HEAD") or "").strip()
    status = [ln for ln in (git(path, "status", "--porcelain") or "").splitlines() if ln.strip()]
    tracked = [s for s in status if not s.startswith("??")]
    untracked = [s for s in status if s.startswith("??")]
    if status:
        names = ", ".join(s[3:] for s in (tracked + untracked)[:5])
        out.append(Finding(YELLOW, name, f"{len(tracked)} змінених і {len(untracked)} нових файлів без коміту ({mask(names)})",
                           "закомітити (свої файли) або відкинути; чужі паралельні правки не чіпати"))  # fmt: skip
    up = (git(path, "rev-parse", "--abbrev-ref", "@{u}") or "").strip()
    if not up:
        up = "origin/main" if git(path, "rev-parse", "--verify", "-q", "origin/main") else ""
    if not up:
        out.append(Finding(INFO, name, "нема upstream і `origin/main`", "перевірити remote"))
        return out
    counts = (git(path, "rev-list", "--left-right", "--count", f"HEAD...{up}") or "").split()
    if len(counts) == 2:
        ahead, behind = int(counts[0]), int(counts[1])
        if ahead:
            out.append(Finding(YELLOW, name, f"{ahead} комітів без push (`{branch}` → `{up}`)",
                               "push — лише за окремою згодою власника"))  # fmt: skip
        if behind:
            out.append(Finding(YELLOW, name, f"відстає від `{up}` на {behind} комітів",
                               "`git pull --ff-only` (якщо дерево чисте)"))  # fmt: skip
    if branch not in ("main", "HEAD", ""):
        out.append(
            Finding(
                INFO, name, f"дерево на гілці `{branch}`, а не `main`", "підтвердити, що це чиясь паралельна робота"
            )
        )
    return out


# ---------------------------------------------------------------- «Прод ≠ git»

PROD_GIT_HEAD = re.compile(r"^##\s+Прод\s*≠\s*git\s*$")
COMMENT = re.compile(r"<!--.*?-->")


def prod_git_records(path: Path) -> list[str]:
    """Записи розділу `## Прод ≠ git` у `dev/docs/BACKLOG.md` проєкту (порожньо — розділу нема або «Немає»)."""
    f = path / "dev" / "docs" / "BACKLOG.md"
    if not f.is_file():
        return []
    out: list[str] = []
    inside = False
    for ln in f.read_text(encoding="utf-8", errors="replace").splitlines():
        if ln.startswith("## "):
            inside = bool(PROD_GIT_HEAD.match(ln.strip()))
            continue
        text = COMMENT.sub("", ln).strip()
        if inside and text and text.rstrip(".").lower() not in ("немає", "нема"):
            out.append(text)
    return out


def downgrade_recorded(findings: list[Finding], recorded: set[str]) -> list[Finding]:
    """🔴 прод-розбіжності проєкту із записом у «Прод ≠ git» → ℹ️ «записано — звірити запис» (не ховати)."""
    out = []
    for f in findings:
        if f.level == RED and f.project in recorded and f.what.startswith("прод:"):
            f = Finding(INFO, f.project, f"{f.what} — записано в «Прод ≠ git» проєкту",
                        "звірити запис у BACKLOG: чи збігається з тим, що на проді, чи ще актуальний")  # fmt: skip
        out.append(f)
    return out


# ---------------------------------------------------------------- документи

HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
BULLET = re.compile(r"^[-*]\s+")
HASH_TICKS = re.compile(r"`([0-9a-f]{7,40})`")
CLAIM = re.compile(r"(?:на\s+VPS|на\s+сервері|на\s+проді)[^`\n]{0,25}`([0-9a-f]{7,40})`", re.I)
DATE_RX = re.compile(r"\b20\d\d-[01]\d-[0-3]\d\b")
PLAN_HEAD = re.compile(r"^ПЛАН_(\d+)")
ITEM = re.compile(r"^[-*]\s*\[(.)\]\s")
DEPLOY = "Кроки деплою"
# Перші слова назв, що трапляються в тексті сам по собі (не вказівка на проєкт).
GENERIC_STEMS = {"telegram", "stack"}


def is_hash(token: str) -> bool:
    return any(c.isdigit() for c in token) and any(c in "abcdef" for c in token)


def hashes_in(text: str) -> list[str]:
    seen: list[str] = []
    for m in HASH_TICKS.finditer(text):
        h = m.group(1)[:7]
        if is_hash(m.group(1)) and h not in seen:
            seen.append(h)
    return seen


def headings(lines: list[str]) -> list[tuple[int, int, str]]:
    out = []
    fence = False
    for i, ln in enumerate(lines):
        if ln.startswith("```"):
            fence = not fence
        m = None if fence else HEADING.match(ln)
        if m:
            out.append((i, len(m.group(1)), m.group(2)))
    return out


def deploy_units(lines: list[str]) -> list[tuple[int, str, str]]:
    """Блоки «Кроків деплою»: (рядок, заголовок, текст). Зона — від заголовка з «Кроки деплою» до наступного
    заголовка того ж чи вищого рівня без цих слів; усередині ділиться за заголовками й за абзацами, що починаються з `**`."""
    heads = headings(lines)
    units: list[tuple[int, str, str]] = []
    i = 0
    while i < len(heads):
        idx, lvl, title = heads[i]
        if DEPLOY not in title:
            i += 1
            continue
        end_line, j = len(lines), i + 1
        while j < len(heads):
            if heads[j][1] <= lvl and DEPLOY not in heads[j][2]:
                end_line = heads[j][0]
                break
            j += 1
        zone_heads = {h[0]: h[2] for h in heads[i : j if j < len(heads) else len(heads)]}
        cur_line, cur_title, buf = idx, title, []
        for n in range(idx + 1, end_line):
            ln = lines[n]
            new_title = zone_heads.get(n)
            para = ln.startswith("**") and (n == idx + 1 or not lines[n - 1].strip())
            if new_title is not None or para:
                units.append((cur_line, cur_title, "\n".join(buf)))
                cur_line, cur_title, buf = n, new_title if new_title is not None else ln.strip("* ")[:80], [ln]
            else:
                buf.append(ln)
        units.append((cur_line, cur_title, "\n".join(buf)))
        while i < len(heads) and heads[i][0] < end_line:
            i += 1
    return units


def chunks(lines: list[str]) -> list[tuple[int, str]]:
    """Пункти списку й абзаци: (перший рядок, текст)."""
    out: list[tuple[int, str]] = []
    cur: list[str] = []
    start = 0
    for n, ln in enumerate([*lines, ""]):
        boundary = not ln.strip() or HEADING.match(ln) or (BULLET.match(ln) and cur)
        if boundary and cur:
            out.append((start + 1, " ".join(s.strip() for s in cur)))
            cur = []
        if ln.strip() and not HEADING.match(ln):
            if not cur:
                start = n
            cur.append(ln)
    return out


def project_keys(names: list[str]) -> dict[str, list[str]]:
    keys: dict[str, list[str]] = {}
    for n in names:
        base = n.rsplit("/", 1)[-1].lower()
        stem = re.split(r"[-_.]", base)[0]
        keys[n] = [base] + ([stem] if len(stem) >= 5 and stem not in GENERIC_STEMS else [])
    return keys


def mentioned(text: str, keys: dict[str, list[str]]) -> list[str]:
    low = text.lower()
    return [n for n, ks in keys.items() if any(re.search(rf"(?<![\w-]){re.escape(k)}(?![\w])", low) for k in ks)]


def blame_age(path: Path, line: int) -> float | None:
    out = git(path.parent, "blame", "-L", f"{line},{line}", "--porcelain", "--", path.name)
    m = re.search(r"^author-time (\d+)", out or "", re.M)
    if not m:
        return None
    return (datetime.now().timestamp() - int(m.group(1))) / 86400


def doc_findings(
    name: str,
    root: Path,
    vps: Vps | None,
    names: list[str],
    age_of: Callable[[Path, int], float | None] = blame_age,
) -> list[Finding]:
    out: list[Finding] = []
    by_proj: dict[str, list[VpsRepo]] = {}
    for r in vps.repos.values() if vps else ():
        by_proj.setdefault(vps_name(r.path, vps.stack), []).append(r)
    keys = project_keys(sorted(set(names) | set(by_proj)))
    for rel in ("dev/docs/BACKLOG.md",):
        path = root / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        tag = f"{rel.removeprefix('dev/')}"
        # 1. Кроки деплою, коміт яких уже на сервері; ✅-блоки, що не перенесені в архів.
        for line, title, body in deploy_units(lines):
            known = []
            for h in hashes_in(title + "\n" + body):
                homes = [p for p, rs in by_proj.items() if any(h in r.hashes for r in rs)]
                if homes:
                    own = name in homes
                    known.append(f"`{h}`" + ("" if own or name == "stack" else f" ({', '.join(homes)})"))
            done_mark = "✅" in title
            if known:
                out.append(Finding(YELLOW, name, f"{tag}:{line + 1} «{title[:70]}»: коміт(и) {', '.join(known[:4])} уже в HEAD на сервері, а крок лишився в «Кроках деплою»",
                                   "перевірити, чи крок виконано; виконаний — перенести в `archive/DEPLOY_HISTORY.md` (дата, коміт, що перевірено)"))  # fmt: skip
            elif done_mark:
                out.append(Finding(YELLOW, name, f"{tag}:{line + 1} «{title[:70]}»: позначено ✅, але лишився в «Кроках деплою»",
                                   "перенести в `archive/DEPLOY_HISTORY.md` (тут лише невиконане)"))  # fmt: skip
        # 2. [~] старші за 3 дні.
        for n, ln in enumerate(lines, 1):
            if re.match(r"^[-*]\s*\[~\]", ln):
                age = age_of(path, n)
                if age is not None and age > STALE_PROGRESS_DAYS:
                    out.append(Finding(YELLOW, name, f"{tag}:{n} `[~]` висить {age:.0f} дн: «{ln[:70]}»",
                                       "довести до `[x]`, повернути в `[ ]` або поставити `[!]` з питанням"))  # fmt: skip
        # 3. План із усіма [x], не заархівований; план без блоку в BACKLOG.
        plan_dir = path.parent
        sections: dict[str, list[str]] = {}
        sec_line: dict[str, int] = {}
        for idx, lvl, title in headings(lines):
            m = PLAN_HEAD.match(title)
            if m and lvl == 2:
                end = next((j for j, l2, _ in headings(lines) if j > idx and l2 <= 2), len(lines))
                items = [m2.group(1) for ln in lines[idx + 1 : end] if (m2 := ITEM.match(ln))]
                sections[m.group(1)] = items
                sec_line[m.group(1)] = idx + 1
        for num, items in sections.items():
            plan_files = sorted(plan_dir.glob(f"ПЛАН_{num}*.md"))
            if items and all(i.lower() == "x" for i in items) and plan_files:
                out.append(Finding(YELLOW, name, f"{tag}:{sec_line[num]} ПЛАН_{num}: усі {len(items)} пунктів `[x]`, але план не в `archive/`",
                                   "архівувати за розділом «Завершення плану» `dev/docs/rules/ORCHESTRATOR.md` (за згодою власника)"))  # fmt: skip
        for f in sorted(plan_dir.glob("ПЛАН_*.md")):
            num = re.match(r"ПЛАН_(\d+)", f.name).group(1)  # type: ignore[union-attr]
            if num not in sections:
                out.append(Finding(INFO, name, f"{f.relative_to(root).as_posix()}: плану нема блоку в `{tag}` і він не в `archive/`",
                                   "якщо план закрито — архівувати; якщо ні — повернути блок у BACKLOG"))  # fmt: skip
        # 4. «Відкриті питання»: закриті `[x]` з датою рішення мають бути в архіві.
        heads = headings(lines)
        for k, (idx, lvl, title) in enumerate(heads):
            if "Відкриті питання" not in title:
                continue
            end = next((j for j, l2, _ in heads[k + 1 :] if l2 <= lvl), len(lines))
            for n, text_ in chunks(lines[idx + 1 : end]):
                if (m := ITEM.match(text_)) and m.group(1).lower() == "x":
                    d = DATE_RX.search(text_)
                    out.append(Finding(YELLOW, name, f"{tag}:{idx + 1 + n} вирішене питання лишилось у «Відкритих питаннях»"
                                       + (f" (дата {d.group(0)})" if d else "") + f": «{text_[:70]}»",
                                       "перенести в `archive/DEPLOY_HISTORY.md` з датою й рішенням"))  # fmt: skip
        # 5. Абзаци про рішення власника з датою — матеріал для ручного розбору; заявлений коміт прод ≠ HEAD.
        seen_claims: set[tuple[str, str]] = set()
        stale: dict[str, list[tuple[int, str, int, str]]] = {}
        unknown: list[tuple[int, str, str]] = []
        for n, text_ in chunks(lines):
            if re.search(r"Рішення власника", text_, re.I) and DATE_RX.search(text_) and not ITEM.match(text_):
                out.append(Finding(INFO, name, f"{tag}:{n} «{text_[:80]}…» — питання/рішення з датою",
                                   "ручний розбір: звірити з `DECISIONS.md`/`DEPLOY_HISTORY.md`, чи не вирішено після цієї дати"))  # fmt: skip
            if not vps:
                continue
            for m in CLAIM.finditer(text_):
                full = m.group(1)
                if not is_hash(full):
                    continue
                h = full[:7]
                cands = [c for c in (mentioned(text_, keys) or [name]) if c in by_proj]
                if not cands or (h, tag) in seen_claims:
                    continue
                seen_claims.add((h, tag))
                hit = [(c, r) for c in cands for r in by_proj[c] if h in r.hashes]
                if not hit:  # хеш міг бути з іншого репо — шукаємо в усіх
                    hit = [(c, r) for c, rs in by_proj.items() for r in rs if h in r.hashes]
                if not hit:
                    unknown.append((n, h, ", ".join(cands)))
                for c, r in hit:
                    pos = r.hashes.index(h)
                    if pos:
                        stale.setdefault(c, []).append((n, h, pos, r.head[:7]))
        for c, rows in stale.items():
            n, h, pos, head = rows[0]
            if len(rows) == 1:
                out.append(Finding(YELLOW, name, f"{tag}:{n} «на сервері `{h}`» ({c}), а там уже `{head}` (+{pos} комітів)",
                                   "оновити пункт: що саме зараз на проді"))  # fmt: skip
            else:
                lines_ = ", ".join(str(r[0]) for r in rows[:6])
                out.append(Finding(INFO, name, f"{tag}: {len(rows)} заявлень «на сервері `<коміт>`» про {c} (рядки {lines_}) відстають від HEAD `{head}`",
                                   "якщо це історичні записи (знімок на дату) — лишити; якщо поточний стан — оновити"))  # fmt: skip
        for n, h, cands_ in unknown:
            out.append(Finding(YELLOW, name, f"{tag}:{n} «на сервері `{h}`» ({cands_}): цього коміту нема в історії жодного репо на сервері",
                               "документ застарів (інша гілка/історія) — звірити з `git log` на сервері і виправити"))  # fmt: skip
    return out


# ---------------------------------------------------------------- звіт


def render(findings: list[Finding], day: str, host: str = "", local: bool = True, prod: bool = False) -> str:
    counts = {lv: sum(1 for f in findings if f.level == lv) for lv in (RED, YELLOW, INFO)}
    out = [f"# Звірка документів, коду, GitHub і проду — {day}", ""]
    out.append(f"Підсумок: {RED} {counts[RED]}, {YELLOW} {counts[YELLOW]}, {INFO} {counts[INFO]}. "
               f"Джерела: документи — так; локальні репо — {'так' if local else 'ні'}; "
               f"прод — {('так, хост `' + host + '`') if prod else 'ні (немає виводу скрипта)'}.")  # fmt: skip
    out.append("Сканер лише читає; виправлення — окремі кроки (push і зміни на сервері — за згодою власника).")
    for lv in (RED, YELLOW, INFO):
        rows = [f for f in findings if f.level == lv]
        out += ["", f"## {LEVEL_TITLES[lv]} ({len(rows)})", ""]
        if not rows:
            out.append("Нема.")
            continue
        out += ["| Проєкт | Що не так | Що зробити |", "|---|---|---|"]
        for f in sorted(rows, key=lambda x: (x.project, x.what)):
            what = f.what.replace("|", "\\|")
            out.append(f"| {f.project} | {what} | {f.todo.replace('|', chr(92) + '|')} |")
    out.append("")
    return mask("\n".join(out))


def collect(root: Path, vps: Vps | None, fetch: bool, local: bool = True) -> list[Finding]:
    repos = discover(root)
    names = [n for n, _ in repos]
    findings: list[Finding] = []
    for name, path in repos:
        if local:
            findings += local_findings(name, path, fetch)
        findings += doc_findings(name, path, vps, names)
    if vps:
        findings += vps_findings(vps)
    recorded = {n for n, p in repos if prod_git_records(p)}
    findings = downgrade_recorded(findings, recorded)
    seen: set[tuple[str, str, str, str]] = set()
    unique = []
    for f in findings:
        key = (f.level, f.project, f.what, f.todo)
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("script", help="надрукувати bash-скрипт збору для сервера")
    sp.add_argument("--stack", default=STACK_VPS, help=f"тека стека на сервері (типово {STACK_VPS})")
    sp.add_argument("--out", type=Path, help="файл для скрипта (типово stdout)")
    rp = sub.add_parser("report", help="звіт: локальні репо, документи, прод (якщо дано вивід скрипта)")
    rp.add_argument("output", type=Path, nargs="?", help="вивід скрипта із сервера")
    rp.add_argument(
        "--root", type=Path, default=Path(__file__).resolve().parents[3], help="корінь стека (з bots/ і sites/)"
    )
    rp.add_argument("--md", type=Path, help="куди писати звіт (за замовчуванням stdout)")
    rp.add_argument("--no-fetch", action="store_true", help="не робити git fetch локально")
    rp.add_argument("--no-local", action="store_true", help="пропустити локальні git-перевірки (лише документи й прод)")
    rp.add_argument("--date", default=date.today().isoformat())
    args = ap.parse_args(argv)
    if args.cmd == "script":
        script = build_script(args.stack.rstrip("/")).encode("utf-8")  # байти: на Windows без CRLF
        if args.out:
            args.out.write_bytes(script)
        else:
            sys.stdout.buffer.write(script)
        return 0
    vps = parse_vps(args.output.read_text(encoding="utf-8", errors="replace")) if args.output else None
    findings = collect(args.root.resolve(), vps, fetch=not args.no_fetch, local=not args.no_local)
    text = render(findings, args.date, vps.host if vps else "", local=not args.no_local, prod=vps is not None)
    if args.md:
        args.md.write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.buffer.write(text.encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
