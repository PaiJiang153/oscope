"""将实时采集和离线回放接入同一检测与存储流程。"""
import json
import logging
import threading
import time
from collections.abc import Iterator
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, TextIO

from .attributor.evidence import Alarm
from .attributor.snapshot import snapshot
from .collector.model import ProcSample
from .collector.system import (
    Batch, Details, FdStat, Process, Sample, Sampler,
    detect_capabilities, read_details,
)
from .config import Settings
from .detector.engine import Engine, LabObservation
from .labs.runner import Labs
from .store.db import Store

LOG = logging.getLogger(__name__)


def write_batch(stream: TextIO, batch: Batch, lab: LabObservation | None = None) -> None:
    data = {"version": 1, **asdict(batch)}
    if lab is not None:
        data["lab"] = asdict(lab)
    stream.write(json.dumps(data, ensure_ascii=False, allow_nan=False) + "\n")
    stream.flush()


def recordings(stream: TextIO) -> Iterator[tuple[Batch, LabObservation | None]]:
    previous = float("-inf")
    for number, line in enumerate(stream, 1):
        if not line.strip():
            continue
        try:
            data = json.loads(line, parse_constant=lambda token: None)
            if data["version"] != 1:
                raise ValueError("不支持的回放版本")
            system = Sample(**data["system"])
            if not previous < system.ts < float("inf") or not 0 <= system.wall < float("inf"):
                raise ValueError("时间戳无效或未严格递增")
            processes = []
            seen = set()
            for obj in data["processes"]:
                raw = ProcSample(**obj.pop("raw"))
                details = obj.pop("details", None)
                if details is not None:
                    fd = details.pop("fd", None)
                    details = Details(**details, fd=FdStat(**fd) if fd is not None else None)
                process = Process(**obj, raw=raw, details=details)
                if process.ts != system.ts or raw.pid in seen:
                    raise ValueError("进程样本时间或 PID 无效")
                seen.add(raw.pid)
                processes.append(process)
            previous = system.ts
            record = data.get("lab")
            lab = None
            if record is not None:
                from .attributor.evidence import Evidence

                pid, ticks = record["identity"]
                pressure = Evidence(**record["pressure"]) if record.get("pressure") else None
                lab = LabObservation(record["name"], (pid, ticks), pressure,
                                     tuple(Evidence(**item) for item in record["pids"]))
            yield Batch(system, tuple(processes), data.get("collect_s", 0),
                        data.get("self_cpu_pct"), data.get("self_rss_kib")), lab
        except (KeyError, AttributeError, ValueError, TypeError) as exc:
            raise ValueError(f"回放第 {number} 行无效：{exc}") from exc


def batches(stream: TextIO) -> Iterator[Batch]:
    for batch, _ in recordings(stream):
        yield batch


class Runtime:
    def __init__(self, store: Store, settings: Settings, proc: Path = Path("/proc"),
                 cgroup: Path = Path("/sys/fs/cgroup"), lab_dir: Path | None = None,
                 mode: str = "live") -> None:
        self.store = store
        self.settings = settings
        self.proc = proc
        self.cgroup = cgroup
        self.sampler = Sampler(proc, settings)
        self.engine = Engine(settings)
        self.labs = Labs(store, lab_dir)
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.batch: Batch | None = None
        self.latest_fd: dict[tuple[int, int], int] = {}
        self.latest_details: dict[tuple[int, int], Details] = {}
        self.mode = mode
        self.interval = settings.interval
        self.signals: list[dict[str, str | float]] = []
        self.ingest_ms: float | None = None
        self.last_tick: float | None = None
        self.error: str | None = None
        self.capabilities: dict[str, Any] = (
            detect_capabilities(proc, cgroup) if mode == "live"
            else {"os": "离线回放模式", "kernel": "replay", "psi": {}, "cgroup_v2": False,
                  "controllers": [], "schedstat": False}
        )

    def ingest(self, batch: Batch, observation: LabObservation | None = None) -> list[Alarm]:
        started = time.monotonic()
        alarms = self.engine.evaluate(batch, observation)
        if self.mode == "replay":
            alarms = [replace(alarm, scope="replay") for alarm in alarms]
        elif self.mode == "live":
            alarms = [replace(alarm, snapshot=snapshot(batch.processes, alarm.pid, self.proc, self.cgroup))
                      if alarm.pid is not None else alarm for alarm in alarms]
        signals = list(self.engine.signals)
        self.store.record(batch, alarms, signals)
        self.labs.correlate(alarms)
        ingest_ms = (time.monotonic() - started) * 1000
        with self.lock:
            fd: dict[tuple[int, int], int] = {}
            details_cache: dict[tuple[int, int], Details] = {}
            for item in batch.processes:
                if item.details is not None:
                    details_cache[item.identity] = item.details
                    if item.details.fd is not None:
                        fd[item.identity] = item.details.fd.total
                else:
                    if item.identity in self.latest_fd:
                        fd[item.identity] = self.latest_fd[item.identity]
                    if item.identity in self.latest_details:
                        details_cache[item.identity] = self.latest_details[item.identity]
            self.latest_fd = fd
            self.latest_details = details_cache
            self.batch = batch
            self.signals = signals
            self.ingest_ms = ingest_ms
            self.last_tick = time.monotonic()
            self.error = None
        return alarms

    def run(self, record: TextIO | None = None) -> None:
        degraded = False
        while not self.stop.is_set():
            start = time.monotonic()
            try:
                observation = self.labs.observe()
                priority = frozenset((observation.identity,)) if observation else frozenset()
                batch = self.sampler.sample(priority)
                self.ingest(batch, observation)
                if record is not None:
                    write_batch(record, batch, observation)
                slow = len(batch.processes) > self.settings.large_process_count
                if slow != degraded:
                    LOG.info("进程数 %d，%s采样周期", len(batch.processes), "延长" if slow else "恢复")
                    degraded = slow
                with self.lock:
                    self.interval = max(self.settings.interval, self.settings.slow_interval) if slow else self.settings.interval
            except Exception:
                LOG.exception("采集周期失败")
                with self.lock:
                    self.error = "采集周期失败，请检查服务日志"
            self.stop.wait(max(0.0, self.interval - (time.monotonic() - start)))

    def health(self) -> dict[str, Any]:
        with self.lock:
            batch = self.batch
            age = time.monotonic() - self.last_tick if self.last_tick is not None else None
            sampling = self.mode == "live" and age is not None and age <= self.interval * 3 and not self.error
            ingest_ms = self.ingest_ms
            recent = list(self.signals)
        persisted = self.store.signals(60)
        return {
            "mode": self.mode, "sampling": sampling, "interval_s": self.interval,
            "process_count": len(batch.processes) if batch else 0,
            "collect_ms": round(batch.collect_s * 1000, 2) if batch else None,
            "ingest_ms": round(ingest_ms, 2) if ingest_ms is not None else None,
            "self_cpu_pct": batch.self_cpu_pct if batch else None,
            "self_rss_kib": batch.self_rss_kib if batch else None,
            "sample_wall": batch.system.wall if batch else None, "error": self.error,
            "signals": persisted[-6:] if persisted else recent,
            "capabilities": self.capabilities,
        }

    def processes(self, sort: str, limit: int, query: str = "") -> list[dict[str, Any]]:
        with self.lock:
            processes = self.batch.processes if self.batch else ()
            fd = self.latest_fd
            details = self.latest_details
        if query:
            needle = query.strip().lower()
            processes = tuple(
                item for item in processes
                if needle in item.raw.comm.lower() or needle == str(item.raw.pid)
            )
        values = {"cpu": lambda x: x.cpu_pct, "rss": lambda x: x.raw.rss_kib,
                  "delay": lambda x: x.run_delay_pct, "fd": lambda x: fd.get(x.identity)}
        key = values[sort]
        ranked = sorted(processes, key=lambda item: (key(item) is None, -(key(item) or 0), item.raw.pid))
        return [{
            "pid": item.raw.pid, "ppid": item.raw.ppid, "comm": item.raw.comm,
            "state": item.raw.state, "start_ticks": item.raw.start_ticks,
            "cpu_pct": item.cpu_pct, "rss_kib": item.raw.rss_kib,
            "anon_kib": details[item.identity].anon_kib if item.identity in details else None,
            "run_delay_pct": item.run_delay_pct,
            "fd_count": fd.get(item.identity),
        } for item in ranked[:limit]]

    def process_detail(self, pid: int) -> dict[str, Any] | None:
        with self.lock:
            processes = self.batch.processes if self.batch else ()
            cached_details = self.latest_details
        target = next((item for item in processes if item.raw.pid == pid), None)
        if target is None:
            return None
        details = target.details or cached_details.get(target.identity)
        snap: dict[str, Any] = {}
        if self.mode == "live":
            live_details = read_details(self.proc, target.raw)
            if live_details is not None:
                details = live_details
                target = replace(target, details=live_details)
            snap = snapshot(processes, pid, self.proc, self.cgroup)
        return {
            "pid": target.raw.pid,
            "ppid": target.raw.ppid,
            "comm": target.raw.comm,
            "state": target.raw.state,
            "start_ticks": target.raw.start_ticks,
            "cpu_pct": target.cpu_pct,
            "cpu_source": target.cpu_source,
            "run_delay_pct": target.run_delay_pct,
            "rss_kib": target.raw.rss_kib,
            "details": asdict(details) if details else None,
            "snapshot": snap,
        }
