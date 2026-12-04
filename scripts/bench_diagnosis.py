"""25 次正负例受控诊断评测：验证真假慢任务区分、负例零误报与正例首检延迟。"""
import argparse
import csv
import random
from pathlib import Path
from statistics import median

from oscope.collector.model import ProcSample
from oscope.collector.system import Batch, Details, Process, Sample
from oscope.config import DEFAULT
from oscope.detector.engine import Engine, LabObservation

SCENARIOS = (
    ("idle", "none", False),
    ("normal_compute", "none", False),
    ("normal_mem_burst", "none", True),
    ("cpu_starvation", "cpu_starvation", False),
    ("memory_leak_lab", "memory_leak", True),
)


def _run_trial(scenario: str, expected: str, use_lab_window: bool,
               trial_no: int, seed: int) -> dict[str, str | int | float]:
    rng = random.Random(seed)
    engine = Engine(DEFAULT)
    pid = 3000 + trial_no
    ticks = 1000 + trial_no * 17
    trigger_ts = 5.0
    duration_s = 36
    obs = LabObservation(scenario, (pid, ticks)) if use_lab_window else None

    first_alarm = None
    first_ts = None
    anon_kib = 12_000

    for sec in range(duration_s):
        ts = float(sec)
        wall = 1800000000.0 + ts
        cpu_pct = 3.0 + rng.uniform(-0.5, 0.8)
        delay_pct = 0.4 + rng.uniform(0.0, 0.6)
        state = "S"

        if sec >= trigger_ts:
            if scenario == "normal_compute":
                # 正常高计算（真算力慢任务）：高 on-CPU，极低调度排队等待
                cpu_pct = rng.uniform(82.0, 96.0)
                delay_pct = rng.uniform(0.5, 4.0)
                state = "R"
            elif scenario == "normal_mem_burst":
                # 正常内存分配后回落（大回撤 > 15%）：不应误判为泄漏
                offset = sec - int(trigger_ts)
                if offset < 12:
                    anon_kib = 12_000 + offset * 2500
                elif offset < 22:
                    anon_kib = 42_000 - (offset - 11) * 2000
                else:
                    anon_kib = 22_000 + rng.randint(-200, 200)
            elif scenario == "cpu_starvation":
                # 受控 CPU 争抢（排队慢任务）：高 run_delay，低 on-CPU
                cpu_pct = rng.uniform(9.0, 22.0)
                delay_pct = rng.uniform(52.0, 84.0)
                state = "R"
            elif scenario == "memory_leak_lab":
                # 持续匿名页增长（叠加少量 <=6% GC 锯齿回撤）
                step = sec - int(trigger_ts) + 1
                jitter = -1200 if step % 6 == 0 else rng.randint(0, 300)
                anon_kib = 12_000 + step * 2100 + jitter

        raw = ProcSample(pid, f"task_{scenario[:8]}", state, 1, ticks, 100 + sec * 5, rss_kib=anon_kib + 4096)
        proc = Process(ts, raw, cpu_pct=cpu_pct, run_delay_pct=delay_pct, elapsed_s=1.0,
                       details=Details(anon_kib=anon_kib), cpu_source="schedstat")
        sys_sample = Sample(ts, wall, cpu_pct=max(2.0, min(99.0, cpu_pct)),
                            mem_total_kib=4_000_000, mem_avail_kib=2_800_000,
                            cached_kib=260_000, psi_cpu10=1.0, psi_mem10=0.0, psi_io10=0.0)
        alarms = engine.evaluate(Batch(sys_sample, (proc,)), obs)
        if alarms and first_alarm is None:
            first_alarm = alarms[0]
            first_ts = ts

    predicted = first_alarm.type if first_alarm else "none"
    delay_s = round(first_ts - trigger_ts, 2) if (first_ts is not None and expected != "none") else ""
    if expected == "none":
        outcome = "TN" if predicted == "none" else "FP"
    else:
        outcome = "TP" if predicted == expected else "FN"

    return {
        "trial_id": f"T{trial_no:02d}",
        "scenario": scenario,
        "window_mode": "lab_25s" if scenario == "memory_leak_lab" else "default",
        "expected_label": expected,
        "pid": pid,
        "trigger_ts": trigger_ts,
        "predicted_label": predicted,
        "outcome": outcome,
        "delay_s": delay_s,
        "evidence_path": first_alarm.evidence[0].path if first_alarm else "",
        "verify_cmd": first_alarm.verify_cmd if first_alarm else "",
    }


def run_suite(repeats: int = 5, seed: int = 20261204) -> list[dict[str, str | int | float]]:
    rows = []
    trial_no = 0
    for scenario, expected, use_lab_window in SCENARIOS:
        for rep in range(repeats):
            trial_no += 1
            rows.append(_run_trial(scenario, expected, use_lab_window, trial_no, seed + trial_no * 31))
    return rows


def summarize(rows: list[dict[str, str | int | float]]) -> dict[str, int | float]:
    tp = sum(r["outcome"] == "TP" for r in rows)
    tn = sum(r["outcome"] == "TN" for r in rows)
    fp = sum(r["outcome"] == "FP" for r in rows)
    fn = sum(r["outcome"] == "FN" for r in rows)
    cpu_delays = [float(r["delay_s"]) for r in rows if r["scenario"] == "cpu_starvation" and r["delay_s"] != ""]
    mem_delays = [float(r["delay_s"]) for r in rows if r["scenario"] == "memory_leak_lab" and r["delay_s"] != ""]
    return {
        "total": len(rows),
        "positive_total": tp + fn,
        "positive_correct": tp,
        "negative_total": tn + fp,
        "negative_false_positives": fp,
        "cpu_starvation_median_delay_s": round(median(cpu_delays), 2) if cpu_delays else 0.0,
        "memory_leak_lab_median_delay_s": round(median(mem_delays), 2) if mem_delays else 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--seed", type=int, default=20261204)
    parser.add_argument("--output", type=Path, default=Path("results/diagnosis-25trials.csv"))
    args = parser.parse_args()
    rows = run_suite(args.repeats, args.seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    stats = summarize(rows)
    print(f"Saved {args.output}: total={stats['total']} TP={stats['positive_correct']}/{stats['positive_total']} "
          f"FP={stats['negative_false_positives']}/{stats['negative_total']} "
          f"cpu_median={stats['cpu_starvation_median_delay_s']}s mem_lab_median={stats['memory_leak_lab_median_delay_s']}s")


if __name__ == "__main__":
    main()
