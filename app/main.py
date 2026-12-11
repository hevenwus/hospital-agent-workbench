"""Hospital Agent Workbench — FastAPI entry."""
from __future__ import annotations

import logging

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

load_dotenv()

from app.config import get_settings  # noqa: E402
from app.api.routes import router  # noqa: E402

settings = get_settings()

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("hospital-agent")

app = FastAPI(
    title="Hospital Agent Workbench",
    description=(
        "Production multi-agent hospital workbench: triage / appointment / insurance / drug safety + "
        "5-layer guardrails + LangGraph Supervisor + LangSmith"
    ),
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if not settings.is_production else [],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api/v1", tags=["workbench"])


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s: %s", request.url.path, exc)
    return JSONResponse(
        status_code=500,
        content={
            "detail": "Internal server error. Please retry or contact ops.",
            "path": str(request.url.path),
        },
    )


@app.on_event("startup")
async def startup():
    logger.info(
        "Hospital Agent Workbench starting | env=%s | model=%s | tracing=%s",
        settings.app_env,
        settings.deepseek_model,
        settings.langchain_tracing_v2,
    )
    from app.agents.supervisor import get_hospital_graph

    get_hospital_graph()
    logger.info("LangGraph supervisor compiled and ready")


@app.get("/")
async def root():
    return {
        "service": "Hospital Agent Workbench",
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/api/v1/health",
    }
