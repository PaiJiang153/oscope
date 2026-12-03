"""面板所用的 HTTP 契约。"""
import time
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from ..attributor.report import diagnostic_bundle
from ..labs.runner import LabError
from ..runtime import Runtime


def ok(data: Any) -> dict[str, Any]:
    return {"ok": True, "data": data}


def routes(runtime: Runtime, web_root: Path) -> APIRouter:
    router = APIRouter()

    @router.get("/")
    def index() -> FileResponse:
        return FileResponse(web_root / "index.html")

    @router.get("/api/health")
    def health() -> dict[str, Any]:
        return ok(runtime.health())

    @router.get("/api/overview")
    def overview() -> dict[str, Any]:
        return ok(runtime.store.overview(runtime.settings.overview_s))

    @router.get("/api/signals")
    def signals() -> dict[str, Any]:
        return ok(runtime.store.signals(runtime.settings.overview_s))

    @router.get("/api/processes")
    def processes(sort: Literal["cpu", "rss", "delay", "fd"] = "cpu",
                  limit: Annotated[int, Query(ge=1, le=500)] = 20,
                  q: Annotated[str, Query(max_length=64)] = "") -> dict[str, Any]:
        return ok(runtime.processes(sort, limit, q))

    @router.get("/api/processes/{pid}")
    def process_detail(pid: int) -> dict[str, Any]:
        if pid < 1:
            raise HTTPException(422, "PID 必须为正整数")
        result = runtime.process_detail(pid)
        if result is None:
            raise HTTPException(404, "找不到该进程或进程已退出")
        return ok(result)

    @router.get("/api/alarms")
    def alarms(limit: Annotated[int, Query(ge=1, le=500)] = 50) -> dict[str, Any]:
        return ok(runtime.store.alarms(limit))

    @router.get("/api/alarms/{alarm_id}")
    def alarm(alarm_id: str) -> dict[str, Any]:
        result = runtime.store.alarm(alarm_id)
        if result is None:
            raise HTTPException(404, "找不到该告警")
        return ok(result)

    @router.get("/api/labs")
    def labs(limit: Annotated[int, Query(ge=1, le=50)] = 10) -> dict[str, Any]:
        return ok(runtime.store.labs(limit))

    @router.post("/api/labs/{name}/start", status_code=202)
    def start_lab(name: str, request: Request) -> dict[str, Any]:
        if runtime.mode != "live":
            raise HTTPException(409, "回放模式无法启动实验")
        # 拒绝来自其他站点的浏览器请求，CLI 可省略 Origin。
        origin = request.headers.get("origin")
        if origin is not None and origin != str(request.base_url).rstrip("/"):
            raise HTTPException(403, "实验必须从本机面板发起")
        try:
            return ok(runtime.labs.start(name))
        except LabError as exc:
            raise HTTPException(409, str(exc)) from exc

    @router.get("/api/labs/{lab_id}")
    def lab(lab_id: str) -> dict[str, Any]:
        result = runtime.store.lab(lab_id)
        if result is None:
            raise HTTPException(404, "找不到该实验")
        return ok(result)

    @router.get("/api/export")
    def export_report() -> dict[str, Any]:
        health_data = runtime.health()
        overview_data = runtime.store.overview(runtime.settings.overview_s)
        signal_data = runtime.store.signals(runtime.settings.overview_s)
        alarm_data = runtime.store.alarms(50)
        proc_data = runtime.processes("rss", 15)
        content = diagnostic_bundle(health_data, overview_data, signal_data, alarm_data, proc_data)
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
        return ok({"filename": f"oscope-diagnosis-{stamp}.md", "markdown": content})

    return router
