"""验证引擎仲裁与内存清理、存储恢复与回放强校验、实验负载资源自清理。"""
import io
import json
import os
from dataclasses import replace
from pathlib import Path

import pytest

from oscope.collector.model import ProcSample
from oscope.collector.system import Batch, Details, FdStat, Process, Sample
from oscope.config import DEFAULT
from oscope.detector.engine import Engine, LabObservation
from oscope.labs.fd_leak import run as run_fd_leak
from oscope.labs.mem_leak import run as run_mem_leak
from oscope.runtime import recordings
from oscope.store.db import Store


def _sample(ts: float, psi_io: float = 0.0, psi_mem: float = 0.0, mem_avail: int = 100_000) -> Sample:
    return Sample(ts, 1800000000.0 + ts, cpu_pct=12.0, mem_total_kib=512_000,
                  mem_avail_kib=mem_avail, cached_kib=10_000,
                  psi_cpu10=1.0, psi_mem10=psi_mem, psi_io10=psi_io)


def _proc(ts: float, pid: int = 77, state: str = "S", cpu: float = 15.0,
          delay: float = 5.0, details: Details | None = None) -> Process:
    return Process(ts, ProcSample(pid, "svc", state, 1, 500, 100, rss_kib=4096),
                   cpu_pct=cpu, run_delay_pct=delay, elapsed_s=1.0,
                   details=details, cpu_source="schedstat")


def test_engine_arbitration_prefers_higher_confidence_and_cleans_dead_procs() -> None:
    engine = Engine(DEFAULT)
    # 构造同时满足 cpu_starvation (conf=0.85) 与 io_wait (conf=0.78) 的进程样本
    for ts in (1.0, 2.0, 3.0):
        b = Batch(_sample(ts, psi_io=40.0), (_proc(ts, pid=77, state="D", cpu=12.0, delay=55.0),))
        alarms = engine.evaluate(b)
    assert len(alarms) == 1
    assert alarms[0].type == "cpu_starvation"

    # 进程 77 退出后，引擎必须回收其 history 和 details 避免内存泄漏
    engine.evaluate(Batch(_sample(4.0), ()))
    assert (77, 500) not in engine.history
    assert (77, 500) not in engine.details


def test_engine_lab_fd_leak_end_to_end() -> None:
    engine = Engine(DEFAULT)
    obs = LabObservation("fd_leak", (77, 500))
    emitted = []
    for ts in range(0, 20):
        fd = FdStat(4 + ts * 4, 0, ts * 4, 0, 4, 0)
        b = Batch(_sample(float(ts)), (_proc(float(ts), pid=77, details=Details(fd=fd)),))
        emitted.extend(engine.evaluate(b, obs))
    assert any(a.type == "fd_leak" and a.scope == "lab" for a in emitted)


def test_store_recover_labs_and_list_order(tmp_path: Path) -> None:
    store = Store(tmp_path / "oscope.sqlite", DEFAULT)
    store.save_lab({"id": "lab-1", "name": "mem_leak", "started": 100.0, "ended": 130.0, "status": "finished"})
    store.save_lab({"id": "lab-2", "name": "fd_leak", "started": 200.0, "status": "running"})
    store.recover_labs()
    recovered = store.lab("lab-2")
    assert recovered is not None
    assert recovered["status"] == "interrupted"
    assert recovered["ended"] is not None
    history = store.labs(limit=10)
    assert [item["id"] for item in history] == ["lab-2", "lab-1"]
    store.close()
    # close 后再次查询自动重连不报错
    assert len(store.labs(limit=10)) == 2
    store.close()


def test_recordings_rejects_bad_version_non_monotonic_and_duplicate_pid() -> None:
    bad_ver = io.StringIO(json.dumps({"version": 2, "system": {}, "processes": []}) + "\n")
    with pytest.raises(ValueError, match="不支持的回放版本"):
        list(recordings(bad_ver))

    base = {
        "version": 1,
        "system": {"ts": 10.0, "wall": 1800000010.0},
        "processes": [],
    }
    non_mono = io.StringIO(json.dumps(base) + "\n" + json.dumps(base) + "\n")
    with pytest.raises(ValueError, match="时间戳无效"):
        list(recordings(non_mono))

    dup_pid = {
        "version": 1,
        "system": {"ts": 10.0, "wall": 1800000010.0},
        "processes": [
            {"ts": 10.0, "raw": {"pid": 5, "comm": "a", "state": "S", "ppid": 1, "start_ticks": 1, "cpu_ticks": 1}},
            {"ts": 10.0, "raw": {"pid": 5, "comm": "b", "state": "S", "ppid": 1, "start_ticks": 2, "cpu_ticks": 1}},
        ],
    }
    with pytest.raises(ValueError, match="进程样本时间或 PID 无效"):
        list(recordings(io.StringIO(json.dumps(dup_pid) + "\n")))


def test_lab_workloads_clean_up_resources() -> None:
    before = len(os.listdir("/proc/self/fd"))
    run_fd_leak(1)
    after = len(os.listdir("/proc/self/fd"))
    assert after <= before + 1
    run_mem_leak(1)
