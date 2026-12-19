from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import settings
from .db import init_db
from .errors import AppError, error_payload
from .routers import auth, artifacts, devices, experiments, mcp, meta, projects, reports, runner, runs
from .seed import seed_all
from .services.orchestrator import coordinator


logging.basicConfig(
    level=logging.DEBUG if settings.debug else logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("paper2exp")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed_all()
    # Recover durable runs left in pending/running/waiting_human after a process restart.
    for run_id in coordinator.recover_active_runs():
        try:
            coordinator.start(run_id)
            logger.info("recovered active run %s", run_id)
        except RuntimeError:
            break
    try:
        yield
    finally:
        for task in list(coordinator._tasks.values()):  # noqa: SLF001
            task.cancel()


app = FastAPI(
    title="Paper2Exp API",
    version=settings.version,
    description=(
        "论文创新点复现与消融实验平台的确定性编排后端。"
        "产品主流程：Paper → Repo → Environment → Innovation → Ablation → Report。"
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)


@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    trace_id = request.headers.get("x-request-id") or uuid.uuid4().hex
    request.state.trace_id = trace_id
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except AppError as exc:
        response = JSONResponse(
            status_code=exc.status_code,
            content=error_payload(exc.code, exc.message, exc.details, trace_id),
        )
    except Exception as exc:  # keep the trace id even for unexpected middleware-adjacent failures
        logger.exception("unhandled error trace_id=%s", trace_id)
        response = JSONResponse(
            status_code=500,
            content=error_payload("E_INTERNAL", f"服务异常：{type(exc).__name__}", None, trace_id),
        )
    response.headers["X-Request-ID"] = trace_id
    response.headers["X-Response-Time-ms"] = f"{(time.perf_counter() - started) * 1000:.1f}"
    return response


def _trace_id(request: Request) -> str:
    return getattr(request.state, "trace_id", None) or request.headers.get("x-request-id") or uuid.uuid4().hex


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError):
    return JSONResponse(
        status_code=exc.status_code,
        content=error_payload(exc.code, exc.message, exc.details, _trace_id(request)),
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=400,
        content=error_payload(
            "E_INVALID_ARGS",
            "请求参数不合法",
            jsonable_encoder(exc.errors()),
            _trace_id(request),
        ),
    )


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException):
    mapping = {
        400: "E_INVALID_ARGS",
        401: "E_AUTH",
        403: "E_PERM",
        404: "E_NOT_FOUND",
        409: "E_STATE",
        413: "E_TOO_LARGE",
        429: "E_BUDGET",
    }
    return JSONResponse(
        status_code=exc.status_code,
        content=error_payload(
            mapping.get(exc.status_code, "E_INTERNAL"),
            str(exc.detail),
            None,
            _trace_id(request),
        ),
    )


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    trace_id = _trace_id(request)
    logger.exception("unhandled error trace_id=%s path=%s", trace_id, request.url.path)
    return JSONResponse(
        status_code=500,
        content=error_payload("E_INTERNAL", f"服务异常：{type(exc).__name__}: {str(exc)[:300]}", None, trace_id),
    )


@app.get("/health", tags=["system"])
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": settings.app_name,
        "version": settings.version,
        "environment": settings.environment,
    }


@app.get("/api/v1/health", tags=["system"])
def api_health() -> dict[str, Any]:
    return health()


API_PREFIX = "/api/v1"
for router in (
    auth.router,
    meta.router,
    projects.router,
    runs.router,
    experiments.router,
    reports.router,
    devices.router,
    runner.router,
    artifacts.router,
    mcp.router,
):
    app.include_router(router, prefix=API_PREFIX)
