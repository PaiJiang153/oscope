"""归因时保存进程命令行、状态、祖先链、FD 分类以及可读的 cgroup 指标。"""
from dataclasses import asdict
from pathlib import Path
from typing import Any

from ..collector.cgroup import current_group
from ..collector.procfs import parse_stat, parse_status_extra, read_cmdline, read_text
from ..collector.system import Process


def snapshot(processes: tuple[Process, ...], pid: int, proc: Path,
             cgroup: Path) -> dict[str, Any]:
    by_pid = {item.raw.pid: item for item in processes}
    subject = by_pid.get(pid)
    if subject is None:
        return {}
    branch = []
    seen = set()
    item = subject
    while item is not None and item.raw.pid not in seen and len(branch) < 32:
        raw = item.raw
        branch.append({"pid": raw.pid, "ppid": raw.ppid, "comm": raw.comm,
                       "start_ticks": raw.start_ticks})
        seen.add(raw.pid)
        item = by_pid.get(raw.ppid)
    result: dict[str, Any] = {
        "cmdline": None,
        "status": None,
        "ancestry": branch,
        "fd": asdict(subject.details.fd) if subject.details and subject.details.fd else None,
        "memory": ({
            "anon_kib": subject.details.anon_kib,
            "pss_kib": subject.details.pss_kib,
            "rss_kib": subject.details.rss_kib,
            "shared_clean_kib": subject.details.shared_clean_kib,
        } if subject.details else None),
        "cgroup": None,
    }
    path = proc / str(pid)
    cmdline = read_cmdline(proc, pid)
    extra = parse_status_extra(read_text(path / "status") or "")
    group = current_group(read_text(path / "cgroup") or "")
    try:
        check = parse_stat(read_text(path / "stat") or "")
    except ValueError:
        return result
    if check.start_ticks != subject.raw.start_ticks:
        return result
    result["cmdline"] = cmdline
    if extra:
        result["status"] = extra
    if group is None:
        return result
    target = (cgroup / group.lstrip("/")).resolve()
    if not target.is_relative_to(cgroup.resolve()):
        return result
    fields = ("pids.max", "pids.current", "pids.events",
              "memory.current", "memory.peak", "memory.events",
              "cpu.stat", "io.stat")
    result["cgroup"] = {"path": group, "fields": {
        name: value.strip() for name in fields if (value := read_text(target / name)) is not None}}
    return result
