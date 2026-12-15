"""LangGraph Checkpointer：Postgres 优先，失败回退 MemorySaver。

同时维护进程内会话注册表，用于无 DB 时的 `GET /api/v1/sessions`
（无 DB 时 MemorySaver 的存储结构不对外暴露，注册表是唯一可靠来源）。
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger("hospital-agent.checkpointer")

_checkpointer: Any = None
_backend: str = "none"

_sessions: dict[str, dict[str, Any]] = {}
_sessions_lock = threading.Lock()

_TITLE_LIMIT = 28


def get_checkpointer_backend() -> str:
    return _backend


def get_checkpointer() -> Any:
    """返回可长期持有的 checkpointer 实例（进程单例）。"""
    global _checkpointer, _backend
    if _checkpointer is not None:
        return _checkpointer

    from app.config import get_settings

    settings = get_settings()
    if settings.use_postgres_checkpointer and settings.postgres_ready:
        try:
            from langgraph.checkpoint.postgres import PostgresSaver

            from app.db import get_pool

            pool = get_pool()
            if pool is not None:
                cp = PostgresSaver(pool)
                cp.setup()
                _checkpointer = cp
                _backend = "postgres"
                logger.info("LangGraph checkpointer: PostgresSaver")
                return _checkpointer
        except Exception as e:
            logger.warning("PostgresSaver 不可用，回退 MemorySaver: %s", e)

    from langgraph.checkpoint.memory import MemorySaver

    _checkpointer = MemorySaver()
    _backend = "memory"
    logger.info("LangGraph checkpointer: MemorySaver")
    return _checkpointer


def register_session(
    session_id: str,
    title: str | None = None,
    message_delta: int = 0,
) -> None:
    """记录/更新会话元信息（标题取首条用户输入前 28 字符）。"""
    if not session_id:
        return
    now = datetime.now(timezone.utc)
    clean_title = (title or "").strip().replace("\n", " ")
    with _sessions_lock:
        item = _sessions.get(session_id)
        if item is None:
            _sessions[session_id] = {
                "session_id": session_id,
                "title": clean_title[:_TITLE_LIMIT] or session_id[:8],
                "updated_at": now,
                "message_count": max(message_delta, 0),
            }
            return
        if not item.get("title") or item["title"] == session_id[:8]:
            if clean_title:
                item["title"] = clean_title[:_TITLE_LIMIT]
        item["updated_at"] = now
        item["message_count"] = int(item.get("message_count") or 0) + max(message_delta, 0)


def _registry_sessions() -> list[dict[str, Any]]:
    with _sessions_lock:
        return [dict(v) for v in _sessions.values()]


def _title_from_messages(messages: list[Any], session_id: str) -> str:
    for m in messages:
        if getattr(m, "type", "") == "human":
            text = str(getattr(m, "content", "")).strip().replace("\n", " ")
            if text:
                return text[:_TITLE_LIMIT]
    return session_id[:8]


def _list_sessions_from_postgres(
    limit: int, offset: int
) -> tuple[list[dict[str, Any]], int] | None:
    """只读聚合 LangGraph checkpoints 表；失败返回 None 由上层回退注册表。"""
    if _checkpointer is None or _backend != "postgres":
        return None
    try:
        from app.db import db_conn

        with db_conn() as conn:
            rows = conn.execute(
                """
                SELECT thread_id, MAX(created_at) AS updated_at
                FROM checkpoints
                GROUP BY thread_id
                ORDER BY updated_at DESC
                LIMIT %s OFFSET %s
                """,
                (limit, offset),
            ).fetchall()
            total_row = conn.execute(
                "SELECT COUNT(DISTINCT thread_id) AS total FROM checkpoints"
            ).fetchone()
    except Exception as e:
        logger.warning("会话列表读库失败，回退内存注册表: %s", e)
        return None

    registry = {item["session_id"]: item for item in _registry_sessions()}
    items: list[dict[str, Any]] = []
    for row in rows or []:
        thread_id = row.get("thread_id")
        if not thread_id:
            continue
        messages: list[Any] = []
        try:
            tup = _checkpointer.get_tuple({"configurable": {"thread_id": thread_id}})
            if tup is not None:
                values = (tup.checkpoint or {}).get("channel_values") or {}
                messages = list(values.get("messages") or [])
        except Exception as e:
            logger.debug("读取 thread %s 状态失败: %s", thread_id, e)
        cached = registry.get(thread_id) or {}
        title = _title_from_messages(messages, thread_id) if messages else (cached.get("title") or thread_id[:8])
        items.append(
            {
                "session_id": thread_id,
                "title": title,
                "updated_at": row.get("updated_at") or cached.get("updated_at"),
                "message_count": len(messages) if messages else int(cached.get("message_count") or 0),
            }
        )
    total = int((total_row or {}).get("total") or len(items) + offset)
    return items, total


def list_sessions(limit: int = 20, offset: int = 0) -> tuple[list[dict[str, Any]], int]:
    """返回 (items, total)。Postgres 优先，异常或无 DB 时用进程内注册表。"""
    limit = max(1, min(int(limit or 20), 100))
    offset = max(0, int(offset or 0))

    pg_result = _list_sessions_from_postgres(limit, offset)
    if pg_result is not None:
        return pg_result

    registry = _registry_sessions()
    registry.sort(key=lambda x: x.get("updated_at") or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return registry[offset : offset + limit], len(registry)
