"""cleanup_scan (аудит чистки сервера) на штучному виводі — без сервера й Docker.

- захищені шляхи (штатні теки бекапу, бази, сертифікати, frozen/, ключі й конфіги /root, dot-файли, /etc, томи баз)
  у звіт не потрапляють жодним рядком;
- у /root: *.bak-*, deploy-*, predeploy-*, env-backups/, порожні файли-сліди `0`/`GET`/`POST`/`{{.Destination}}…` — є;
- *.sql-схеми з git і backup.sh у теці стека — не кандидати;
- backups/temp/: рядок на підтеку з «Тримати до» (🟢 строк минув, 🟡 без README/дати, ⚪ строк не минув); копії
  за масками поза temp/ — окремий розділ;
- скрипт збору лише читає (нема rm/mv/-delete/-exec/cat/prune), бере теку стека з --stack і працює на справжній теці.

Запуск: python tests/check_cleanup_scan.py
"""

# ruff: noqa: S108 — /tmp тут лише шляхи штучного виводу сервера

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("cleanup_scan", ROOT / "dev/tools/audit/cleanup_scan.py")
cs = importlib.util.module_from_spec(spec)
sys.modules["cleanup_scan"] = cs
spec.loader.exec_module(cs)

R = cs.HOME
errors: list[str] = []


def expect(ok: bool, message: str) -> None:
    if not ok:
        errors.append(message)


NOW = 1795000000  # 2026-11-17
DAY = 86400


def e(path: str, size: int = 10, days: float = 40, kind: str = "f", tag: str = "E") -> str:
    return f"{tag}\t{size}\t{NOW - days * DAY:.1f}\t{kind}\t{path}"


SAMPLE = "\n".join(
    [
        f"NOW\t{NOW}",
        "HOST\tvps-test",
        "DF\t400000000\t300000000\t100000000",
        "STACK\t/opt/stack",
        # кандидати
        e(R + "/docker-compose.yml.bak-2026-10-03", 2000, 45),
        e(R + "/nginx.conf.bak-2026-10-20", 3000, 32),
        e(R + "/deploy-shop", 4096, 30, "d"),
        e(R + "/deploy-p13", 4096, 20, "d"),
        e(R + "/predeploy-shop-20261101", 4096, 20, "d"),
        e(R + "/nginx-before-pull-20261121", 4096, 0.5, "d"),
        e(R + "/env-backups", 4096, 50, "d"),
        e(R + "/n10_backup", 4096, 50, "d"),
        e(R + "/apt-removed-2026-10-21", 4096, 31, "d"),
        e(R + "/letsencrypt-2026-10-22.tgz", 900000, 30),
        e(R + "/release-shop-20261020.log", 5000, 32),
        e(R + "/0", 0, 60),
        e(R + "/GET", 3, 60),
        e(R + "/POST", 3, 60),
        e(R + "/{{.Destination}}{{println}}{{end}}", 0, 60),
        e("/opt/stack/docker/.env.bak-2026-10-01", 800, 51),
        e("/opt/stack/sites/my_shop/data/shop_pre_old_20261001.dump", 9_000_000, 50),
        e("/opt/stack/backups/old-manual-2026-09-01.sql.gz", 7_000_000, 80),
        e("/tmp/stack-predeploy.tar.gz", 1_000_000, 12),
        "S\t120\t" + R + "/deploy-shop",
        "S\t52000\t" + R + "/env-backups",
        # не кандидати (захищене, код)
        e(R + "/.ssh", 4096, 100, "d"),
        e(R + "/.config", 4096, 100, "d"),
        e(R + "/.bash_history", 50000, 1),
        e("/opt/stack/data/postgres/19/old.bak", 4096, 100),
        e("/opt/stack/data/letsencrypt/archive.bak-2026-01-01", 4096, 100, "d"),
        e(R + "/snap", 4096, 100, "d"),
        e("/opt/stack/backups/db/shop-pre-0042.sql.gz", 5_000_000, 40),
        e("/opt/stack/backups/enc/db/postgres_shop_2026-11-20.dump.age", 5_000_000, 1),
        e("/opt/stack/backups/files/files_2026-10-01.tar.gz", 50_000_000, 50),
        e("/opt/stack/frozen/old_bot/db.sql.gz", 5_000_000, 50),
        e("/opt/stack/backups/backup.sh", 9000, 90),
        e("/opt/stack/scripts/deploy-app.sh", 9000, 90),
        e("/opt/stack/bots/my_bot/database.sql", 12000, 90),
        e("/etc/nginx/nginx.conf.bak", 100, 90),
        e("/tmp/systemd-private-abc-nginx.service-x", 4096, 30, "d"),
        e("/tmp/cleanup-scan.sh", 5000, 0),
        e("/tmp/.X11-unix", 4096, 31, "d"),
        e("/tmp/snap-private-tmp", 4096, 31, "d"),
        e(R + "/va.jsonl", 239708, 30),
        e("/var/lib/docker/overlay2/abc/big.bin", 900_000_000, 90, tag="BIG"),
        e("/opt/stack/backups/mirror/bots/x/storage/media/v.mp4", 900_000_000, 90, tag="BIG"),
        e(R + "/old-video.mp4", 500_000_000, 90),  # домашня тека: той самий файл бачать обидва проходи
        e(R + "/old-video.mp4", 500_000_000, 90, tag="BIG"),
        e(R + "/huge.dump", 500_000_000, 90),
        e(R + "/huge.dump", 500_000_000, 90, tag="BIG"),
        "IMG\tsha256abc\t1.2GB\t2026-10-01 10:00:00 +0000 UTC",
        "VOL\\tstack_postgres_data\\tlocal",
        "VOL\tleftover_cache\tlocal",
        "VOLS\t2048\tleftover_cache",
        # backups/temp/: строк минув, строк попереду, без README, без дати, файл без теки, шаблон
        e("/opt/stack/backups/temp/20261101-1200-shop-env", 4096, 16, "d", tag="TMP"),
        e("/opt/stack/backups/temp/20261116-0900-api-compose", 4096, 1, "d", tag="TMP"),
        e("/opt/stack/backups/temp/20261110-1000-no-readme", 4096, 7, "d", tag="TMP"),
        e("/opt/stack/backups/temp/20261110-1100-no-date", 4096, 7, "d", tag="TMP"),
        e("/opt/stack/backups/temp/stray.env", 100, 3, tag="TMP"),
        e("/opt/stack/backups/temp/README.template.md", 900, 3, tag="TMP"),
        "S\t40\t/opt/stack/backups/temp/20261101-1200-shop-env",
        "TKEEP\t/opt/stack/backups/temp/20261101-1200-shop-env\tyes\t2026-11-15",
        "TKEEP\t/opt/stack/backups/temp/20261116-0900-api-compose\tyes\t2026-11-30",
        "TKEEP\t/opt/stack/backups/temp/20261110-1000-no-readme\tno\t",
        "TKEEP\t/opt/stack/backups/temp/20261110-1100-no-date\tyes\t",
        "END",
    ]
)

scan = cs.parse(SAMPLE)
report, cands = cs.render(scan, "2026-11-21")
paths = {c.entry.path for c in cands}

must = [
    R + "/docker-compose.yml.bak-2026-10-03",
    R + "/nginx.conf.bak-2026-10-20",
    R + "/deploy-shop",
    R + "/deploy-p13",
    R + "/predeploy-shop-20261101",
    R + "/nginx-before-pull-20261121",
    R + "/env-backups",
    R + "/n10_backup",
    R + "/apt-removed-2026-10-21",
    R + "/letsencrypt-2026-10-22.tgz",
    R + "/release-shop-20261020.log",
    R + "/0",
    R + "/GET",
    R + "/POST",
    R + "/{{.Destination}}{{println}}{{end}}",
    "/opt/stack/docker/.env.bak-2026-10-01",
    "/opt/stack/sites/my_shop/data/shop_pre_old_20261001.dump",
    "/opt/stack/backups/old-manual-2026-09-01.sql.gz",
    "/tmp/stack-predeploy.tar.gz",
    R + "/old-video.mp4",
    "docker:image sha256abc",
    "docker:volume leftover_cache",
]
for p in must:
    expect(p in paths, f"кандидата нема: {p}")
    expect(cs._md_path(p) in report, f"у звіті нема рядка: {p}")

forbidden = [
    R + "/.ssh", R + "/.config", R + "/.bash_history", R + "/snap", "/opt/stack/data/",
    "/opt/stack/backups/db/", "/opt/stack/backups/enc/", "/opt/stack/backups/files/", "/opt/stack/backups/mirror/",
    "/opt/stack/frozen",
    "/opt/stack/backups/backup.sh", "deploy-app.sh", "database.sql",
    "/etc/", "/var/lib/docker", "systemd-private", ".X11-unix", "snap-private-tmp", "va.jsonl",
    "cleanup-scan", "stack_postgres_data",
]  # fmt: skip
for p in forbidden:
    expect(p not in report, f"захищене/не-кандидат у звіті: {p}")

by_path = {c.entry.path: c for c in cands}
expect(len(by_path) == len(cands), "той самий файл у звіті двічі")
expect(by_path[R + "/0"].level == "green", "порожній слід `0` — не 🟢")
expect(by_path[R + "/GET"].type == "слід команди", "GET (3 байти) — не слід команди")
expect(by_path[R + "/nginx-before-pull-20261121"].level == "white", "свіжий бекап nginx — не ⚪")
expect(by_path[R + "/env-backups"].secrets == cs.SECRETS_YES, "env-backups без позначки секретів")
expect(by_path[R + "/env-backups"].entry.size == 52000 * 1024, "розмір теки з du не підхоплено")
expect(by_path[R + "/letsencrypt-2026-10-22.tgz"].secrets == cs.SECRETS_YES, "letsencrypt без позначки секретів")
expect(by_path[R + "/old-video.mp4"].level == "big", "великий файл не в окремому розділі")
expect("## Відсіяно як захищене" in report and "штатний бекап — " in report, "нема лічильника")

# backups/temp/: стани за «Тримати до» + без README/дати; шаблон README не рядок; копії за маскою поза temp/ — окремо.
temps = {PurePosixPath(t.entry.path).name: t for t in scan.temps}
expect(len(temps) == 5 and "README.template.md" not in temps, f"temp: очікувалось 5 підтек, є {sorted(temps)}")
tl = {
    n: (t.level, t.keep_until.isoformat() if t.keep_until else None)
    for n, t in map(lambda x: (x[0], cs.classify_temp(x[1], scan.now)), temps.items())
}
expect(tl["20261101-1200-shop-env"] == ("green", "2026-11-15"), f"temp: строк минув не 🟢: {tl}")
expect(tl["20261116-0900-api-compose"] == ("white", "2026-11-30"), f"temp: строк не минув не ⚪: {tl}")
expect(tl["20261110-1000-no-readme"][0] == "yellow", "temp: без README не 🟡")
expect(tl["20261110-1100-no-date"][0] == "yellow", "temp: без дати не 🟡")
expect(tl["stray.env"][0] == "yellow", "temp: файл без теки не 🟡")
expect(temps["20261101-1200-shop-env"].entry.size == 40 * 1024, "temp: розмір теки з du не підхоплено")
expect("## Тимчасові копії `backups/temp/`" in report, "нема розділу temp/")
expect("🟡 без README |" in report and "🟢 строк минув 3 дн тому" in report, "стани temp/ не в звіті")
expect("## Копії поза `backups/temp/`" in report, "нема розділу «Копії поза»")
rule_part = report.split("## Копії поза `backups/temp/`")[1].split("## Відсіяно")[0]
for p in (R + "/deploy-shop", R + "/nginx.conf.bak-2026-10-20", "/tmp/stack-predeploy.tar.gz"):
    expect(cs._md_path(p) in rule_part, f"«Копії поза»: нема {p}")
for p in (R + "/0", R + "/release-shop-20261020.log", "/opt/stack/backups/temp/2", "docker:image", "old-video"):
    expect(p not in rule_part, f"«Копії поза»: зайве {p}")
expect(not any("/opt/stack/backups/temp/" in c.entry.path for c in cands), "temp/ потрапила в кандидати за масками")

# Захист кодом, а не лише в звіті.
for p in ("/opt/stack/backups/logs/cron.log", "/opt/stack/frozen", R + "/.ssh/id_ed25519", "/etc/passwd"):
    expect(cs.protected_reason(p) is not None, f"protected_reason пропустив {p}")
expect(cs.protected_reason("/opt/stack/backups/old.tgz") is None, "корінь backups/ — не штатна тека")
expect(cs.protected_reason(R + "/deploy-shop") is None, "deploy-shop помилково захищено")
expect(cs.protected_reason("/srv/my stack/frozen/x", "/srv/my stack") is not None, "захист не йде за --stack")

# Скрипт збору — лише читання.
script = cs.build_script()
for bad in (" rm ", "rm -", " mv ", "-delete", "-exec", " cat ", "prune -f", "system prune", "volume rm", "truncate"):
    expect(bad not in script, f"у скрипті збору заборонене: {bad!r}")
for need in (
    "-path '/opt/stack/backups/temp'",
    "TKEEP",
    "grep -m1 '^| *Тримати до'",
    "-path '/opt/stack/backups/db'",
    "-path '/opt/stack/frozen'",
    "dangling=true",
    "timeout 300 find /",
):
    expect(need in script, f"у скрипті нема: {need}")


def find_sh() -> str | None:
    """sh, у якого є GNU find: на Windows — з Git."""
    if os.name != "nt":
        return shutil.which("sh") if sys.platform != "darwin" else None
    # Не `bash` із PATH: на Windows це може бути bash із WSL.
    core = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True).stdout.strip()
    tool = Path(core).parents[2] / "bin/bash.exe"
    return str(tool) if tool.is_file() else None


# Частина скрипта про стек — на вигаданій теці з пробілом у назві (увесь скрипт обходить диск, тут це зайве).
sh = find_sh()
if sh is None:
    print("SKIP прогін скрипта: немає sh")
else:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        stack = Path(folder).resolve() / "my stack"
        for rel in ("docker/.env.bak-2026-01-01", "backups/db/shop.sql.gz", "data/postgres/a.bak", "sites/shop/app.py"):
            (stack / rel).parent.mkdir(parents=True, exist_ok=True)
            (stack / rel).write_text("x", encoding="utf-8")
        copy = stack / "backups/temp/20260101-shop"
        copy.mkdir(parents=True)
        (copy / "README.md").write_text("| Тримати до | 2026-01-31 |\n", encoding="utf-8")
        full = cs.build_script(stack.as_posix())
        part = full[full.index("export LC_ALL") : full.index("printf 'NOW")]
        part += full[full.index("# 3. Тека") : full.index("# 4. Весь диск")]
        run = subprocess.run([sh, "-c", part], capture_output=True, encoding="utf-8", errors="replace", timeout=120)
        out = run.stdout.replace("\r", "")
        expect("/docker/.env.bak-2026-01-01" in out, f"скрипт не знайшов .env.bak: {out} {run.stderr}")
        expect("shop.sql.gz" not in out and "a.bak" not in out, f"скрипт зайшов у захищене: {out}")
        expect("TKEEP\t" in out and "\tyes\t2026-01-31" in out, f"скрипт не прочитав «Тримати до»: {out}")
        expect("ERR" not in out, f"помилки збору: {out} {run.stderr}")
        # Через ввід, а не -c: довший за 8 КБ аргумент bash.exe з Git для Windows обрізає.
        check = subprocess.run([sh, "-n"], input=full.encode(), capture_output=True)
        expect(check.returncode == 0, f"синтаксис скрипта: {check.stderr.decode('utf-8', 'replace')}")

if errors:
    print("FAIL check_cleanup_scan:\n" + "\n".join(errors))
    sys.exit(1)
print(
    "OK   check_cleanup_scan: захищені теки відсіяно кодом, сліди й тимчасові бекапи /root у звіті, скрипт лише читає"
)
