"""五条纯规则。规则引用的字段均由采集层提供。"""
from dataclasses import dataclass
from itertools import combinations
from statistics import median

from ..attributor.evidence import Alarm, Evidence, make_alarm
from ..collector.system import Process, Sample
from ..config import Settings


@dataclass(frozen=True)
class Context:
    system: Sample
    baseline: Sample | None
    config: Settings
    lab: bool = False
    local_io_psi: Evidence | None = None


def trend(points: list[tuple[float, int]]) -> float:
    """等距选取至多 31 个观测，再取成对斜率的中位数。"""
    if len(points) > 31:
        points = [points[i * (len(points) - 1) // 30] for i in range(31)]
    return median((end - start) * 60 / (b - a)
                  for (a, start), (b, end) in combinations(points, 2) if b > a)


def memory_leak(samples: list[Process], ctx: Context) -> Alarm | None:
    if not samples:
        return None
    seconds = ctx.config.lab_memory_window_s if ctx.lab else ctx.config.memory_window_s
    latest = samples[-1]
    points = [(x.ts, x.details.anon_kib * 1024) for x in samples
              if x.details and x.details.anon_kib is not None]
    boundary = latest.ts - seconds
    first = next((i - 1 for i, (ts, _) in enumerate(points) if ts > boundary), len(points) - 1)
    if first < 0 or len(points) - first < 3:
        return None
    points = points[first:]
    (start, a), (end, b) = points[0], points[-1]
    window = end - start
    if end != latest.ts or window < seconds or (b - a) * 60 <= ctx.config.memory_slope_bpm * window:
        return None
    if any(v < u for (_, u), (_, v) in zip(points, points[1:])):
        return None
    slope = trend(points)
    if slope <= ctx.config.memory_slope_bpm:
        return None
    evidence = [Evidence(f"/proc/{latest.raw.pid}/smaps_rollup", "Anonymous", b, "B", window, a, slope)]
    baseline = ctx.baseline
    if baseline and baseline.cached_kib is not None and ctx.system.cached_kib is not None:
        increase = (ctx.system.cached_kib - baseline.cached_kib) * 1024
        # 总体缓存变化属于背景，实验已隔离并直接读取进程匿名页。
        if not ctx.lab and increase > (b - a) * ctx.config.cache_fraction:
            return None
        evidence.append(Evidence("/proc/meminfo", "Cached", ctx.system.cached_kib, "KiB",
                                 ctx.system.ts - baseline.ts, baseline.cached_kib))
    label = "教学观察窗" if ctx.lab else "生产观察窗"
    return make_alarm(ctx.system, "memory_leak", "warning", 0.85,
                      f"PID {latest.raw.pid} 匿名页在 {window:.1f} 秒内增加 "
                      f"{(b-a)/1048576:.1f} MiB（{label}），疑似持续保留内存。",
                      tuple(evidence), ("复读 smaps_rollup 的 Anonymous 字段。", "检查堆对象是否持续存活。"),
                      latest, "lab" if ctx.lab else "live")


def fd_leak(samples: list[Process], ctx: Context) -> Alarm | None:
    if not samples or not samples[-1].details or not samples[-1].details.fd:
        return None
    latest = samples[-1]
    observed = [(s.ts, s.details.fd) for s in samples if s.details and s.details.fd]
    if len(observed) < 3:
        return None
    start, a = next(((ts, fd) for ts, fd in reversed(observed)
                     if latest.ts - ts >= ctx.config.fd_window_s), observed[-1])
    b = observed[-1][1]
    window = latest.ts - start
    if window < ctx.config.fd_window_s or (b.total-a.total) * 60 <= ctx.config.fd_slope_per_min * window:
        return None
    slope = trend([(ts, fd.total) for ts, fd in observed if ts >= start])
    kind = "socket" if b.socket >= b.pipe else "pipe"
    count = getattr(b, kind)
    if slope <= ctx.config.fd_slope_per_min or count / b.total <= ctx.config.fd_kind_ratio:
        return None
    path = f"/proc/{latest.raw.pid}/fd"
    return make_alarm(ctx.system, "fd_leak", "warning", 0.8,
                      f"{kind} 描述符占比 {count / b.total:.0%}，FD 从 {a.total} 增至 {b.total}，疑似未关闭。",
                      (Evidence(path, "entry_count", b.total, "个", window, a.total, slope),
                       Evidence(path, kind, count, "个", window, getattr(a, kind))),
                      ("重复列出 /proc/PID/fd，检查 socket 或 pipe 的关闭路径。",), latest)


def io_wait(samples: list[Process], ctx: Context) -> Alarm | None:
    psi = ctx.local_io_psi
    if psi is None and ctx.system.psi_io10 is not None:
        psi = Evidence("/proc/pressure/io", "some.avg10", ctx.system.psi_io10, "%", 10)
    if psi is None or not isinstance(psi.value, (float, int)) or psi.value <= ctx.config.io_psi or not samples:
        return None
    latest = samples[-1]
    items = [x for x in samples if latest.ts - x.ts <= ctx.config.short_window_s]
    blocked = sum(x.raw.state == "D" for x in items)
    fraction = blocked / len(items)
    window = latest.ts - items[0].ts
    base = f"/proc/{latest.raw.pid}"
    evidence = [psi]
    if len(items) >= ctx.config.io_min_states and fraction > ctx.config.io_d_fraction:
        evidence.append(Evidence(base + "/stat", "state", latest.raw.state, "", window))
        evidence.append(Evidence(base + "/stat", "state=D 采样占比", fraction * 100, "%", window))
        conclusion = f"D 态占 {fraction:.0%}，与 I/O PSI 升高同时出现。"
    else:
        writes = [(x.ts, x.details.write_bytes) for x in items
                  if x.details and x.details.write_bytes is not None]
        if (len(writes) < 2 or latest.run_delay_pct is None
                or latest.run_delay_pct >= ctx.config.low_run_delay):
            return None
        (start, before), (end, after) = writes[0], writes[-1]
        wr = (after - before) / (end - start)
        if wr < ctx.config.io_write_bps:
            return None
        evidence.extend((Evidence(base + "/io", "write_bytes", after, "B", end - start, before),
                         Evidence(base + "/schedstat", "run_delay / wall", latest.run_delay_pct,
                                  "%", latest.elapsed_s)))
        conclusion = f"写入速率 {wr / 1048576:.1f} MiB/s，调度等待低，主要表现为 I/O 压力。"
    return make_alarm(ctx.system, "io_wait", "warning", 0.78, conclusion, tuple(evidence),
                      ("核对压力窗口，检查对应块设备及同步写入。",), latest,
                      "lab" if ctx.lab else "live")


def cpu_starvation(samples: list[Process], ctx: Context) -> Alarm | None:
    if not samples:
        return None
    latest = samples[-1]
    wait, cpu = latest.run_delay_pct, latest.cpu_pct
    if (wait is None or cpu is None or latest.cpu_source != "schedstat"
            or wait <= ctx.config.cpu_wait or cpu >= ctx.config.cpu_upper):
        return None
    path = f"/proc/{latest.raw.pid}/schedstat"
    return make_alarm(ctx.system, "cpu_starvation", "warning", 0.85,
                      f"可运行队列等待占 {wait:.1f}%，实际运行占 {cpu:.1f}%，疑似 CPU 调度争抢。",
                      (Evidence(path, "Δrun_delay_ns / Δwall_ns", wait, "%", latest.elapsed_s),
                       Evidence(path, "Δon_cpu_ns / Δwall_ns", cpu, "%", latest.elapsed_s)),
                      ("比较同一窗口内其他进程的运行时间与可运行队列等待。",), latest)


def mem_pressure(samples: list[Process], ctx: Context) -> Alarm | None:
    latest, before = ctx.system, ctx.baseline
    if (before is None or before.mem_avail_kib is None or latest.mem_avail_kib is None
            or latest.psi_mem10 is None or latest.psi_mem10 <= ctx.config.mem_psi
            or latest.mem_avail_kib >= before.mem_avail_kib):
        return None
    return make_alarm(latest, "mem_pressure", "critical", 0.9,
                      f"内存 PSI 为 {latest.psi_mem10:.1f}%，可用内存下降，存在系统级内存压力。",
                      (Evidence("/proc/pressure/memory", "some.avg10", latest.psi_mem10, "%", 10),
                       Evidence("/proc/meminfo", "MemAvailable", latest.mem_avail_kib, "KiB",
                                latest.ts - before.ts, before.mem_avail_kib)),
                      ("比较 Cached 与 SwapFree，检查内存回收和交换活动。",))
