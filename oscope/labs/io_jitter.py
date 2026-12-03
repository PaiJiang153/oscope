"""低速临时文件同步写，观察 I/O 控制器和 PSI。"""
import os
import time
from pathlib import Path


def run(seconds: int, directory: Path) -> None:
    deadline = time.monotonic() + seconds
    block = b"x" * (1024 * 1024)
    with (directory / "io-probe.bin").open("xb", buffering=0) as stream:
        while time.monotonic() < deadline and stream.tell() < 48 * len(block):
            stream.write(block)
            os.fsync(stream.fileno())
            time.sleep(0.05)
