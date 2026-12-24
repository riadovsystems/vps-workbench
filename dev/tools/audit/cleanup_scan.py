"""Аудит чистки сервера: тимчасові бекапи, сліди деплоїв, забуті дампи й архіви.

Порядок роботи, захищені теки й тлумачення звіту — dev/maintenance/rules/CLEANUP_AUDIT.md.

Дві команди (обидві лише читають; видаляє власник окремим кроком):
    python dev/tools/audit/cleanup_scan.py script [--stack /opt/stack] --out cleanup-scan.sh
        Друкує POSIX sh для сервера: лише find/du/df/stat і `docker image|volume ls -f dangling=true`.
        Вміст файлів не читає; виняток — рядок «Тримати до» з README.md підтек backups/temp/.
    python dev/tools/audit/cleanup_scan.py report <вивід> [--md <файл>] [--date РРРР-ММ-ДД]
        Розбирає вивід скрипта в Markdown за шаблоном правила.

Захищені шляхи (`protected_paths`) відсіюються кодом і в скрипті, і в звіті: туди вони не потрапляють навіть рядком,
лише лічильником за правилом.
"""

# ruff: noqa: S108 — /tmp тут лише шляхи на сервері, які сканер класифікує, а не тимчасові файли

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath

STACK = "/opt/stack"
HOME = "/root"

# Шлях → чому захищено. Захищене й усе, що всередині.
SYSTEM_PATHS: dict[str, str] = {
    f"{HOME}/.ssh": "ключі SSH",
    f"{HOME}/.config": "конфіг програм",
    "/etc": "конфіг системи",
    "/var/lib/docker": "томи й образи Docker (лише через docker ls)",
    "/var/lib/containerd": "Docker",
    "/var/lib/postgresql": "база",
    "/var/lib/mysql": "база",
    "/var/log/journal": "журнал systemd",
    "/proc": "система",
    "/sys": "система",
    "/dev": "система",
    "/run": "система",
    "/boot": "система",
    "/usr": "система",
    "/snap": "система",
    "/var/lib/snapd": "система",
    "/swapfile": "своп",
}
# Те саме всередині стека. Нова тека з даними сервісу чи копіями — рядок сюди.
STACK_PATHS: dict[str, str] = {
    "backups/db": "штатний бекап",
    "backups/files": "штатний бекап",
    "backups/logs": "штатний бекап",
    "backups/mirror": "штатний бекап",
    "backups/enc": "штатний бекап",
    "backups/state": "штатний бекап: стан дзеркал",
    "backups/rclone.conf": "доступ до копії поза сервером",
    "data/postgres": "база",
    "data/mysql": "база",
    "data/redis": "база",
    "data/letsencrypt": "сертифікати й ключі",
    "frozen": "заморожені проєкти",
}
# Томи Docker, які не чіпати, навіть якщо «без власника».
PROTECTED_VOLUME = re.compile(r"postgres|mysql|pgdata|mariadb|mongo|redis|fail2ban", re.I)

# Сильні маски — за суфіксом, діють усюди.
STRONG_MASKS = (
    ".env.bak*", "*.env.bak*", "*.bak", "*.bak-*", "*.bak.*", "*.bak_*", "*.old", "*.orig",
    "*.dump", "*.sql", "*.sql.gz", "*.tar", "*.tar.*", "*.tgz",
)  # fmt: skip
# Слабкі — за назвою; у теці стека ловлять і код (backup.sh, deploy-app.sh), тож там діють лише з датою в імені.
WEAK_MASKS = ("*backup*", "predeploy-*", "deploy-*", "*-before-*")
CODE_SUFFIXES = {
    ".py",
    ".sh",
    ".md",
    ".yml",
    ".yaml",
    ".json",
    ".js",
    ".ts",
    ".toml",
    ".txt",
    ".conf",
    ".html",
    ".css",
    ".cfg",
}
# Тека, де живе код і git: при обході стека сюди не заходимо.
PRUNE_NAMES = (".git", "node_modules", ".venv", "venv", "__pycache__", "site-packages", ".ruff_cache", ".pytest_cache")
DATE_IN_NAME = re.compile(r"(?<!\d)(?:19|20)\d\d[-_.]?[01]\d[-_.]?[0-3]\d(?!\d)|(?<!\d)1[6-9]\d{8}(?!\d)")
SECRET_HINTS = (
    ".env",
    "env-backup",
    "secret",
    "token",
    "key",
    "letsencrypt",
    "credential",
    ".pem",
    "htpasswd",
    "passwd",
)
SQL_MIN_BYTES = 1 << 20  # *.sql менше 1 МіБ у теці стека — схеми й міграції з git, не дампи
BIG_MIN = "100M"
BIG_DAYS = 30
FRESH_DAYS = 7
OLD_DAYS = 30
OWN_FILES = ("cleanup-scan",)  # власний скрипт і вивід у /tmp — не кандидати
# Сліди зламаних команд: `> 0` замість `2>&1`, curl -X GET у файл, неекранований `{{…}}` docker --format.
TRACE_NAME = re.compile(r"^\d+$|^(GET|POST|PUT|DELETE|HEAD|PATCH|OPTIONS)$|\{\{|\}\}|^-")
TRACE_MAX_BYTES = 1024
# Системні сокети й приватні теки сервісів у /tmp — не сміття, навіть старі.
TMP_SYSTEM = re.compile(r"^\.|^systemd-private-|^snap-private-tmp$")

SECRETS_YES = "містить секрети/персональні дані"
SECRETS_MAYBE = "можливо (перевірити `find -name '*.env*'`, вміст не відкривати)"
SECRETS_NO = "ні"


# ---------------------------------------------------------------- захист


def protected_paths(stack: str = STACK) -> dict[str, str]:
    return {**SYSTEM_PATHS, **{f"{stack}/{rel}": why for rel, why in STACK_PATHS.items()}}


def protected_reason(path: str, stack: str = STACK) -> str | None:
    """Чому шлях захищений, або None. Перевіряє і сам шлях, і всіх предків."""
    p = PurePosixPath(path)
    for base, why in protected_paths(stack).items():
        if p == PurePosixPath(base) or PurePosixPath(base) in p.parents:
            return why
    parent = str(p.parent)
    if p.name.startswith(".") and (parent == "/root" or re.fullmatch(r"/home/[^/]+", parent)):
        return "dot-файли домашньої теки (історія оболонки, конфіг)"
    return None


# ---------------------------------------------------------------- shell-скрипт збору


def _q(s: str) -> str:
    return "'" + s.replace("'", "'\\''") + "'"


def _iname(masks: tuple[str, ...]) -> str:
    return " -o ".join(f"-iname {_q(m)}" for m in masks)


def build_script(stack: str = STACK) -> str:
    temp = f"{stack}/backups/temp"
    prune_paths = " -o ".join(f"-path {_q(p)}" for p in [*protected_paths(stack), temp])
    prune_names = " -o ".join(f"-name {_q(n)}" for n in PRUNE_NAMES)
    masks = _iname(STRONG_MASKS + WEAK_MASKS)
    rec = r"E\t%s\t%T@\t%y\t%p\n"
    big = r"BIG\t%s\t%T@\t%y\t%p\n"
    tmp = r"TMP\t%s\t%T@\t%y\t%p\n"
    return f"""#!/bin/sh
# Згенеровано dev/tools/audit/cleanup_scan.py script. ЛИШЕ ЧИТАННЯ: find/du/df/stat, docker ls.
# Вміст файлів не читається; виняток — рядок «Тримати до» з README.md підтек backups/temp/.
export LC_ALL=C
R='{rec}'
sizes() {{ xargs -0 -r timeout 120 du -sk 2>/dev/null | awk '{{print "S\\t" $0}}'; }}
printf 'NOW\\t%s\\n' "$(date +%s)"
printf 'HOST\\t%s\\n' "$(hostname)"
printf 'STACK\\t%s\\n' {_q(stack)}
[ "$(id -u)" = 0 ] || printf 'ERR\\tзапущено не від root: чужі теки не видно\\n'
df -Pk / | awk 'NR==2 {{print "DF\\t" $2 "\\t" $3 "\\t" $4}}'

# 1. Домашні теки: верхній рівень (маски, порожні файли-сліди, датовані імена, логи).
for h in /root /home/*; do
  [ -d "$h" ] || continue
  timeout 60 find "$h" -mindepth 1 -maxdepth 1 -printf "$R" || printf 'ERR\\thome %s\\n' "$h"
  find "$h" -mindepth 1 -maxdepth 1 -type d ! -name '.*' -print0 | sizes
done

# 2. /tmp і /var/tmp: верхній рівень.
for d in /tmp /var/tmp; do
  [ -d "$d" ] || continue
  timeout 60 find "$d" -mindepth 1 -maxdepth 1 -printf "$R" || printf 'ERR\\ttmp %s\\n' "$d"
  find "$d" -mindepth 1 -maxdepth 1 -type d ! -name '.*' ! -name 'systemd-private-*' -print0 | sizes
done

# 3. Тека стека за масками (без захищених тек, .git, node_modules, venv).
if [ -d {_q(stack)} ]; then
  timeout 300 find {_q(stack)} \\( {prune_paths} -o {prune_names} \\) -prune -o \\( {masks} \\) -printf "$R" -prune \\
    || printf 'ERR\\tstack\\n'
  timeout 300 find {_q(stack)} \\( {prune_paths} -o {prune_names} \\) -prune \\
    -o -type d \\( {masks} \\) -print0 -prune \\
    | sizes
fi

# 3a. Тимчасові копії backups/temp/: верхній рівень, розміри й рядок «Тримати до» з README.md.
T={_q(temp)}
if [ -d "$T" ]; then
  timeout 60 find "$T" -mindepth 1 -maxdepth 1 -printf '{tmp}' || printf 'ERR\\ttemp\\n'
  find "$T" -mindepth 1 -maxdepth 1 -type d -print0 | sizes
  for d in "$T"/*; do
    [ -d "$d" ] || continue
    if [ -f "$d/README.md" ]; then
      k=$(grep -m1 '^| *Тримати до' "$d/README.md" | grep -oE '[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}' | head -n1)
      printf 'TKEEP\\t%s\\tyes\\t%s\\n' "$d" "$k"
    else
      printf 'TKEEP\\t%s\\tno\\t\\n' "$d"
    fi
  done
fi

# 4. Весь диск: великі (> {BIG_MIN}) файли, старші {BIG_DAYS} днів, поза системними й захищеними теками.
timeout 300 find / -xdev \\( {prune_paths} \\) -prune -o -type f -size +{BIG_MIN} -mtime +{BIG_DAYS} -printf '{big}' \\
  || printf 'ERR\\tbig\\n'

# 5. Docker: образи й томи без власника.
if command -v docker >/dev/null 2>&1; then
  timeout 60 docker image ls -f dangling=true --format 'IMG\\t{{{{.ID}}}}\\t{{{{.Size}}}}\\t{{{{.CreatedAt}}}}'
  timeout 60 docker volume ls -f dangling=true --format 'VOL\\t{{{{.Name}}}}\\t{{{{.Driver}}}}'
  for v in $(timeout 60 docker volume ls -q -f dangling=true); do
    timeout 60 du -sk "/var/lib/docker/volumes/$v/_data" 2>/dev/null | awk -v v="$v" '{{print "VOLS\\t" $1 "\\t" v}}'
  done
fi
printf 'END\\n'
"""


# ---------------------------------------------------------------- розбір виводу


@dataclass
class Entry:
    path: str
    size: int  # байти
    mtime: float
    kind: str  # f, d, l, img, vol
    area: str  # home, tmp, stack, big, docker


@dataclass
class Candidate:
    entry: Entry
    type: str
    secrets: str
    level: str  # green, yellow, white, big
    why: str
    action: str


@dataclass
class TempCopy:
    """Підтека backups/temp/: README і дата «Тримати до» з нього."""

    entry: Entry
    has_readme: bool = False
    keep_until: date | None = None
    level: str = ""  # green, yellow, white
    state: str = ""
    action: str = ""


@dataclass
class Scan:
    now: float = 0.0
    host: str = ""
    df: tuple[int, int, int] | None = None
    stack: str = STACK
    entries: list[Entry] | None = None
    errors: list[str] | None = None
    ended: bool = False
    temps: list[TempCopy] | None = None


def _area(path: str) -> str:
    parent = str(PurePosixPath(path).parent)
    if parent == "/root" or re.fullmatch(r"/home/[^/]+", parent):
        return "home"
    if parent in ("/tmp", "/var/tmp"):
        return "tmp"
    return "stack"


_UNITS = {"B": 1, "KB": 1000, "MB": 1000**2, "GB": 1000**3, "TB": 1000**4, "KIB": 1024, "MIB": 1024**2, "GIB": 1024**3}


def _docker_size(text: str) -> int:
    m = re.fullmatch(r"\s*([\d.]+)\s*([A-Za-z]+)\s*", text)
    if not m:
        return 0
    return int(float(m.group(1)) * _UNITS.get(m.group(2).upper(), 1))


def _docker_time(text: str) -> float:
    try:
        return datetime.fromisoformat(text.strip()[:19]).timestamp()
    except ValueError:
        return 0.0


def parse(text: str) -> Scan:
    scan = Scan(entries=[], errors=[], temps=[])
    keeps: dict[str, tuple[bool, date | None]] = {}
    sizes: dict[str, int] = {}
    vol_sizes: dict[str, int] = {}
    seen: set[str | tuple[str, str]] = set()
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if line.startswith(("IMG\\t", "VOL\\t")):
            line = line.replace("\\t", "\t")
        parts = line.split("\t")
        tag = parts[0]
        try:
            if tag == "NOW":
                scan.now = float(parts[1])
            elif tag == "HOST":
                scan.host = parts[1]
            elif tag == "DF":
                scan.df = (int(parts[1]), int(parts[2]), int(parts[3]))
            elif tag == "STACK":
                scan.stack = parts[1]
            elif tag == "TMP" and len(parts) >= 5:
                path = "\t".join(parts[4:])
                if path not in seen and not PurePosixPath(path).name.startswith("README"):  # шаблон README — не копія
                    seen.add(path)
                    scan.temps.append(TempCopy(Entry(path, int(parts[1]), float(parts[2]), parts[3], "temp")))
            elif tag == "TKEEP" and len(parts) >= 3:
                raw_date = parts[3].strip() if len(parts) > 3 else ""
                keeps[parts[1]] = (parts[2] == "yes", date.fromisoformat(raw_date) if raw_date else None)
            elif tag in ("E", "BIG") and len(parts) >= 5:
                path = "\t".join(parts[4:])
                area = "big" if tag == "BIG" else _area(path)
                if (area, path) in seen:
                    continue
                seen.add((area, path))
                scan.entries.append(Entry(path, int(parts[1]), float(parts[2]), parts[3], area))
            elif tag == "S" and len(parts) >= 3:
                sizes["\t".join(parts[2:])] = int(parts[1]) * 1024
            elif tag == "IMG" and len(parts) >= 4:
                scan.entries.append(Entry(f"docker:image {parts[1]}", _docker_size(parts[2]),
                                          _docker_time(parts[3]), "img", "docker"))  # fmt: skip
            elif tag == "VOL" and len(parts) >= 2:
                scan.entries.append(Entry(f"docker:volume {parts[1]}", 0, 0.0, "vol", "docker"))
            elif tag == "VOLS" and len(parts) >= 3:
                vol_sizes[parts[2]] = int(parts[1]) * 1024
            elif tag == "ERR":
                scan.errors.append(" ".join(parts[1:]))
            elif tag == "END":
                scan.ended = True
        except (ValueError, IndexError):
            scan.errors.append(f"не розібрано: {line[:120]}")
    for t in scan.temps:
        if t.entry.kind == "d" and t.entry.path in sizes:
            t.entry.size = sizes[t.entry.path]
        t.has_readme, t.keep_until = keeps.get(t.entry.path, (False, None))
    for e in scan.entries:
        if e.kind == "d" and e.path in sizes:
            e.size = sizes[e.path]
        if e.kind == "vol":
            e.size = vol_sizes.get(e.path.removeprefix("docker:volume "), 0)
    return scan


# ---------------------------------------------------------------- класифікація


def _match(name: str, masks: tuple[str, ...]) -> bool:
    low = name.lower()
    return any(fnmatch(low, m.lower()) for m in masks)


def _type(name: str, kind: str) -> str:
    low = name.lower()
    if low == ".env" or ".env." in low or low.endswith(".env") or "env-backup" in low:
        return "енв"
    if _match(low, ("*.dump", "*.sql", "*.sql.gz", "*.sql.*")) or "dump" in low:
        return "база"
    if _match(low, ("*.tar", "*.tar.*", "*.tgz", "*.zip")):
        return "архів"
    if low.endswith(".log") or ".log." in low:
        return "лог"
    if kind == "d":
        return "тека"
    return "код/конфіг"


def _secrets(name: str, typ: str, kind: str) -> str:
    low = name.lower()
    if typ in ("енв", "база") or any(h in low for h in SECRET_HINTS):
        return SECRETS_YES
    if typ == "архів" or kind == "d":
        return SECRETS_MAYBE
    return SECRETS_NO


def classify_temp(t: TempCopy, now: float, stack: str = STACK) -> TempCopy:
    """Рівень копії з backups/temp/: строк минув — 🟢, немає README чи дати — 🟡, строк не минув — ⚪."""
    today = datetime.fromtimestamp(now, UTC).date()
    name = PurePosixPath(t.entry.path).name
    if t.entry.kind != "d":
        t.level, t.state = "yellow", "файл без теки й README"
        t.action = f"перенести в теку `{stack}/backups/temp/<дата>-<проєкт>-<що>/` з README.md або видалити"
    elif not t.has_readme:
        t.level, t.state = "yellow", "без README"
        t.action = "з'ясувати, чия копія; додати README.md (шаблон — у правилі) або видалити"
    elif t.keep_until is None:
        t.level, t.state = "yellow", "без README (нема дати «Тримати до»)"
        t.action = "дописати рядок «Тримати до» у README.md або видалити"
    elif t.keep_until < today:
        t.level, t.state = "green", f"строк минув {(today - t.keep_until).days} дн тому"
        t.action = f"видалити `{name}` за згодою власника"
    else:
        t.level, t.state = "white", f"ще {(t.keep_until - today).days} дн"
        t.action = "лишити до кінця строку"
    return t


def scattered(c: Candidate) -> bool:
    """Ручна копія за маскою поза backups/temp/ (не слід команди й не лог)."""
    if c.entry.area not in ("home", "tmp", "stack"):
        return False
    return c.why.startswith("маска") or (c.why == "дата в імені" and c.type != "лог")


def classify(e: Entry, now: float, stack: str = STACK) -> Candidate | str | None:
    """Candidate, або рядок-причина захисту (для лічильника), або None — не кандидат."""
    if e.area != "docker":
        why = protected_reason(e.path, stack)
        if why:
            return why
    age = (now - e.mtime) / 86400 if e.mtime else 0.0
    name = PurePosixPath(e.path).name
    if any(name.startswith(o) for o in OWN_FILES):
        return None

    if e.area == "docker":
        if e.kind == "vol":
            vol = e.path.removeprefix("docker:volume ")
            if PROTECTED_VOLUME.search(vol):
                return "том бази чи fail2ban"
            return Candidate(e, "том", SECRETS_MAYBE, "yellow", "том без контейнера",
                             "з'ясувати, чий том; `docker volume rm` лише за згодою власника")  # fmt: skip
        level = "white" if age <= FRESH_DAYS else "green"
        return Candidate(e, "образ", SECRETS_NO, level, "dangling-образ", "`docker image prune` за згодою власника")

    strong = _match(name, STRONG_MASKS)
    weak = _match(name, WEAK_MASKS)
    dated = bool(DATE_IN_NAME.search(name))
    suffix = PurePosixPath(name).suffix.lower()
    why = ""
    if e.area == "big":
        typ = _type(name, e.kind)
        return Candidate(e, typ, _secrets(name, typ, e.kind), "big", "великий старий файл поза масками",
                         "з'ясувати призначення; не видаляти без власника")  # fmt: skip
    if e.area == "stack":
        if name.lower().endswith(".sql") and e.size < SQL_MIN_BYTES:
            return None  # схема/міграція з git
        if strong:
            why = "маска"
        elif weak and dated and (e.kind == "d" or suffix not in CODE_SUFFIXES):
            why = "маска + дата в імені"
        else:
            return None
    else:  # home, tmp
        trace = e.size == 0 or (e.size <= TRACE_MAX_BYTES and TRACE_NAME.search(name))
        if e.kind == "f" and trace:
            why = "порожній файл" if e.size == 0 else "крихітний файл з іменем-токеном"
            return Candidate(e, "слід команди", SECRETS_NO, "green", f"{why} — слід зламаної команди", "видалити")
        if e.area == "tmp" and TMP_SYSTEM.search(name) and not (strong or weak):
            return None
        if strong or weak:
            why = "маска"
        elif dated:
            why = "дата в імені"
        elif name.lower().endswith(".log") or ".log." in name.lower():
            why = "лог"
        elif e.area == "tmp" and age > FRESH_DAYS:
            why = f"у tmp старше {FRESH_DAYS} дн"
        else:
            return None

    typ = _type(name, e.kind)
    sec = _secrets(name, typ, e.kind)
    if age <= FRESH_DAYS:
        level, action = "white", "свіже — точка відкату; переглянути на наступному аудиті"
    elif sec == SECRETS_NO and age > OLD_DAYS:
        level, action = "green", "видалити"
    else:
        level = "yellow"
        if typ in ("база", "енв"):
            action = "переконатись, що є свіжий штатний бекап, потім видалити; вміст не відкривати"
        elif name.lower().startswith(("deploy-", "predeploy-")):
            action = "переконатись, що відкат на цю версію не потрібен, потім видалити"
        elif typ == "архів":
            action = "звірити зі штатним бекапом, потім видалити"
        else:
            action = "переглянути назву й дату; видалити, якщо не потрібне"
    return Candidate(e, typ, sec, level, why, action)


# ---------------------------------------------------------------- звіт


def human(n: int) -> str:
    size = float(n)
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if size < 1024 or unit == "ГБ":
            return f"{size:.0f} {unit}" if unit == "Б" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} Б"


def _md_path(path: str) -> str:
    return "`" + path.replace("`", "'").replace("|", "\\|") + "`"


LEVELS = (
    ("green", "🟢 Можна видаляти", "Порожні сліди, dangling-образи, старі (> 30 дн) копії без секретів."),
    ("yellow", "🟡 Перевірити, потім видалити", "Старші 7 дн, але з секретами, даними або невідомим вмістом."),
    ("white", "⚪ Поки лишити", "Свіжіші за 7 дн — можлива точка відкату."),
    ("big", "Великі старі файли поза масками", f"> {BIG_MIN}, старші {BIG_DAYS} дн; призначення — з'ясувати."),
)


def render(scan: Scan, day: str) -> tuple[str, list[Candidate]]:
    cands: list[Candidate] = []
    skipped: dict[str, int] = {}
    for e in scan.entries:
        r = classify(e, scan.now, scan.stack)
        if isinstance(r, Candidate):
            cands.append(r)
        elif isinstance(r, str):
            skipped[r] = skipped.get(r, 0) + 1
    # Великий файл, який уже є в таблицях за маскою, вдруге не показуємо.
    listed = {c.entry.path for c in cands if c.level != "big"}
    cands = [c for c in cands if c.level != "big" or c.entry.path not in listed]
    cands.sort(key=lambda c: (-c.entry.size, c.entry.path))
    total = sum(c.entry.size for c in cands if c.level != "big")
    secret_n = sum(1 for c in cands if c.secrets == SECRETS_YES)
    out = [f"# Аудит чистки — {day}", "", "## Підсумок", ""]
    host = scan.host or "?"
    if scan.df:
        size_kb, used_kb, free_kb = scan.df
        out.append(f"Хост `{host}`, диск `/`: зайнято {human(used_kb * 1024)} з {human(size_kb * 1024)}, "
                   f"вільно {human(free_kb * 1024)}.")  # fmt: skip
    n_main = sum(1 for c in cands if c.level != "big")
    n_temp = len(scan.temps)
    out.append(f"Тимчасових копій у `backups/temp/`: {n_temp}; розкиданих поза нею: "
               f"{sum(1 for c in cands if scattered(c))}.")  # fmt: skip
    out.append(f"Кандидатів: {n_main} на {human(total)}; з них «{SECRETS_YES}» — {secret_n}. "
               f"Великих старих файлів поза масками — {sum(1 for c in cands if c.level == 'big')}.")  # fmt: skip
    if not scan.ended:
        out.append("**Вивід обірвано (нема END) — скан неповний.**")
    if scan.errors:
        out.append("Помилки/таймаути збору: " + "; ".join(scan.errors[:10]) + ".")
    out += ["", "Видалення — лише за згодою власника на конкретний список (dev/maintenance/rules/CLEANUP_AUDIT.md)."]
    for key, title, hint in LEVELS:
        rows = [c for c in cands if c.level == key]
        out += ["", f"## {title}", "", hint, ""]
        if not rows:
            out.append("Нема.")
            continue
        out.append("| Шлях | Розмір | Вік, дн | Тип | Секрети | Чому | Рекомендація |")
        out.append("|---|---|---|---|---|---|---|")
        for c in rows:
            age = f"{(scan.now - c.entry.mtime) / 86400:.0f}" if c.entry.mtime else "?"
            out.append(f"| {_md_path(c.entry.path)} | {human(c.entry.size)} | {age} | {c.type} | {c.secrets} "
                       f"| {c.why} | {c.action} |")  # fmt: skip
    temps = sorted((classify_temp(t, scan.now, scan.stack) for t in scan.temps), key=lambda t: (t.level, t.entry.path))
    out += ["", "## Тимчасові копії `backups/temp/`", "",
            "Строк — рядок «Тримати до» з README.md теки. 🟢 строк минув; 🟡 немає README чи дати; "
            "⚪ строк не минув.", ""]  # fmt: skip
    if temps:
        out.append("| Тека | Розмір | Вік, дн | Тримати до | Стан | Рекомендація |")
        out.append("|---|---|---|---|---|---|")
        icon = {"green": "🟢", "yellow": "🟡", "white": "⚪"}
        for t in temps:
            age = f"{(scan.now - t.entry.mtime) / 86400:.0f}" if t.entry.mtime else "?"
            keep = t.keep_until.isoformat() if t.keep_until else "—"
            out.append(f"| {_md_path(t.entry.path)} | {human(t.entry.size)} | {age} | {keep} "
                       f"| {icon[t.level]} {t.state} | {t.action} |")  # fmt: skip
    else:
        out.append("Нема.")
    rule = [c for c in cands if scattered(c)]
    out += ["", "## Копії поза `backups/temp/`", "",
            "Копії за масками поза `backups/temp/` і поза захищеним (ті самі рядки є й у таблицях вище за віком). "
            f"Перенести в `{scan.stack}/backups/temp/<дата>-<проєкт>-<що>/` з README.md і строком «Тримати до» "
            "або видалити; перенос — лише за списком, який власник погодив.", ""]  # fmt: skip
    if rule:
        out.append("| Шлях | Розмір | Вік, дн | Тип | Секрети | Рівень | Що зробити |")
        out.append("|---|---|---|---|---|---|---|")
        lvl = {"green": "🟢", "yellow": "🟡", "white": "⚪"}
        for c in rule:
            age = f"{(scan.now - c.entry.mtime) / 86400:.0f}" if c.entry.mtime else "?"
            todo = "перенести в `backups/temp/` з README або видалити" if c.level == "white" else c.action
            out.append(f"| {_md_path(c.entry.path)} | {human(c.entry.size)} | {age} | {c.type} | {c.secrets} "
                       f"| {lvl.get(c.level, c.level)} | {todo} |")  # fmt: skip
    else:
        out.append("Нема.")
    out += ["", "## Відсіяно як захищене", "", "Шляхи не наводяться — лише кількість записів за правилом.", ""]
    out += [f"- {why} — {n}" for why, n in sorted(skipped.items())] or ["Нема."]
    out += ["", "## Питання власнику", "", "<що з 🟢 і 🟡 видаляти — список шляхів; заповнює аудитор>", ""]
    return "\n".join(out), cands


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("script", help="надрукувати shell-скрипт збору для сервера")
    sp.add_argument("--stack", default=STACK, help=f"тека стека на сервері (типово {STACK})")
    sp.add_argument("--out", type=Path, help="файл для скрипта (типово stdout)")
    rp = sub.add_parser("report", help="розібрати вивід скрипта у Markdown")
    rp.add_argument("output", type=Path)
    rp.add_argument("--md", type=Path, help="куди писати звіт (за замовчуванням stdout)")
    rp.add_argument("--date", default=date.today().isoformat())
    args = ap.parse_args(argv)
    if args.cmd == "script":
        script = build_script(args.stack.rstrip("/")).encode("utf-8")  # байти: на Windows без CRLF
        if args.out:
            args.out.write_bytes(script)
        else:
            sys.stdout.buffer.write(script)
        return 0
    scan = parse(args.output.read_text(encoding="utf-8", errors="replace"))
    text, _ = render(scan, args.date)
    if args.md:
        args.md.write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.buffer.write(text.encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
