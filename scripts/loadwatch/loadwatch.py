#!/usr/bin/env python3
"""loadwatch: who used the processor and who waited for it, twice a second, for the last 3 days.

It answers "why did the server not respond at 14:20?". Usual monitoring keeps an average of the whole server over
minutes; this keeps every container and every service of the host apart. It runs as a systemd service,
and scripts/setup-host.sh installs it.

Every TICK seconds it writes:
  H  the server as a whole: busy cores; steal (cores taken by neighbours on the same physical machine); iowait; how long
     processes stood in the queue for the processor, the disk and memory (PSI); free memory and swap;
  C  every container and every service of the host (cron.service, docker.service, user.slice for SSH sessions) that did
     something in this tick: cores, disk (KB), wait for the processor (ms), memory (MB).
New containers are noticed by themselves.

The records are in logs/loadwatch/YYYYMMDD-HH.tsv.gz (the hour is UTC); older than KEEP_HOURS are deleted.

To look (local time):
  loadwatch 14:00 14:30              every 10 s: cores, steal, queue, the 5 busiest containers
  loadwatch 14:20 14:21 --step 1     second by second
  loadwatch 14:00 --day 2026-10-19   another day (without an end: to the end of the hour)
  loadwatch peaks --hours 12         the worst moments of the last 12 hours, by the time in the queue
  loadwatch status                   files, size, the last record
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

TICK = 0.5
FLUSH_EVERY = 30
NAMES_EVERY = 600  # and at once when a container without a name appears
GROUPS_EVERY = 5  # how often to look for new containers
MEM_EVERY = 10  # memory of a container, not more often
KEEP_HOURS = 72
ROOT = Path(os.environ.get("LOADWATCH_ROOT", "/"))  # the tests put a fake /proc and /sys here
# The stack is found from this file, also through the link /usr/local/bin/loadwatch
DATA = Path(os.environ.get("LOADWATCH_DATA") or Path(__file__).resolve().parents[2] / "logs" / "loadwatch")
CGROUP = ROOT / "sys/fs/cgroup"
NCPU = os.cpu_count() or 1


# --- reading the counters ----------------------------------------------------------------------------------------


def _read(path: Path | str) -> str:
    # os.read is several times cheaper than Path.read_text, and there are about a hundred files twice a second
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return ""
    try:
        return os.read(fd, 65536).decode()
    except OSError:
        return ""
    finally:
        os.close(fd)


def _psi_total(text: str) -> int:
    """`total=` of the line `some`: microseconds when at least one process waited."""
    for line in text.splitlines():
        if line.startswith("some"):
            return int(line.rsplit("total=", 1)[1])
    return 0


def read_host() -> dict[str, int]:
    fields = _read(ROOT / "proc/stat").splitlines()[0].split()[1:]
    user, nice, system, idle, iowait, irq, softirq, steal = (int(x) for x in fields[:8])
    mem = {}
    for line in _read(ROOT / "proc/meminfo").splitlines():
        key, _, rest = line.partition(":")
        mem[key] = int(rest.split()[0]) if rest.split() else 0
    return {
        "busy": user + nice + system + irq + softirq,
        "iowait": iowait,
        "steal": steal,
        "all": user + nice + system + idle + iowait + irq + softirq + steal,
        "psi_cpu": _psi_total(_read(ROOT / "proc/pressure/cpu")),
        "psi_io": _psi_total(_read(ROOT / "proc/pressure/io")),
        "psi_mem": _psi_total(_read(ROOT / "proc/pressure/memory")),
        "mem_avail_kb": mem.get("MemAvailable", 0),
        "swap_used_kb": mem.get("SwapTotal", 0) - mem.get("SwapFree", 0),
    }


def _io_bytes(text: str) -> int:
    total = 0
    for line in text.splitlines():
        for item in line.split()[1:]:
            key, _, value = item.partition("=")
            if key in ("rbytes", "wbytes") and value.isdigit():
                total += int(value)
    return total


def cgroups() -> list[tuple[str, str]]:
    """(key, directory): containers and services from system.slice, and SSH sessions (user.slice)."""
    found = []
    system = CGROUP / "system.slice"
    try:
        entries = list(system.iterdir())
    except OSError:
        entries = []
    for path in entries:
        name = path.name
        if not path.is_dir() or name.endswith((".mount", ".socket", ".swap")):
            continue
        found.append((name, str(path)))
    if (CGROUP / "user.slice").is_dir():
        found.append(("user.slice", str(CGROUP / "user.slice")))
    return found


def read_usage(path: str) -> int:
    """`usage_usec`, the first line of cpu.stat. The rest is read only for those who worked."""
    first = _read(path + "/cpu.stat").split("\n", 1)[0].split()
    return int(first[1]) if len(first) == 2 and first[0] == "usage_usec" else 0


def read_extra(path: str) -> tuple[int, int]:
    """(bytes of disk, microseconds in the queue for the processor)."""
    return _io_bytes(_read(path + "/io.stat")), _psi_total(_read(path + "/cpu.pressure"))


def read_mem(path: str) -> int:
    return int(_read(path + "/memory.current").strip() or 0)


def container_names() -> dict[str, str]:
    """`docker-<full id>.scope` -> the name of the container; stopped ones too."""
    try:
        out = subprocess.run(
            ["/usr/bin/docker", "ps", "-a", "--no-trunc", "--format", "{{.ID}}\t{{.Names}}"],
            capture_output=True, text=True, timeout=10, check=False,
        ).stdout  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return {}
    names = {}
    for line in out.splitlines():
        cid, _, name = line.partition("\t")
        if cid and name:
            names[f"docker-{cid}.scope"] = name
    return names


def label(key: str, names: dict[str, str]) -> str:
    if key.startswith("docker-"):
        return names.get(key, "docker:" + key[7:19])
    for suffix in (".service", ".scope", ".slice"):
        if key.endswith(suffix):
            return "host:" + key[: -len(suffix)]
    return "host:" + key


# --- writing ------------------------------------------------------------------------------------------------------


class Recorder:
    def __init__(self) -> None:
        DATA.mkdir(parents=True, exist_ok=True)
        self.buffer: list[str] = []
        self.names: dict[str, str] = {}
        self.names_at = -1e9
        self.groups: list[tuple[str, str]] = []
        self.groups_at = -1e9
        self.flushed_at = time.monotonic()
        self.pruned_hour = ""
        self.prev_host: dict[str, int] | None = None
        self.prev_t = 0.0
        self.usage: dict[str, int] = {}  # the last usage_usec
        self.extra: dict[str, tuple[int, int]] = {}  # the last (disk, queue)
        self.mem: dict[str, tuple[float, int]] = {}  # (when it was read, bytes)

    def tick(self, now_wall: float, now_mono: float) -> None:
        if now_mono - self.groups_at >= GROUPS_EVERY:
            self.groups, self.groups_at = cgroups(), now_mono
            unnamed = any(k.startswith("docker-") and k not in self.names for k, _ in self.groups)
            if unnamed or now_mono - self.names_at >= NAMES_EVERY:
                self.names = container_names() or self.names
                self.names_at = now_mono
        host = read_host()
        rows = []
        for key, path in self.groups:
            usage = read_usage(path)
            before = self.usage.get(key)
            self.usage[key] = usage
            if before is None:  # seen for the first time: only a starting point
                self.extra[key] = read_extra(path)
                continue
            if usage == before:
                continue
            io, wait = read_extra(path)
            io0, wait0 = self.extra.get(key, (io, wait))
            self.extra[key] = (io, wait)
            seen, mem = self.mem.get(key, (-1e9, 0))
            if now_mono - seen >= MEM_EVERY:
                mem = read_mem(path)
                self.mem[key] = (now_mono, mem)
            rows.append((key, usage - before, max(io - io0, 0), max(wait - wait0, 0), mem))
        if self.prev_host is not None:
            self._emit(now_wall, max(now_mono - self.prev_t, 1e-3), host, rows)
        self.prev_host, self.prev_t = host, now_mono

    def _emit(self, ts: float, dt_s: float, host: dict[str, int], rows: list[tuple[str, int, int, int, int]]) -> None:
        p = self.prev_host or host
        jiffies = max(host["all"] - p["all"], 1)
        cores = lambda k: (host[k] - p[k]) / jiffies * NCPU  # noqa: E731
        ms = lambda k: max(host[k] - p[k], 0) / 1000  # noqa: E731
        self.buffer.append(
            f"H\t{ts:.1f}\t{cores('busy'):.2f}\t{cores('steal'):.2f}\t{cores('iowait'):.2f}"
            f"\t{ms('psi_cpu'):.0f}\t{ms('psi_io'):.0f}\t{ms('psi_mem'):.0f}"
            f"\t{host['mem_avail_kb'] // 1024}\t{host['swap_used_kb'] // 1024}"
        )
        for key, usage_us, io_b, wait_us, mem in rows:
            cpu = usage_us / 1e6 / dt_s
            io_kb, wait = io_b // 1024, wait_us / 1000
            if cpu < 0.01 and not io_kb and wait < 1:
                continue
            name = label(key, self.names)
            self.buffer.append(f"C\t{ts:.1f}\t{name}\t{cpu:.2f}\t{io_kb}\t{wait:.0f}\t{mem // 1048576}")

    def flush(self) -> None:
        if self.buffer:
            by_hour: dict[str, list[str]] = {}
            for line in self.buffer:
                ts = float(line.split("\t", 2)[1])
                hour = dt.datetime.fromtimestamp(ts, dt.UTC).strftime("%Y%m%d-%H")
                by_hour.setdefault(hour, []).append(line)
            for hour, lines in by_hour.items():
                with gzip.open(DATA / f"{hour}.tsv.gz", "at", encoding="utf-8") as out:  # one more gzip member
                    out.write("\n".join(lines) + "\n")
            self.buffer.clear()
        self.flushed_at = time.monotonic()
        hour = time.strftime("%Y%m%d%H")
        if hour != self.pruned_hour:
            prune()
            self.pruned_hour = hour


def prune(now: float | None = None) -> list[str]:
    """Delete the hours older than KEEP_HOURS, by the name of the file."""
    limit = dt.datetime.fromtimestamp(now or time.time(), dt.UTC) - dt.timedelta(hours=KEEP_HOURS)
    removed = []
    for path in DATA.glob("*.tsv.gz"):
        try:
            hour = dt.datetime.strptime(path.name[:11], "%Y%m%d-%H").replace(tzinfo=dt.UTC)
        except ValueError:
            continue
        if hour + dt.timedelta(hours=1) < limit:
            path.unlink(missing_ok=True)
            removed.append(path.name)
    return removed


def record() -> int:
    rec = Recorder()
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    signal.signal(signal.SIGINT, lambda *_: stop.append(1))
    start = time.monotonic()
    n = 0
    while not stop:
        rec.tick(time.time(), time.monotonic())
        if time.monotonic() - rec.flushed_at >= FLUSH_EVERY:
            rec.flush()
        n += 1
        time.sleep(max(0.0, start + n * TICK - time.monotonic()))  # no drift; missed ticks are skipped
        if start + n * TICK < time.monotonic() - TICK:
            n = int((time.monotonic() - start) / TICK)
    rec.flush()
    return 0


# --- looking ---------------------------------------------------------------------------------------------------


def _load(t0: float, t1: float) -> tuple[list[list[str]], list[list[str]]]:
    hosts, conts = [], []
    hour = dt.datetime.fromtimestamp(t0, dt.UTC).replace(minute=0, second=0, microsecond=0)
    while hour.timestamp() <= t1:
        path = DATA / f"{hour:%Y%m%d-%H}.tsv.gz"
        if path.exists():
            try:
                with gzip.open(path, "rt", encoding="utf-8") as src:
                    lines = src.read().splitlines()
            except (OSError, EOFError):  # the last piece is being written right now
                lines = []
            for line in lines:
                row = line.split("\t")
                if len(row) > 2 and t0 <= float(row[1]) < t1:
                    (hosts if row[0] == "H" else conts).append(row)
        hour += dt.timedelta(hours=1)
    return hosts, conts


def _buckets(t0: float, t1: float, step: float) -> tuple[dict[int, dict], dict[int, dict[str, list[float]]]]:
    hosts, conts = _load(t0, t1)
    hb: dict[int, dict] = {}
    for r in hosts:
        b = hb.setdefault(int((float(r[1]) - t0) // step), {"n": 0, "busy": 0.0, "steal": 0.0, "psi": [0.0, 0.0, 0.0],
                                                             "mem": r[8], "swap": r[9]})  # fmt: skip
        b["n"] += 1
        b["busy"] += float(r[2])
        b["steal"] += float(r[3])
        for i in range(3):
            b["psi"][i] += float(r[5 + i])
        b["mem"], b["swap"] = r[8], r[9]
    cb: dict[int, dict[str, list[float]]] = {}
    for r in conts:
        slot = cb.setdefault(int((float(r[1]) - t0) // step), {})
        acc = slot.setdefault(r[2], [0.0, 0.0, 0.0])
        acc[0] += float(r[3])
        acc[1] += float(r[4])
        acc[2] += float(r[5])
    return hb, cb


def _row(t0: float, step: float, i: int, h: dict, conts: dict[str, list[float]], top: int) -> str:
    n = max(h["n"], 1)
    span_ms = n * TICK * 1000
    when = dt.datetime.fromtimestamp(t0 + i * step).strftime("%H:%M:%S")
    psi = [h["psi"][k] / span_ms * 100 for k in range(3)]
    ranked = sorted(conts.items(), key=lambda kv: kv[1][0], reverse=True)[:top]
    who = "  ".join(f"{name} {acc[0] / n:.2f}" + (f" (queue {acc[2]:.0f} ms)" if acc[2] >= 50 else "")
                    for name, acc in ranked if acc[0] / n >= 0.05)  # fmt: skip
    return (
        f"{when}  cores {h['busy'] / n:4.2f}  steal {h['steal'] / n:4.2f}  queue: CPU {psi[0]:3.0f}%"
        f" disk {psi[1]:3.0f}% memory {psi[2]:3.0f}%  free {h['mem']}M swap {h['swap']}M  | {who or '-'}"
    )


def _when(text: str, day: dt.date) -> float:
    parts = [int(x) for x in text.split(":")] + [0, 0]
    return dt.datetime(day.year, day.month, day.day, parts[0], parts[1], parts[2]).timestamp()


def show(args: argparse.Namespace) -> int:
    day = dt.date.fromisoformat(args.day) if args.day else dt.date.today()
    t0 = _when(args.start, day)
    if args.end:
        t1 = _when(args.end, day)
    else:  # to the end of the hour it starts in
        t1 = _when(args.start.split(":")[0] + ":59:59", day) + 1
    hb, cb = _buckets(t0, t1, args.step)
    if not hb:
        print("nothing for this time; the last", KEEP_HOURS, "hours are kept")
        return 1
    print(f"cores: busy out of {NCPU}; queue: % of the time when somebody waited; | container and its cores")
    for i in sorted(hb):
        print(_row(t0, args.step, i, hb[i], cb.get(i, {}), args.top))
    return 0


def peaks(args: argparse.Namespace) -> int:
    t1 = time.time()
    t0 = t1 - args.hours * 3600
    hb, cb = _buckets(t0, t1, 5)
    if not hb:
        print("no records")
        return 1
    score = lambda i: (hb[i]["psi"][0] + hb[i]["psi"][1]) / max(hb[i]["n"], 1)  # noqa: E731
    worst = sorted(hb, key=score, reverse=True)[: args.top]
    print(f"the longest queues of the last {args.hours} h (pieces of 5 s, the worst first):")
    for i in worst:
        print(_row(t0, 5, i, hb[i], cb.get(i, {}), 5))
    return 0


def status(_args: argparse.Namespace) -> int:
    files = sorted(DATA.glob("*.tsv.gz"))
    size = sum(f.stat().st_size for f in files)
    print(f"{DATA}: {len(files)} files, {size / 1048576:.1f} MB; kept for {KEEP_HOURS} h")
    if files:
        print(f"the oldest hour is {files[0].name[:11]} UTC, the newest {files[-1].name[:11]} UTC")
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["record"]:
        return record()
    if argv[:1] in (["peaks"], ["status"]):
        parser = argparse.ArgumentParser(prog=f"loadwatch {argv[0]}")
        parser.add_argument("--hours", type=float, default=12)
        parser.add_argument("--top", type=int, default=15)
        args = parser.parse_args(argv[1:])
        return peaks(args) if argv[0] == "peaks" else status(args)
    parser = argparse.ArgumentParser(prog="loadwatch", description="The load of the last 3 days, local time.")
    parser.add_argument("start", help="HH:MM[:SS]")
    parser.add_argument("end", nargs="?", help="HH:MM[:SS]; without it, the end of the hour")
    parser.add_argument("--day", help="YYYY-MM-DD, today by default")
    parser.add_argument("--step", type=float, default=10, help="seconds in a line, 10 by default")
    parser.add_argument("--top", type=int, default=5)
    return show(parser.parse_args(argv[1:] if argv[:1] == ["show"] else argv))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
