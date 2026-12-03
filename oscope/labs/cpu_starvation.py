"""在受限 CPUQuota 的 cgroup 内制造多任务调度竞争，用于观察 schedstat run_delay。"""
import subprocess
import sys
import time

_BUSY_SCRIPT = (
    "import time\n"
    "end = time.monotonic() + float(__import__('sys').argv[1])\n"
    "x = 0\n"
    "while time.monotonic() < end:\n"
    "    x = (x + 1) & 0xFFFF\n"
)


def run(seconds: int) -> None:
    deadline = time.monotonic() + seconds
    children: list[subprocess.Popen[bytes]] = []
    try:
        # 派生 3 个同组计算子进程，与主进程共 4 个可运行任务争抢 50% CPU 配额。
        for _ in range(3):
            children.append(subprocess.Popen(
                [sys.executable, "-c", _BUSY_SCRIPT, str(seconds)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            ))
        x = 0
        while time.monotonic() < deadline:
            for _ in range(5000):
                x = (x + 1) & 0xFFFF
    finally:
        for child in children:
            child.terminate()
        for child in children:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
