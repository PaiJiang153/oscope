"""验证证据、时间窗、回放、归档及 API 契约。"""
from dataclasses import asdict, replace
from pathlib import Path

from fastapi.testclient import TestClient

from oscope.api.app import create_app
from oscope.collector.model import ProcSample
from oscope.collector.system import Batch, Details, FdStat, Process, Sample, system_cpu
from oscope.config import DEFAULT
from oscope.detector.engine import Engine
from oscope.detector.rules import Context, fd_leak, io_wait, mem_pressure
from oscope.runtime import Runtime, batches, write_batch
from oscope.store.db import Store


def batch(ts: float, anon: int = 1000, ticks: int = 10) -> Batch:
    process = Process(ts, ProcSample(42, "example", "S", 1, ticks, 10), details=Details(anon))
    return Batch(Sample(ts, 1800000000 + ts, cpu_pct=4, mem_avail_kib=8000,
                        cached_kib=100, psi_io10=0.1), (process,))


def test_memory_evidence_and_cooldown() -> None:
    engine = Engine(DEFAULT)
    output = []
    for ts in range(0, 661, 5):
        output.extend(engine.evaluate(batch(ts, 1000 + ts * 30)))
    alarm = output[0]
    assert alarm.type == "memory_leak"
    assert alarm.evidence[0].path == "/proc/42/smaps_rollup"
    assert alarm.evidence[0].value == 19000 * 1024
    assert alarm.evidence[0].window_s == 600
    assert len(output) == 2


def test_pid_reuse_and_missing_fields_do_not_create_leak() -> None:
    engine = Engine(DEFAULT)
    for ts in range(0, 661, 5):
        assert not engine.evaluate(batch(ts, ts * 40, ticks=10 if ts < 300 else 20))


def test_io_and_memory_pressure() -> None:
    first = batch(0).system
    last = replace(batch(14).system, psi_io10=40, psi_mem10=42, mem_avail_kib=1000)
    points = [replace(batch(ts).processes[0], raw=replace(batch(ts).processes[0].raw, state="D"))
              for ts in (12, 13, 14)]
    ctx = Context(last, first, DEFAULT)
    assert io_wait(points, ctx).type == "io_wait"
    assert mem_pressure([], ctx).evidence[1].start_value == 8000
    assert io_wait(points, Context(replace(last, psi_io10=None), first, DEFAULT)) is None


def test_fd_growth() -> None:
    points = []
    for ts, count in [(0, 3), (30, 4), (65, 6)]:
        row = batch(ts).processes[0]
        points.append(replace(row, details=Details(fd=FdStat(count, count, 0, 0, 0, 0))))
    alarm = fd_leak(points, Context(batch(65).system, None, DEFAULT))
    assert alarm.evidence[1].value == 6


def test_cpu_guest_is_not_double_counted() -> None:
    assert system_cpu((110, 0, 0, 100, 0), (100, 0, 0, 90, 0)) == 50
    assert system_cpu((90, 0, 0, 100, 0), (100, 0, 0, 90, 0)) is None


def test_wal_rollup_and_unique_sessions(tmp_path: Path) -> None:
    cfg = replace(DEFAULT, process_history_s=120)
    store = Store(tmp_path / "test.sqlite", cfg)
    store.record(batch(1), [])
    store.record(batch(2), [])
    store.record(batch(240), [])
    other = Store(store.path, cfg)
    other.record(batch(240), [])
    with store.connect() as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert conn.execute("SELECT observations FROM proc_minute").fetchone() == (2,)
        assert conn.execute("SELECT COUNT(*) FROM sample").fetchone() == (4,)


def test_api_replay_and_input_validation(tmp_path: Path) -> None:
    record = tmp_path / "test.jsonl"
    target = batch(2)
    with record.open("w", encoding="utf-8") as output:
        write_batch(output, target)
    with record.open(encoding="utf-8") as stream:
        assert [asdict(entry) for entry in batches(stream)] == [asdict(target)]
    runtime = Runtime(Store(tmp_path / "test.sqlite", DEFAULT), DEFAULT, mode="replay")
    runtime.ingest(target)
    with TestClient(create_app(runtime), base_url="http://127.0.0.1") as client:
        assert client.get("/").status_code == 200
        assert client.get("/assets/echarts.min.js").status_code == 200
        assert client.get("/api/health").json()["data"]["mode"] == "replay"
        assert client.get("/api/overview").json()["data"][0]["ts"] == 2
        assert client.get("/api/processes").json()["data"][0]["pid"] == 42
        assert client.get("/api/processes?sort=bad").json()["ok"] is False
        assert client.get("/api/alarms/unknown").status_code == 404
        assert client.post("/api/labs/mem_leak/start").status_code == 409
        assert client.get("/api/health", headers={"Host": "other.example"}).status_code == 403
