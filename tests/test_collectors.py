"""用合成 procfs 内容测试解析、内核线程跳过与降级。"""
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from oscope.collector.cgroup import controllers, current_group
from oscope.collector.procfs import (
    collect, parse_rss, parse_schedstat, parse_stat, parse_status_extra,
    read_cmdline, utilization,
)
from oscope.collector.psi import parse_pressure
from oscope.collector.system import (
    detect_capabilities, is_kernel_thread, load_averages, parse_numbers,
)

STAT = "42 (a ) name) S 1 0 0 0 0 0 0 0 0 0 10 20 0 0 0 0 0 0 800 0"
KTHREAD_STAT = "99 (kworker/0:1) I 2 0 0 0 0 0 0 0 0 0 1 2 0 0 0 0 0 0 100 0"


class CollectorTests(unittest.TestCase):
    def test_stat_abi(self) -> None:
        sample = parse_stat(STAT)
        self.assertEqual((sample.pid, sample.comm, sample.state, sample.ppid, sample.cpu_ticks, sample.start_ticks),
                         (42, "a ) name", "S", 1, 30, 800))
        # 验证第 24 列 RSS 页数直接换算为 KiB（免读 /proc/PID/status）
        full_stat = STAT + " 256"
        self.assertEqual(parse_stat(full_stat, page_kib=4).rss_kib, 1024)
        self.assertIsNone(parse_stat(STAT + " 0", page_kib=4).rss_kib)

    def test_invalid_stat(self) -> None:
        with self.assertRaises(ValueError):
            parse_stat("5 (broken) S")

    def test_rss(self) -> None:
        self.assertEqual(parse_rss("Name: x\nVmRSS: 443 kB\n"), 443)
        self.assertEqual(parse_rss("VmRSS:\t 1200 kB"), 1200)
        self.assertIsNone(parse_rss("VmRSS: 4 MB"))
        self.assertIsNone(parse_rss("Name: kworker\nState: I\n"))

    def test_status_extra(self) -> None:
        raw = "Name:\tpy\nThreads:\t8\nVmRSS:\t1024 kB\nVmSwap:\t256 kB\n"
        self.assertEqual(parse_status_extra(raw), {"Threads": 8, "VmSwap": 256})
        self.assertEqual(parse_status_extra("Name:\tkworker\n"), {})

    def test_read_cmdline_sanitizes_and_truncates(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            proc = Path(root)
            (proc / "42").mkdir()
            (proc / "42/cmdline").write_bytes(b"python3\x00-m\x00oscope\x00\x01run\x00")
            self.assertEqual(read_cmdline(proc, 42), "python3 -m oscope  run")
            long_cmd = b"a" * 300
            (proc / "42/cmdline").write_bytes(long_cmd)
            text = read_cmdline(proc, 42, limit=20)
            self.assertEqual(text, "a" * 20 + "…")
            (proc / "42/cmdline").write_bytes(b"")
            self.assertIsNone(read_cmdline(proc, 42))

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

    def test_collect_fake_tree_and_kthread_detection(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            proc = Path(root)
            (proc / "42").mkdir()
            (proc / "42/stat").write_text(STAT)
            (proc / "99").mkdir()
            (proc / "99/stat").write_text(KTHREAD_STAT)
            (proc / "43").mkdir()
            result = collect(proc)
            self.assertEqual(sorted(result), [42, 99])
            self.assertIsNone(result[42].rss_kib)
            self.assertFalse(is_kernel_thread(result[42]))
            self.assertTrue(is_kernel_thread(result[99]))

    def test_load_averages_and_parse_numbers(self) -> None:
        self.assertEqual(load_averages("0.50 1.25 2.00 1/200 123"), (0.5, 1.25, 2.0))
        self.assertEqual(load_averages("nan 0 0"), (None, None, None))
        parsed = parse_numbers("MemTotal: 16384 kB\nBad: x kB\nRead: 100\n", "kB")
        self.assertEqual(parsed, {"MemTotal": 16384})

    def test_detect_capabilities_degraded(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            caps = detect_capabilities(base / "proc", base / "cg")
            self.assertFalse(caps["cgroup_v2"])
            self.assertFalse(caps["schedstat"])
            self.assertEqual(caps["psi"], {"cpu": False, "memory": False, "io": False})


if __name__ == "__main__":
    unittest.main()
