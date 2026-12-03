"""服务、回放和实验的命令行操作。"""
import json
import logging
import os
import sys
import tempfile
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict, replace
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from .config import DEFAULT
from .runtime import Runtime, recordings
from .store.db import Store

LOG = logging.getLogger(__name__)


@contextmanager
def own_database(path: Path) -> Generator[None, None, None]:
    """避免同一数据库的实验状态被两个实时服务同时维护。"""
    import fcntl

    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = path.with_name(path.name + ".lock")
    with lock.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise OSError("该数据库已由另一个 OScope 进程使用") from exc
        yield


def run(port: int, interval: float, path: Path, record: Path | None, lab_dir: Path | None) -> int:
    if not Path("/proc/self/stat").is_file():
        print("实时采集需要 Linux procfs。Windows 可以使用 replay。", file=sys.stderr)
        return 2
    import uvicorn
    from .api.app import create_app

    config = replace(DEFAULT, interval=interval)
    os.umask(0o077)
    path = path.resolve()
    with own_database(path):
        store = Store(path, config)
        runtime = Runtime(store, config, lab_dir=lab_dir)
        if record:
            record.parent.mkdir(parents=True, exist_ok=True)
            with record.open("x", encoding="utf-8") as stream:
                uvicorn.run(create_app(runtime, stream), host="127.0.0.1", port=port, access_log=False)
        else:
            uvicorn.run(create_app(runtime), host="127.0.0.1", port=port, access_log=False)
    return 0


def replay(path: Path, port: int | None) -> int:
    with tempfile.TemporaryDirectory(prefix="oscope-replay-") as temporary:
        runtime = Runtime(Store(Path(temporary) / "replay.sqlite", DEFAULT), DEFAULT, mode="replay")
        count = 0
        with path.open(encoding="utf-8") as stream:
            for batch, observation in recordings(stream):
                for alarm in runtime.ingest(batch, observation):
                    if port is None:
                        print(json.dumps(asdict(alarm), ensure_ascii=False))
                count += 1
        if count == 0:
            raise ValueError("回放文件没有采样")
        print(f"回放完成，共 {count} 轮采样。", file=sys.stderr)
        if port is not None:
            import uvicorn
            from .api.app import create_app

            uvicorn.run(create_app(runtime), host="127.0.0.1", port=port, access_log=False)
    return 0


def lab(name: str, port: int, output: Path | None) -> int:
    opener = build_opener(ProxyHandler({}))
    base = f"http://127.0.0.1:{port}/api/labs"

    def request(path: str, method: str = "GET") -> dict:
        try:
            with opener.open(Request(base + path, method=method), timeout=5) as response:
                return json.load(response)["data"]
        except HTTPError as exc:
            raise ValueError(json.load(exc).get("error", str(exc))) from exc

    state = request(f"/{name}/start", "POST")
    print(f"实验 ID：{state['id']}")
    deadline = time.monotonic() + 75
    while time.monotonic() < deadline:
        state = request(f"/{state['id']}")
        if "ended" in state:
            report = state.get("report", state.get("note", "实验结束"))
            if output:
                output.write_text(report, encoding="utf-8")
            print(report)
            return int(state["status"] != "finished")
        time.sleep(1)
    raise ValueError("等待实验报告超时")
