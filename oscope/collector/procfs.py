"""读取 Linux procfs；路径支持注入，便于测试。"""
import logging
import os
from dataclasses import replace
from pathlib import Path
from .model import ProcSample

LOG = logging.getLogger(__name__)

def read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        LOG.debug("读取失败 %s: %s", path, exc)
        return None

def parse_stat(raw: str) -> ProcSample:
    """comm 可以包含空格、右括号和换行；字段索引按 stat ABI。"""
    left, right = raw.find("("), raw.rfind(")")
    if not 1 <= left < right:
        raise ValueError("stat 缺少 comm")
    fields = raw[right + 1:].split()
    if len(fields) < 20:
        raise ValueError("stat 字段不全")
    return ProcSample(int(raw[:left]), raw[left + 1:right], fields[0], int(fields[1]),
                      int(fields[19]), int(fields[11]) + int(fields[12]))

def parse_rss(raw: str) -> int | None:
    for line in raw.splitlines():
        key, _, value = line.partition(":")
        if key == "VmRSS":
            fields = value.split()
            if len(fields) == 2 and fields[0].isdigit() and fields[1] == "kB":
                return int(fields[0])
    return None

def parse_schedstat(raw: str) -> tuple[int, int] | None:
    fields = raw.split()
    if len(fields) < 3 or not all(x.isascii() and x.isdecimal() for x in fields[:3]):
        return None
    on_cpu, wait, slices = map(int, fields[:3])
    return (on_cpu, wait) if on_cpu or wait or slices else None

def collect(root: Path) -> dict[int, ProcSample]:
    out: dict[int, ProcSample] = {}
    try:
        with os.scandir(root) as entries:
            for entry in entries:
                if not entry.name.isascii() or not entry.name.isdecimal():
                    continue
                p = root / entry.name
                raw = read_text(p / "stat")
                if raw is None:
                    continue
                try:
                    baseline = parse_stat(raw)
                except ValueError:
                    LOG.debug("跳过无法解析的 %s", p)
                    continue
                sched = parse_schedstat(read_text(p / "schedstat") or "")
                out[baseline.pid] = replace(baseline,
                    rss_kib=parse_rss(read_text(p / "status") or ""),
                    on_cpu_ns=sched[0] if sched else None,
                    run_delay_ns=sched[1] if sched else None)
    except OSError as exc:
        LOG.warning("无法遍历 procfs：%s", exc)
    return out

def fd_count(root: Path, pid: int) -> int | None:
    try:
        with os.scandir(root / str(pid) / "fd") as entries:
            return sum(1 for _ in entries)
    except OSError:
        return None

def rate(current: int | None, previous: int | None, denominator: float) -> float | None:
    if current is None or previous is None or current < previous or denominator <= 0:
        return None
    return (current - previous) * 100 / denominator

def utilization(current: ProcSample, previous: ProcSample | None,
                elapsed_ns: int, hz: int | None) -> tuple[float | None, float | None]:
    if previous is None or (current.pid, current.start_ticks) != (previous.pid, previous.start_ticks):
        return None, None
    cpu = rate(current.on_cpu_ns, previous.on_cpu_ns, elapsed_ns)
    if cpu is None and hz is not None:
        cpu = rate(current.cpu_ticks, previous.cpu_ticks, elapsed_ns * hz / 1_000_000_000)
    wait = rate(current.run_delay_ns, previous.run_delay_ns, elapsed_ns)
    return cpu, wait
