"""全面覆盖检测算法、五条规则边界、快照/报告、实验校验、API 下钻与真实录制回放。"""
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from oscope.api.app import create_app
from oscope.attributor.evidence import Alarm, Evidence
from oscope.attributor.report import format_value, markdown
from oscope.attributor.snapshot import snapshot
from oscope.collector.model import ProcSample
from oscope.collector.system import Batch, Details, FdStat, Process, Sample
from oscope.config import DEFAULT
from oscope.detector.cusum import CUSUM
from oscope.detector.engine import Engine
from oscope.detector.ewma import EWMA
from oscope.detector.rules import (
    Context, cpu_starvation, fd_leak, io_wait, mem_pressure, memory_leak,
)
from oscope.labs.runner import LabError, worker
from oscope.runtime import Runtime, recordings
from oscope.store.db import Store


def make_proc(ts: float, pid: int = 42, comm: str = "worker", state: str = "S",
              ppid: int = 1, ticks: int = 10, rss_kib: int | None = 8192,
              cpu_pct: float | None = 10.0, run_delay_pct: float | None = 1.0,
              cpu_source: str | None = "schedstat",
              details: Details | None = None) -> Process:
    raw = ProcSample(pid, comm, state, ppid, ticks, 100, rss_kib=rss_kib)
    return Process(ts, raw, cpu_pct=cpu_pct, run_delay_pct=run_delay_pct,
                   elapsed_s=1.0, details=details, cpu_source=cpu_source)


def make_sample(ts: float, cpu: float = 10.0, mem_avail: int = 100_000,
                cached: int = 10_000, psi_io: float | None = 0.5,
                psi_mem: float | None = 0.5) -> Sample:
    return Sample(ts, 1800000000.0 + ts, cpu_pct=cpu, mem_total_kib=512_000,
                  mem_avail_kib=mem_avail, cached_kib=cached,
                  psi_cpu10=0.5, psi_mem10=psi_mem, psi_io10=psi_io)


# --- 1. 统计检测器：EWMA + Winsorized CUSUM ---

def test_ewma_detects_step_and_ignores_single_spike() -> None:
    cfg = replace(DEFAULT, baseline_points=20, consecutive=3)
    ewma = EWMA(cfg)
    for i in range(25):
        assert not ewma.update(10.0 + (0.2 if i % 2 else -0.2))
    # 孤立单点毛刺不应误报
    assert not ewma.update(50.0)
    assert not ewma.update(10.0)
    # 连续 3 点跃升触发
    assert not ewma.update(30.0)
    assert not ewma.update(30.0)
    assert ewma.update(30.0)


def test_cusum_detects_drift_and_resists_single_spike() -> None:
    cfg = replace(DEFAULT, baseline_points=30, cusum_k=0.75, cusum_h=6.0, cusum_clip=3.0)
    cusum = CUSUM(cfg)
    for i in range(30):
        assert not cusum.update(10.0 + (0.3 if i % 2 else -0.3))
    # 单点极大毛刺被 Winsorized 限幅截断，不会单次击穿 h
    assert not cusum.update(80.0)
    assert not cusum.update(10.0)
    # 持续缓漂可靠检出
    hits = [cusum.update(10.0 + 0.15 * step) for step in range(1, 40)]
    assert any(hits)


# --- 2. 五条归因规则边界测试 ---

def test_memory_leak_tolerates_small_gc_sawtooth_and_rejects_large_drop() -> None:
    # 锯齿状增长：允许小幅回撤（< 15%），仍可靠捕获真实泄漏
    sawtooth_kib = [10_000, 15_000, 14_500, 20_000, 19_200, 26_000, 32_000]
    samples = [make_proc(ts * 100.0, details=Details(anon_kib=v))
               for ts, v in enumerate(sawtooth_kib)]
    ctx = Context(make_sample(600.0), make_sample(0.0), DEFAULT)
    alarm = memory_leak(samples, ctx)
    assert alarm is not None
    assert alarm.type == "memory_leak"
    assert "smaps_rollup" in alarm.verify_cmd

    # 先涨后跌（大回撤 > 15%）：不应误报内存泄漏
    drop_kib = [10_000, 35_000, 36_000, 22_000, 25_000, 28_000, 30_000]
    drop_samples = [make_proc(ts * 100.0, details=Details(anon_kib=v))
                    for ts, v in enumerate(drop_kib)]
    assert memory_leak(drop_samples, ctx) is None


def test_memory_leak_filters_page_cache_surge_in_live_mode() -> None:
    samples = [make_proc(float(ts), details=Details(anon_kib=10_000 + ts * 30))
               for ts in range(0, 601, 10)]
    # 系统 Cached 暴涨 50 MiB，超过进程匿名增长的一半
    live_ctx = Context(make_sample(600.0, cached=60_000), make_sample(0.0, cached=10_000), DEFAULT, lab=False)
    assert memory_leak(samples, live_ctx) is None
    # 教学隔离模式下直接核对进程匿名页，不被宿主机缓存干扰
    lab_ctx = Context(make_sample(600.0, cached=60_000), make_sample(570.0, cached=10_000), DEFAULT, lab=True)
    assert memory_leak(samples, lab_ctx) is not None


def test_fd_leak_covers_regular_and_anon_inode_and_lab_window() -> None:
    # 普通文件句柄泄漏（regular）
    reg_points = [
        make_proc(0.0, details=Details(fd=FdStat(10, 0, 0, 0, 8, 2))),
        make_proc(30.0, details=Details(fd=FdStat(25, 0, 0, 0, 23, 2))),
        make_proc(65.0, details=Details(fd=FdStat(40, 0, 0, 0, 38, 2))),
    ]
    alarm = fd_leak(reg_points, Context(make_sample(65.0), None, DEFAULT))
    assert alarm is not None
    assert alarm.evidence[1].field == "regular"
    assert "/proc/42/fd" in alarm.verify_cmd

    # 教学短窗口（15 秒）检出 pipe 泄漏
    pipe_points = [
        make_proc(0.0, details=Details(fd=FdStat(6, 0, 2, 0, 4, 0))),
        make_proc(8.0, details=Details(fd=FdStat(26, 0, 22, 0, 4, 0))),
        make_proc(16.0, details=Details(fd=FdStat(46, 0, 42, 0, 4, 0))),
    ]
    lab_alarm = fd_leak(pipe_points, Context(make_sample(16.0), None, DEFAULT, lab=True))
    assert lab_alarm is not None
    assert lab_alarm.scope == "lab"
    assert lab_alarm.evidence[1].field == "pipe"

    # 类型分散（均 <= 70%）不误报
    mixed = [
        make_proc(0.0, details=Details(fd=FdStat(10, 3, 3, 2, 2, 0))),
        make_proc(35.0, details=Details(fd=FdStat(20, 6, 6, 4, 4, 0))),
        make_proc(65.0, details=Details(fd=FdStat(30, 9, 9, 6, 6, 0))),
    ]
    assert fd_leak(mixed, Context(make_sample(65.0), None, DEFAULT)) is None


def test_io_wait_write_throughput_path_and_guards() -> None:
    ctx = Context(make_sample(10.0, psi_io=35.0), make_sample(0.0), DEFAULT)
    low_delay_writes = [
        make_proc(2.0, state="R", run_delay_pct=2.0, details=Details(write_bytes=0)),
        make_proc(7.0, state="S", run_delay_pct=3.0, details=Details(write_bytes=40 * 1024 * 1024)),
    ]
    alarm = io_wait(low_delay_writes, ctx)
    assert alarm is not None
    assert alarm.type == "io_wait"
    assert alarm.evidence[1].field == "write_bytes"

    # 若调度等待很高，说明是 CPU 争抢而非纯 I/O 写入
    high_delay = [
        make_proc(2.0, state="R", run_delay_pct=45.0, details=Details(write_bytes=0)),
        make_proc(7.0, state="R", run_delay_pct=45.0, details=Details(write_bytes=40 * 1024 * 1024)),
    ]
    assert io_wait(high_delay, ctx) is None


def test_cpu_starvation_window_filters_single_spike() -> None:
    ctx = Context(make_sample(5.0), make_sample(0.0), DEFAULT)
    # 单秒毛刺：4 个点里只有最后 1 点超阈 -> 不误报
    spike_only = [
        make_proc(1.0, cpu_pct=20.0, run_delay_pct=2.0),
        make_proc(2.0, cpu_pct=20.0, run_delay_pct=3.0),
        make_proc(3.0, cpu_pct=20.0, run_delay_pct=1.0),
        make_proc(4.0, cpu_pct=15.0, run_delay_pct=48.0),
    ]
    assert cpu_starvation(spike_only, ctx) is None

    # 持续争抢：3/4 点满足 run_delay > 30% 且 cpu < 50% -> 触发
    sustained = [
        make_proc(1.0, cpu_pct=18.0, run_delay_pct=42.0),
        make_proc(2.0, cpu_pct=16.0, run_delay_pct=55.0),
        make_proc(3.0, cpu_pct=22.0, run_delay_pct=12.0),
        make_proc(4.0, cpu_pct=14.0, run_delay_pct=60.0),
    ]
    alarm = cpu_starvation(sustained, ctx)
    assert alarm is not None
    assert alarm.type == "cpu_starvation"
    assert "schedstat" in alarm.verify_cmd

    # 退化到 stat tick 时不应触发 cpu_starvation
    fallback = [replace(p, cpu_source="stat") for p in sustained]
    assert cpu_starvation(fallback, ctx) is None


def test_mem_pressure_links_top_rss_and_ignores_tiny_jitter() -> None:
    procs = [
        make_proc(15.0, pid=100, comm="heavy_app", rss_kib=512_000),
        make_proc(15.0, pid=101, comm="mid_app", rss_kib=128_000),
        make_proc(15.0, pid=102, comm="tiny", rss_kib=4_096),
    ]
    # 仅下降 100 KiB（< 1 MiB 抖动门槛）不应触发
    tiny_ctx = Context(make_sample(15.0, mem_avail=99_900, psi_mem=45.0),
                       make_sample(0.0, mem_avail=100_000), DEFAULT)
    assert mem_pressure(procs, tiny_ctx) is None

    # 显著下降 20 MiB：触发并附带 Top 进程证据
    real_ctx = Context(make_sample(15.0, mem_avail=80_000, psi_mem=45.0),
                       make_sample(0.0, mem_avail=100_000), DEFAULT)
    alarm = mem_pressure(procs, real_ctx)
    assert alarm is not None
    assert alarm.severity == "critical"
    assert "heavy_app(100)" in alarm.conclusion
    assert any(ev.path == "/proc/100/status" for ev in alarm.evidence)


def test_alarm_rejects_empty_evidence() -> None:
    with pytest.raises(ValueError):
        Alarm("a-1", 1.0, 1, "x", "memory_leak", "warning", 0.8, "c", (), ("s",))


# --- 3. 快照、报告格式化与目录穿越防护 ---

def test_snapshot_collects_cmdline_status_cgroup_and_blocks_traversal(tmp_path: Path) -> None:
    proc_root = tmp_path / "proc"
    cg_root = tmp_path / "cgroup"
    (proc_root / "42").mkdir(parents=True)
    (proc_root / "42/stat").write_text("42 (demo) S 1 0 0 0 0 0 0 0 0 0 1 2 0 0 0 0 0 0 800 0")
    (proc_root / "42/cmdline").write_bytes(b"python3\x00app.py\x00--port=8000\x00")
    (proc_root / "42/status").write_text("Name:\tdemo\nThreads:\t4\nVmRSS:\t2048 kB\nVmSwap:\t128 kB\n")
    (proc_root / "42/cgroup").write_text("0::/oscope.slice\n")
    (cg_root / "oscope.slice").mkdir(parents=True)
    (cg_root / "oscope.slice/pids.max").write_text("64\n")
    (cg_root / "oscope.slice/memory.events").write_text("high 0\nmax 1\n")

    p1 = make_proc(1.0, pid=1, comm="init", ppid=0, ticks=1)
    p42 = make_proc(1.0, pid=42, comm="demo", ppid=1, ticks=800,
                    details=Details(anon_kib=1024, fd=FdStat(5, 1, 2, 0, 2, 0)))
    snap = snapshot((p1, p42), 42, proc_root, cg_root)
    assert snap["cmdline"] == "python3 app.py --port=8000"
    assert snap["status"] == {"Threads": 4, "VmSwap": 128}
    assert [a["pid"] for a in snap["ancestry"]] == [42, 1]
    assert snap["cgroup"]["fields"]["pids.max"] == "64"
    assert "max 1" in snap["cgroup"]["fields"]["memory.events"]

    # 目录穿越路径必须被拒绝
    (proc_root / "42/cgroup").write_text("0::/../../etc\n")
    blocked = snapshot((p1, p42), 42, proc_root, cg_root)
    assert blocked["cgroup"] is None


def test_report_formatting_and_markdown() -> None:
    assert format_value(71.4285714, "%") == "71.43 %"
    assert "61.8 MiB" in format_value(64_806_912, "B")
    md = markdown({
        "name": "mem_leak", "status": "finished", "cgroup": "/lab.scope", "pid": 123,
        "elapsed_s": 30.2, "delay_s": 25.1,
        "alarm": {
            "conclusion": "检测到匿名页增长",
            "evidence": [{"path": "/proc/123/smaps_rollup", "field": "Anonymous",
                          "value": 64_806_912, "unit": "B", "window_s": 25.0}],
            "suggest": ["检查堆分配"],
            "verify_cmd": "grep Anonymous /proc/123/smaps_rollup",
        },
    })
    assert "61.8 MiB" in md
    assert "grep Anonymous /proc/123/smaps_rollup" in md


# --- 4. 信号持久化、API 进程下钻、实验安全校验与真实录制回放 ---

def test_signals_persisted_and_api_process_detail_and_filter(tmp_path: Path) -> None:
    cfg = replace(DEFAULT, baseline_points=5, consecutive=3)
    store = Store(tmp_path / "oscope.sqlite", cfg)
    runtime = Runtime(store, cfg, mode="replay")
    for i in range(12):
        cpu = 10.0 + (0.1 if i % 2 else -0.1) if i < 6 else 65.0
        b = Batch(make_sample(float(i), cpu=cpu), (
            make_proc(float(i), pid=42, comm="python3", cpu_pct=cpu,
                      details=Details(anon_kib=2048, fd=FdStat(8, 2, 2, 0, 4, 0))),
            make_proc(float(i), pid=99, comm="nginx", cpu_pct=2.0),
        ))
        runtime.ingest(b)

    with TestClient(create_app(runtime), base_url="http://127.0.0.1") as client:
        sigs = client.get("/api/signals").json()["data"]
        assert any(s["algorithm"] in ("EWMA", "CUSUM") for s in sigs)
        filtered = client.get("/api/processes?q=ngin").json()["data"]
        assert len(filtered) == 1 and filtered[0]["pid"] == 99
        detail = client.get("/api/processes/42").json()["data"]
        assert detail["pid"] == 42
        assert detail["details"]["anon_kib"] == 2048
        assert client.get("/api/processes/99999").status_code == 404
        assert client.get("/api/processes/0").status_code == 422
        assert client.get("/api/labs").json()["data"] == []
        # 检查安全头
        resp = client.get("/api/health")
        assert "default-src 'self'" in resp.headers["content-security-policy"]
        assert resp.headers["x-content-type-options"] == "nosniff"
        # 检查一键导出诊断快照报告
        exported = client.get("/api/export").json()["data"]
        assert exported["filename"].endswith(".md")
        assert "# OScope 系统诊断快照报告" in exported["markdown"]
        assert "python3" in exported["markdown"]


def test_lab_worker_rejects_invalid_params_and_missing_scope(tmp_path: Path) -> None:
    with pytest.raises(LabError):
        worker("unknown_lab", "oscope-lab-1.scope", tmp_path, 10)
    with pytest.raises(LabError):
        worker("mem_leak", "oscope-lab-1.scope", tmp_path, 999)
    with pytest.raises(LabError):
        worker("fd_leak", "nonexistent-scope.scope", tmp_path, 10)


def test_replay_demo_recordings_produce_real_evidence(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1] / "demo"
    for filename, expected_type in (("mem_leak.jsonl", "memory_leak"), ("fork_bomb.jsonl", "pids_limit")):
        demo_file = root / filename
        assert demo_file.is_file()
        store = Store(tmp_path / f"{expected_type}.sqlite", DEFAULT)
        runtime = Runtime(store, DEFAULT, mode="replay")
        alarms = []
        with demo_file.open(encoding="utf-8") as stream:
            for b, obs in recordings(stream):
                alarms.extend(runtime.ingest(b, obs))
        store.close()
        assert any(a.type == expected_type and a.evidence for a in alarms), (filename, alarms)


def test_benchmark_scripts_are_deterministic_and_aligned() -> None:
    from scripts.bench_detectors import compare as compare_detectors
    from scripts.bench_diagnosis import run_suite, summarize

    det_rows = compare_detectors(trials=20, seed=20261203)
    # 同一场景下，全部 5 个检测器的负样本分母必须完全一致
    for scenario in ("spike", "normal"):
        denoms = {r["negative_points"] for r in det_rows if r["scenario"] == scenario}
        assert len(denoms) == 1
    detectors = {r["detector"] for r in det_rows}
    assert {"threshold", "ewma", "classic_cusum", "cusum", "hybrid"} <= detectors

    diag_rows = run_suite(repeats=5, seed=20261204)
    stats = summarize(diag_rows)
    assert stats["total"] == 25
    assert stats["positive_correct"] == stats["positive_total"] == 10
    assert stats["negative_false_positives"] == 0
