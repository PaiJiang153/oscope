"""使用稳健 MAD 尺度检测相对 EWMA 基线的连续偏离。"""
from collections import deque
from statistics import median

from ..config import Settings


class EWMA:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.values: deque[float] = deque(maxlen=settings.baseline_points)
        self.level: float | None = None
        self.streak = 0
        self.direction = 0

    def update(self, value: float) -> bool:
        cfg = self.settings
        if self.level is not None and len(self.values) == cfg.baseline_points:
            center = median(self.values)
            scale = max(cfg.mad_floor, 1.4826 * median(abs(x - center) for x in self.values))
            z = (value - self.level) / scale
            if abs(z) > cfg.robust_z:
                direction = 1 if z > 0 else -1
                self.streak = self.streak + 1 if direction == self.direction else 1
                self.direction = direction
                return self.streak == cfg.consecutive
        self.streak = 0
        self.values.append(value)
        self.level = value if self.level is None else self.level + cfg.ewma_alpha * (value - self.level)
        return False
