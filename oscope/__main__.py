"""OScope 终端入口。"""
import argparse
import math
import logging
import os
import platform
import sys
import time
from pathlib import Path
from .collector.cgroup import controllers, current_group
from .collector.procfs import collect, fd_count, parse_stat, read_text, utilization
from .collector.psi import parse_pressure

def doctor(proc: Path, cgroup: Path) -> int:
    os_name = f"{platform.system()} {platform.release()}"
    try:
        release = platform.freedesktop_os_release()
        pretty = release.get("PRETTY_NAME") or release.get("NAME")
        if pretty:
            os_name = f"{pretty} ({platform.release()})"
    except (AttributeError, OSError):
        pass
    print(f"系统：{os_name}")
    for name in ("stat", "meminfo", "loadavg", "self/stat", "self/status", "self/schedstat",
                 "self/smaps_rollup", "self/io"):
        print(f"/proc/{name:<18} {'可读' if read_text(proc / name) is not None else '不可读或不存在'}")
    for group in ("cpu", "memory", "io"):
        psi = parse_pressure(read_text(proc / "pressure" / group) or "")
        print(f"PSI {group}: {', '.join(psi) if psi else '不可用'}")
    cg = controllers(cgroup)
    print("cgroup v2:", ("、".join(cg) or "已识别，无可见控制器") if cg is not None else "不可用")
    print("当前进程分组:", current_group(read_text(proc / "self/cgroup") or "") or "不可用")
    print("降级策略：schedstat 缺失时用 CPU ticks；内核线程跳过详采；无权限和不支持的指标显示 —。")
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
    run_parser = commands.add_parser("run", help="启动采集和本机面板")
    run_parser.add_argument("--interval", type=float, default=1.0)
    run_parser.add_argument("--port", type=int, default=8000)
    run_parser.add_argument("--db", type=Path, default=Path(".oscope/oscope.sqlite"))
    run_parser.add_argument("--record", type=Path, help="将过程样本记录到新 JSONL 文件")
    run_parser.add_argument("--lab-dir", type=Path, help="实验临时目录，I/O 实验需位于本地块设备")
    lab_parser = commands.add_parser("lab", help="运行教学实验并输出报告")
    lab_parser.add_argument("name", choices=("mem_leak", "fork_bomb", "io_jitter", "fd_leak", "cpu_starvation"))
    lab_parser.add_argument("--port", type=int, default=8000)
    lab_parser.add_argument("--output", type=Path)
    replay_parser = commands.add_parser("replay", help="离线处理记录样本")
    replay_parser.add_argument("recording", type=Path)
    replay_parser.add_argument("--port", type=int, help="可选，启动离线回放面板")
    args = parser.parse_args(argv)
    if args.command == "doctor":
        return doctor(Path("/proc"), Path("/sys/fs/cgroup"))
    if args.command in {"run", "top"} and (not math.isfinite(args.interval) or not 0.05 <= args.interval <= 60):
        parser.error("interval 必须在 0.05–60 秒")
    if args.command == "top":
        if not 1 <= args.limit <= 500:
            top_parser.error("limit 必须在 1–500")
        return top(Path("/proc"), args.limit, args.interval)
    if args.port is not None and not 1024 <= args.port <= 65535:
        parser.error("port 必须在 1024–65535")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    from . import cli

    try:
        if args.command == "run":
            return cli.run(args.port, args.interval, args.db, args.record, args.lab_dir)
        if args.command == "lab":
            return cli.lab(args.name, args.port, args.output)
        return cli.replay(args.recording, args.port)
    except (OSError, ValueError) as exc:
        print(f"OScope：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
