"""OScope 终端入口。"""
import argparse
import math
import os
import platform
import sys
import time
from pathlib import Path
from .collector.cgroup import controllers, current_group
from .collector.procfs import collect, fd_count, parse_stat, read_text, utilization
from .collector.psi import parse_pressure

def doctor(proc: Path, cgroup: Path) -> int:
    print(f"系统：{platform.system()} {platform.release()}")
    for name in ("stat", "meminfo", "loadavg", "self/stat", "self/status", "self/schedstat",
                 "self/smaps_rollup", "self/io"):
        print(f"/proc/{name:<18} {'可读' if read_text(proc / name) is not None else '不可读或不存在'}")
    for group in ("cpu", "memory", "io"):
        psi = parse_pressure(read_text(proc / "pressure" / group) or "")
        print(f"PSI {group}: {', '.join(psi) if psi else '不可用'}")
    cg = controllers(cgroup)
    print("cgroup v2:", ("、".join(cg) or "已识别，无可见控制器") if cg is not None else "不可用")
    print("当前进程分组:", current_group(read_text(proc / "self/cgroup") or "") or "不可用")
    print("降级策略：schedstat 缺失时用 CPU ticks；无权限和不支持的指标显示 —。")
    return 0

def format_cell(value: int | float | None) -> str:
    if value is None:
        return "—"
    return f"{value:.1f}" if isinstance(value, float) else str(value)

def top(proc: Path, limit: int, interval: float) -> int:
    if not (proc / "self/stat").is_file():
        print("top 需要 Linux procfs；可先运行 doctor。", file=sys.stderr)
        return 2
    try:
        hz = int(os.sysconf("SC_CLK_TCK"))
        if hz <= 0:
            hz = None
    except (AttributeError, OSError, ValueError):
        hz = None
    before = collect(proc)
    started = time.monotonic_ns()
    time.sleep(interval)
    after = collect(proc)
    elapsed = time.monotonic_ns() - started
    if not after:
        print("未能读取进程样本。", file=sys.stderr)
        return 1
    rows = [(sample, *utilization(sample, before.get(pid), elapsed, hz)) for pid, sample in after.items()]
    rows.sort(key=lambda row: (row[1] is None, -(row[1] or 0), row[0].pid))
    print(f"{'PID':>7} {'COMM':<24} {'CPU%':>8} {'RSS(KiB)':>10} {'FD':>6} {'RUN_DELAY%':>11}")
    for sample, cpu, wait in rows[:limit]:
        comm = "".join(c if c.isprintable() else "?" for c in sample.comm)[:24]
        # 再核对身份，避免给已经被复用的 PID 附上旧行的 FD。
        raw = read_text(proc / str(sample.pid) / "stat")
        fds = None
        try:
            if raw and parse_stat(raw).start_ticks == sample.start_ticks:
                fds = fd_count(proc, sample.pid)
        except ValueError:
            pass
        print(f"{sample.pid:>7} {comm:<24} {format_cell(cpu):>8} {format_cell(sample.rss_kib):>10} "
              f"{format_cell(fds):>6} {format_cell(wait):>11}")
    return 0

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="oscope")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="检查 Linux 内核接口")
    top_parser = commands.add_parser("top", help="采样并显示一次进程排行")
    top_parser.add_argument("--limit", type=int, default=15)
    top_parser.add_argument("--interval", type=float, default=1.0)
    args = parser.parse_args(argv)
    if args.command == "doctor":
        return doctor(Path("/proc"), Path("/sys/fs/cgroup"))
    if not 1 <= args.limit <= 500 or not math.isfinite(args.interval) or not 0.05 <= args.interval <= 60:
        top_parser.error("limit 必须在 1–500，interval 必须在 0.05–60 秒")
    return top(Path("/proc"), args.limit, args.interval)

if __name__ == "__main__":
    raise SystemExit(main())
