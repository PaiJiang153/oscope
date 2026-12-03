"""采样、保留和判据配置。"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    interval: float = 1.0
    detail_period: int = 5
    large_process_count: int = 2000
    slow_interval: float = 5.0
    collect_warning_s: float = 0.2
    process_history_s: int = 1800
    rollup_history_s: int = 7 * 86400
    overview_s: int = 300
    cooldown_s: int = 60
    short_window_s: int = 15
    memory_window_s: int = 600
    lab_memory_window_s: int = 25
    memory_slope_bpm: int = 1024 * 1024
    memory_max_drawdown: float = 0.15
    memory_min_non_decreasing: float = 0.6
    cache_fraction: float = 0.5
    fd_window_s: int = 60
    lab_fd_window_s: int = 15
    fd_slope_per_min: float = 1.0
    fd_kind_ratio: float = 0.7
    io_psi: float = 20.0
    io_d_fraction: float = 0.5
    io_min_states: int = 3
    io_write_bps: int = 4 * 1024 * 1024
    low_run_delay: float = 10.0
    cpu_wait: float = 30.0
    cpu_upper: float = 50.0
    cpu_starvation_min_samples: int = 3
    cpu_starvation_fraction: float = 0.6
    mem_psi: float = 30.0
    mem_pressure_min_drop_kib: int = 1024
    ewma_alpha: float = 0.3
    robust_z: float = 4.0
    consecutive: int = 3
    baseline_points: int = 45
    mad_floor: float = 0.2
    cusum_k: float = 0.75
    cusum_h: float = 6.0
    cusum_clip: float = 3.0


DEFAULT = Settings()
