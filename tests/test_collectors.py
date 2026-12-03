"""用合成 procfs 内容测试解析和降级。"""
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from oscope.collector.cgroup import controllers, current_group
from oscope.collector.procfs import collect, parse_rss, parse_schedstat, parse_stat, utilization
from oscope.collector.psi import parse_pressure

STAT = "42 (a ) name) S 1 0 0 0 0 0 0 0 0 0 10 20 0 0 0 0 0 0 800 0"

class CollectorTests(unittest.TestCase):
    def test_stat_abi(self) -> None:
        sample = parse_stat(STAT)
        self.assertEqual((sample.pid, sample.comm, sample.state, sample.ppid, sample.cpu_ticks, sample.start_ticks),
                         (42, "a ) name", "S", 1, 30, 800))

    def test_invalid_stat(self) -> None:
        with self.assertRaises(ValueError):
            parse_stat("5 (broken) S")

    def test_rss(self) -> None:
        self.assertEqual(parse_rss("Name: x\nVmRSS: 443 kB"), 443)
        self.assertIsNone(parse_rss("VmRSS: 4 MB"))

    def test_schedstat(self) -> None:
        self.assertEqual(parse_schedstat("10 20 30"), (10, 20))
        self.assertIsNone(parse_schedstat("0 0 0"))

    def test_cpu_delay(self) -> None:
        old = replace(parse_stat(STAT), on_cpu_ns=0, run_delay_ns=0)
        new = replace(old, on_cpu_ns=400_000_000, run_delay_ns=150_000_000)
        self.assertEqual(utilization(new, old, 1_000_000_000, 100), (40, 15))
        self.assertEqual(utilization(replace(new, start_ticks=1000), old, 1_000_000_000, 100), (None, None))

    def test_ticks_fallback(self) -> None:
        old = parse_stat(STAT)
        self.assertEqual(utilization(replace(old, cpu_ticks=50), old, 1_000_000_000, 100), (20, None))
        self.assertEqual(utilization(replace(old, cpu_ticks=1), old, 1_000_000_000, 100), (None, None))

    def test_pressure(self) -> None:
        values = parse_pressure("some avg10=12.3 avg60=8 avg300=1 total=123\nfull avg10=nan avg60=0 avg300=0 total=0")
        self.assertEqual(values["some"].avg10, 12.3)
        self.assertNotIn("full", values)

    def test_cgroup(self) -> None:
        self.assertEqual(current_group("1:old:/x\n0::/user.slice"), "/user.slice")
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            self.assertIsNone(controllers(path))
            (path / "cgroup.controllers").write_text("cpu memory")
            self.assertEqual(controllers(path), ("cpu", "memory"))

    def test_collect_fake_tree(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            proc = Path(root)
            (proc / "42").mkdir()
            (proc / "42/stat").write_text(STAT)
            (proc / "43").mkdir()
            self.assertEqual(list(collect(proc)), [42])
            self.assertIsNone(collect(proc)[42].rss_kib)

if __name__ == "__main__":
    unittest.main()
