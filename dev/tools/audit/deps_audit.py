"""Аудит залежностей усіх проєктів стека: піни, свіжість, вразливості.

Порядок роботи й тлумачення звіту — dev/maintenance/rules/DEPS_AUDIT.md.

Що робить (лише читає, нічого не встановлює й не міняє):
  1. Обходить проєкти: сам стек, bots/*, sites/*, libs/* (або ті, що передані в --only).
     У git-репо бере `git ls-files` (лише закомічене), без git — обхід теки без
     node_modules/.venv/dist. Тека без git і без маніфестів — лише рядок «Поза аудитом».
  2. Розбирає маніфести: requirements*.txt і requirements/*.txt, constraints.txt,
     pyproject.toml, package.json, package-lock.json, Dockerfile*, compose*.yml.
  3. Питає реєстри: PyPI JSON (остання стабільна, requires_python), npm registry
     (dist-tags.latest), Docker Hub (теги офіційних образів).
  4. Перевіряє закріплені версії в OSV.dev (querybatch) — PyPI і npm, разом із
     транзитивними з package-lock.json і constraints.txt.
  5. Пише JSON (--json) і Markdown-звіт (--md).

Запуск із кореня стека:
    python dev/tools/audit/deps_audit.py --md dev/maintenance/reports/deps_<дата>_raw.md
    python dev/tools/audit/deps_audit.py --only sites/my_shop bots/my_bot
    python dev/tools/audit/deps_audit.py --freeze-dir <тека з pip freeze із контейнерів>

Мережа: лише публічні API (pypi.org, registry.npmjs.org, hub.docker.com, api.osv.dev);
назовні йдуть тільки назви й версії пакетів.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
GROUPS = ("bots", "libs", "sites")  # теки, у яких лежать окремі проєкти
UA = {"User-Agent": "deps-audit/1.0 (+python-urllib)"}
SKIP_DIRS = {
    "node_modules",
    ".venv",
    "venv",
    "_venv",
    "dist",
    "build",
    "__pycache__",
    ".git",
    ".claude",
    "worktrees",
    "media",
    "data",
    "backups",
    "logs",
}
PRE_RE = re.compile(r"(a|b|rc|dev|alpha|beta|pre|canary|next|nightly)", re.I)
REQ_RE = re.compile(r"^\s*([A-Za-z0-9_.\-]+)(\[[^\]]*\])?\s*(.*?)\s*(?:;.*)?$")

# ---------------------------------------------------------------- моделі


@dataclass
class Dep:
    project: str
    file: str
    ecosystem: str  # PyPI | npm | docker
    name: str
    spec: str  # як записано: "==1.2.3", "^4.0.0", "3.14.8-slim"
    pinned: str | None  # точна версія, якщо запінено
    direct: bool = True
    dev: bool = False
    latest: str | None = None
    note: str = ""
    vulns: list[dict] = field(default_factory=list)


# ---------------------------------------------------------------- HTTP

_cache: dict[str, object] = {}


def get_json(url: str, data: dict | None = None, timeout: int = 30):
    key = url + (json.dumps(data, sort_keys=True) if data else "")
    if key in _cache:
        return _cache[key]
    body = json.dumps(data).encode() if data is not None else None
    headers = dict(UA)
    if body:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers)  # noqa: S310 — лише https-адреси реєстрів із коду
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
                res = json.loads(r.read().decode())
                _cache[key] = res
                return res
        except urllib.error.HTTPError as e:
            if e.code == 404:
                _cache[key] = None
                return None
            if attempt == 2:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == 2:
                raise
    return None


# ---------------------------------------------------------------- версії


def vkey(v: str):
    parts = re.split(r"[.\-+]", v)
    out = []
    for p in parts:
        out.append((0, int(p), "") if p.isdigit() else (1, 0, p))
    return out


def is_stable(v: str) -> bool:
    return not PRE_RE.search(v.split("+")[0].split(".", 1)[-1] if v[:1].isdigit() else v)


def pypi_latest(name: str) -> tuple[str | None, str]:
    d = get_json(f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json")
    if not d:
        return None, "немає на PyPI"
    cands = []
    for ver, files in d.get("releases", {}).items():
        if not files or all(f.get("yanked") for f in files):
            continue
        if re.search(r"(a|b|rc|dev)\d*", ver.lower()):
            continue
        cands.append(ver)
    if not cands:
        return d["info"]["version"], ""
    best = max(cands, key=vkey)
    return best, d["info"].get("requires_python") or ""


def npm_latest(name: str) -> str | None:
    d = get_json(f"https://registry.npmjs.org/{name.replace('/', '%2F')}")
    if not d:
        return None
    return (d.get("dist-tags") or {}).get("latest")


# Репозиторії образів, що переїхали: «старий → новий». Старий репозиторій зупиняється на якійсь версії,
# і звірка з ним мовчки видає «актуальний», хоча нові патчі виходять лише в новому.
# nginx-unprivileged: nginxinc/ → nginx/ (старий завис на 1.30.6).
IMAGE_MOVES = {
    "nginxinc/nginx-unprivileged": "nginx/nginx-unprivileged",
}
# «Лінія» (межі, де шукаємо найновіший патч): node — мажор, python — мажор.мінор; решта — без останнього числа.
LINE_DEPTH = {"node": 1, "python": 2}


def docker_line(image: str, nums: str) -> list[str]:
    """node 24.21.0 → [24]; python 3.14.8 → [3, 14]; решта: 1.30.8 → [1, 30], 16.15 → [16]."""
    parts = nums.split(".")
    base = image.rsplit("/", 1)[-1]
    if base in LINE_DEPTH:
        return parts[: LINE_DEPTH[base]]
    return parts[: max(len(parts) - 1, 1)]


def _hub_tags(repo: str, name_filter: str | None, pages: int = 4):
    ns, _, rn = repo.partition("/")
    url = f"https://hub.docker.com/v2/namespaces/{ns}/repositories/{rn}/tags?page_size=100&ordering=last_updated"
    if name_filter:
        url += "&name=" + urllib.parse.quote(name_filter)
    for _ in range(pages):
        d = get_json(url)
        if not d:
            return
        yield from (t["name"] for t in d.get("results", []))
        url = d.get("next")
        if not url:
            return


def docker_check(image: str, tag: str) -> tuple[str | None, str]:
    """Найновіший тег того самого «варіанта» (суфікс -slim, -alpine…) і примітка («образ переїхав», «не звірено»)."""
    repo = image.split("@")[0]
    if repo.count("/") == 0:
        repo = f"library/{repo}"
    elif "." in repo.split("/")[0]:  # ghcr.io, quay.io — не Docker Hub
        return None, "не звірено: реєстр не Docker Hub"
    m = re.match(r"^v?(\d+(?:\.\d+)*)(.*)$", tag)
    if not m:
        return None, f"не звірено: тег `{tag}` не версія"
    nums, suffix = m.group(1), m.group(2)
    depth = nums.count(".") + 1
    pat = re.compile(r"^v?(\d+" + r"\.\d+" * (depth - 1) + r")" + re.escape(suffix) + r"$")
    line = docker_line(repo.removeprefix("library/"), nums)
    note = ""
    if repo in IMAGE_MOVES:
        note = f"образ переїхав: {repo} → {IMAGE_MOVES[repo]}"
        repo = IMAGE_MOVES[repo]
    best = best_line = None
    # 1) сторінки за датою — найновіший тег узагалі; 2) фільтр ?name=<лінія> — найновіший у лінії (глибокі теги)
    for flt in (None, ".".join(line)):
        for name in _hub_tags(repo, flt):
            mm = pat.match(name)
            if not mm:
                continue
            v = mm.group(1)
            if "nginx" in repo and v.count(".") >= 1 and int(v.split(".")[1]) % 2:
                continue  # непарний мінор nginx — mainline, не stable
            if best is None or vkey(v) > vkey(best):
                best = v
            if v.split(".")[: len(line)] == line and (best_line is None or vkey(v) > vkey(best_line)):
                best_line = v
    if not best:
        return None, (note + "; " if note else "") + "не звірено: тегів не знайдено на Docker Hub"
    if best_line and best_line != best and best_line != nums:
        return f"{best}{suffix} (у лінії {'.'.join(line)}: {best_line}{suffix})", note
    return f"{best}{suffix}", note


def docker_status(d: Dep) -> str:
    """Статус образу: актуальний / оновлення / плаваючий тег + примітки («образ переїхав», «не звірено»)."""
    parts = [d.note] if d.note and d.note != "digest" else []
    if d.latest:
        if not d.pinned:
            parts.append("плаваючий тег")
        elif bump_kind(d.pinned, d.latest):
            parts.append(f"оновлення ({bump_kind(d.pinned, d.latest)})")
        else:
            parts.append("актуальний")
    elif not any("не звірено" in p for p in parts):
        parts.append("не звірено")
    return "; ".join(parts)


# ---------------------------------------------------------------- парсери


def parse_requirements(project: str, rel: str, text: str, transitive: bool) -> list[Dep]:
    out = []
    for raw in text.splitlines():
        line = raw.split(" #", 1)[0].strip()
        if not line or line.startswith(("#", "-", "git+", "http")):
            continue
        m = REQ_RE.match(line)
        if not m:
            continue
        name, spec = m.group(1), (m.group(3) or "").replace(" ", "")
        pinned = spec[2:] if spec.startswith("==") and "*" not in spec and "," not in spec else None
        out.append(
            Dep(
                project,
                rel,
                "PyPI",
                name,
                spec or "(без версії)",
                pinned,
                direct=not transitive,
                dev="dev" in rel.lower() or "test" in rel.lower(),
            )
        )
    return out


def parse_pyproject(project: str, rel: str, text: str) -> list[Dep]:
    try:
        d = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return []
    proj = d.get("project", {})
    groups = {"": proj.get("dependencies", [])}
    groups.update(proj.get("optional-dependencies", {}))
    groups.update({k: v for k, v in d.get("dependency-groups", {}).items() if isinstance(v, list)})
    out = []
    for g, items in groups.items():
        for it in items:
            if not isinstance(it, str):
                continue
            out += [Dep(**{**asdict(x), "dev": bool(g)}) for x in parse_requirements(project, rel, it, False)]
    return out


def parse_package_json(project: str, rel: str, text: str) -> list[Dep]:
    try:
        d = json.loads(text)
    except json.JSONDecodeError:
        return []
    out = []
    for sect, dev in (("dependencies", False), ("devDependencies", True), ("optionalDependencies", False)):
        for name, spec in (d.get(sect) or {}).items():
            exact = re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][\w.\-]+)?", spec)
            out.append(Dep(project, rel, "npm", name, spec, spec if exact else None, dev=dev))
    return out


def parse_uv_lock(project: str, rel: str, text: str) -> list[Dep]:
    """uv.lock: усі пакети (прямі й транзитивні) з точними версіями; сам проєкт (source virtual/editable) — ні."""
    try:
        d = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return []
    out = []
    for pk in d.get("package", []):
        src = pk.get("source", {})
        if "virtual" in src or "editable" in src or not pk.get("version"):
            continue
        out.append(Dep(project, rel, "PyPI", pk["name"], pk["version"], pk["version"], direct=False))
    return out


def parse_package_lock(project: str, rel: str, text: str) -> list[Dep]:
    try:
        d = json.loads(text)
    except json.JSONDecodeError:
        return []
    out = []
    for path, meta in (d.get("packages") or {}).items():
        if not path or "node_modules/" not in path or meta.get("link"):
            continue
        name = meta.get("name") or path.rsplit("node_modules/", 1)[-1]
        ver = meta.get("version")
        if ver:
            out.append(Dep(project, rel, "npm", name, ver, ver, direct=False, dev=bool(meta.get("dev"))))
    return out


FROM_RE = re.compile(r"^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)", re.I | re.M)
IMAGE_RE = re.compile(r"^\s*image:\s*['\"]?([^\s'\"#]+)", re.M)


def parse_images(project: str, rel: str, text: str, compose: bool) -> list[Dep]:
    out = []
    stages = set(re.findall(r"^\s*FROM\s+.*?\s+AS\s+(\S+)", text, re.I | re.M))
    for ref in (IMAGE_RE if compose else FROM_RE).findall(text):
        if ref.lower() in {s.lower() for s in stages} or "$" in ref or ref == "scratch":
            continue
        base, _, digest = ref.partition("@")
        name, _, tag = base.rpartition(":") if ":" in base.split("/")[-1] else (base, "", "")
        tag = tag or "latest"
        floating = tag in {"latest", "stable", "lts"} or re.fullmatch(r"\d+(-[\w.]+)?", tag)
        # python:3.14-slim, node:24-alpine — рухомі теги: патч міняється сам при кожній збірці
        if name.rsplit("/", 1)[-1] in {"python", "node"} and re.fullmatch(r"\d+\.\d+(-[\w.]+)?", tag):
            floating = True
        pinned = None if floating else tag
        note = "digest" if digest else ""
        out.append(Dep(project, rel, "docker", name, tag, pinned, note=note))
    return out


# ---------------------------------------------------------------- обхід


def list_files(proj_dir: Path) -> list[str]:
    if (proj_dir / ".git").exists():
        r = subprocess.run(  # noqa: S603 — фіксована команда git
            ["git", "-C", str(proj_dir), "ls-files"],  # noqa: S607
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if r.returncode == 0:
            return r.stdout.splitlines()
    files = []
    for dp, dns, fns in os.walk(proj_dir):
        dns[:] = [d for d in dns if d not in SKIP_DIRS]
        for f in fns:
            files.append(os.path.relpath(os.path.join(dp, f), proj_dir).replace("\\", "/"))
    return files


def manifest_kind(rel: str) -> str | None:
    n = rel.rsplit("/", 1)[-1].lower()
    parent = rel.rsplit("/", 2)[-2].lower() if "/" in rel else ""
    if n == "constraints.txt" or n.startswith("constraints"):
        return "constraints"
    if (n.startswith("requirements") and n.endswith(".txt")) or (parent == "requirements" and n.endswith(".txt")):
        return "requirements"
    if n == "pyproject.toml":
        return "pyproject"
    if n == "package.json":
        return "package"
    if n == "package-lock.json":
        return "lock"
    if n == "uv.lock":
        return "uvlock"
    if n.startswith("dockerfile") or n.endswith(".dockerfile"):  # Web.Dockerfile
        return "dockerfile"
    if re.fullmatch(r"(docker-)?compose[\w.\-]*\.ya?ml", n):
        return "compose"
    return None


def collect(projects: list[Path], root: Path = ROOT) -> tuple[list[Dep], dict]:
    deps: list[Dep] = []
    meta: dict = {}
    for p in projects:
        name = p.relative_to(root).as_posix() if p != root else "stack"
        files = [f for f in list_files(p) if manifest_kind(f)]
        if p == root:
            files = [f for f in files if f.split("/", 1)[0] not in GROUPS]
        has_git = (p / ".git").exists()
        if p != root and not has_git and not files:
            print(f"Поза аудитом: {name} — без git і маніфестів")
            continue
        info = {"git": has_git, "manifests": files, "has_lock": False, "python_runtime": None}
        for rel in files:
            path = p / rel
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            k = manifest_kind(rel)
            if k == "requirements":
                deps += parse_requirements(name, rel, text, False)
            elif k == "constraints":
                deps += parse_requirements(name, rel, text, True)
            elif k == "pyproject":
                deps += parse_pyproject(name, rel, text)
            elif k == "package":
                deps += parse_package_json(name, rel, text)
            elif k == "lock":
                info["has_lock"] = True
                deps += parse_package_lock(name, rel, text)
            elif k == "uvlock":
                info["has_lock"] = True
                deps += parse_uv_lock(name, rel, text)
            elif k in ("dockerfile", "compose"):
                deps += parse_images(name, rel, text, k == "compose")
        meta[name] = info
    return deps, meta


def collect_freeze(freeze_dir: Path) -> list[Dep]:
    """Фактично встановлене в контейнерах: <контейнер>.pip.txt (pip freeze)."""
    out = []
    for f in sorted(freeze_dir.glob("*.pip.txt")):
        proj = f.name.split(".pip.txt")[0]
        out += parse_requirements(f"[prod] {proj}", f.name, f.read_text(encoding="utf-8", errors="replace"), True)
    return out


# ---------------------------------------------------------------- OSV


def osv_scan(deps: list[Dep]) -> None:
    targets = {}
    for d in deps:
        if d.pinned and d.ecosystem in ("PyPI", "npm"):
            targets.setdefault((d.ecosystem, d.name.lower() if d.ecosystem == "PyPI" else d.name, d.pinned), [])
            targets[(d.ecosystem, d.name.lower() if d.ecosystem == "PyPI" else d.name, d.pinned)].append(d)
    keys = list(targets)
    ids_by_key: dict = {}
    for i in range(0, len(keys), 500):
        chunk = keys[i : i + 500]
        q = {"queries": [{"package": {"ecosystem": e, "name": n}, "version": v} for e, n, v in chunk]}
        res = get_json("https://api.osv.dev/v1/querybatch", q, timeout=60) or {"results": []}
        for k, r in zip(chunk, res.get("results", []), strict=False):
            ids_by_key[k] = [v["id"] for v in r.get("vulns", [])]
    all_ids = sorted({i for ids in ids_by_key.values() for i in ids})
    with ThreadPoolExecutor(16) as ex:
        details = dict(
            zip(all_ids, ex.map(lambda i: get_json(f"https://api.osv.dev/v1/vulns/{i}"), all_ids), strict=True)
        )
    for k, ids in ids_by_key.items():
        eco, name, _ = k
        vl = []
        for i in ids:
            v = details.get(i) or {}
            aliases = v.get("aliases", [])
            sev = (v.get("database_specific") or {}).get("severity")
            fixed = []
            for a in v.get("affected", []):
                pk = a.get("package", {})
                if pk.get("name", "").lower() != name.lower():
                    continue
                for r in a.get("ranges", []):
                    fixed += [e["fixed"] for e in r.get("events", []) if "fixed" in e]
                sev = sev or (a.get("ecosystem_specific") or {}).get("severity")
            vl.append(
                {
                    "id": i,
                    "aliases": aliases,
                    "severity": (sev or "?").upper(),
                    "summary": (v.get("summary") or v.get("details", "")[:120]).strip(),
                    "fixed": sorted(set(fixed), key=vkey),
                    "published": (v.get("published") or "")[:10],
                }
            )
        # GHSA і PYSEC часто дублюють одне одного — лишаємо по одному на набір аліасів
        seen, uniq = set(), []
        for v in sorted(vl, key=lambda x: (not x["id"].startswith("GHSA"), x["id"])):
            ident = frozenset([v["id"], *v["aliases"]])
            if seen & ident:
                continue
            seen |= ident
            uniq.append(v)
        for d in targets[k]:
            d.vulns = uniq


# ---------------------------------------------------------------- свіжість


def fill_latest(deps: list[Dep]) -> None:
    py = sorted({d.name.lower() for d in deps if d.ecosystem == "PyPI" and d.direct})
    npm = sorted({d.name for d in deps if d.ecosystem == "npm" and d.direct})
    img = sorted({(d.name, d.spec) for d in deps if d.ecosystem == "docker"})
    with ThreadPoolExecutor(16) as ex:
        pyres = dict(zip(py, ex.map(pypi_latest, py), strict=True))
        npmres = dict(zip(npm, ex.map(npm_latest, npm), strict=True))
        imgres = dict(zip(img, ex.map(lambda t: docker_check(*t), img), strict=True))
    for d in deps:
        if d.ecosystem == "PyPI" and d.direct:
            d.latest, rp = pyres.get(d.name.lower(), (None, ""))
            if rp:
                d.note = (d.note + f" requires_python {rp}").strip()
        elif d.ecosystem == "npm" and d.direct:
            d.latest = npmres.get(d.name)
        elif d.ecosystem == "docker":
            d.latest, nt = imgres.get((d.name, d.spec), (None, "не звірено: немає відповіді"))
            d.note = "; ".join(x for x in (d.note, nt) if x)


def bump_kind(cur: str | None, new: str | None) -> str:
    if not cur or not new or cur == new:
        return ""
    a, b = re.findall(r"\d+", cur), re.findall(r"\d+", new)
    if not a or not b:
        return "?"
    if vkey(new) < vkey(cur):
        return ""
    if a[0] != b[0]:
        return "major" if not (a[0] == "0" and b[0] == "0") else "minor"
    if a[0] == "0":  # 0.x — мінор ламає за semver
        return "major" if a[1:2] != b[1:2] else "patch"
    if a[1:2] != b[1:2]:
        return "minor"
    return "patch"


# ---------------------------------------------------------------- звіт

SEV_ORDER = {"CRITICAL": 0, "HIGH": 1, "MODERATE": 2, "MEDIUM": 2, "LOW": 3, "?": 4}


def render_md(deps: list[Dep], meta: dict) -> str:
    L = [
        f"# Аудит залежностей — {date.today().isoformat()}",
        "",
        "Згенеровано `dev/tools/audit/deps_audit.py`; як читати — `dev/maintenance/rules/DEPS_AUDIT.md`.",
        "",
    ]
    vul = [d for d in deps if d.vulns]
    L += ["## 1. Вразливості (OSV.dev)", ""]
    if not vul:
        L.append("Не знайдено.")
    else:
        L += [
            "Один рядок — пакет+версія. «Безпечна від» — найменша версія, що закриває всі знайдені ID. "
            "Проєкт із `*` — транзитивна залежність, `[prod]` — фактично встановлене в контейнері.",
            "",
            "| Сев. | Пакет | Версія | Безпечна від | К-сть | Де | Приклади |",
            "|---|---|---|---|---|---|---|",
        ]
        agg: dict = {}
        for d in vul:
            k = (d.ecosystem, d.name.lower(), d.pinned)
            a = agg.setdefault(k, {"where": set(), "vulns": {}})
            a["where"].add(d.project + ("" if d.direct else "*"))
            for v in d.vulns:
                a["vulns"][v["id"]] = v
        rows = []
        for (eco, name, ver), a in agg.items():
            vs = list(a["vulns"].values())
            sev = min(vs, key=lambda v: SEV_ORDER.get(v["severity"], 4))["severity"]
            fixes = [v["fixed"][-1] for v in vs if v["fixed"]]
            safe = max(fixes, key=vkey) if fixes else "—"
            ex = "; ".join(
                f"{v['id']} {v['summary'][:55]}" for v in sorted(vs, key=lambda v: SEV_ORDER.get(v["severity"], 4))[:2]
            ).replace("|", "/")
            rows.append(
                (
                    SEV_ORDER.get(sev, 4),
                    f"| {sev} | {name} ({eco}) | {ver} | {safe} | {len(vs)} | {', '.join(sorted(a['where']))} | {ex} |",
                )
            )
        L += [r[1] for r in sorted(rows)]
    L += ["", "## 2. Порушення правила пінів", ""]
    bad = [d for d in deps if d.direct and not d.pinned]
    if not bad:
        L.append("Немає.")
    else:
        L += ["| Проєкт | Файл | Пакет | Як записано |", "|---|---|---|---|"]
        for d in sorted(bad, key=lambda x: (x.project, x.file, x.name)):
            if d.file.endswith("pyproject.toml"):
                continue  # pyproject — метадані з діапазонами, джерело збірки — requirements
            L.append(f"| {d.project} | {d.file} | {d.name} | `{d.spec}` |")
    L += ["", "## 3. Доступні оновлення прямих залежностей", ""]
    L += ["| Проєкт | Файл | Пакет | Зараз | Найновіша | Тип |", "|---|---|---|---|---|---|"]
    upd = [
        d
        for d in deps
        if d.direct
        and d.pinned
        and d.latest
        and bump_kind(d.pinned, d.latest)
        and not d.file.endswith("pyproject.toml")
    ]
    order = {"major": 0, "minor": 1, "patch": 2, "?": 3}
    for d in sorted(upd, key=lambda x: (x.project, order[bump_kind(x.pinned, x.latest)], x.name)):
        L.append(f"| {d.project} | {d.file} | {d.name} | {d.pinned} | {d.latest} | {bump_kind(d.pinned, d.latest)} |")
    L += ["", "## 3б. Образи Docker (усі, зі статусом)", ""]
    L += ["| Проєкт | Файл | Образ | Тег | Найновіша | Статус |", "|---|---|---|---|---|---|"]
    for d in sorted((x for x in deps if x.ecosystem == "docker"), key=lambda x: (x.project, x.file, x.name)):
        L.append(f"| {d.project} | {d.file} | {d.name} | {d.spec} | {d.latest or '—'} | {docker_status(d)} |")
    L += ["", "## 4. Проєкти", "", "| Проєкт | git | lock-файл | Маніфести |", "|---|---|---|---|"]
    for p, i in meta.items():
        L.append(
            f"| {p} | {'так' if i['git'] else '**ні**'} | {'так' if i['has_lock'] else '—'} | "
            f"{', '.join(i['manifests']) or '—'} |"
        )
    return "\n".join(L) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Аудит залежностей стека (лише читає).")
    ap.add_argument("--root", type=Path, default=ROOT, help="корінь стека (типово — той, де лежить скрипт)")
    ap.add_argument("--only", nargs="*", help="шляхи проєктів відносно кореня (сам стек — '.')")
    ap.add_argument("--json")
    ap.add_argument("--md")
    ap.add_argument("--freeze-dir", help="тека з *.pip.txt (pip freeze із бойових контейнерів)")
    ap.add_argument("--no-latest", action="store_true", help="лише вразливості, без запитів свіжості")
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    root = a.root.resolve()
    if a.only:
        projects = [(root / p).resolve() for p in a.only]
    else:
        found = [p for group in GROUPS if (root / group).is_dir() for p in sorted((root / group).iterdir())]
        projects = [root, *(p for p in found if p.is_dir() and not p.name.startswith("."))]
    missing = [str(p) for p in projects if not p.is_dir()]
    if missing:
        print(f"FAIL: немає тек: {', '.join(missing)}")
        return 2
    deps, meta = collect(projects, root)
    if a.freeze_dir:
        deps += collect_freeze(Path(a.freeze_dir))
    if not a.no_latest:
        fill_latest(deps)
    osv_scan(deps)
    if a.json:
        Path(a.json).write_text(
            json.dumps({"meta": meta, "deps": [asdict(d) for d in deps]}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    md = render_md(deps, meta)
    if a.md:
        Path(a.md).write_text(md, encoding="utf-8")
    nv = sum(1 for d in deps if d.vulns)
    print(f"OK: проєктів {len(meta)}, залежностей {len(deps)}, з вразливостями {nv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
