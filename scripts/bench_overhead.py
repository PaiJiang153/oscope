"""按单核 CPU 百分比和进程树 RSS 对比监控组件。"""
import argparse
import csv
import math
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import psutil


def usage(roots: dict[str, psutil.Process]) -> dict[str, tuple[float, int]]:
    result = {}
    for name, process in roots.items():
        cpu = rss = 0
        try:
            items = [process, *process.children(recursive=True)]
        except psutil.Error:
            continue
        for item in items:
            try:
                with item.oneshot():
                    times = item.cpu_times()
                    cpu += times.user + times.system
                    rss += item.memory_info().rss
            except psutil.Error:
                continue
        result[name] = (cpu, rss)
    return result


def measure(roots: dict[str, psutil.Process], seconds: int) -> list[dict[str, Any]]:
    start = time.monotonic()
    baseline = usage(roots)
    peak = {name: data[1] for name, data in baseline.items()}
    while time.monotonic() - start < seconds:
        time.sleep(1)
        end = usage(roots)
        for name, (_, rss) in end.items():
            peak[name] = max(peak.get(name, 0), rss)
    elapsed = time.monotonic() - start
    rows = []
    for name in roots:
        cpu = None
        if name in baseline and name in end and end[name][0] >= baseline[name][0]:
            cpu = round(100 * (end[name][0] - baseline[name][0]) / elapsed, 3)
        rows.append({"tool": name, "kernel": platform.release(), "duration_s": round(elapsed, 2),
                     "logical_cores": psutil.cpu_count(), "avg_cpu_pct_single_core": cpu,
                     "peak_rss_mib": round(peak[name] / 1048576, 3) if name in peak else None,
                     "status": "measured" if cpu is not None else "unavailable"})
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--port", type=int, default=18800)
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--node-exporter-pid", type=int)
    parser.add_argument("--netdata-pid", type=int)
    parser.add_argument("--output", type=Path, default=Path("results/overhead.csv"))
    args = parser.parse_args()
    if args.seconds < 1:
        parser.error("seconds 必须为正数")
    if not math.isfinite(args.interval) or not 0.05 <= args.interval <= 60:
        parser.error("interval 必须在 0.05–60 秒")
    if platform.system() != "Linux":
        parser.error("实时开销测试需在 Linux 上运行")
    from urllib.request import ProxyHandler, build_opener

    opener = build_opener(ProxyHandler({}))
    with tempfile.TemporaryDirectory(prefix="oscope-bench-") as temp:
        process = subprocess.Popen([sys.executable, "-m", "oscope", "run", "--port", str(args.port),
                                    "--interval", str(args.interval),
                                    "--db", str(Path(temp) / "bench.sqlite")])
        try:
            for _ in range(60):
                if process.poll() is not None:
                    raise RuntimeError("OScope 提前退出")
                try:
                    with opener.open(f"http://127.0.0.1:{args.port}/api/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(0.2)
            else:
                raise RuntimeError("OScope 启动超时")
            roots = {"oscope": psutil.Process(process.pid)}
            for name, pid in (("node_exporter", args.node_exporter_pid), ("netdata", args.netdata_pid)):
                if pid is not None and psutil.pid_exists(pid):
                    roots[name] = psutil.Process(pid)
            rows = measure(roots, args.seconds)
            for row in rows:
                row["oscope_interval_s"] = args.interval
            for name in ("node_exporter", "netdata"):
                if name not in roots:
                    rows.append({"tool": name, "status": "not_run"})
        finally:
            process.terminate()
            process.wait(timeout=15)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with args.output.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(args.output)


if __name__ == "__main__":
    main()
