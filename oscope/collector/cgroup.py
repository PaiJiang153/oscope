"""识别 cgroup v2，不申请权限，不调整资源限制。"""
from pathlib import Path
from .procfs import read_text

def controllers(root: Path) -> tuple[str, ...] | None:
    raw = read_text(root / "cgroup.controllers")
    return tuple(raw.split()) if raw is not None else None

def current_group(raw: str) -> str | None:
    for line in raw.splitlines():
        if line.startswith("0::/"):
            return line[3:]
    return None
