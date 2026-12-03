"""稳健基线上的双侧限幅（Winsorized）CUSUM，兼顾慢漂灵敏度与抗单点毛刺。"""
from statistics import median

from ..config import Settings


class CUSUM:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.values: list[float] = []
        self.center: float | None = None
        self.scale = settings.mad_floor
        self.up = 0.0
        self.down = 0.0

    def update(self, value: float) -> bool:
        cfg = self.settings
        if self.center is None:
            self.values.append(value)
            if len(self.values) == cfg.baseline_points:
                self.center = median(self.values)
                self.scale = max(cfg.mad_floor, 1.4826 * median(abs(v - self.center) for v in self.values))
            return False
        raw_dev = (value - self.center) / self.scale
        # 限幅单步残差，避免孤立野点单次击穿阈值 h，同时保持对持续缓漂的累加灵敏度。
        clip = cfg.cusum_clip
        deviation = max(-clip, min(clip, raw_dev))
        self.up = max(0.0, self.up + deviation - cfg.cusum_k)
        self.down = max(0.0, self.down - deviation - cfg.cusum_k)
        if max(self.up, self.down) > cfg.cusum_h:
            self.up = self.down = 0.0
            return True
        return False
