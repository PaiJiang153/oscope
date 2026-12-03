"""教学演示：固定数量的短命子进程，用于观察 pids 控制器。"""
import errno
import subprocess
import sys
import time


def run(seconds: int) -> None:
    children: list[subprocess.Popen[bytes]] = []
    try:
        for _ in range(8):
            try:
                children.append(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"]))
            except OSError as exc:
                if exc.errno != errno.EAGAIN:
                    raise
                break
        time.sleep(seconds)
    finally:
        for child in children:
            child.terminate()
        for child in children:
            child.wait()
