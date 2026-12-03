"""实验运行器。内核限制核对通过后才运行负载。"""
import errno
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from ..attributor.evidence import Alarm, Evidence
from ..attributor.report import markdown
from ..collector.cgroup import current_group
from ..collector.procfs import parse_stat, read_text
from ..collector.psi import parse_pressure
from ..collector.system import parse_numbers
from ..detector.engine import LabObservation
from ..store.db import Store

LOG = logging.getLogger(__name__)
NAMES = ("mem_leak", "fork_bomb", "io_jitter", "fd_leak", "cpu_starvation")
CGROUP = Path("/sys/fs/cgroup")
MEMORY_MAX = 160 * 1024 * 1024
TASKS_MAX = 6
IO_BPS = 2 * 1024 * 1024


class LabError(RuntimeError):
    """运行条件不满足。"""


@dataclass
class Active:
    result: dict[str, Any]
    unit: str
    directory: tempfile.TemporaryDirectory[str]
    process: subprocess.Popen[bytes]
    started: float
    limit: int
    identity: tuple[int, int] | None = None
    group: Path | None = None
    first_write: tuple[float, int] | None = None


def locate_device(path: Path) -> str:
    device = path.stat().st_dev
    entry = Path("/sys/dev/block") / f"{os.major(device)}:{os.minor(device)}"
    for line in (entry / "uevent").read_text().splitlines():
        if line.startswith("DEVNAME="):
            dev = Path("/dev") / line.split("=", 1)[1]
            if dev.is_block_device():
                return str(dev)
    raise LabError("实验目录需要可识别的本地块设备")


def group_count(group: Path, file: str, key: str) -> int | None:
    try:
        for line in (group / file).read_text().splitlines():
            pair = line.split()
            if len(pair) == 2 and pair[0] == key:
                return int(pair[1])
    except (OSError, ValueError):
        pass
    return None


def worker(name: str, unit: str, directory: Path, seconds: int) -> None:
    """在 scope 内复核 cgroup 文件与有效上限，失败时在分配资源前退出。"""
    if name not in NAMES or not 1 <= seconds <= 60:
        raise LabError("实验参数无效")
    group_name = current_group(Path("/proc/self/cgroup").read_text())
    if not group_name or Path(group_name).name != unit:
        raise LabError("进程未进入预期的独立 cgroup")
    group = CGROUP / group_name.lstrip("/")
    if int((group / "pids.max").read_text()) > TASKS_MAX:
        raise LabError("pids.max 未生效")
    if int((group / "memory.max").read_text()) > MEMORY_MAX:
        raise LabError("memory.max 未生效")
    cpu_limit = group / "cpu.max"
    if cpu_limit.is_file():
        quota, period = map(int, cpu_limit.read_text().split())
        if quota <= 0 or period <= 0 or quota > period // 2:
            raise LabError("CPUQuota 未生效")
    elif name == "cpu_starvation":
        raise LabError("当前 systemd 用户会话没有可用的 cpu.max 控制器")
    io_limit = None
    if name == "io_jitter":
        # systemd 可能将分区路径归一到父设备，核对 scope 实际限速。
        try:
            io_limit = (group / "io.max").read_text().strip()
        except FileNotFoundError as exc:
            raise LabError("当前 systemd 用户会话没有可用的 io.max 控制器") from exc
        if not any(value.startswith("wbps=") and value[5:].isdigit() and 0 < int(value[5:]) <= IO_BPS
                   for value in io_limit.split()):
            raise LabError("io.max 写入限速未生效")
    proc = parse_stat(Path("/proc/self/stat").read_text())
    pids_baseline = group_count(group, "pids.events", "max")
    data = {"pid": proc.pid, "start_ticks": proc.start_ticks, "group": group_name,
            "pids_baseline": pids_baseline, "cpu_quota": cpu_limit.is_file(), "wall": time.time(),
            "io_limit": io_limit}
    path = directory / "worker.tmp"
    path.write_text(json.dumps(data), encoding="utf-8")
    path.replace(directory / "worker.json")
    if name == "mem_leak":
        from .mem_leak import run

        run(seconds)
    elif name == "fork_bomb":
        from .fork_bomb import run

        run(seconds)
    elif name == "io_jitter":
        from .io_jitter import run

        run(seconds, directory)
    elif name == "fd_leak":
        from .fd_leak import run

        run(seconds)
    elif name == "cpu_starvation":
        from .cpu_starvation import run

        run(seconds)


class Labs:
    def __init__(self, store: Store, directory: Path | None = None) -> None:
        self.store = store
        self.directory = directory
        self.lock = threading.RLock()
        self.active: Active | None = None
        self.closing = False

    def start(self, name: str) -> dict[str, Any]:
        if name not in NAMES:
            raise LabError("未知实验")
        with self.lock:
            if self.closing or self.active:
                raise LabError("当前有实验在运行或正在关闭")
            if not (CGROUP / "cgroup.controllers").is_file() or not shutil.which("systemd-run"):
                raise LabError("教学实验需要 Linux、cgroup v2 和可用的 systemd 用户会话")
            lab_id = uuid4().hex[:12]
            unit = f"oscope-lab-{lab_id}.scope"
            seconds = {
                "mem_leak": 42, "fork_bomb": 10, "io_jitter": 35,
                "fd_leak": 28, "cpu_starvation": 20,
            }[name]
            try:
                directory = tempfile.TemporaryDirectory(prefix="oscope-", dir=self.directory)
            except OSError as exc:
                raise LabError(f"无法建立实验目录：{exc}") from exc
            path = Path(directory.name).resolve()
            command = ["systemd-run", "--user", "--scope", "--quiet", f"--unit={unit}",
                       f"-pMemoryMax={MEMORY_MAX}", f"-pTasksMax={TASKS_MAX}",
                       "-pCPUQuota=50%", f"-pRuntimeMaxSec={seconds + 9}s"]
            process = None
            try:
                if name == "io_jitter":
                    command.append("-pIOAccounting=yes")
                    command.append(f"-pIOWriteBandwidthMax={locate_device(path)} {IO_BPS}")
                command.extend((sys.executable, "-m", __name__, "--worker",
                                name, unit, str(path), str(seconds)))
                with (path / "worker.log").open("wb") as log:
                    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log,
                                               stderr=log, start_new_session=True)
                result = {"id": lab_id, "name": name, "started": time.time(), "status": "starting"}
                self.store.save_lab(result)
            except (OSError, LabError) as exc:
                directory.cleanup()
                raise LabError(f"无法启动隔离实验：{exc}") from exc
            except BaseException:
                if process is not None:
                    process.terminate()
                    process.wait(timeout=10)
                directory.cleanup()
                raise
            self.active = Active(result, unit, directory, process, time.monotonic(), seconds + 12)
            return dict(result)

    def observe(self) -> LabObservation | None:
        with self.lock:
            active = self.active
            if active is None:
                return None
            path = Path(active.directory.name)
            if active.identity is None and (path / "worker.json").is_file():
                data = json.loads((path / "worker.json").read_text(encoding="utf-8"))
                active.identity = (data["pid"], data["start_ticks"])
                active.group = CGROUP / data["group"].lstrip("/")
                active.result.update(status="running", cgroup=data["group"], pid=data["pid"],
                                     worker_wall=data["wall"], pids_baseline=data["pids_baseline"],
                                     cpu_quota=data["cpu_quota"])
                if data["io_limit"]:
                    active.result["io_observation"] = {"io_max": data["io_limit"]}
                self.store.save_lab(active.result)
            if active.process.poll() is not None:
                self._finish("finished" if active.process.returncode == 0 else "failed")
                return None
            age = time.monotonic() - active.started
            if age > active.limit:
                self._finish("timeout", stop=True)
                return None
            if active.group is None or active.identity is None:
                return None
            group = active.group
            pressure = None
            pids: tuple[Evidence, ...] = ()
            try:
                value = parse_pressure((group / "io.pressure").read_text()).get("some")
                if value:
                    pressure = Evidence(str(group / "io.pressure"), "some.avg10", value.avg10, "%", 10)
            except OSError:
                pass
            io = active.result.get("io_observation")
            if io is not None:
                io_path = f"/proc/{active.identity[0]}/io"
                writes = parse_numbers(read_text(Path(io_path)) or "").get("write_bytes")
                if writes is not None:
                    if active.first_write is None:
                        active.first_write = (age, writes)
                    started, first = active.first_write
                    io["writes"] = asdict(Evidence(io_path, "write_bytes", writes, "B", age - started, first))
                if pressure is not None and pressure.value >= io.get("peak_psi", 0):
                    io["peak_psi"] = pressure.value
                    io["psi_path"] = pressure.path
            baseline = active.result.get("pids_baseline")
            if active.result["name"] == "fork_bomb" and baseline is not None:
                count = group_count(group, "pids.events", "max")
                try:
                    limit = int((group / "pids.max").read_text())
                    if count is not None and count > baseline:
                        pids = (Evidence(str(group / "pids.events"), "max", count, "次", age, baseline),
                                Evidence(str(group / "pids.max"), "limit", limit, "个", age))
                except (OSError, ValueError):
                    pass
            return LabObservation(active.result["name"], active.identity, pressure, pids)

    def correlate(self, alarms: list[Alarm]) -> None:
        with self.lock:
            active = self.active
            if active is None or active.identity is None or active.result.get("alarm"):
                return
            expected = {
                "mem_leak": "memory_leak", "fork_bomb": "pids_limit",
                "io_jitter": "io_wait", "fd_leak": "fd_leak",
                "cpu_starvation": "cpu_starvation",
            }
            for alarm in alarms:
                if (alarm.pid == active.identity[0] and alarm.scope == "lab"
                        and alarm.type == expected[active.result["name"]]):
                    active.result.update(alarm=asdict(alarm),
                                         delay_s=max(0.0, alarm.ts - active.result["worker_wall"]))
                    self.store.save_lab(active.result)
                    break

    def close(self) -> None:
        with self.lock:
            self.closing = True
            if self.active:
                self._finish("interrupted", stop=True)

    def _finish(self, status: str, stop: bool = False) -> None:
        active = self.active
        if active is None:
            return
        path = Path(active.directory.name)
        if stop:
            try:
                subprocess.run(["systemctl", "--user", "stop", active.unit], timeout=5,
                               check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except (OSError, subprocess.TimeoutExpired):
                LOG.warning("未能通过 systemctl 停止 %s", active.unit)
            if active.process.poll() is None:
                try:
                    os.killpg(active.process.pid, signal.SIGKILL)
                except OSError as exc:
                    if exc.errno != errno.ESRCH:
                        LOG.warning("停止实验进程组失败：%s", exc)
                active.process.wait(timeout=5)
        log = (path / "worker.log").read_text(encoding="utf-8", errors="replace")[-1200:].strip()
        active.result.update(status=status, ended=time.time(), exit_code=active.process.returncode,
                             elapsed_s=time.monotonic() - active.started, note=log)
        active.result["report"] = markdown(active.result)
        active.directory.cleanup()
        self.active = None
        self.store.save_lab(active.result)


if __name__ == "__main__" and len(sys.argv) == 6 and sys.argv[1] == "--worker":
    try:
        worker(sys.argv[2], sys.argv[3], Path(sys.argv[4]), int(sys.argv[5]))
    except (OSError, ValueError, LabError) as failure:
        LOG.error("%s", failure)
        raise SystemExit(1) from failure
