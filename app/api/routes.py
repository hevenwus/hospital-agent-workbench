"""HTTP 路由层：唯一 HTTP 适配层（参数校验 / 错误映射 / DTO 组装）。"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request

from app import hitl_store
from app import __version__ as app_version
from app.agents.checkpointer import (
    get_checkpointer_backend,
    list_sessions as list_registered_sessions,
    register_session,
)
from app.agents.rag import get_knowledge_store
from app.agents.supervisor import (
    AgentBusyError,
    UpstreamLLMError,
    get_hospital_graph,
    run_hospital_agent,
)
from app.config import get_settings
from app.models.schemas import (
    ChatRequest,
    ChatResponse,
    HealthResponse,
    HITLDecision,
    HITLResponse,
    PendingHITLItem,
    PendingHITLList,
    RiskLevel,
    SessionHistory,
    SessionList,
    SessionSummary,
    ToolCallInfo,
)

router = APIRouter()
logger = logging.getLogger("hospital-agent.api")

APP_VERSION = app_version

_rate_buckets: dict[str, list[float]] = {}
_rate_lock = threading.Lock()


def _enforce_rate_limit(key: str) -> None:
    """进程内滑窗限流（G-14）。配置 ≤0 时关闭。"""
    limit = get_settings().rate_limit_per_minute
    if limit <= 0:
        return
    now = time.monotonic()
    with _rate_lock:
        bucket = [t for t in _rate_buckets.get(key, []) if now - t < 60]
        if len(bucket) >= limit:
            _rate_buckets[key] = bucket
            raise HTTPException(status_code=429, detail="请求过于频繁，请稍等片刻再试。")
        bucket.append(now)
        _rate_buckets[key] = bucket


def _parse_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    settings = get_settings()
    return HealthResponse(
        status="healthy",
        version=APP_VERSION,
        env=settings.app_env,
        tracing_enabled=bool(settings.langchain_tracing_v2),
        timestamp=datetime.now(timezone.utc),
    )


@router.get("/health/detail")
def health_detail() -> dict:
    """开发排障：DB / checkpointer / RAG 后端状态。禁止 500、禁止泄漏连接串。"""
    settings = get_settings()
    detail: dict = {
        "app_env": settings.app_env,
        "checkpointer": get_checkpointer_backend(),
        "database_url_set": settings.postgres_ready,
        "use_postgres_checkpointer": settings.use_postgres_checkpointer,
        "use_pgvector_rag": settings.use_pgvector_rag,
        "hitl_enabled": settings.hitl_enabled,
        "hitl_auto_approve": settings.hitl_auto_approve_active,
        "rate_limit_per_minute": settings.rate_limit_per_minute,
    }
    try:
        from app.db import ping

        detail["postgres"] = ping()
    except Exception as e:
        detail["postgres"] = {"configured": settings.postgres_ready, "ok": False, "error": str(e)}
    try:
        detail["rag_backend"] = get_knowledge_store().backend
    except Exception as e:
        detail["rag_backend"] = f"error: {e}"
    return detail


@router.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest, request: Request) -> ChatResponse:
    settings = get_settings()
    if len(req.message) > settings.max_message_length:
        raise HTTPException(status_code=400, detail="消息过长")

    session_id = (req.session_id or "").strip() or str(uuid.uuid4())
    client_key = session_id or f"ip:{(request.client.host if request.client else 'unknown')}"
    _enforce_rate_limit(client_key)

    force = req.force_agent.value if req.force_agent else None
    t0 = time.perf_counter()
    try:
        result = run_hospital_agent(
            message=req.message,
            session_id=session_id,
            force_agent=force,
        )
    except UpstreamLLMError as e:
        raise HTTPException(status_code=502, detail=e.detail) from e
    except AgentBusyError as e:
        raise HTTPException(status_code=503, detail=e.detail) from e
    latency = int((time.perf_counter() - t0) * 1000)

    requires_hitl = bool(result.get("requires_hitl"))
    hitl_token = result.get("hitl_token")
    if requires_hitl and hitl_token:
        hitl_store.save_pending(
            token=hitl_token,
            session_id=session_id,
            message=req.message,
            draft_reply=result.get("draft_reply") or result["reply"],
        )
    logger.info(
        "chat | session=%s risk=%s hitl=%s latency_ms=%s patient_set=%s",
        session_id,
        result.get("risk_level"),
        requires_hitl,
        latency,
        bool(req.patient_id),
    )

    register_session(session_id, title=req.message, message_delta=2)

    tool_calls = [
        ToolCallInfo(name=t.get("name", ""), args=t.get("args") or {}, result=t.get("result"))
        for t in result.get("tool_calls") or []
    ]

    return ChatResponse(
        reply=result["reply"],
        session_id=session_id,
        agent_path=result.get("agent_path") or [],
        risk_level=RiskLevel(result.get("risk_level", "low")),
        requires_hitl=requires_hitl,
        hitl_token=hitl_token if requires_hitl else None,
        tool_calls=tool_calls,
        latency_ms=latency,
    )


@router.post("/hitl/decide", response_model=HITLResponse)
def hitl_decide(decision: HITLDecision) -> HITLResponse:
    """医生审批：原子领取 + 落定，同 token 只成功一次。"""
    doctor_id = decision.doctor_id
    note = decision.note
    pending = hitl_store.claim_pending(
        decision.hitl_token,
        approved=decision.approved,
        doctor_id=doctor_id,
        note=note,
    )
    if not pending:
        return HITLResponse(status="expired", reply=None, session_id="")

    session_id = str(pending.get("session_id") or "")
    logger.info(
        "hitl decide | token=%s status=%s doctor=%s session=%s",
        decision.hitl_token,
        "approved" if decision.approved else "rejected",
        doctor_id,
        session_id,
    )

    if not decision.approved:
        reply = f"医生（{doctor_id}）已拒绝该请求。" + (f" 备注：{note}" if note else "")
        return HITLResponse(status="rejected", reply=reply, session_id=session_id)

    reply = (
        str(pending.get("draft_reply") or "")
        + f"\n\n（已由医生 {doctor_id} 确认"
        + (f"：{note}" if note else "")
        + "）"
    )
    return HITLResponse(status="approved", reply=reply, session_id=session_id)


@router.get("/sessions", response_model=SessionList)
def list_sessions(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> SessionList:
    items, total = list_registered_sessions(limit=limit, offset=offset)
    return SessionList(
        items=[
            SessionSummary(
                session_id=str(item.get("session_id") or ""),
                title=str(item.get("title") or "")[:28],
                updated_at=_parse_dt(item.get("updated_at")),
                message_count=int(item.get("message_count") or 0),
            )
            for item in items
            if item.get("session_id")
        ],
        total=int(total),
    )


@router.get("/sessions/{session_id}", response_model=SessionHistory)
def get_session(session_id: str) -> SessionHistory:
    """从 checkpointer 拉取会话历史。"""
    graph = get_hospital_graph()
    config = {"configurable": {"thread_id": session_id}}
    try:
        snap = graph.get_state(config)
        values = getattr(snap, "values", None) or {}
        raw_messages = values.get("messages") or []
        messages = [
            {
                "type": getattr(m, "type", "unknown"),
                "content": str(getattr(m, "content", m))[:4000],
            }
            for m in raw_messages
        ]
        if not messages:
            raise HTTPException(status_code=404, detail="会话不存在或无法读取")
        created_at = None
        created_raw = getattr(snap, "created_at", None)
        if created_raw:
            created_at = _parse_dt(created_raw)
        return SessionHistory(session_id=session_id, messages=messages, created_at=created_at)
    except HTTPException:
        raise
    except Exception as e:
        logger.warning("读取会话失败 | session=%s | %s", session_id, e)
        raise HTTPException(status_code=404, detail="会话不存在或无法读取") from e


@router.get("/hitl/pending", response_model=PendingHITLList)
def list_pending_hitl(
    status: Literal["pending", "approved", "rejected", "expired"] = "pending",
    limit: int = Query(50, ge=1, le=200),
) -> PendingHITLList:
    """医生待审批队列：只返回截断预览，不返回完整消息/草案（防 PHI 扩散）。"""
    rows = hitl_store.list_pending(status=status, limit=limit)
    items = [
        PendingHITLItem(
            hitl_token=str(row.get("hitl_token") or ""),
            session_id=str(row.get("session_id") or ""),
            message_preview=str(row.get("message_preview") or "")[:80],
            draft_preview=str(row.get("draft_preview") or "")[:80],
            # 进入审批队列的请求均为 L1 判定的 high（critical 直接拦截）
            risk_level=RiskLevel.HIGH,
            created_at=_parse_dt(row.get("created_at")),
            status=status,
        )
        for row in rows
        if row.get("hitl_token")
    ]
    return PendingHITLList(items=items, total=len(items))
