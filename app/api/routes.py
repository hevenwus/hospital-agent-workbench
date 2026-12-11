"""HTTP routes."""
from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from app.agents.supervisor import get_hospital_graph, run_hospital_agent
from app.config import get_settings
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

_pending_hitl: dict[str, dict] = {}


@router.get("/health", response_model=HealthResponse)
async def health():
    settings = get_settings()
    return HealthResponse(
        status="healthy",
        version="1.0.0",
        env=settings.app_env,
        tracing_enabled=bool(settings.langchain_tracing_v2),
        timestamp=datetime.now(timezone.utc),
    )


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
        _pending_hitl[result["hitl_token"]] = {
            "session_id": session_id,
            "message": req.message,
            "draft_reply": result["reply"],
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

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
    pending = _pending_hitl.pop(decision.hitl_token, None)
    if not pending:
        return HITLResponse(status="expired", reply=None, session_id="")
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
