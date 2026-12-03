"""解析 PSI 数据；保留缺失行。"""
import math
from .model import Pressure

def parse_pressure(raw: str) -> dict[str, Pressure]:
    result: dict[str, Pressure] = {}
    for line in raw.splitlines():
        name, _, pairs = line.strip().partition(" ")
        if name not in {"some", "full"}:
            continue
        values = dict(piece.split("=", 1) for piece in pairs.split() if "=" in piece)
        try:
            averages = tuple(float(values[k]) for k in ("avg10", "avg60", "avg300"))
            total = int(values["total"])
            if all(math.isfinite(x) and 0 <= x <= 100 for x in averages) and total >= 0:
                result[name] = Pressure(averages[0], averages[1], averages[2], total)
        except (KeyError, ValueError):
            continue
    return result
