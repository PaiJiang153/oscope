"""可控管道描述符增长，用于教学验证 fd_leak 规则与 /proc/PID/fd 分类统计。"""
import os
import time


def run(seconds: int) -> None:
    deadline = time.monotonic() + seconds
    fds: list[int] = []
    try:
        while time.monotonic() < deadline:
            if len(fds) < 120:
                r_fd, w_fd = os.pipe()
                fds.extend((r_fd, w_fd))
            time.sleep(0.4)
    finally:
        for fd in fds:
            try:
                os.close(fd)
            except OSError:
                pass
