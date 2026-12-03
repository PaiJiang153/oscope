"""分阶段耗时剖析脚本：在可控 400 进程规模下拆解采集、检测、入库三阶段开销。"""
import argparse
import csv
import sqlite3
import tempfile
import time
from pathlib import Path

from oscope.collector.system import Sampler
from oscope.config import DEFAULT
from oscope.detector.engine import Engine
from oscope.store.db import Store


def build_fake_proc(root: Path, user_procs: int = 200, kernel_threads: int = 200) -> None:
    (root / "stat").write_text("cpu  1000 10 500 8000 100 0 20 0 0 0\n")
    (root / "meminfo").write_text(
        "MemTotal:       16384000 kB\nMemAvailable:    8192000 kB\n"
        "Cached:          2048000 kB\nSwapTotal:             0 kB\n"
    )
    (root / "loadavg").write_text("0.42 0.38 0.35 1/400 9999\n")
    (root / "pressure").mkdir()
    for name in ("cpu", "memory", "io"):
        (root / "pressure" / name).write_text("some avg10=0.50 avg60=0.30 avg300=0.10 total=1000\n")
    for i in range(user_procs):
        pid = 1000 + i
        p = root / str(pid)
        p.mkdir()
        (p / "stat").write_text(f"{pid} (app_{i}) S 1 1 1 0 -1 0 0 0 0 0 120 45 0 0 20 0 1 0 100 16777216 4096\n")
        (p / "status").write_text(f"Name:\tapp_{i}\nThreads:\t2\nVmRSS:\t16384 kB\nVmSwap:\t0 kB\n")
        (p / "schedstat").write_text("500000000 1000000 120\n")
        (p / "smaps_rollup").write_text("Rss: 16384 kB\nPss: 12000 kB\nAnonymous: 8192 kB\nShared_Clean: 4096 kB\n")
        (p / "io").write_text("read_bytes: 4096\nwrite_bytes: 8192\n")
        (p / "fd").mkdir()
    for i in range(kernel_threads):
        pid = 2000 + i
        p = root / str(pid)
        p.mkdir()
        (p / "stat").write_text(f"{pid} (kworker/{i}) I 2 0 0 0 -1 0 0 0 0 0 5 15 0 0 20 0 1 0 10 0 0\n")
        (p / "status").write_text(f"Name:\tkworker/{i}\nThreads:\t1\n")
        (p / "schedstat").write_text("1000000 50000 10\n")


def profile(rounds: int, user_procs: int, kernel_threads: int) -> list[dict[str, str | int | float]]:
    with tempfile.TemporaryDirectory(prefix="oscope-prof-") as temp:
        base = Path(temp)
        proc = base / "proc"
        proc.mkdir()
        build_fake_proc(proc, user_procs, kernel_threads)
        sampler = Sampler(proc, DEFAULT)
        engine = Engine(DEFAULT)
        store = Store(base / "profile.sqlite", DEFAULT)
        collect_ms = detect_ms = store_ms = 0.0
        try:
            for _ in range(rounds):
                t0 = time.perf_counter()
                batch = sampler.sample()
                t1 = time.perf_counter()
                alarms = engine.evaluate(batch)
                t2 = time.perf_counter()
                store.record(batch, alarms, engine.signals)
                t3 = time.perf_counter()
                collect_ms += (t1 - t0) * 1000
                detect_ms += (t2 - t1) * 1000
                store_ms += (t3 - t2) * 1000
        finally:
            store.close()
        total = collect_ms + detect_ms + store_ms
        return [
            {"stage": "collector_procfs", "rounds": rounds, "procs": user_procs + kernel_threads,
             "avg_ms": round(collect_ms / rounds, 3), "share_pct": round(collect_ms / total * 100, 1)},
            {"stage": "detector_rules", "rounds": rounds, "procs": user_procs + kernel_threads,
             "avg_ms": round(detect_ms / rounds, 3), "share_pct": round(detect_ms / total * 100, 1)},
            {"stage": "store_sqlite_wal", "rounds": rounds, "procs": user_procs + kernel_threads,
             "avg_ms": round(store_ms / rounds, 3), "share_pct": round(store_ms / total * 100, 1)},
            {"stage": "total_per_round", "rounds": rounds, "procs": user_procs + kernel_threads,
             "avg_ms": round(total / rounds, 3), "share_pct": 100.0},
        ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=30)
    parser.add_argument("--user-procs", type=int, default=200)
    parser.add_argument("--kernel-threads", type=int, default=200)
    parser.add_argument("--output", type=Path, default=Path("results/profile.csv"))
    args = parser.parse_args()
    rows = profile(args.rounds, args.user_procs, args.kernel_threads)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    for row in rows:
        print(f"{row['stage']:<18} {row['avg_ms']:>7.3f} ms ({row['share_pct']:>5.1f}%)")


if __name__ == "__main__":
    main()
