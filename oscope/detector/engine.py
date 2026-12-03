"""时间窗、异常提示、诊断优先级与去重。"""
from collections import deque
from dataclasses import dataclass

from ..attributor.evidence import Alarm, Evidence, make_alarm
from ..collector.system import Batch, Process, Sample
from ..config import Settings
from . import rules
from .cusum import CUSUM
from .ewma import EWMA


@dataclass(frozen=True)
class LabObservation:
    name: str
    identity: tuple[int, int]
    pressure: Evidence | None = None
    pids: tuple[Evidence, ...] = ()


class Engine:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.system: deque[Sample] = deque()
        self.history: dict[tuple[int, int], deque[Process]] = {}
        self.details: dict[tuple[int, int], deque[Process]] = {}
        self.last: dict[tuple[tuple[int, int] | None, str], float] = {}
        self.ewma = {key: EWMA(settings) for key in ("cpu_pct", "psi_cpu10", "psi_mem10", "psi_io10")}
        self.cusum = {key: CUSUM(settings) for key in self.ewma}
        self.signals: list[dict[str, str | float]] = []

    def evaluate(self, batch: Batch, lab: LabObservation | None = None) -> list[Alarm]:
        sample = batch.system
        cfg = self.settings
        ts = sample.ts
        long_window = max(cfg.memory_window_s, cfg.fd_window_s) + cfg.slow_interval * cfg.detail_period * 2
        self.system.append(sample)
        while len(self.system) > 1 and self.system[1].ts < ts - long_window:
            self.system.popleft()
        baseline = next((s for s in reversed(self.system) if s.ts <= ts - cfg.short_window_s), None)
        self.signals = []
        for field, detector in self.ewma.items():
            value = getattr(sample, field)
            if value is not None:
                for algorithm, state in (("EWMA", detector), ("CUSUM", self.cusum[field])):
                    if state.update(value):
                        self.signals.append({"algorithm": algorithm, "field": field,
                                             "value": round(value, 2), "ts": ts, "wall": sample.wall})
        alarms = []
        global_alarm = rules.mem_pressure(list(batch.processes), rules.Context(sample, baseline, cfg))
        if global_alarm:
            self._emit(alarms, global_alarm, None, ts)
        alive = set()
        for current in batch.processes:
            identity = current.identity
            alive.add(identity)
            history = self.history.setdefault(identity, deque())
            history.append(current)
            while history[0].ts < ts - cfg.short_window_s:
                history.popleft()
            lab_process = lab is not None and lab.identity == identity
            io_psi = lab.pressure if lab_process else None
            context = rules.Context(sample, baseline, cfg, lab_process, io_psi)
            pending = [rules.cpu_starvation(list(history), context)]
            if io_psi is not None or (sample.psi_io10 is not None and sample.psi_io10 > cfg.io_psi):
                pending.append(rules.io_wait(list(history), context))
            if current.details:
                details = self.details.setdefault(identity, deque())
                details.append(current)
                while len(details) > 1 and details[1].ts < ts - long_window:
                    details.popleft()
                seconds = cfg.lab_memory_window_s if lab_process else cfg.memory_window_s
                if details[0].ts <= ts - seconds:
                    memory_base = next((s for s in reversed(self.system) if s.ts <= ts - seconds), None)
                    memory_ctx = rules.Context(sample, memory_base, cfg, lab_process)
                    pending.append(rules.memory_leak(list(details), memory_ctx))
                fd_seconds = cfg.lab_fd_window_s if lab_process else cfg.fd_window_s
                if details[0].ts <= ts - fd_seconds:
                    pending.append(rules.fd_leak(list(details), context))
            if lab_process and lab.pids:
                pids_path = lab.pids[0].path
                pending.append(make_alarm(sample, "pids_limit", "warning", 0.99,
                                          "cgroup 的 pids.events.max 计数增加，任务创建触及本组上限。",
                                          lab.pids,
                                          ("读取本实验分组的 pids.events 和 pids.max。",
                                           "检查子进程派生速率与回收逻辑，防止任务数打满。"),
                                          current, "lab",
                                          verify_cmd=f"cat {pids_path}"))
            weights = {"critical": 2, "warning": 1}
            candidates = [alarm for alarm in pending if alarm is not None]
            if candidates:
                alarm = max(candidates, key=lambda item: (weights[item.severity], item.confidence))
                self._emit(alarms, alarm, identity, ts)
        for identity in self.history.keys() - alive:
            self.history.pop(identity)
            self.details.pop(identity, None)
        self.last = {key: when for key, when in self.last.items() if ts - when < cfg.cooldown_s}
        return alarms

    def _emit(self, alarms: list[Alarm], alarm: Alarm, identity: tuple[int, int] | None, ts: float) -> None:
        key = (identity, alarm.type)
        if ts - self.last.get(key, float("-inf")) >= self.settings.cooldown_s:
            self.last[key] = ts
            alarms.append(alarm)
