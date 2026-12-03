"""证据和告警数据契约。"""
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from ..collector.system import Process, Sample


@dataclass(frozen=True)
class Evidence:
    path: str
    field: str
    value: float | int | str
    unit: str
    window_s: float
    start_value: float | int | None = None
    slope_per_min: float | None = None


@dataclass(frozen=True)
class Alarm:
    id: str
    ts: float
    pid: int | None
    comm: str | None
    type: str
    severity: str
    confidence: float
    conclusion: str
    evidence: tuple[Evidence, ...]
    suggest: tuple[str, ...]
    scope: str = "live"
    snapshot: dict[str, Any] | None = None
    verify_cmd: str = ""

    def __post_init__(self) -> None:
        if not self.evidence:
            raise ValueError("所有诊断均须提供证据")


def make_alarm(system: Sample, kind: str, severity: str, confidence: float, conclusion: str,
               evidence: tuple[Evidence, ...], suggest: tuple[str, ...],
               process: Process | None = None, scope: str = "live",
               verify_cmd: str = "") -> Alarm:
    return Alarm("a-" + uuid4().hex[:16], system.wall, process.raw.pid if process else None,
                 process.raw.comm if process else None, kind, severity, confidence,
                 conclusion, evidence, suggest, scope, verify_cmd=verify_cmd)
