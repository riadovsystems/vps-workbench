"""Живі лічильники БД і Redis `dev/tools/audit/db_stats.py`.

- Самоперевірка скрипта: згенерований скрипт чистий; дописана команда запису чи скидання (RESET, CONFIG SET,
  CREATE EXTENSION, pg_stat_statements_reset, FLUSHALL, KEYS, DEL, ALTER SYSTEM, DELETE FROM, docker restart) —
  ловиться; `script` з такою командою не друкує нічого й дає код 1.
- Звіт із записаного виводу `tests/fixtures/db_stats/output_sample.txt` (з «приманками»): значення ключів, аргументи
  SLOWLOG, літерали SQL, номер телефону в префіксі — не потрапляють у звіт; агрегати на місці.
- Прогін згенерованого скрипта в bash із заглушкою `docker` (без Redis, Postgres, MySQL): пароль Redis лише в
  змінній середовища, не в argv; у Redis ідуть лише TTL-запити, у SQL — нічого із забороненого; у виводі вже немає
  імен ключів і аргументів; гілки «pg_stat_statements є» і «вимкнено» (`PGSS_OFF`).

Без bash (на Windows — Git Bash) — код 2 і `SKIP` для частини з заглушкою: це НЕ зелена перевірка.

Запуск: python tests/check_db_stats.py
"""

# ruff: noqa: S603  # bash і скрипт — з репозиторію, аргументи задає сам тест

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "dev" / "tools" / "audit" / "db_stats.py"
FX = ROOT / "tests" / "fixtures" / "db_stats"
PASSWORD = "admin-secret-pw-42"  # noqa: S105  # вигаданий
PHONE = "+" + "48111222333"  # вигаданий; у зразках — @PHONE@
SECRETS = ("secret-key-name", "secret-arg-value", PHONE, PHONE[1:], "12345678", "SECRETVALUE")
INJECTIONS = (
    "rcli CONFIG SET maxmemory 0",
    "rcli SLOWLOG RESET",
    "rcli CONFIG RESETSTAT",
    "echo 'SELECT pg_stat_statements_reset();' | pg postgres",
    "echo 'CREATE EXTENSION IF NOT EXISTS pg_stat_statements;' | pg app",
    "rcli FLUSHALL",
    "rcli KEYS '*'",
    "rcli DEL shop_bot:x",
    "echo 'ALTER SYSTEM SET work_mem = 1' | pg postgres",
    "echo 'DELETE FROM lots' | my",
    "docker restart postgres",
)

errors: list[str] = []


def expect(ok: bool, message: str) -> None:
    if not ok:
        errors.append(message)


def load_tool():
    spec = importlib.util.spec_from_file_location("db_stats", TOOL)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["db_stats"] = mod
    spec.loader.exec_module(mod)
    return mod


def find_bash() -> str | None:
    if os.name != "nt":
        return shutil.which("bash")
    # Не `bash` із PATH: на Windows це може бути bash із WSL.
    core = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True).stdout.strip()
    tool = Path(core).parents[2] / "bin/bash.exe"
    return str(tool) if tool.is_file() else None


def no_secrets(text: str, where: str) -> None:
    for s in (*SECRETS, PASSWORD):
        expect(s not in text, f"{where}: витік «{s}»")


def check_selftest(ds) -> None:
    script = ds.build_script()
    expect("/srv/x/docker/.env" in ds.build_script(stack="/srv/x"), "--stack не діє")
    expect(ds.forbidden(script) == [], f"згенерований скрипт має заборонене: {ds.forbidden(script)}")
    for inj in INJECTIONS:
        expect(bool(ds.forbidden(script + "\n" + inj + "\n")), f"самоперевірка не ловить: {inj}")
    saved = ds.SCRIPT
    ds.SCRIPT = saved.replace("printf 'END\\n'", "rcli CONFIG SET appendonly no\nprintf 'END\\n'")
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ds.main(["script"])
    finally:
        ds.SCRIPT = saved
    expect(code == 1 and not out.getvalue() and "CONFIG SET" in err.getvalue(), "script із CONFIG SET мав відмовити")


def check_report(ds) -> None:
    raw = (FX / "output_sample.txt").read_bytes().decode("utf-8").replace("@PHONE@", PHONE)
    md = ds.render(ds.parse(raw), "2026-12-17")
    no_secrets(md, "звіт із записаного виводу")
    for part in (
        "# Живі лічильники БД і Redis — 2026-12-17",
        "`get`",
        "`shop_bot:`",
        "| 1 | `news_bot:` | 2 | 1 ⚠ |",
        "(без префікса)",
        "**не завантажено**",
        "**pg_stat_statements вимкнено**",
        "| shop | orders | 1200 | 5400000 | 10 |",
        "`UPDATE accounts SET session = '?' WHERE id = ?`",
        "catalog",
        "- redis: PING не пройшов",
    ):
        expect(part in md, f"звіт без «{part}»")
    expect("`SET`" in md and "| `?` | 1 |" in md, "SLOWLOG: команда SET і «?» замість аргументу з пробілами")
    st = ds.parse(raw.replace("END", ""))
    expect(not st.complete and "неповний" in ds.render(st, "d"), "вивід без END має позначатись неповним")


STUB_DOCKER = r"""#!/bin/bash
printf 'ARGV %s\n' "$*" >> "$STUB_DIR/argv.log"
# Контейнери за мітками: Redis — з окремим іменем, решти «немає», тоді скрипт бере назву сервісу.
if [ "$1" = ps ]; then case "$*" in *service=redis) echo redis-id ;; esac; exit 0; fi
shift
[ "$1" = "-i" ] && shift
[ "$1" = "-e" ] && shift 2
ctr="$1"; shift
case "$ctr" in
  redis-id)
    [ "${REDISCLI_AUTH:-}" = "$STUB_PW" ] || { echo "NOAUTH"; exit 1; }
    shift 4
    case "$*" in
      PING) echo PONG ;;
      "INFO commandstats") cat "$FX/commandstats.txt" ;;
      "CONFIG GET slowlog-log-slower-than") printf 'slowlog-log-slower-than\r\n10000\r\n' ;;
      "SLOWLOG LEN") printf '2\r\n' ;;
      "--json SLOWLOG GET 128") cat "$FX/slowlog.json" ;;
      "INFO keyspace") printf '# Keyspace\r\ndb1:keys=6,expires=3,avg_ttl=0\r\n' ;;
      "-n 1 --scan --count 1000") sed "s/@PHONE@/$PHONE/" "$FX/keys.txt" ;;
      "-n 1")
        while IFS= read -r line; do
          printf '%s\n' "$line" >> "$STUB_DIR/redis_stdin.log"
          case "$line" in *nottl*) echo -1 ;; *) echo 3600 ;; esac
        done ;;
      *) echo "unknown redis $*" >&2; exit 1 ;;
    esac ;;
  postgres|mysql)
    [ "$1" = true ] && exit 0
    db="${5:-}"
    sql="$(cat)"
    printf '%s\n' "$sql" >> "$STUB_DIR/sql.log"
    case "$sql" in
      *shared_preload_libraries*) [ "${STUB_PGSS:-0}" = 1 ] && echo pg_stat_statements || echo "" ;;
      *pg_postmaster_start_time*) printf 'PGUP\t1734000000\n' ;;
      *"FROM pg_database"*) printf 'app\npostgres\n' ;;
      *"FROM pg_extension"*) [ "${STUB_PGSS:-0}" = 1 ] && [ "$db" = app ] && echo 1 || echo 0 ;;
      *pg_stat_user_tables*) printf 'PGTAB\t%s\tlots\t1200\t5400000\t10\t5\t3\t0\t4500\n' "$db" ;;
      *pg_stat_statements_info*) cat "$FX/pg_stat_statements.txt" ;;
      *events_statements_summary_by_digest*) cat "$FX/mysql_digest.txt" ;;
      *) echo "unknown sql" >&2; exit 1 ;;
    esac ;;
  *) exit 1 ;;
esac
"""


def run_script(bash: str, tmp: Path, script: Path, pgss: bool) -> tuple[int, str, str]:
    state = tmp / ("state_on" if pgss else "state_off")
    state.mkdir()
    env = {
        **os.environ,
        "STUB_DIR": state.as_posix(),
        "STUB_PW": PASSWORD,
        "STUB_PGSS": "1" if pgss else "0",
        "FX": FX.as_posix(),
        "PHONE": PHONE,
        "STUB_PATH": (tmp / "stub").as_posix(),
        "STACK_ENV_FILE": (tmp / "stack.env").as_posix(),
        "LC_ALL": "C.UTF-8",
    }
    wrapper = 'PATH="$(cygpath -u "$STUB_PATH" 2>/dev/null || printf %s "$STUB_PATH"):$PATH"; exec bash "$@"'
    res = subprocess.run(
        [bash, "-c", wrapper, "wrapper", script.as_posix()],
        env=env,
        capture_output=True,
        timeout=120,
        check=False,
        encoding="utf-8",
        errors="replace",
    )
    logs = "".join(
        (state / n).read_bytes().decode("utf-8", "replace")
        for n in ("argv.log", "sql.log", "redis_stdin.log")
        if (state / n).is_file()
    )
    return res.returncode, res.stdout + res.stderr, logs


def check_stub(ds, bash: str) -> None:
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        (tmp / "stub").mkdir()
        stub = tmp / "stub" / "docker"
        stub.write_bytes(STUB_DOCKER.encode("utf-8"))
        stub.chmod(0o755)
        (tmp / "stack.env").write_bytes(f"REDIS_PASSWORD=old\nREDIS_ADMIN_PASSWORD='{PASSWORD}'\n".encode())
        script = tmp / "db-stats.sh"
        script.write_bytes(ds.build_script().encode("utf-8"))
        res = subprocess.run([bash, "-n", script.as_posix()], capture_output=True, check=False, encoding="utf-8")
        expect(res.returncode == 0, f"bash -n: {res.stderr.strip()}")

        for pgss in (True, False):
            label = "pgss" if pgss else "без pgss"
            code, out, logs = run_script(bash, tmp, script, pgss)
            expect(code == 0 and out.rstrip().endswith("END"), f"{label}: код {code}, кінець виводу: {out[-300:]!r}")
            no_secrets(out, f"{label}: вивід скрипта (те, що виходить із сервера)")
            argv = [ln for ln in logs.splitlines() if ln.startswith("ARGV ")]
            expect(argv and all(PASSWORD not in a for a in argv), f"{label}: пароль в argv")
            expect(ds.forbidden(logs.replace("ARGV ", "")) == [], f"{label}: заборонене в запитах: {logs[:200]}")
            state = tmp / ("state_on" if pgss else "state_off")
            rlog = (state / "redis_stdin.log").read_bytes().decode() if (state / "redis_stdin.log").is_file() else ""
            expect(rlog and all(ln.startswith('TTL "') for ln in rlog.splitlines()), f"{label}: у Redis не лише TTL")
            for tag in ("RCMD\tget\t120000", "RSLOW\t14\t1734400000\t15234\tSET", "RSLOWCFG\t10000\t2", "PGTAB\tapp"):
                expect(tag in out, f"{label}: у виводі немає «{tag}»")
            expect("RKEYS\t1\tnews_bot:\t2\t1" in out, f"{label}: ключі news_bot: 2, без TTL 1")
            expect("RKEYS\t1\t-\t2\t1" in out, f"{label}: ключі без префікса (телефон, голий id) — 2, без TTL 1")
            expect("MYDG\ttime\tcatalog" in out, f"{label}: немає MySQL digest")
            if pgss:
                expect("PGSS\ttime\tshop" in out and "PGSS_OFF" not in out, "pgss: немає PGSS")
                expect("PGEXT\tapp\t1" in out and "PGSPL\tpg_stat_statements" in out, "pgss: PGEXT/PGSPL")
            else:
                expect("PGSS_OFF" in out and "PGSS\t" not in out, "без pgss: має бути PGSS_OFF")
            md = ds.render(ds.parse(out), "2026-12-17")
            no_secrets(md, f"{label}: звіт")
            expect("`news_bot:`" in md and "`SCAN`" in md, f"{label}: звіт без префікса чи SLOWLOG SCAN")
            if pgss:
                expect("`SELECT * FROM accounts WHERE token = '?' AND phone = ?`" in md, "pgss: літерали в звіті")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    ds = load_tool()
    check_selftest(ds)
    check_report(ds)
    bash = find_bash()
    if bash is None:
        print("SKIP: немає bash (на Windows — Git Bash); самотест і звіт:", "OK" if not errors else "FAIL")
        for e in errors:
            print("  -", e)
        return 1 if errors else 2
    check_stub(ds, bash)
    if errors:
        print(f"FAIL check_db_stats: {len(errors)}")
        for e in errors:
            print(f"  - {e}")
        return 1
    print(f"OK   check_db_stats: самотест ({len(INJECTIONS)} заборонених), звіт без значень, скрипт із заглушкою")
    return 0


if __name__ == "__main__":
    sys.exit(main())
