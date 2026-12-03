"""读取 Linux procfs；路径支持注入，便于测试。"""
import logging
import os
from dataclasses import replace
from pathlib import Path

from .model import ProcSample

LOG = logging.getLogger(__name__)


def _page_kib() -> int:
    try:
        return max(1, int(os.sysconf("SC_PAGESIZE")) // 1024)
    except (AttributeError, OSError, ValueError):
        return 4


PAGE_KIB = _page_kib()


def read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        LOG.debug("读取失败 %s: %s", path, exc)
        return None


def _read_str(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return None


def parse_stat(raw: str, page_kib: int = PAGE_KIB) -> ProcSample:
    """comm 可以包含空格、右括号和换行；字段索引按 stat ABI（第 24 列为 RSS 页数）。"""
    left, right = raw.find("("), raw.rfind(")")
    if not 1 <= left < right:
        raise ValueError("stat 缺少 comm")
    fields = raw[right + 1:].split()
    if len(fields) < 20:
        raise ValueError("stat 字段不全")
    rss_kib: int | None = None
    if len(fields) >= 22 and fields[21].isascii() and fields[21].isdecimal():
        pages = int(fields[21])
        if pages > 0:
            rss_kib = pages * page_kib
    return ProcSample(int(raw[:left]), raw[left + 1:right], fields[0], int(fields[1]),
                      int(fields[19]), int(fields[11]) + int(fields[12]), rss_kib=rss_kib)


def parse_rss(raw: str) -> int | None:
    idx = raw.find("VmRSS:")
    if idx == -1 or (idx > 0 and raw[idx - 1] != "\n"):
        idx = raw.find("\nVmRSS:")
        if idx == -1:
            return None
        idx += 1
    end = raw.find("\n", idx)
    line = raw[idx + 6:end if end != -1 else None]
    fields = line.split()
    if len(fields) == 2 and fields[0].isascii() and fields[0].isdecimal() and fields[1] == "kB":
        return int(fields[0])
    return None


def parse_status_extra(raw: str) -> dict[str, int]:
    """提取 Threads 与 VmSwap 等可选进程状态字段。"""
    out: dict[str, int] = {}
    for key in ("Threads", "VmSwap"):
        token = f"{key}:"
        idx = raw.find(token)
        if idx > 0 and raw[idx - 1] != "\n":
            idx = raw.find("\n" + token)
            if idx != -1:
                idx += 1
        if idx == -1:
            continue
        end = raw.find("\n", idx)
        fields = raw[idx + len(token):end if end != -1 else None].split()
        if fields and fields[0].isascii() and fields[0].isdecimal():
            if key == "VmSwap" and (len(fields) != 2 or fields[1] != "kB"):
                continue
            out[key] = int(fields[0])
    return out


def read_cmdline(root: Path, pid: int, limit: int = 240) -> str | None:
    """安全读取并清理 /proc/<pid>/cmdline，避免二进制和控制字符。"""
    try:
        raw = (root / str(pid) / "cmdline").read_bytes()
    except OSError:
        return None
    if not raw:
        return None
    parts = [piece.decode("utf-8", errors="replace") for piece in raw.split(b"\x00") if piece]
    if not parts:
        return None
    text = " ".join(parts)
    cleaned = "".join(ch if ch.isprintable() else " " for ch in text).strip()
    if not cleaned:
        return None
    return cleaned[:limit] + ("…" if len(cleaned) > limit else "")


def parse_schedstat(raw: str) -> tuple[int, int] | None:
    fields = raw.split()
    if len(fields) < 3 or not all(x.isascii() and x.isdecimal() for x in fields[:3]):
        return None
    on_cpu, wait, slices = map(int, fields[:3])
    return (on_cpu, wait) if on_cpu or wait or slices else None


def collect(root: Path) -> dict[int, ProcSample]:
    """批量采集 procfs 进程快照：直接从 stat 第 24 列算 RSS，免去每轮读 status。"""
    out: dict[int, ProcSample] = {}
    root_str = str(root)
    try:
        with os.scandir(root_str) as entries:
            for entry in entries:
                name = entry.name
                if not name.isascii() or not name.isdecimal():
                    continue
                base = f"{root_str}/{name}"
                raw = _read_str(base + "/stat")
                if raw is None:
                    continue
                try:
                    baseline = parse_stat(raw)
                except ValueError:
                    LOG.debug("跳过无法解析的 %s", base)
                    continue
                rss_kib = baseline.rss_kib
                # 若 stat 不含第 24 列（如精简测试样本），则回退读取 status。
                if rss_kib is None and baseline.pid != 2 and baseline.ppid != 2:
                    right = raw.rfind(")")
                    if len(raw[right + 1:].split()) < 22:
                        rss_kib = parse_rss(_read_str(base + "/status") or "")
                sched_raw = _read_str(base + "/schedstat")
                sched = parse_schedstat(sched_raw) if sched_raw else None
                out[baseline.pid] = replace(
                    baseline,
                    rss_kib=rss_kib,
                    on_cpu_ns=sched[0] if sched else None,
                    run_delay_ns=sched[1] if sched else None,
                )
    except OSError as exc:
        LOG.warning("无法遍历 procfs：%s", exc)
    return out


def fd_count(root: Path, pid: int) -> int | None:
    try:
        with os.scandir(root / str(pid) / "fd") as entries:
            return sum(1 for _ in entries)
    except OSError:
        return None


def rate(current: int | None, previous: int | None, denominator: float) -> float | None:
    if current is None or previous is None or current < previous or denominator <= 0:
        return None
    return (current - previous) * 100 / denominator


def utilization(current: ProcSample, previous: ProcSample | None,
                elapsed_ns: int, hz: int | None) -> tuple[float | None, float | None]:
    if previous is None or (current.pid, current.start_ticks) != (previous.pid, previous.start_ticks):
        return None, None
    cpu = rate(current.on_cpu_ns, previous.on_cpu_ns, elapsed_ns)
    if cpu is None and hz is not None:
        cpu = rate(current.cpu_ticks, previous.cpu_ticks, elapsed_ns * hz / 1_000_000_000)
    wait = rate(current.run_delay_ns, previous.run_delay_ns, elapsed_ns)
    return cpu, wait
