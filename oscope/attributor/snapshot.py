"""归因时保存进程祖先、FD 分类以及可读的 cgroup 指标。"""
from dataclasses import asdict
from pathlib import Path
from typing import Any

from ..collector.cgroup import current_group
from ..collector.procfs import parse_stat, read_text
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
    result: dict[str, Any] = {"ancestry": branch, "fd": None, "cgroup": None}
    if subject.details and subject.details.fd:
        result["fd"] = asdict(subject.details.fd)
    path = proc / str(pid)
    group = current_group(read_text(path / "cgroup") or "")
    try:
        check = parse_stat(read_text(path / "stat") or "")
    except ValueError:
        return result
    if group is None or check.start_ticks != subject.raw.start_ticks:
        return result
    target = (cgroup / group.lstrip("/")).resolve()
    if not target.is_relative_to(cgroup.resolve()):
        return result
    fields = ("pids.max", "pids.current", "memory.current", "memory.peak", "cpu.stat", "io.stat")
    result["cgroup"] = {"path": group, "fields": {
        name: value.strip() for name in fields if (value := read_text(target / name)) is not None}}
    return result
