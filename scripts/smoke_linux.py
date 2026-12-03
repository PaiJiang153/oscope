"""通过真实 procfs 验证服务，并可采集三个隔离实验的验收数据。"""
import argparse
import json
import platform
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener


def request(port: int, path: str, method: str = "GET") -> dict | list:
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(Request(f"http://127.0.0.1:{port}/api/{path}", method=method), timeout=4) as reply:
            return json.load(reply)["data"]
    except HTTPError as exc:
        raise RuntimeError(json.load(exc)) from exc


def wait_for(port: int, path: str, ready, seconds: int) -> dict | list:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            answer = request(port, path)
            if ready(answer):
                return answer
        except OSError:
            pass
        time.sleep(0.4)
    raise RuntimeError(f"等待 {path} 超时")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--labs", action="store_true")
    parser.add_argument("--lab-name", choices=("mem_leak", "fork_bomb", "io_jitter", "fd_leak", "cpu_starvation"),
                        help="只验收指定实验")
    parser.add_argument("--allow-io-unavailable", action="store_true",
                        help="验收没有 I/O 控制器时能否安全拒绝实验")
    parser.add_argument("--lab-dir", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path, default=Path("results"))
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    port = 18801
    with (args.output / "server.log").open("wb") as log:
        process = subprocess.Popen([sys.executable, "-m", "oscope", "run", "--port", str(port),
                                    "--lab-dir", str(args.lab_dir),
                                    "--record", str(args.output / "live.jsonl"),
                                    "--db", str(args.output / "smoke.sqlite")], stdout=log, stderr=log)
        try:
            health = wait_for(port, "health", lambda data: data["sampling"] and data["process_count"], 15)
            samples = wait_for(port, "overview", lambda data: len(data) >= 2 and data[-1]["cpu_pct"] is not None, 15)
            assert samples[-1]["mem_avail_kib"] > 0
            assert request(port, "processes?sort=cpu&limit=5")
            output = {"platform": platform.platform(), "release": platform.freedesktop_os_release(),
                      "health": health, "labs": {}}
            names = (args.lab_name,) if args.lab_name else ("mem_leak", "fork_bomb", "fd_leak", "io_jitter") if args.labs else ()
            if names:
                for name in names:
                    lab_id = request(port, f"labs/{name}/start", "POST")["id"]
                    lab = wait_for(port, f"labs/{lab_id}", lambda data: data.get("ended"), 65)
                    output["labs"][name] = lab
                    print(name, lab["status"], (lab.get("alarm") or {}).get("type"), lab.get("note"), flush=True)
                    (args.output / f"{name}.md").write_text(lab["report"], encoding="utf-8")
            (args.output / "smoke.json").write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
            if names:
                expected = {"mem_leak": "memory_leak", "fork_bomb": "pids_limit",
                            "fd_leak": "fd_leak", "cpu_starvation": "cpu_starvation"}
                for name, kind in expected.items():
                    if name not in names:
                        continue
                    lab = output["labs"][name]
                    assert lab["status"] == "finished", (name, lab)
                    assert (lab.get("alarm") or {}).get("type") == kind, (name, lab)
                    assert lab["alarm"]["evidence"]
                if "mem_leak" in names:
                    assert output["labs"]["mem_leak"]["delay_s"] < 60
            if "io_jitter" in names:
                io = output["labs"]["io_jitter"]
                if args.allow_io_unavailable and io["status"] == "failed":
                    assert "没有可用的 io.max 控制器" in io["note"], io
                else:
                    assert io["status"] == "finished", io
                    assert "wbps=" in io["io_observation"]["io_max"]
        finally:
            process.terminate()
            process.wait(timeout=20)


if __name__ == "__main__":
    main()
