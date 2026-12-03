"""创建仅供本机访问的应用。"""
import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TextIO

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from ..runtime import Runtime
from .routes import routes

LOG = logging.getLogger(__name__)


def create_app(runtime: Runtime, record: TextIO | None = None) -> FastAPI:
    source = Path(__file__).resolve().parents[2] / "web"
    web = source if (source / "index.html").exists() else Path(__file__).resolve().parents[1] / "assets"

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        thread = None
        if runtime.mode == "live":
            runtime.store.recover_labs()
            thread = threading.Thread(target=runtime.run, args=(record,), name="oscope-sampler", daemon=True)
            thread.start()
        try:
            yield
        finally:
            runtime.stop.set()
            if thread:
                thread.join(timeout=8)
            runtime.labs.close()
            runtime.store.close()

    app = FastAPI(title="OScope", lifespan=lifespan, docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def local_host(request: Request, call_next):
        if request.url.hostname not in {"127.0.0.1", "localhost", "::1"}:
            return JSONResponse({"ok": False, "error": "仅接受本机 Host"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; object-src 'none'; frame-ancestors 'none'")
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse({"ok": False, "error": str(exc.detail)}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"ok": False, "error": "请求参数不符合接口要求"}, status_code=422)

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception) -> JSONResponse:
        LOG.error("接口处理失败", exc_info=exc)
        return JSONResponse({"ok": False, "error": "接口处理失败，请检查服务日志"}, status_code=500)

    app.include_router(routes(runtime, web))
    app.mount("/assets", StaticFiles(directory=web), name="assets")
    return app
