"""不可变采样数据。"""
from dataclasses import dataclass

@dataclass(frozen=True)
class ProcSample:
    pid: int
    comm: str
    state: str
    ppid: int
    start_ticks: int
    cpu_ticks: int
    rss_kib: int | None = None
    on_cpu_ns: int | None = None
    run_delay_ns: int | None = None

@dataclass(frozen=True)
class Pressure:
    avg10: float
    avg60: float
    avg300: float
    total: int
