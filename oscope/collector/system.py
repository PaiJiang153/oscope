"""系统样本、进程差分与轮转明细。"""
import logging
import math
import os
import platform
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import Settings
from .cgroup import controllers, current_group
from .model import ProcSample
from .procfs import collect, parse_stat, read_text, utilization
from .psi import parse_pressure

LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Sample:
    ts: float
    wall: float
    cpu_pct: float | None = None
    mem_total_kib: int | None = None
    mem_avail_kib: int | None = None
    cached_kib: int | None = None
    swap_total_kib: int | None = None
    load1: float | None = None
    load5: float | None = None
    load15: float | None = None
    psi_cpu10: float | None = None
    psi_mem10: float | None = None
    psi_io10: float | None = None


@dataclass(frozen=True)
class FdStat:
    total: int
    socket: int
    pipe: int
    anon_inode: int
    regular: int
    unknown: int


@dataclass(frozen=True)
class Details:
    anon_kib: int | None = None
    pss_kib: int | None = None
    rss_kib: int | None = None
    shared_clean_kib: int | None = None
    read_bytes: int | None = None
    write_bytes: int | None = None
    fd: FdStat | None = None


@dataclass(frozen=True)
class Process:
    ts: float
    raw: ProcSample
    cpu_pct: float | None = None
    run_delay_pct: float | None = None
    elapsed_s: float = 0.0
    details: Details | None = None
    cpu_source: str | None = None

    @property
    def identity(self) -> tuple[int, int]:
        return self.raw.pid, self.raw.start_ticks


@dataclass(frozen=True)
class Batch:
    system: Sample
    processes: tuple[Process, ...]
    collect_s: float = 0.0
    self_cpu_pct: float | None = None
    self_rss_kib: int | None = None


def parse_numbers(raw: str, unit: str = "") -> dict[str, int]:
    values = {}
    for line in raw.splitlines():
        key, sep, rest = line.partition(":")
        fields = rest.split()
        if sep and fields and fields[0].isascii() and fields[0].isdecimal() and fields[1:] == unit.split():
            values[key] = int(fields[0])
    return values


def cpu_times(raw: str) -> tuple[int, ...] | None:
    fields = raw.splitlines()[0].split() if raw else []
    if len(fields) >= 5 and fields[0] == "cpu" and all(x.isascii() and x.isdecimal() for x in fields[1:9]):
        # guest 与 guest_nice 已包含在 user 与 nice 中。
        return tuple(map(int, fields[1:9]))
    return None


def system_cpu(now: tuple[int, ...] | None, old: tuple[int, ...] | None) -> float | None:
    if now is None or old is None or len(now) != len(old):
        return None
    delta = [a - b for a, b in zip(now, old)]
    total = sum(delta)
    if total <= 0 or min(delta) < 0:
        return None
    idle = sum(delta[3:5])
    return 100 * (total - idle) / total


def load_averages(raw: str) -> tuple[float | None, float | None, float | None]:
    fields = raw.split()
    if len(fields) >= 3:
        try:
            a, b, c = map(float, fields[:3])
            if all(math.isfinite(value) and value >= 0 for value in (a, b, c)):
                return a, b, c
        except ValueError:
            pass
    return None, None, None


def fd_stat(path: Path) -> FdStat | None:
    counts = dict.fromkeys(("socket", "pipe", "anon_inode", "regular", "unknown"), 0)
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                try:
                    target = os.readlink(entry.path)
                except OSError:
                    counts["unknown"] += 1
                    continue
                prefix = target.split(":", 1)[0]
                kind = prefix if prefix in ("socket", "pipe", "anon_inode") else "regular"
                counts[kind] += 1
    except OSError:
        return None
    return FdStat(sum(counts.values()), **counts)


def read_details(root: Path, sample: ProcSample) -> Details | None:
    path = root / str(sample.pid)
    smaps = parse_numbers(read_text(path / "smaps_rollup") or "", "kB")
    io = parse_numbers(read_text(path / "io") or "")
    fd = fd_stat(path / "fd")
    try:
        if parse_stat(read_text(path / "stat") or "").start_ticks != sample.start_ticks:
            return None
    except ValueError:
        return None
    return Details(smaps.get("Anonymous"), smaps.get("Pss"), smaps.get("Rss"),
                   smaps.get("Shared_Clean"), io.get("read_bytes"), io.get("write_bytes"), fd)


def detect_capabilities(proc: Path, cgroup: Path) -> dict[str, Any]:
    """启动时探测一次内核与观测接口能力，供健康检查与面板展示。"""
    os_name = f"{platform.system()} {platform.release()}"
    try:
        os_release = platform.freedesktop_os_release()
        os_name = os_release.get("PRETTY_NAME") or os_release.get("NAME") or os_name
    except (AttributeError, OSError):
        pass
    psi = {name: bool(parse_pressure(read_text(proc / "pressure" / name) or ""))
           for name in ("cpu", "memory", "io")}
    cg = controllers(cgroup)
    return {
        "os": os_name,
        "kernel": platform.release(),
        "psi": psi,
        "cgroup_v2": cg is not None,
        "controllers": list(cg) if cg is not None else [],
        "cgroup_path": current_group(read_text(proc / "self/cgroup") or ""),
        "schedstat": read_text(proc / "self/schedstat") is not None,
        "smaps_rollup": read_text(proc / "self/smaps_rollup") is not None,
        "io": read_text(proc / "self/io") is not None,
    }


def is_kernel_thread(sample: ProcSample) -> bool:
    """内核线程没有用户态匿名页与 FD，跳过详采可显著降低 procfs 系统调用开销。"""
    return sample.rss_kib is None and (sample.pid == 2 or sample.ppid == 2)


def can_read_details(root: Path, pid: int, euid: int) -> bool:
    """非 root 用户跳过其他用户进程的 smaps_rollup/io/fd 详采，避免大量必然 EACCES 的 syscall。"""
    if euid == 0 or root != Path("/proc"):
        return True
    try:
        return os.stat(f"/proc/{pid}").st_uid == euid
    except OSError:
        return False


class Sampler:
    def __init__(self, root: Path, settings: Settings) -> None:
        self.root = root
        self.settings = settings
        self.previous: dict[int, ProcSample] = {}
        self.previous_cpu: tuple[int, ...] | None = None
        self.previous_ts: float | None = None
        self.previous_process_time: float | None = None
        self.round = 0
        self.euid = os.geteuid() if hasattr(os, "geteuid") else 0
        try:
            self.hz: int | None = max(1, int(os.sysconf("SC_CLK_TCK")))
        except (AttributeError, OSError, ValueError):
            self.hz = None

    def sample(self, priority: frozenset[tuple[int, int]] = frozenset()) -> Batch:
        ts = time.monotonic()
        wall = time.time()
        own_time = time.process_time()
        elapsed = ts - self.previous_ts if self.previous_ts is not None else 0.0
        elapsed_ns = round(elapsed * 1e9)
        cpu = cpu_times(read_text(self.root / "stat") or "")
        mem = parse_numbers(read_text(self.root / "meminfo") or "", "kB")
        load = load_averages(read_text(self.root / "loadavg") or "")
        pressure = [parse_pressure(read_text(self.root / "pressure" / name) or "").get("some")
                    for name in ("cpu", "memory", "io")]
        system = Sample(ts, wall, system_cpu(cpu, self.previous_cpu), mem.get("MemTotal"),
                        mem.get("MemAvailable"), mem.get("Cached"), mem.get("SwapTotal"),
                        *load, *(value.avg10 if value is not None else None for value in pressure))
        current = collect(self.root)
        processes = []
        period = self.settings.detail_period
        slot = self.round % period
        for pid, raw in current.items():
            prev = self.previous.get(pid)
            cpu_pct, delay = utilization(raw, prev, elapsed_ns, self.hz)
            source = None
            if cpu_pct is not None and prev is not None:
                sched = (raw.on_cpu_ns is not None and prev.on_cpu_ns is not None
                         and raw.on_cpu_ns >= prev.on_cpu_ns)
                source = "schedstat" if sched else "stat"
            detail = None
            identity = (pid, raw.start_ticks)
            if identity in priority or (
                not is_kernel_thread(raw)
                and pid % period == slot
                and can_read_details(self.root, pid, self.euid)
            ):
                detail = read_details(self.root, raw)
            processes.append(Process(ts, raw, cpu_pct, delay, elapsed, detail, source))
        self_cpu = ((own_time - self.previous_process_time) / elapsed * 100
                    if elapsed > 0 and self.previous_process_time is not None else None)
        rss = current.get(os.getpid())
        self.previous, self.previous_cpu, self.previous_ts = current, cpu, ts
        self.previous_process_time = own_time
        self.round += 1
        duration = time.monotonic() - ts
        if duration > self.settings.collect_warning_s:
            LOG.warning("采集 %.1f ms，共 %d 个进程", duration * 1000, len(processes))
        return Batch(system, tuple(processes), duration, self_cpu, rss.rss_kib if rss else None)
