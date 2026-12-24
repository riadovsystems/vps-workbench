"""loadwatch on a made-up /proc and /sys, without Linux and Docker.

- a tick counts cores, steal and queues of the server and of every container, and writes only those who did something;
- a new container is noticed by itself, with its name from `docker ps` or `docker:<id>` without it;
- services of the host are separate lines, `host:cron`;
- `loadwatch HH:MM HH:MM` shows the busiest containers, `peaks` the longest queue;
- hours older than KEEP_HOURS are deleted.

    python tests/check_loadwatch.py

Exit code: 0 or 1.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import importlib.util
import io
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
errors: list[str] = []


def expect(ok: bool, message: str) -> None:
    if not ok:
        errors.append(message)


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def host(root: Path, busy: int, steal: int, idle: int, psi_cpu: int) -> None:
    write(root, "proc/stat", f"cpu  {busy} 0 0 {idle} 0 0 0 {steal} 0 0\n")
    write(
        root,
        "proc/meminfo",
        "MemTotal: 12000000 kB\nMemAvailable: 4096000 kB\nSwapTotal: 4194304 kB\nSwapFree: 4194304 kB\n",
    )
    for kind, total in (("cpu", psi_cpu), ("io", 0), ("memory", 0)):
        write(root, f"proc/pressure/{kind}", f"some avg10=0.00 avg60=0.00 avg300=0.00 total={total}\n")


def group(root: Path, name: str, cpu_usec: int, wait_usec: int = 0) -> None:
    base = f"sys/fs/cgroup/system.slice/{name}"
    write(root, f"{base}/cpu.stat", f"usage_usec {cpu_usec}\nuser_usec {cpu_usec}\n")
    write(root, f"{base}/io.stat", "8:0 rbytes=0 wbytes=0 rios=0 wios=0\n")
    write(root, f"{base}/cpu.pressure", f"some avg10=0.00 avg60=0.00 avg300=0.00 total={wait_usec}\n")
    write(root, f"{base}/memory.current", "104857600\n")


with tempfile.TemporaryDirectory() as tmp:
    fake, data = Path(tmp) / "root", Path(tmp) / "data"
    os.environ["LOADWATCH_ROOT"], os.environ["LOADWATCH_DATA"] = str(fake), str(data)
    spec = importlib.util.spec_from_file_location("loadwatch", ROOT / "scripts/loadwatch/loadwatch.py")
    lw = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lw)
    lw.NCPU = 6
    lw.GROUPS_EVERY = 0  # here, at every tick
    busy_id, quiet_id, new_id = "a" * 64, "b" * 64, "c" * 64
    lw.container_names = lambda: {f"docker-{busy_id}.scope": "shop_worker"}

    # Tick 1 is the starting point. By tick 2 (0.5 s later) the worker used one core and waited for 200 ms, cron used
    # 0.1 of a core, the quiet container did nothing, and a new container appeared.
    host(fake, busy=1000, steal=0, idle=9000, psi_cpu=0)
    group(fake, f"docker-{busy_id}.scope", 0)
    group(fake, f"docker-{quiet_id}.scope", 0)
    group(fake, "cron.service", 0)
    group(fake, "ssh.socket", 0)  # not a process
    rec = lw.Recorder()
    t0 = dt.datetime(2026, 10, 20, 14, 20, 0).timestamp()
    rec.tick(t0, 100.0)
    host(fake, busy=1100, steal=50, idle=9850, psi_cpu=150_000)  # of 1000: 10% busy, 5% steal
    group(fake, f"docker-{busy_id}.scope", 500_000, wait_usec=200_000)
    group(fake, "cron.service", 50_000)
    group(fake, f"docker-{new_id}.scope", 999_999)
    rec.tick(t0 + 0.5, 100.5)
    # Tick 3: the new container has something to compare with.
    group(fake, f"docker-{new_id}.scope", 999_999 + 250_000)
    rec.tick(t0 + 1.0, 101.0)
    # flush() deletes the old hours at once, so the time must be the one of the records
    lw.time.time = lambda: t0 + 60
    rec.flush()

    lines = []
    for path in data.glob("*.tsv.gz"):
        import gzip

        lines += gzip.open(path, "rt", encoding="utf-8").read().splitlines()
    names = [line.split("\t")[2] for line in lines if line.startswith("C")]
    expect(len([x for x in lines if x.startswith("H")]) == 2, f"2 lines H expected: {lines}")
    expect("shop_worker" in names, f"no container by its name: {names}")
    expect("host:cron" in names, f"no cron of the host: {names}")
    expect(f"docker:{new_id[:12]}" in names, f"the new container is not noticed: {names}")
    expect(not any(n.startswith(f"docker:{quiet_id[:12]}") for n in names), f"a quiet container is written: {names}")
    expect(not any("socket" in n for n in names), f"*.socket is written: {names}")
    worker = next(line.split("\t") for line in lines if "shop_worker" in line)
    expect(worker[3] == "1.00" and worker[5] == "200", f"wrong cores or queue: {worker}")
    h2 = next(line.split("\t") for line in lines if line.startswith("H"))
    expect(h2[2] == "0.60" and h2[3] == "0.30", f"cores 0.60 and steal 0.30 expected: {h2}")

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = lw.main(["14:20", "14:21", "--day", "2026-10-20", "--step", "1"])
    text = out.getvalue()
    expect(rc == 0 and "shop_worker 1.00 (queue 200 ms)" in text, f"the table:\n{text}")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        lw.time.time = lambda: t0 + 60
        lw.main(["peaks", "--hours", "1", "--top", "1"])
    expect("shop_worker" in out.getvalue(), f"peaks:\n{out.getvalue()}")

    old = data / "20261016-10.tsv.gz"
    old.write_bytes(b"")
    fresh = data / "20261020-12.tsv.gz"
    fresh.write_bytes(b"")
    removed = lw.prune(now=dt.datetime(2026, 10, 20, 13, 0, tzinfo=dt.UTC).timestamp())
    expect(removed == [old.name] and fresh.exists(), f"deleted: {removed}")

if errors:
    print("FAIL check_loadwatch:\n" + "\n".join(errors))
    sys.exit(1)
print("OK: loadwatch")
