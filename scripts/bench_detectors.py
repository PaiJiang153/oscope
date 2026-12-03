"""固定种子的检测器对比。注入序列仅用于算法测试。"""
import argparse
import csv
import random
from collections.abc import Callable
from pathlib import Path
from statistics import median

from oscope.config import DEFAULT
from oscope.detector.cusum import CUSUM
from oscope.detector.ewma import EWMA


def sequences(seed: int, trials: int, scenario: str) -> list[list[float]]:
    rng = random.Random(seed)
    start = 80
    output = []
    for _ in range(trials):
        values = [rng.gauss(10, 0.45) for _ in range(140)]
        for index in range(start, len(values)):
            if scenario == "step":
                values[index] += 4
            elif scenario == "drift":
                values[index] += 0.035 * (index - start + 1)
        output.append(values)
    return output


def threshold() -> Callable[[float], bool]:
    return lambda value: value > 12.0


def compare(trials: int, seed: int) -> list[dict[str, str | int | float]]:
    factories = {"threshold": threshold, "ewma": lambda: EWMA(DEFAULT).update,
                 "cusum": lambda: CUSUM(DEFAULT).update}
    output = []
    for scenario in ("step", "drift", "normal"):
        inputs = sequences(seed, trials, scenario)
        for name, create in factories.items():
            delays = []
            false_alarms = negatives = 0
            for values in inputs:
                update = create()
                first = None
                for index, value in enumerate(values):
                    triggered = update(value)
                    fault = index >= 80 and scenario != "normal"
                    if fault and triggered and first is None:
                        first = index - 80
                    if not fault and index >= DEFAULT.baseline_points:
                        negatives += 1
                        false_alarms += int(triggered)
                if first is not None:
                    delays.append(first)
            output.append({"scenario": scenario, "detector": name, "trials": trials,
                           "recall": round(len(delays) / trials, 4) if scenario != "normal" else "",
                           "false_alarms": false_alarms, "negative_points": negatives,
                           "false_positive_rate": round(false_alarms / negatives, 6),
                           "median_delay_s": median(delays) if delays else "",
                           "root_cause": "no"})
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trials", type=int, default=100)
    parser.add_argument("--seed", type=int, default=20261203)
    parser.add_argument("--output", type=Path, default=Path("results/detectors.csv"))
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("trials 必须为正数")
    rows = compare(args.trials, args.seed)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with args.output.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(args.output)


if __name__ == "__main__":
    main()
