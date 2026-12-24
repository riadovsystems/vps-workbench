"""Живі лічильники запитів до Redis, Postgres і MySQL стека. Лише читання.

Порядок роботи й тлумачення — dev/maintenance/rules/QUERY_AUDIT.md (крок 2 «Живі лічильники»).

Дві команди за схемою `cleanup_scan.py` (скрипт → прогін на сервері від root → звіт):
    python dev/tools/audit/db_stats.py script [--stack /opt/stack] --out db-stats.sh
        Друкує bash-скрипт для сервера. Перед друком сам перевіряє себе (`forbidden()`): команда запису чи скидання
        статистики (RESET, CONFIG SET, CREATE EXTENSION, FLUSH*, KEYS, pg_stat_statements_reset …) — відмова.
    python dev/tools/audit/db_stats.py report <вивід> [--md <файл>] [--date РРРР-ММ-ДД] [--top N]
        Розбирає вивід скрипта в Markdown.

Що збирає скрипт:
- Redis (сервіс `redis`, користувач admin, пароль — REDISCLI_AUTH зі змінної середовища, не в argv):
  `INFO commandstats`; `SLOWLOG GET` — лише id, час, тривалість і НАЗВА команди (аргументи відкидаються ще на сервері);
  `INFO keyspace` + `SCAN` + `TTL` — кількість ключів і ключів без TTL за префіксом (до першої «:»); префікс не за
  формою `[a-z][a-z0-9_]*:` — «(без префікса)». Імена ключів і значення із сервера не виходять.
- Postgres (сервіс `postgres`, psql через локальний сокет контейнера): `shared_preload_libraries`, наявність
  розширення в кожній базі; `pg_stat_statements` — топ за сумарним часом і за кількістю викликів (лише DML, текст
  нормалізований Postgres-ом), де розширення немає — рядок `PGSS_OFF`; завжди — `pg_stat_user_tables` (seq_scan
  проти idx_scan, n_tup_*).
- MySQL (сервіс `mysql`, пароль — MYSQL_PWD усередині контейнера): `performance_schema.
  events_statements_summary_by_digest` — топ за часом і кількістю (DIGEST_TEXT уже без значень).

Контейнери скрипт знаходить за мітками Compose (проєкт `stack`, назва сервісу); інші імена — змінними
`REDIS_CONTAINER`, `PG_CONTAINER`, `MYSQL_CONTAINER`. Сервісу немає — рядок у «Помилках збору», решта збирається.

Звіт додатково маскує літерали в SQL (`'…'` → `'?'`, числа → `?`) і пропускає лише імена, схожі на імена команд,
таблиць і префіксів: навіть якщо у виводі опиниться значення, у звіт воно не потрапить.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

TOP = 20
STACK = "/opt/stack"

# Що не має з'явитися в згенерованому скрипті ніде (і в SQL, і в командах Redis). Ключ — пояснення для звіту.
FORBIDDEN = {
    "RESET (скидання статистики)": re.compile(r"(?i)(?<![\w.])reset\b"),
    "pg_stat_statements_reset()": re.compile(r"(?i)pg_stat_statements_reset|pg_stat_reset"),
    "CONFIG SET / REWRITE / RESETSTAT": re.compile(r"(?i)\bconfig\s+(set|rewrite|resetstat)\b"),
    "CREATE EXTENSION": re.compile(r"(?i)\bcreate\s+extension\b"),
    "DDL (CREATE/ALTER/DROP/TRUNCATE)": re.compile(
        r"(?i)\b(create\s+(table|index|role|user|database)|alter\s+(system|table|role|user|database)|drop\s+\w+|"
        r"truncate\s+\w+)\b"
    ),
    "запис SQL (INSERT INTO / UPDATE … SET / DELETE FROM)": re.compile(
        r"(?i)\binsert\s+into\b|\bupdate\s+\w+\s+set\b|\bdelete\s+from\b"
    ),
    "Redis FLUSHALL/FLUSHDB": re.compile(r"(?i)\bflush(all|db)\b"),
    "Redis KEYS": re.compile(r"(?i)\brcli\b[^\n]*\bkeys\b"),
    "Redis запис/видалення (SET/DEL/UNLINK/EXPIRE/PERSIST)": re.compile(
        r"(?i)\b(rcli|redis-cli)\b[^\n]*\b(set|del|unlink|expire|persist|debug|shutdown|slaveof|replicaof)\b"
    ),
    "SHUTDOWN / перезапуск": re.compile(r"(?i)\bshutdown\b|\bdocker\s+(restart|stop|start|rm|compose)\b"),
}

SCRIPT = r"""#!/bin/bash
# Згенеровано dev/tools/audit/db_stats.py script. ЛИШЕ ЧИТАННЯ:
# Redis INFO, SLOWLOG GET, SCAN, TTL; Postgres і MySQL — SELECT/SHOW. Нічого не пише й не скидає.
# Імена ключів і значення із сервера не виходять: ключі рахуються тут за префіксом, SLOWLOG — лише назва команди.
# Паролі — змінними середовища (REDISCLI_AUTH; MYSQL_PWD усередині контейнера), не в argv.
set -u
export LC_ALL=C
STACK_ENV_FILE="${STACK_ENV_FILE:-@STACK@/docker/.env}"
# Контейнер сервісу docker/compose.yml; немає такого — сама назва сервісу, і нижче буде рядок ERR.
ctr() {
  id="$(docker ps -q -f label=com.docker.compose.project=stack -f "label=com.docker.compose.service=$1" | head -n1)"
  printf '%s' "${id:-$1}"
}
REDIS_CONTAINER="${REDIS_CONTAINER:-$(ctr redis)}"
PG_CONTAINER="${PG_CONTAINER:-$(ctr postgres)}"
MYSQL_CONTAINER="${MYSQL_CONTAINER:-$(ctr mysql)}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

printf 'NOW\t%s\n' "$(date +%s)"
printf 'HOST\t%s\n' "$(hostname)"

# ---- Redis
REDISCLI_AUTH="$(grep '^REDIS_ADMIN_PASSWORD=' "$STACK_ENV_FILE" 2>/dev/null | tail -n1 | cut -d= -f2- | tr -d '\r')"
REDISCLI_AUTH="${REDISCLI_AUTH#\"}"; REDISCLI_AUTH="${REDISCLI_AUTH%\"}"
REDISCLI_AUTH="${REDISCLI_AUTH#\'}"; REDISCLI_AUTH="${REDISCLI_AUTH%\'}"
export REDISCLI_AUTH
rcli() { docker exec -i -e REDISCLI_AUTH "$REDIS_CONTAINER" redis-cli --user admin --no-auth-warning "$@"; }
if [ -z "$REDISCLI_AUTH" ]; then
  printf 'ERR\tredis\tREDIS_ADMIN_PASSWORD порожній у %s\n' "$STACK_ENV_FILE"
elif ! rcli PING </dev/null 2>/dev/null | grep -q PONG; then
  printf 'ERR\tredis\tPING не пройшов\n'
else
  rcli INFO commandstats </dev/null | tr -d '\r' | awk -F'[:,=]' '/^cmdstat_/ {
    name = substr($1, 9); c = u = r = f = 0
    for (i = 2; i < NF; i += 2) {
      if ($i == "calls") c = $(i + 1); else if ($i == "usec") u = $(i + 1)
      else if ($i == "rejected_calls") r = $(i + 1); else if ($i == "failed_calls") f = $(i + 1)
    }
    printf "RCMD\t%s\t%s\t%s\t%s\t%s\n", name, c, u, r, f }'
  printf 'RSLOWCFG\t%s\t%s\n' "$(rcli CONFIG GET slowlog-log-slower-than </dev/null | tr -d '\r' | sed -n 2p)" \
    "$(rcli SLOWLOG LEN </dev/null | tr -d '\r')"
  # Лише [id, час, мкс, "КОМАНДА" — аргументи (ключі, значення) відрізаються тут.
  rcli --json SLOWLOG GET 128 </dev/null | tr -d ' \r\n' \
    | grep -oE '\[[0-9]+,[0-9]+,[0-9]+,\["[A-Za-z][A-Za-z0-9|._-]*"' \
    | sed -E 's/^\[([0-9]+),([0-9]+),([0-9]+),\["([^"]*)"$/RSLOW\t\1\t\2\t\3\t\4/'
  for db in $(rcli INFO keyspace </dev/null | tr -d '\r' | sed -n 's/^db\([0-9][0-9]*\):.*/\1/p'); do
    rcli -n "$db" --scan --count 1000 </dev/null | tr -d '\r' | sed '/^$/d' > "$WORK/klist"
    [ -s "$WORK/klist" ] || continue
    while IFS= read -r k; do
      k="${k//\\/\\\\}"; k="${k//\"/\\\"}"
      printf 'TTL "%s"\n' "$k"
    done < "$WORK/klist" | rcli -n "$db" | tr -d '\r' > "$WORK/tlist"
    paste -d ' ' "$WORK/tlist" "$WORK/klist" | awk -v db="$db" '
      { ttl = $1; key = $0; sub(/^-?[0-9]+ /, "", key); i = index(key, ":")
        p = (i > 0) ? substr(key, 1, i) : ""
        if (p !~ /^[a-z][a-z0-9_]*:$/) p = "-"
        n[p]++; if (ttl == -1) nt[p]++ }
      END { for (p in n) printf "RKEYS\t%s\t%s\t%d\t%d\n", db, p, n[p], nt[p] + 0 }'
  done
fi

# ---- Postgres
pg() { docker exec -i "$PG_CONTAINER" sh -c 'psql -X -q -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1"' _ "$1"; }
if ! docker exec "$PG_CONTAINER" true </dev/null 2>/dev/null; then
  printf 'ERR\tpostgres\tконтейнер %s недоступний\n' "$PG_CONTAINER"
else
  printf 'PGSPL\t%s\n' "$(echo 'SHOW shared_preload_libraries;' | pg postgres | tr -d '\r')"
  echo "SELECT concat_ws(chr(9), 'PGUP', extract(epoch FROM pg_postmaster_start_time())::bigint);" | pg postgres
  ssdb=""
  dbs="$(echo 'SELECT datname FROM pg_database WHERE NOT datistemplate AND datallowconn ORDER BY 1;' | pg postgres)"
  for db in $dbs; do
    has="$(echo "SELECT count(*) FROM pg_extension WHERE extname = 'pg_stat_statements';" | pg "$db" | tr -d '\r')"
    printf 'PGEXT\t%s\t%s\n' "$db" "$has"
    [ "$has" = "1" ] && [ -z "$ssdb" ] && ssdb="$db"
    pg "$db" <<'SQL' || printf 'ERR\tpostgres\tpg_stat_user_tables у %s\n' "$db"
SELECT concat_ws(chr(9), 'PGTAB', current_database(), relname, seq_scan, seq_tup_read, coalesce(idx_scan, 0),
  n_tup_ins, n_tup_upd, n_tup_del, n_live_tup)
FROM pg_stat_user_tables ORDER BY seq_tup_read DESC LIMIT @TOP@;
SQL
  done
  if [ -z "$ssdb" ]; then
    printf 'PGSS_OFF\n'
  else
    pg "$ssdb" <<'SQL' || printf 'ERR\tpostgres\tpg_stat_statements\n'
SELECT concat_ws(chr(9), 'PGSSINFO', dealloc, extract(epoch FROM stats_reset)::bigint) FROM pg_stat_statements_info;
SELECT concat_ws(chr(9), 'PGSS', 'time', d.datname, s.calls, round(s.total_exec_time)::bigint,
  round(s.mean_exec_time::numeric, 2), s.rows, left(q.text, 400))
FROM pg_stat_statements s JOIN pg_database d ON d.oid = s.dbid
CROSS JOIN LATERAL (SELECT regexp_replace(regexp_replace(regexp_replace(s.query, '\s+', ' ', 'g'),
  '''(?:[^'']|'''')*''', '''?''', 'g'), '(?<![\w$])\d+(?:\.\d+)?', '?', 'g') AS text) q
WHERE s.query ~* '^\s*(select|insert|update|delete|with|merge)\M'
ORDER BY s.total_exec_time DESC LIMIT @TOP@;
SELECT concat_ws(chr(9), 'PGSS', 'calls', d.datname, s.calls, round(s.total_exec_time)::bigint,
  round(s.mean_exec_time::numeric, 2), s.rows, left(q.text, 400))
FROM pg_stat_statements s JOIN pg_database d ON d.oid = s.dbid
CROSS JOIN LATERAL (SELECT regexp_replace(regexp_replace(regexp_replace(s.query, '\s+', ' ', 'g'),
  '''(?:[^'']|'''')*''', '''?''', 'g'), '(?<![\w$])\d+(?:\.\d+)?', '?', 'g') AS text) q
WHERE s.query ~* '^\s*(select|insert|update|delete|with|merge)\M'
ORDER BY s.calls DESC LIMIT @TOP@;
SQL
  fi
fi

# ---- MySQL
my() { docker exec -i "$MYSQL_CONTAINER" sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysql -uroot -N -B -r'; }
if ! docker exec "$MYSQL_CONTAINER" true </dev/null 2>/dev/null; then
  printf 'ERR\tmysql\tконтейнер %s недоступний\n' "$MYSQL_CONTAINER"
else
  my <<'SQL' || printf 'ERR\tmysql\tperformance_schema\n'
SELECT CONCAT_WS(CHAR(9), 'MYUP', VARIABLE_VALUE) FROM performance_schema.global_status WHERE VARIABLE_NAME = 'Uptime';
SELECT CONCAT_WS(CHAR(9), 'MYDG', 'time', SCHEMA_NAME, COUNT_STAR, ROUND(SUM_TIMER_WAIT / 1000000000),
  ROUND(AVG_TIMER_WAIT / 1000000000, 2), SUM_ROWS_EXAMINED, SUM_ROWS_SENT, SUM_NO_INDEX_USED,
  LEFT(REPLACE(REPLACE(DIGEST_TEXT, CHAR(10), ' '), CHAR(9), ' '), 400))
FROM performance_schema.events_statements_summary_by_digest
WHERE SCHEMA_NAME IS NOT NULL AND SCHEMA_NAME NOT IN ('mysql', 'performance_schema', 'sys', 'information_schema')
  AND DIGEST_TEXT REGEXP '^(SELECT|INSERT|UPDATE|DELETE|REPLACE|WITH)'
ORDER BY SUM_TIMER_WAIT DESC LIMIT @TOP@;
SELECT CONCAT_WS(CHAR(9), 'MYDG', 'calls', SCHEMA_NAME, COUNT_STAR, ROUND(SUM_TIMER_WAIT / 1000000000),
  ROUND(AVG_TIMER_WAIT / 1000000000, 2), SUM_ROWS_EXAMINED, SUM_ROWS_SENT, SUM_NO_INDEX_USED,
  LEFT(REPLACE(REPLACE(DIGEST_TEXT, CHAR(10), ' '), CHAR(9), ' '), 400))
FROM performance_schema.events_statements_summary_by_digest
WHERE SCHEMA_NAME IS NOT NULL AND SCHEMA_NAME NOT IN ('mysql', 'performance_schema', 'sys', 'information_schema')
  AND DIGEST_TEXT REGEXP '^(SELECT|INSERT|UPDATE|DELETE|REPLACE|WITH)'
ORDER BY COUNT_STAR DESC LIMIT @TOP@;
SQL
fi
printf 'END\n'
"""


def forbidden(text: str) -> list[str]:
    """Назви заборонених команд, знайдених у тексті скрипта (порожньо — скрипт лише читає)."""
    return [name for name, rx in FORBIDDEN.items() if rx.search(text)]


def build_script(top: int = TOP, stack: str = STACK) -> str:
    return SCRIPT.replace("@TOP@", str(int(top))).replace("@STACK@", stack)


# ---------------------------------------------------------------- розбір виводу

NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$.\-]{0,62}$")  # таблиці, бази, схеми
REDIS_CMD_RE = re.compile(r"^[a-z][a-z0-9|_\-]{0,40}$")
SLOW_CMD_RE = re.compile(r"^[A-Za-z][A-Za-z0-9|._\-]{0,30}$")
PREFIX_RE = re.compile(r"^[a-z][a-z0-9_]*:$")
NO_PREFIX = "(без префікса)"
STRING_LIT = re.compile(r"'(?:[^']|'')*'")
NUMBER_LIT = re.compile(r"(?<![\w$])-?\d+(?:\.\d+)?(?![\w])")


def safe_name(value: str) -> str:
    return value if NAME_RE.match(value) else "?"


def mask_sql(text: str) -> str:
    """Літерали — у `?`: навіть ненормалізований текст запиту не винесе значень у звіт."""
    text = STRING_LIT.sub("'?'", text)
    text = NUMBER_LIT.sub("?", text)
    return text.replace("|", "\\|").replace("`", "").strip()  # `ідентифікатори` MySQL — без лапок у Markdown


def num(value: str) -> float:
    try:
        return float(value)
    except ValueError:
        return 0.0


@dataclass
class Stats:
    host: str = ""
    now: int = 0
    redis_cmds: list[tuple[str, int, int, int, int]] = field(default_factory=list)  # name, calls, usec, rej, fail
    slow_cfg: tuple[str, str] = ("", "")
    slow: list[tuple[int, int, str]] = field(default_factory=list)  # ts, usec, cmd
    keys: dict[tuple[str, str], list[int]] = field(default_factory=dict)  # (db, prefix) -> [keys, no_ttl]
    pg_spl: str | None = None
    pg_up: int = 0
    pg_ext: dict[str, bool] = field(default_factory=dict)
    pg_off: bool = False
    pgss_info: tuple[str, int] = ("", 0)
    pgss: dict[str, list[list[str]]] = field(default_factory=lambda: defaultdict(list))
    pg_tables: list[list[str]] = field(default_factory=list)
    my_up: int = 0
    mydg: dict[str, list[list[str]]] = field(default_factory=lambda: defaultdict(list))
    errors: list[str] = field(default_factory=list)
    complete: bool = False


def parse(text: str) -> Stats:
    st = Stats()
    for raw in text.splitlines():
        f = raw.rstrip("\r").split("\t")
        tag = f[0]
        if tag == "NOW" and len(f) > 1 and f[1].isdigit():
            st.now = int(f[1])
        elif tag == "HOST" and len(f) > 1:
            st.host = safe_name(f[1])
        elif tag == "RCMD" and len(f) >= 6 and REDIS_CMD_RE.match(f[1]):
            st.redis_cmds.append((f[1], int(num(f[2])), int(num(f[3])), int(num(f[4])), int(num(f[5]))))
        elif tag == "RSLOWCFG" and len(f) >= 3:
            st.slow_cfg = (f[1] if f[1].lstrip("-").isdigit() else "?", f[2] if f[2].isdigit() else "?")
        elif tag == "RSLOW" and len(f) >= 5:
            cmd = f[4].upper() if SLOW_CMD_RE.match(f[4]) else "?"
            st.slow.append((int(num(f[2])), int(num(f[3])), cmd))
        elif tag == "RKEYS" and len(f) >= 5:
            prefix = f[2] if PREFIX_RE.match(f[2]) else NO_PREFIX
            slot = st.keys.setdefault((f[1] if f[1].isdigit() else "?", prefix), [0, 0])
            slot[0] += int(num(f[3]))
            slot[1] += int(num(f[4]))
        elif tag == "PGSPL":
            libs = [x.strip() for x in (f[1] if len(f) > 1 else "").split(",") if x.strip()]
            st.pg_spl = ", ".join(safe_name(x) for x in libs)
        elif tag == "PGUP" and len(f) > 1:
            st.pg_up = int(num(f[1]))
        elif tag == "PGEXT" and len(f) >= 3:
            st.pg_ext[safe_name(f[1])] = f[2].strip() == "1"
        elif tag == "PGSS_OFF":
            st.pg_off = True
        elif tag == "PGSSINFO" and len(f) >= 3:
            st.pgss_info = (f[1] if f[1].isdigit() else "?", int(num(f[2])))
        elif tag == "PGSS" and len(f) >= 8 and f[1] in ("time", "calls"):
            st.pgss[f[1]].append([safe_name(f[2]), f[3], f[4], f[5], f[6], mask_sql("\t".join(f[7:]))])
        elif tag == "PGTAB" and len(f) >= 10:
            st.pg_tables.append([safe_name(f[1]), safe_name(f[2]), *[x if x.isdigit() else "?" for x in f[3:10]]])
        elif tag == "MYUP" and len(f) > 1:
            st.my_up = int(num(f[1]))
        elif tag == "MYDG" and len(f) >= 10 and f[1] in ("time", "calls"):
            row = [safe_name(f[2]), *[x if re.fullmatch(r"[\d.]+", x) else "?" for x in f[3:9]]]
            st.mydg[f[1]].append([*row, mask_sql("\t".join(f[9:]))])
        elif tag == "ERR" and len(f) >= 2:
            st.errors.append(safe_name(f[1]) + (": " + mask_sql(f[2]) if len(f) > 2 else ""))
        elif tag == "END":
            st.complete = True
    return st


# ---------------------------------------------------------------- звіт


def table(head: list[str], rows: list[list[str]]) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return out or ["—"]


def when(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, UTC).strftime("%Y-%m-%d %H:%M UTC") if epoch else "?"


def hours(seconds: float) -> str:
    return f"{seconds / 3600:.1f} год" if seconds else "?"


def render(st: Stats, day: str, top: int = TOP) -> str:
    out = [f"# Живі лічильники БД і Redis — {day}", ""]
    out.append(
        f"Знімок: хост `{st.host or '?'}`, {when(st.now)}."
        + ("" if st.complete else " **Вивід неповний (немає END).**")
    )
    out += ["", "## Redis", ""]
    if st.redis_cmds:
        total_calls = sum(c[1] for c in st.redis_cmds) or 1
        by_time = sorted(st.redis_cmds, key=lambda c: -c[2])[:top]
        out += [f"### Команди за сумарним часом (INFO commandstats, топ-{top})", ""]
        out += table(
            ["Команда", "Викликів", "Частка викликів", "Час, с", "мкс/виклик", "Відхилено", "Помилок"],
            [
                [f"`{n}`", c, f"{c / total_calls:.1%}", f"{u / 1e6:.1f}", f"{u / c:.1f}" if c else "—", r, fl]
                for n, c, u, r, fl in by_time
            ],
        )
        by_calls = sorted(st.redis_cmds, key=lambda c: -c[1])[:10]
        out += ["", "### Команди за кількістю (топ-10)", ""]
        out += table(
            ["Команда", "Викликів", "Частка"], [[f"`{n}`", c, f"{c / total_calls:.1%}"] for n, c, *_ in by_calls]
        )
    if st.slow_cfg != ("", "") or st.slow:
        agg: dict[str, list[int]] = {}
        for _, us, cmd in st.slow:
            a = agg.setdefault(cmd, [0, 0])
            a[0] += 1
            a[1] = max(a[1], us)
        out += [
            "",
            f"### SLOWLOG (поріг {st.slow_cfg[0]} мкс; у журналі {st.slow_cfg[1]}; розібрано {len(st.slow)})",
            "",
        ]
        rows = [[f"`{c}`", n, f"{mx / 1000:.1f}"] for c, (n, mx) in sorted(agg.items(), key=lambda x: -x[1][1])]
        out += table(["Команда", "Записів", "Найдовше, мс"], rows) if rows else ["Повільних команд немає."]
    if st.keys:
        out += ["", "### Ключі за префіксом (⚠ — є ключі без TTL або без префікса)", ""]
        rows = []
        for (db, prefix), (n, nottl) in sorted(st.keys.items(), key=lambda x: (-x[1][1], -x[1][0])):
            flag = " ⚠" if nottl or prefix == NO_PREFIX else ""
            rows.append([db, f"`{prefix}`" if prefix != NO_PREFIX else prefix, n, f"{nottl}{flag}"])
        out += table(["БД", "Префікс", "Ключів", "Без TTL"], rows)
        total_nottl = sum(v[1] for v in st.keys.values())
        out += ["", f"Усього ключів {sum(v[0] for v in st.keys.values())}, без TTL {total_nottl}."]
    if not (st.redis_cmds or st.keys):
        out.append("Даних Redis немає (див. «Помилки збору»).")

    out += ["", "## Postgres", ""]
    if st.pg_spl is not None:
        enabled = "pg_stat_statements" in (st.pg_spl or "")
        out.append(
            f"`shared_preload_libraries` = `{st.pg_spl or ''}` — pg_stat_statements "
            + ("завантажено." if enabled else "**не завантажено** (`shared_preload_libraries` у `docker/compose.yml`).")
            + f" Кластер працює з {when(st.pg_up)}."
        )
        missing = sorted(db for db, ok in st.pg_ext.items() if not ok)
        if st.pg_ext:
            out.append(
                f"Розширення є в: {', '.join(sorted(d for d, ok in st.pg_ext.items() if ok)) or '—'}; "
                f"немає в: {', '.join(missing) or '—'}."
            )
    if st.pg_off:
        out += ["", "**pg_stat_statements вимкнено** — нижче лише `pg_stat_user_tables`."]
    if st.pgss_info[0]:
        out.append(f"Статистика pg_stat_statements з {when(st.pgss_info[1])}, витіснень записів: {st.pgss_info[0]}.")
    head = ["База", "Викликів", "Сумарно, мс", "Середнє, мс", "Рядків", "Запит (без значень)"]
    for key, title in (("time", "за сумарним часом"), ("calls", "за кількістю викликів")):
        if st.pgss.get(key):
            out += ["", f"### Запити {title} (топ-{top})", ""]
            out += table(head, [[r[0], r[1], r[2], r[3], r[4], f"`{r[5]}`"] for r in st.pgss[key][:top]])
    if st.pg_tables:
        out += ["", "### Таблиці: послідовні скани проти індексних (pg_stat_user_tables)", ""]
        rows = sorted(st.pg_tables, key=lambda r: -num(r[3]))[:top]
        out += table(
            ["База", "Таблиця", "seq_scan", "рядків seq", "idx_scan", "ins", "upd", "del", "живих"],
            [[*r[:2], *r[2:]] for r in rows],
        )

    out += ["", "## MySQL", ""]
    if st.my_up:
        out.append(f"performance_schema накопичує з запуску сервера: {hours(st.my_up)} тому.")
    head = ["Схема", "Викликів", "Сумарно, мс", "Середнє, мс", "Переглянуто рядків", "Віддано", "Без індексу", "Запит"]
    for key, title in (("time", "за сумарним часом"), ("calls", "за кількістю викликів")):
        if st.mydg.get(key):
            out += ["", f"### Запити {title} (топ-{top})", ""]
            out += table(head, [[*r[:7], f"`{r[7]}`"] for r in st.mydg[key][:top]])
    if not st.mydg:
        out.append("Даних MySQL немає (див. «Помилки збору»).")

    out += ["", "## Помилки збору", ""]
    out += [f"- {e}" for e in st.errors] or ["Немає."]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Живі лічильники запитів до БД і Redis (лише читання).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("script", help="надрукувати bash-скрипт збору для сервера")
    sp.add_argument("--top", type=int, default=TOP)
    sp.add_argument("--stack", default=STACK, help=f"тека стека на сервері (типово {STACK})")
    sp.add_argument("--out", type=Path, help="файл для скрипта (типово stdout)")
    rp = sub.add_parser("report", help="розібрати вивід скрипта у Markdown")
    rp.add_argument("output", help="файл із виводом скрипта")
    rp.add_argument("--md", help="записати звіт у файл (інакше — stdout)")
    rp.add_argument("--date", default=date.today().isoformat())
    rp.add_argument("--top", type=int, default=TOP)
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    if args.cmd == "script":
        text = build_script(args.top, args.stack.rstrip("/"))
        bad = forbidden(text)
        if bad:
            print(f"FAIL: у скрипті команди запису/скидання: {', '.join(bad)} — не друкую", file=sys.stderr)
            return 1
        if args.out:
            args.out.write_bytes(text.encode("utf-8"))
        elif hasattr(sys.stdout, "buffer"):  # байти: на Windows без CRLF, скрипт іде на сервер як є
            sys.stdout.buffer.write(text.encode("utf-8"))
        else:
            sys.stdout.write(text)
        return 0

    raw = Path(args.output).read_bytes().decode("utf-8", errors="replace")
    md = render(parse(raw), args.date, args.top)
    if args.md:
        Path(args.md).write_bytes(md.encode("utf-8"))
        print(f"Звіт: {args.md}")
    else:
        print(md, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
