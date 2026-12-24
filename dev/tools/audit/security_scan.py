"""Статичний скан безпеки коду й секретів усіх репо стека: semgrep + gitleaks.

Порядок роботи й тлумачення звіту — dev/maintenance/rules/SECURITY_AUDIT.md.

Що робить (лише читає репо; нічого в них не пише):
  1. Обходить репо: сам стек, bots/*, sites/*, libs/* з `.git` (або ті, що в --only).
  2. semgrep з офлайн-кешу правил (p/python, p/django, p/flask, p/javascript, p/secrets) — нативно з venv модуля або
     через Docker-образ `semgrep/semgrep:<версія>`; `--metrics=off`, назовні нічого не йде.
  3. gitleaks: історія git (усі коміти) і незакомічені зміни (`--pre-commit`, `--staged`) кожного репо.
  4. Зводить у один формат (проєкт, файл:рядок, правило, рівень), секрет — лише тип і перші 4 символи;
     сирий JSON gitleaks лежить у тимчасовій теці й видаляється одразу після розбору.
  5. Позначає свідомі винятки з dev/maintenance/security_allow.json (правило + місце → причина).

Інструменти ставляться поза репо (тека STACK_SECURITY_TOOLS; типово `vps-workbench/security` у %LOCALAPPDATA%
чи ~/.cache):
    python dev/tools/audit/security_scan.py install     # venv + semgrep, gitleaks із SHA256, кеш правил
Скан (з кореня стека; --root — інша копія, напр. головна, коли запуск із worktree):
    python dev/tools/audit/security_scan.py scan --md dev/maintenance/reports/security_<дата>_raw.md
    python dev/tools/audit/security_scan.py scan --only stack sites/my_shop --semgrep docker

Мережа — лише в `install` (pypi.org, github.com/gitleaks, semgrep.dev/c/p/<набір>). Скан офлайн.
"""

# ruff: noqa: S603, S607  # команди — фіксовані інструменти (semgrep, gitleaks, docker, git), аргументи з коду

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ALLOW_FILE = ROOT / "dev/maintenance/security_allow.json"
REQUIREMENTS = Path(__file__).with_name("requirements.txt")
GROUPS = ("bots", "libs", "sites")  # теки, у яких лежать окремі проєкти

# Версія semgrep — у requirements.txt поруч: її бачить щотижневий огляд залежностей. Docker-образ має той самий тег.
SEMGREP_VERSION = re.search(r"^semgrep==(\S+)", REQUIREMENTS.read_text(encoding="utf-8"), re.M)[1]
SEMGREP_IMAGE = f"semgrep/semgrep:{SEMGREP_VERSION}"
GITLEAKS_VERSION = "8.30.1"  # та сама, що в .github/workflows/ci.yml
# SHA256 архівів gitleaks — з gitleaks_<версія>_checksums.txt релізу; звіряється і з цим списком, і з файлом релізу.
GITLEAKS_SHA256 = {
    "windows_x64.zip": "d29144deff3a68aa93ced33dddf84b7fdc26070add4aa0f4513094c8332afc4e",
    "linux_x64.tar.gz": "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb",
    "linux_arm64.tar.gz": "e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080",
    "darwin_arm64.tar.gz": "b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5",
}
RULESETS = ("python", "django", "flask", "javascript", "secrets")
RULES_URL = "https://semgrep.dev/c/p/{name}"
GITLEAKS_URL = "https://github.com/gitleaks/gitleaks/releases/download/v{v}/{f}"
UA = {"User-Agent": "stack-security-scan/1.0 (+python-urllib)"}

EXCLUDES = ("node_modules", ".venv", "venv", "_venv", "dist", "build", "vendor", "*.min.js", "frozen")
SECRET_PREVIEW = 4  # скільки перших символів секрету показувати у звіті
SECRET_MIN_LEN = 12  # коротший секрет — без жодного символу, лише довжина
MESSAGE_MAX = 160
TOKEN_RE = re.compile(r"[A-Za-z0-9_\-+/=]{16,}")
RUN_TIMEOUT = 1800


# ---------------------------------------------------------------- моделі


@dataclass
class Finding:
    project: str
    file: str
    line: int
    rule: str
    level: str  # ERROR | WARNING | INFO | SECRET
    tool: str  # semgrep | gitleaks
    message: str = ""
    secret_type: str = ""
    secret_preview: str = ""  # перші 4 символи + «…», або «…(N симв.)»
    where: str = ""  # gitleaks: «у дереві» | «лише в історії» | «незакомічене»
    commit: str = ""  # короткий хеш першого коміту, де знайдено
    commits: int = 0
    allowed: str = ""  # причина з security_allow.json
    _key: str = field(default="", repr=False)  # для склеювання однакових секретів (хеш, не сам секрет)

    def place(self) -> str:
        return f"{self.project}/{self.file}"


@dataclass
class Tools:
    """Як запускати інструменти. Тест підставляє сюди заглушки."""

    semgrep: list[str] | None = None  # префікс команди; None — недоступний
    semgrep_docker: bool = False
    rules: list[Path] = field(default_factory=list)
    secret_rules: set[str] = field(default_factory=set)  # ID правил із p/secrets
    gitleaks: list[str] | None = None
    notes: list[str] = field(default_factory=list)  # рядки «Стан інструментів» у звіт


# ---------------------------------------------------------------- маскування


def mask_secret(secret: str) -> str:
    """Лише перші 4 символи; короткий секрет — жодного символу, тільки довжина."""
    secret = secret.strip()
    if len(secret) < SECRET_MIN_LEN:
        return f"…({len(secret)} симв.)"
    return secret[:SECRET_PREVIEW] + "…"


def scrub(text: str, secrets: list[str]) -> str:
    """Прибрати з тексту відомі секрети й усе, схоже на токен (≥ 16 символів, літери й цифри), обрізати."""
    for s in secrets:
        s = s.strip()
        if len(s) >= 4 and s in text:
            text = text.replace(s, mask_secret(s))
    text = TOKEN_RE.sub(lambda m: mask_secret(m.group()) if _tokenish(m.group()) else m.group(), text)
    text = " ".join(text.split())
    return text if len(text) <= MESSAGE_MAX else text[: MESSAGE_MAX - 1] + "…"


def _tokenish(s: str) -> bool:
    return any(c.isdigit() for c in s) and any(c.isalpha() for c in s)


def is_secret_rule(rule: str, secret_rules: set[str] | frozenset[str] = frozenset()) -> bool:
    """Правило з набору p/secrets або явно про вшитий секрет (не «csrf-token» і не «password-empty-string»)."""
    r = rule.lower()
    return rule in secret_rules or any(w in r for w in ("hardcoded", ".secrets.", "-secret"))


def rules_prefix(rules: list[Path], docker: bool) -> str:
    """semgrep дописує до ID правила шлях файла конфігу крапками: `C.Users.….rules.` / `rules.` у Docker."""
    if docker or not rules:
        return "rules."
    return re.sub(r"[\\/:]+", ".", str(rules[0].parent)).strip(".") + "."


def load_secret_rules(file: Path) -> set[str]:
    if not file.exists():
        return set()
    text = file.read_text(encoding="utf-8", errors="replace")
    return {m.group(1) for m in re.finditer(r"^- id:\s*(\S+)", text, re.MULTILINE)}


# ---------------------------------------------------------------- проєкти


def list_projects(root: Path, only: list[str] | None) -> tuple[list[tuple[str, Path]], list[str]]:
    """[(назва, тека)] git-репо; другий список — теки без git (поза скануванням)."""
    if only:
        cands = [(o.strip("/\\") or "stack", root if o in ("stack", ".") else root / o) for o in only]
    else:
        cands = [("stack", root)]
        for group in GROUPS:
            base = root / group
            if base.is_dir():
                cands += [(f"{group}/{p.name}", p) for p in sorted(base.iterdir()) if p.is_dir()]
    projects, skipped = [], []
    for name, path in cands:
        if (path / ".git").exists():
            projects.append((name, path))
        else:
            skipped.append(name)
    return projects, skipped


# ---------------------------------------------------------------- semgrep


def semgrep_args(rules: list[Path], docker: bool, project: str) -> list[str]:
    args = ["scan", "--json", "--quiet", "--metrics=off", "--disable-version-check", "--timeout", "30"]
    if os.name == "nt" and not docker:
        # Нативний semgrep на Windows (бета) з кількома воркерами губить знахідки між прогонами; з одним —
        # стабільно повний набір і навіть швидше.
        args += ["--jobs", "1"]
    for r in rules:
        args += ["--config", f"/rules/{r.name}" if docker else str(r)]
    excludes = list(EXCLUDES) + (list(GROUPS) if project == "stack" else [])
    for e in excludes:
        args += ["--exclude", e]
    return args + ["/src" if docker else "."]


def run_semgrep(tools: Tools, project: str, path: Path) -> tuple[str | None, str]:
    """(JSON-рядок або None, помилка)."""
    if not tools.semgrep:
        return None, "недоступний"
    cmd = list(tools.semgrep)
    if tools.semgrep_docker:
        rules_dir = tools.rules[0].parent if tools.rules else path
        cmd += ["-v", f"{path}:/src:ro", "-v", f"{rules_dir}:/rules:ro", SEMGREP_IMAGE, "semgrep"]
    cmd += semgrep_args(tools.rules, tools.semgrep_docker, project)
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "SEMGREP_SEND_METRICS": "off"}
    try:
        proc = subprocess.run(cmd, cwd=path, capture_output=True, timeout=RUN_TIMEOUT, env=env)
    except subprocess.TimeoutExpired:
        return None, f"перевищено {RUN_TIMEOUT} с"
    except OSError as exc:
        return None, str(exc)
    out = proc.stdout.decode("utf-8", errors="replace").strip()
    if out.startswith("{"):
        return out, ""
    err = proc.stderr.decode("utf-8", errors="replace").strip().splitlines()
    return None, f"код {proc.returncode}: {(err[-1] if err else 'без виводу')[:200]}"


def parse_semgrep(text: str, project: str, path: Path, tools: Tools | None = None) -> tuple[list[Finding], int]:
    """Результати semgrep → Finding (без дублів одного правила з кількох наборів); другий — помилки розбору."""
    tools = tools or Tools()
    prefix = rules_prefix(tools.rules, tools.semgrep_docker)
    data = json.loads(text)
    found: list[Finding] = []
    seen: set[tuple[str, int, str]] = set()
    for r in data.get("results", []):
        rel = str(r.get("path", "")).replace("\\", "/").removeprefix("/src/").removeprefix("./")
        rule = str(r.get("check_id", "")).removeprefix(prefix)
        if (rel, int((r.get("start") or {}).get("line") or 0), rule) in seen:
            continue
        seen.add((rel, int((r.get("start") or {}).get("line") or 0), rule))
        extra = r.get("extra", {}) or {}
        start, end = r.get("start", {}) or {}, r.get("end", {}) or {}
        matched = _matched_text(path / rel, start.get("offset"), end.get("offset"))
        f = Finding(
            project=project,
            file=rel,
            line=int(start.get("line") or 0),
            rule=rule,
            level=str(extra.get("severity", "INFO")).upper(),
            tool="semgrep",
        )
        if is_secret_rule(rule, tools.secret_rules):
            f.level = "SECRET"
            f.secret_type = rule.rsplit(".", 1)[-1]
            f.secret_preview = mask_secret(matched) if matched else ""
        else:
            f.message = scrub(str(extra.get("message", "")), [matched] if matched else [])
        found.append(f)
    return found, len(data.get("errors", []) or [])


def _matched_text(file: Path, a, b) -> str:
    if not isinstance(a, int) or not isinstance(b, int) or b <= a:
        return ""
    try:
        return file.read_bytes()[a:b].decode("utf-8", errors="replace")
    except OSError:
        return ""


# ---------------------------------------------------------------- gitleaks

GITLEAKS_MODES = (("history", []), ("uncommitted", ["--pre-commit"]), ("staged", ["--staged"]))


def run_gitleaks(tools: Tools, path: Path, extra: list[str]) -> tuple[list[dict] | None, str]:
    """Сирі записи gitleaks (із секретами — лише в пам'яті) або (None, помилка). Файл звіту видаляється."""
    if not tools.gitleaks:
        return None, "недоступний"
    with tempfile.TemporaryDirectory(prefix="secscan_") as tmp:
        report = Path(tmp) / "leaks.json"
        cmd = [*tools.gitleaks, "git", *extra, "--report-format", "json", "--report-path", str(report)]
        cmd += ["--exit-code", "0", "--no-banner", "--log-level", "error", str(path)]
        try:
            proc = subprocess.run(cmd, cwd=path, capture_output=True, timeout=RUN_TIMEOUT)
        except subprocess.TimeoutExpired:
            return None, f"перевищено {RUN_TIMEOUT} с"
        except OSError as exc:
            return None, str(exc)
        if proc.returncode != 0 or not report.exists():
            err = proc.stderr.decode("utf-8", errors="replace").strip().splitlines()
            return None, f"код {proc.returncode}: {(err[-1] if err else 'без звіту')[:200]}"
        text = report.read_text(encoding="utf-8", errors="replace").strip() or "[]"
    return json.loads(text), ""


def tracked_files(path: Path) -> set[str] | None:
    """Файли HEAD репо (`git ls-files`); None — git не відповів (тоді «у дереві» — за наявністю файла)."""
    try:
        proc = subprocess.run(["git", "-C", str(path), "ls-files", "-z"], capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return {p for p in proc.stdout.decode("utf-8", errors="replace").split("\0") if p}


def parse_gitleaks(
    leaks: list[dict], project: str, path: Path, mode: str, tracked: set[str] | None = None
) -> list[Finding]:
    """Записи gitleaks → Finding: один на (файл, правило, секрет); секрет — лише маска й хеш для склеювання.

    «у дереві» — файл є в репо зараз (`tracked`) і досі містить секрет; інакше «лише в історії»."""
    groups: dict[str, Finding] = {}
    for leak in leaks:
        secret = str(leak.get("Secret") or leak.get("Match") or "")
        rel = str(leak.get("File", "")).replace("\\", "/").removeprefix("./")
        rule = str(leak.get("RuleID", "gitleaks"))
        key = hashlib.sha256(f"{project}\0{rel}\0{rule}\0{secret}".encode()).hexdigest()
        f = groups.get(key)
        if f is None:
            f = Finding(
                project=project,
                file=rel,
                line=int(leak.get("StartLine") or 0),
                rule=rule,
                level="SECRET",
                tool="gitleaks",
                secret_type=scrub(str(leak.get("Description") or rule), [secret]),
                secret_preview=mask_secret(secret),
                where="незакомічене" if mode != "history" else _where(path / rel, secret, rel, tracked),
                _key=key,
            )
            groups[key] = f
        commit = str(leak.get("Commit") or "")[:8]
        if commit:
            f.commits += 1
            f.commit = f.commit or commit
    return list(groups.values())


def _where(file: Path, secret: str, rel: str = "", tracked: set[str] | None = None) -> str:
    if tracked is not None and rel not in tracked:
        return "лише в історії"
    try:
        text = file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "лише в історії"
    return "у дереві" if secret and secret in text else "лише в історії"


# ---------------------------------------------------------------- винятки


def load_allow(path: Path) -> tuple[list[dict], list[str]]:
    """Записи винятків і помилки формату (виняток без причини не діє)."""
    if not path.exists():
        return [], []
    data = json.loads(path.read_text(encoding="utf-8"))
    entries, errors = [], []
    for i, e in enumerate(data.get("allow", [])):
        if not (isinstance(e, dict) and e.get("rule") and e.get("place") and str(e.get("reason", "")).strip()):
            errors.append(f"security_allow.json: запис {i} без rule/place/reason — не діє")
            continue
        entries.append(e)
    return entries, errors


def apply_allow(findings: list[Finding], entries: list[dict]) -> list[dict]:
    """Позначити винятки; повертає записи, що не збіглися ні з чим (кандидати на прибирання)."""
    used = set()
    for f in findings:
        for i, e in enumerate(entries):
            if fnmatch.fnmatchcase(f.rule, e["rule"]) and fnmatch.fnmatchcase(f.place(), e["place"]):
                f.allowed = str(e["reason"]).strip()
                used.add(i)
                break
    return [e for i, e in enumerate(entries) if i not in used]


# ---------------------------------------------------------------- скан


def scan(root: Path, only: list[str] | None, tools: Tools, allow: Path, docker_fallback: bool = True) -> dict:
    projects, skipped = list_projects(root, only)
    findings: list[Finding] = []
    errors: list[str] = []
    for name, path in projects:
        if tools.semgrep:
            out, err = run_semgrep(tools, name, path)
            if out is None and not tools.semgrep_docker and docker_fallback and shutil.which("docker"):
                tools.notes.append(f"semgrep нативно не відпрацював ({name}: {err}); далі через Docker {SEMGREP_IMAGE}")
                tools.semgrep, tools.semgrep_docker = ["docker", "run", "--rm"], True
                out, err = run_semgrep(tools, name, path)
            if out is None:
                errors.append(f"{name}: semgrep — {err}")
            else:
                got, parse_errors = parse_semgrep(out, name, path, tools)
                findings += got
                if parse_errors:
                    errors.append(f"{name}: semgrep не розібрав файлів — {parse_errors}")
        if tools.gitleaks:
            tracked = tracked_files(path)
            for mode, extra in GITLEAKS_MODES:
                leaks, err = run_gitleaks(tools, path, extra)
                if leaks is None:
                    errors.append(f"{name}: gitleaks ({mode}) — {err}")
                else:
                    findings += parse_gitleaks(leaks, name, path, mode, tracked)
    entries, allow_errors = load_allow(allow)
    unused = apply_allow(findings, entries)
    return {
        "date": date.today().isoformat(),
        "projects": [n for n, _ in projects],
        "skipped": skipped,
        "tools": tools.notes,
        "errors": errors + allow_errors,
        "findings": findings,
        "unused_allow": unused,
    }


# ---------------------------------------------------------------- звіт

LEVEL_ORDER = {"SECRET": 0, "ERROR": 1, "WARNING": 2, "INFO": 3}


def _cell(s: object) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def render_md(res: dict) -> str:
    fs: list[Finding] = res["findings"]
    active = sorted((f for f in fs if not f.allowed), key=lambda f: (LEVEL_ORDER.get(f.level, 9), f.project, f.file))
    allowed = [f for f in fs if f.allowed]
    out = [f"# Скан безпеки (semgrep + gitleaks) — {res['date']}", ""]
    out += ["## Стан інструментів", ""] + ([f"- {n}" for n in res["tools"]] or ["- —"])
    if res["skipped"]:
        out += [f"- Поза скануванням (без git): {', '.join(res['skipped'])}"]
    out += [f"- Помилка: {e}" for e in res["errors"]]
    out += ["", "## Підсумок", "", "| Проєкт | SECRET | ERROR | WARNING | INFO | винятки |", "|" + "---|" * 6]
    for p in res["projects"]:
        mine = [f for f in active if f.project == p]
        cnt = [sum(1 for f in mine if f.level == lv) for lv in ("SECRET", "ERROR", "WARNING", "INFO")]
        out.append(f"| {p} | " + " | ".join(map(str, cnt)) + f" | {sum(1 for f in allowed if f.project == p)} |")
    out += ["", f"## Знахідки ({len(active)})", ""]
    if active:
        out += ["| Рівень | Проєкт | Файл:рядок | Правило | Що | Де |", "|---|---|---|---|---|---|"]
        for f in active:
            what = f"{f.secret_type} `{f.secret_preview}`" if f.level == "SECRET" else f.message
            where = f.where
            if f.commit:
                where += f", коміт {f.commit}" + (f" (+{f.commits - 1})" if f.commits > 1 else "")
            cells = [f.level, f.project, f"{f.file}:{f.line}", f.rule, what, where]
            out.append("| " + " | ".join(_cell(c) for c in cells) + " |")
    else:
        out.append("Немає.")
    out += ["", f"## Свідомі винятки ({len(allowed)})", ""]
    for f in allowed:
        out.append(f"- {f.project}/{f.file}:{f.line} · {f.rule} — {f.allowed}")
    if res["unused_allow"]:
        out += ["", "## Винятки без збігу (прибрати зі security_allow.json?)", ""]
        out += [f"- {e['rule']} @ {e['place']} — {e['reason']}" for e in res["unused_allow"]]
    return "\n".join(out) + "\n"


def to_json(res: dict) -> str:
    data = {**res, "findings": [{k: v for k, v in asdict(f).items() if k != "_key"} for f in res["findings"]]}
    return json.dumps(data, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- інструменти


def default_tools_dir() -> Path:
    env = os.environ.get("STACK_SECURITY_TOOLS")
    if env:
        return Path(env)
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / ".cache") / "vps-workbench" / "security"


def _venv_exe(tools_dir: Path, name: str) -> Path:
    return tools_dir / "venv" / ("Scripts" if os.name == "nt" else "bin") / (name + (".exe" if os.name == "nt" else ""))


def _gitleaks_exe(tools_dir: Path) -> Path:
    return tools_dir / f"gitleaks-{GITLEAKS_VERSION}" / ("gitleaks.exe" if os.name == "nt" else "gitleaks")


def _platform_asset() -> str:
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
    if os.name == "nt":
        return f"windows_{arch}.zip"
    return f"{'darwin' if sys.platform == 'darwin' else 'linux'}_{arch}.tar.gz"


def detect_tools(tools_dir: Path, semgrep_mode: str = "auto", gitleaks_on: bool = True) -> Tools:
    t = Tools()
    rules = [tools_dir / "rules" / f"{n}.yml" for n in RULESETS]
    t.rules = [r for r in rules if r.exists()]
    t.secret_rules = load_secret_rules(tools_dir / "rules" / "secrets.yml")
    missing = [r.stem for r in rules if not r.exists()]
    stamp = tools_dir / "rules" / "STAMP.json"
    when = json.loads(stamp.read_text(encoding="utf-8")).get("date", "?") if stamp.exists() else "?"
    native = _venv_exe(tools_dir, "semgrep")
    if semgrep_mode == "off":
        t.notes.append("semgrep: вимкнено (--semgrep off)")
    elif not t.rules:
        t.notes.append("semgrep: немає офлайн-кешу правил — `security_scan.py install`")
    elif semgrep_mode in ("auto", "native") and native.exists():
        t.semgrep = [str(native)]
        t.notes.append(f"semgrep {SEMGREP_VERSION}: нативно з {native.parent.parent}")
    elif semgrep_mode in ("auto", "docker") and shutil.which("docker"):
        t.semgrep, t.semgrep_docker = ["docker", "run", "--rm"], True
        t.notes.append(f"semgrep {SEMGREP_VERSION}: Docker-образ {SEMGREP_IMAGE}")
    else:
        t.notes.append(f"semgrep: недоступний (режим {semgrep_mode}; немає {native} чи docker) — скан коду пропущено")
    if t.semgrep:
        t.notes.append(f"правила: {', '.join('p/' + r.stem for r in t.rules)} (кеш від {when})")
        if missing:
            t.notes.append(f"правила відсутні в кеші: {', '.join('p/' + m for m in missing)}")
    gl = _gitleaks_exe(tools_dir)
    if not gitleaks_on:
        t.notes.append("gitleaks: вимкнено (--no-gitleaks)")
    elif gl.exists():
        t.gitleaks = [str(gl)]
        t.notes.append(f"gitleaks {GITLEAKS_VERSION}: {gl}")
    else:
        t.notes.append(f"gitleaks: немає {gl} — `security_scan.py install`; скан секретів пропущено")
    return t


def _download(url: str) -> bytes:
    req = urllib.request.Request(url, headers=UA)  # noqa: S310 — лише https-адреси з констант
    with urllib.request.urlopen(req, timeout=120) as r:  # noqa: S310
        return r.read()


def install(tools_dir: Path) -> int:
    tools_dir.mkdir(parents=True, exist_ok=True)
    # 1. semgrep у власному venv модуля (поза репо)
    py = _venv_exe(tools_dir, "python")
    if not py.exists():
        subprocess.run([sys.executable, "-m", "venv", str(tools_dir / "venv")], check=True)
    subprocess.run([str(py), "-m", "pip", "install", "-q", "--upgrade", "pip"], check=True)
    subprocess.run([str(py), "-m", "pip", "install", "-q", "-r", str(REQUIREMENTS)], check=True)
    print(f"semgrep {SEMGREP_VERSION}: {_venv_exe(tools_dir, 'semgrep')}")
    # 2. gitleaks — архів релізу, SHA256 і з checksums-файлу релізу, і з константи
    asset = _platform_asset()
    fname = f"gitleaks_{GITLEAKS_VERSION}_{asset}"
    sums = _download(GITLEAKS_URL.format(v=GITLEAKS_VERSION, f=f"gitleaks_{GITLEAKS_VERSION}_checksums.txt")).decode()
    listed = {ln.split()[1]: ln.split()[0] for ln in sums.splitlines() if len(ln.split()) == 2}
    blob = _download(GITLEAKS_URL.format(v=GITLEAKS_VERSION, f=fname))
    digest = hashlib.sha256(blob).hexdigest()
    pinned = GITLEAKS_SHA256.get(asset)
    if listed.get(fname) != digest or (pinned and pinned != digest):
        print(f"failed: SHA256 {fname} не збігається з checksums релізу — нічого не встановлено")
        return 1
    dest = _gitleaks_exe(tools_dir)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if asset.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            dest.write_bytes(z.read(dest.name))
    else:
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tf:
            member = tf.extractfile("gitleaks")
            if member is None:
                print("failed: у архіві нема gitleaks")
                return 1
            dest.write_bytes(member.read())
        dest.chmod(0o755)
    print(f"gitleaks {GITLEAKS_VERSION}: {dest} (SHA256 {digest[:12]}… звірено)")
    # 3. офлайн-кеш правил semgrep
    rules = tools_dir / "rules"
    rules.mkdir(exist_ok=True)
    for name in RULESETS:
        body = _download(RULES_URL.format(name=name))
        if not body.lstrip().startswith(b"rules:"):
            print(f"failed: p/{name} — відповідь не схожа на правила semgrep")
            return 1
        (rules / f"{name}.yml").write_bytes(body)
    (rules / "STAMP.json").write_text(json.dumps({"date": date.today().isoformat(), "semgrep": SEMGREP_VERSION}))
    print(f"правила: {', '.join('p/' + n for n in RULESETS)} → {rules}")
    return 0


# ---------------------------------------------------------------- CLI


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Скан безпеки коду й секретів (semgrep + gitleaks)")
    ap.add_argument("--tools-dir", type=Path, default=None, help="де venv, gitleaks і кеш правил (поза репо)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("install", help="поставити semgrep у venv, gitleaks із перевіркою SHA256, кеш правил")
    sp = sub.add_parser("scan", help="скан репо")
    sp.add_argument("--root", type=Path, default=ROOT, help="корінь стека (типово — той, де лежить скрипт)")
    sp.add_argument("--only", nargs="*", help="шляхи репо відносно кореня: stack, sites/x, bots/y")
    sp.add_argument("--semgrep", choices=("auto", "native", "docker", "off"), default="auto")
    sp.add_argument("--no-gitleaks", action="store_true")
    sp.add_argument("--allow", type=Path, default=ALLOW_FILE)
    sp.add_argument("--md", type=Path)
    sp.add_argument("--json", type=Path)
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    tools_dir = a.tools_dir or default_tools_dir()
    if a.cmd == "install":
        return install(tools_dir)
    tools = detect_tools(tools_dir, a.semgrep, not a.no_gitleaks)
    res = scan(a.root.resolve(), a.only, tools, a.allow, docker_fallback=a.semgrep == "auto")
    md = render_md(res)
    if a.md:
        a.md.write_text(md, encoding="utf-8", newline="\n")
    if a.json:
        a.json.write_text(to_json(res), encoding="utf-8", newline="\n")
    active = [f for f in res["findings"] if not f.allowed]
    by = {lv: sum(1 for f in active if f.level == lv) for lv in LEVEL_ORDER}
    print(
        f"OK security_scan: репо {len(res['projects'])}, знахідок {len(active)} "
        f"(SECRET {by['SECRET']}, ERROR {by['ERROR']}, WARNING {by['WARNING']}, INFO {by['INFO']}), "
        f"винятків {len(res['findings']) - len(active)}, помилок {len(res['errors'])}"
    )
    if not a.md:
        sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
