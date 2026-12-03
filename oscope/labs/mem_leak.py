"""逐步保留并触页，模拟匿名内存单调增长。"""
import time


def run(seconds: int) -> None:
    deadline = time.monotonic() + seconds
    retained = []
    while time.monotonic() < deadline:
        if len(retained) < 80:
            block = bytearray(1024 * 1024)
            block[::4096] = b"x" * 256
            retained.append(block)
        time.sleep(0.5)
