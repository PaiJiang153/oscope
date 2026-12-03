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
    """等距选取至多 31 个观测，再取成对斜率的中位数（Theil-Sen 估计）。"""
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
    net_gain = b - a
    if end != latest.ts or window < seconds or net_gain * 60 <= ctx.config.memory_slope_bpm * window:
        return None
    # 稳健趋势校验：允许小幅 GC/缓冲回撤，拒绝剧烈震荡或先涨后跌。
    peak = a
    max_drawdown = 0
    non_decreasing = 0
    for (_, u), (_, v) in zip(points, points[1:]):
        if v >= u:
            non_decreasing += 1
        if v > peak:
            peak = v
        elif peak - v > max_drawdown:
            max_drawdown = peak - v
    ratio = non_decreasing / (len(points) - 1)
    if max_drawdown > net_gain * ctx.config.memory_max_drawdown or ratio < ctx.config.memory_min_non_decreasing:
        return None
    slope = trend(points)
    if slope <= ctx.config.memory_slope_bpm:
        return None
    evidence = [Evidence(f"/proc/{latest.raw.pid}/smaps_rollup", "Anonymous", b, "B", window, a, slope)]
    baseline = ctx.baseline
    if baseline and baseline.cached_kib is not None and ctx.system.cached_kib is not None:
        increase = (ctx.system.cached_kib - baseline.cached_kib) * 1024
        # 总体缓存变化属于背景，实验已隔离并直接读取进程匿名页。
        if not ctx.lab and increase > net_gain * ctx.config.cache_fraction:
            return None
        evidence.append(Evidence("/proc/meminfo", "Cached", ctx.system.cached_kib, "KiB",
                                 ctx.system.ts - baseline.ts, baseline.cached_kib))
    label = "教学观察窗" if ctx.lab else "生产观察窗"
    return make_alarm(ctx.system, "memory_leak", "warning", 0.85,
                      f"PID {latest.raw.pid}({latest.raw.comm}) 匿名页在 {window:.1f} 秒内净增 "
                      f"{net_gain/1048576:.1f} MiB（斜率 {slope/1048576:.1f} MiB/min，非减步占比 {ratio:.0%}，{label}），疑似堆增长型内存泄漏。",
                      tuple(evidence),
                      ("复读 smaps_rollup 的 Anonymous 字段确认持续上涨。",
                       "结合进程快照中的 cmdline 检查对象生命周期与分配/释放配对。"),
                      latest, "lab" if ctx.lab else "live",
                      verify_cmd=f"grep -E '^(Rss|Pss|Anonymous):' /proc/{latest.raw.pid}/smaps_rollup")


def fd_leak(samples: list[Process], ctx: Context) -> Alarm | None:
    if not samples or not samples[-1].details or not samples[-1].details.fd:
        return None
    latest = samples[-1]
    seconds = ctx.config.lab_fd_window_s if ctx.lab else ctx.config.fd_window_s
    observed = [(s.ts, s.details.fd) for s in samples if s.details and s.details.fd]
    if len(observed) < 3:
        return None
    start, a = next(((ts, fd) for ts, fd in reversed(observed)
                     if latest.ts - ts >= seconds), observed[-1])
    b = observed[-1][1]
    window = latest.ts - start
    if window < seconds or b.total <= 0 or (b.total - a.total) * 60 <= ctx.config.fd_slope_per_min * window:
        return None
    slope = trend([(ts, fd.total) for ts, fd in observed if ts >= start])
    kinds = ("socket", "pipe", "regular", "anon_inode")
    kind = max(kinds, key=lambda name: getattr(b, name))
    count = getattr(b, kind)
    if slope <= ctx.config.fd_slope_per_min or count / b.total <= ctx.config.fd_kind_ratio:
        return None
    path = f"/proc/{latest.raw.pid}/fd"
    label = "教学观察窗" if ctx.lab else "常规观察窗"
    return make_alarm(ctx.system, "fd_leak", "warning", 0.82,
                      f"PID {latest.raw.pid}({latest.raw.comm}) 的 {kind} 描述符占比 {count / b.total:.0%}，"
                      f"FD 在 {window:.1f} 秒内从 {a.total} 增至 {b.total}（斜率 {slope:.1f}/min，{label}），疑似未 close。",
                      (Evidence(path, "entry_count", b.total, "个", window, a.total, slope),
                       Evidence(path, kind, count, "个", window, getattr(a, kind))),
                      ("重复列出 /proc/PID/fd 并核对 readlink 目标前缀。",
                       "检查文件/套接字/管道在异常分支下是否遗漏 close() 或上下文管理器。"),
                      latest, "lab" if ctx.lab else "live",
                      verify_cmd=f"ls -l /proc/{latest.raw.pid}/fd | head -n 30")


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
        evidence.append(Evidence(base + "/stat", "state=D 采样占比", round(fraction * 100, 2), "%", window))
        conclusion = (f"PID {latest.raw.pid}({latest.raw.comm}) I/O 等待为主：D 态占 {fraction:.0%}，"
                      f"PSI io some.avg10={psi.value:.1f}%。")
    else:
        writes = [(x.ts, x.details.write_bytes) for x in items
                  if x.details and x.details.write_bytes is not None]
        if (len(writes) < 2 or latest.run_delay_pct is None
                or latest.run_delay_pct >= ctx.config.low_run_delay):
            return None
        (start, before), (end, after) = writes[0], writes[-1]
        if end <= start:
            return None
        wr = (after - before) / (end - start)
        if wr < ctx.config.io_write_bps:
            return None
        evidence.extend((Evidence(base + "/io", "write_bytes", after, "B", end - start, before),
                         Evidence(base + "/schedstat", "run_delay / wall", round(latest.run_delay_pct, 2),
                                  "%", latest.elapsed_s)))
        conclusion = (f"PID {latest.raw.pid}({latest.raw.comm}) 写入速率 {wr / 1048576:.1f} MiB/s，"
                      f"调度等待仅 {latest.run_delay_pct:.1f}%，主要瓶颈为块设备 I/O 压力。")
    return make_alarm(ctx.system, "io_wait", "warning", 0.78, conclusion, tuple(evidence),
                      ("核对 PSI 压力窗口与 cgroup io.max 限额。",
                       "检查同步写入（fsync/O_DIRECT）频率及目标块设备队列深度。"),
                      latest, "lab" if ctx.lab else "live",
                      verify_cmd=f"cat {psi.path} {base}/io")


def cpu_starvation(samples: list[Process], ctx: Context) -> Alarm | None:
    if not samples:
        return None
    latest = samples[-1]
    wait, cpu = latest.run_delay_pct, latest.cpu_pct
    if (wait is None or cpu is None or latest.cpu_source != "schedstat"
            or wait <= ctx.config.cpu_wait or cpu >= ctx.config.cpu_upper):
        return None
    # 短时间窗持续占比校验，彻底过滤单秒调度毛刺。
    valid = [x for x in samples
             if x.cpu_source == "schedstat" and x.run_delay_pct is not None and x.cpu_pct is not None]
    if len(valid) < ctx.config.cpu_starvation_min_samples:
        return None
    hits = [x for x in valid if x.run_delay_pct > ctx.config.cpu_wait and x.cpu_pct < ctx.config.cpu_upper]
    if len(hits) / len(valid) < ctx.config.cpu_starvation_fraction:
        return None
    window = max(latest.elapsed_s, valid[-1].ts - valid[0].ts)
    avg_wait = sum(x.run_delay_pct for x in valid if x.run_delay_pct is not None) / len(valid)
    avg_cpu = sum(x.cpu_pct for x in valid if x.cpu_pct is not None) / len(valid)
    path = f"/proc/{latest.raw.pid}/schedstat"
    return make_alarm(ctx.system, "cpu_starvation", "warning", 0.85,
                      f"PID {latest.raw.pid}({latest.raw.comm}) 存在 CPU 调度争抢：run_delay 占 wall "
                      f"{avg_wait:.1f}%（最新 {wait:.1f}%），实际 on-CPU 仅 {avg_cpu:.1f}%，非单核计算瓶颈。",
                      (Evidence(path, "Δrun_delay_ns / Δwall_ns", round(wait, 2), "%", window),
                       Evidence(path, "Δon_cpu_ns / Δwall_ns", round(cpu, 2), "%", window)),
                      ("比较同一时间窗内高 CPU 进程及 cgroup cpu.stat 中的 nr_throttled 计数。",
                       "考虑调整进程 nice 值、cgroup CPUQuota 或绑核隔离关键任务。"),
                      latest, "lab" if ctx.lab else "live",
                      verify_cmd=f"cat {path}")


def mem_pressure(samples: list[Process], ctx: Context) -> Alarm | None:
    latest, before = ctx.system, ctx.baseline
    if (before is None or before.mem_avail_kib is None or latest.mem_avail_kib is None
            or latest.psi_mem10 is None or latest.psi_mem10 <= ctx.config.mem_psi):
        return None
    drop_kib = before.mem_avail_kib - latest.mem_avail_kib
    if drop_kib < ctx.config.mem_pressure_min_drop_kib:
        return None
    evidence = [
        Evidence("/proc/pressure/memory", "some.avg10", round(latest.psi_mem10, 2), "%", 10),
        Evidence("/proc/meminfo", "MemAvailable", latest.mem_avail_kib, "KiB",
                 latest.ts - before.ts, before.mem_avail_kib),
    ]
    top_rss = sorted((p for p in samples if p.raw.rss_kib is not None),
                     key=lambda p: p.raw.rss_kib or 0, reverse=True)[:3]
    for proc in top_rss:
        evidence.append(Evidence(f"/proc/{proc.raw.pid}/status", f"VmRSS({proc.raw.comm})",
                                 proc.raw.rss_kib or 0, "KiB", latest.ts - before.ts))
    suspect = ("；当前高占用进程：" + "、".join(
        f"{p.raw.comm}({p.raw.pid}) {(p.raw.rss_kib or 0)/1024:.0f} MiB" for p in top_rss)
               if top_rss else "")
    return make_alarm(latest, "mem_pressure", "critical", 0.9,
                      f"全局内存压力高（PSI some.avg10={latest.psi_mem10:.1f}%），"
                      f"MemAvailable 下降 {drop_kib/1024:.1f} MiB{suspect}。",
                      tuple(evidence),
                      ("先核对内存回收、page cache 与 swap 活动，再排查高 RSS 进程。",
                       "结合 /proc/PID/smaps_rollup 区分匿名页增长与文件缓存增长。"),
                      verify_cmd="cat /proc/pressure/memory && grep -E 'MemAvailable|Cached|SwapFree' /proc/meminfo")
