"""医院 Agent 工作台 — 生产入口。"""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

load_dotenv()

from app import __version__  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.api.routes import router  # noqa: E402

settings = get_settings()

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("hospital-agent")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(
        "Hospital Agent Workbench starting | version=%s | env=%s | model=%s | tracing=%s",
        __version__,
        settings.app_env,
        settings.deepseek_model,
        settings.langchain_tracing_v2,
    )
    logger.info("CORS allow_origins=%s", settings.cors_origins)

    # G-21：无 DB 时状态在进程内，多 worker 会丢会话与待审批
    if not settings.postgres_ready:
        workers = os.getenv("WEB_CONCURRENCY", "").strip()
        if workers and workers.isdigit() and int(workers) > 1:
            logger.warning(
                "未配置 DATABASE_URL 且 WEB_CONCURRENCY=%s：会话与 HITL 审批存于进程内存，"
                "多 worker 将互相不可见，请改为 --workers 1",
                workers,
            )
        else:
            logger.warning("未配置 DATABASE_URL：会话与 HITL 审批回退进程内存（请以单 worker 运行）")

    if settings.postgres_ready:
        try:
            from app.db import init_schema

            ok = init_schema()
            logger.info("DB schema init: %s", "ok" if ok else "skipped/failed")
        except Exception as e:
            logger.warning("DB schema init error: %s", e)

    from app.agents.checkpointer import get_checkpointer, get_checkpointer_backend
    from app.agents.supervisor import get_hospital_graph

    get_checkpointer()
    get_hospital_graph()
    logger.info("LangGraph ready | checkpointer=%s", get_checkpointer_backend())
    yield


app = FastAPI(
    title="医院 Agent 工作台",
    description=(
        "生产级多 Agent 医院工作台：分诊 / 预约 / 保险 / 药品安全 + "
        "5 层护栏 + LangGraph Supervisor + Postgres/pgvector + LangSmith"
    ),
    version=__version__,
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

_cors_origins = settings.cors_origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    # 通配源与 credentials 在浏览器侧互斥（G-19）
    allow_credentials=_cors_origins != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api/v1", tags=["workbench"])


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s: %s", request.url.path, type(exc).__name__)
    return JSONResponse(
        status_code=500,
        content={
            "detail": "内部服务错误，请稍后重试或联系运维。",
            "path": str(request.url.path),
        },
    )


@app.get("/")
async def root():
    return {
        "service": "医院 Agent 工作台",
        "version": __version__,
        "docs": "/docs",
        "health": "/api/v1/health",
        "health_detail": "/api/v1/health/detail",
    }
