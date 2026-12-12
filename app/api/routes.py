"""HTTP 路由层。"""
from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from app.agents.checkpointer import get_checkpointer_backend
from app.agents.rag import get_knowledge_store
from app.agents.supervisor import get_hospital_graph, run_hospital_agent
from app.config import get_settings
from app import hitl_store
from app.models.schemas import (
    ChatRequest,
    ChatResponse,
    HealthResponse,
    HITLDecision,
    HITLResponse,
    RiskLevel,
    SessionHistory,
    ToolCallInfo,
)

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
async def health():
    settings = get_settings()
    return HealthResponse(
        status="healthy",
        version="1.1.0",
        env=settings.app_env,
        tracing_enabled=bool(settings.langchain_tracing_v2),
        timestamp=datetime.now(timezone.utc),
    )


@router.get("/health/detail")
async def health_detail():
    """开发排障：DB / checkpointer / RAG 后端状态。"""
    settings = get_settings()
    detail: dict = {
        "app_env": settings.app_env,
        "checkpointer": get_checkpointer_backend(),
        "database_url_set": settings.postgres_ready,
        "use_postgres_checkpointer": settings.use_postgres_checkpointer,
        "use_pgvector_rag": settings.use_pgvector_rag,
    }
    try:
        from app.db import ping

        detail["postgres"] = ping()
    except Exception as e:
        detail["postgres"] = {"ok": False, "error": str(e)}
    try:
        store = get_knowledge_store()
        detail["rag_backend"] = store.backend
    except Exception as e:
        detail["rag_backend"] = f"error: {e}"
    return detail


@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    settings = get_settings()
    if len(req.message) > settings.max_message_length:
        raise HTTPException(status_code=400, detail="消息过长")

    session_id = req.session_id or str(uuid.uuid4())
    t0 = time.perf_counter()

    force = req.force_agent.value if req.force_agent else None
    result = run_hospital_agent(
        message=req.message,
        session_id=session_id,
        force_agent=force,
    )

    latency = int((time.perf_counter() - t0) * 1000)

    if result.get("requires_hitl") and result.get("hitl_token"):
        hitl_store.save_pending(
            token=result["hitl_token"],
            session_id=session_id,
            message=req.message,
            draft_reply=result["reply"],
        )

    tool_calls = [
        ToolCallInfo(name=t.get("name", ""), args=t.get("args") or {}, result=t.get("result"))
        for t in result.get("tool_calls") or []
    ]

    return ChatResponse(
        reply=result["reply"],
        session_id=session_id,
        agent_path=result.get("agent_path") or [],
        risk_level=RiskLevel(result.get("risk_level", "low")),
        requires_hitl=bool(result.get("requires_hitl")),
        hitl_token=result.get("hitl_token"),
        tool_calls=tool_calls,
        latency_ms=latency,
    )


@router.post("/hitl/decide", response_model=HITLResponse)
async def hitl_decide(decision: HITLDecision):
    """医生审批接口。"""
    pending = hitl_store.pop_pending(decision.hitl_token)
    if not pending:
        return HITLResponse(
            status="expired",
            reply=None,
            session_id="",
        )
    hitl_store.resolve(
        decision.hitl_token,
        approved=decision.approved,
        doctor_id=decision.doctor_id,
        note=decision.note,
    )
    if not decision.approved:
        return HITLResponse(
            status="rejected",
            reply=f"医生（{decision.doctor_id}）已拒绝该请求。"
            + (f" 备注：{decision.note}" if decision.note else ""),
            session_id=pending["session_id"],
        )
    return HITLResponse(
        status="approved",
        reply=pending["draft_reply"]
        + f"\n\n（已由医生 {decision.doctor_id} 确认"
        + (f"：{decision.note}" if decision.note else "")
        + "）",
        session_id=pending["session_id"],
    )


@router.get("/sessions/{session_id}", response_model=SessionHistory)
async def get_session(session_id: str):
    """从 checkpointer 拉取会话历史。"""
    graph = get_hospital_graph()
    config = {"configurable": {"thread_id": session_id}}
    try:
        snap = graph.get_state(config)
        messages = []
        if snap and snap.values:
            for m in snap.values.get("messages") or []:
                messages.append(
                    {
                        "type": getattr(m, "type", "unknown"),
                        "content": getattr(m, "content", str(m)),
                    }
                )
        return SessionHistory(session_id=session_id, messages=messages)
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"会话不存在或无法读取: {e}") from e
