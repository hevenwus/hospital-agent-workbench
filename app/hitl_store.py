"""HITL 待审批存储：优先 PostgreSQL，失败回退进程内存。"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger("hospital-agent.hitl")

_memory: dict[str, dict[str, Any]] = {}


def save_pending(
    token: str,
    session_id: str,
    message: str,
    draft_reply: str,
) -> None:
    payload = {
        "session_id": session_id,
        "message": message,
        "draft_reply": draft_reply,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "pending",
    }
    try:
        from app.db import db_conn

        with db_conn() as conn:
            conn.execute(
                """
                INSERT INTO hitl_pending (token, session_id, message, draft_reply, status)
                VALUES (%s, %s, %s, %s, 'pending')
                ON CONFLICT (token) DO UPDATE SET
                    session_id = EXCLUDED.session_id,
                    message = EXCLUDED.message,
                    draft_reply = EXCLUDED.draft_reply,
                    status = 'pending',
                    resolved_at = NULL,
                    doctor_id = NULL,
                    note = NULL
                """,
                (token, session_id, message, draft_reply),
            )
        return
    except Exception as e:
        logger.warning("HITL 写库失败，回退内存: %s", e)
        _memory[token] = payload


def pop_pending(token: str) -> dict[str, Any] | None:
    """取出并标记为处理中；不存在返回 None。"""
    try:
        from app.db import db_conn

        with db_conn() as conn:
            row = conn.execute(
                """
                SELECT token, session_id, message, draft_reply, created_at, status
                FROM hitl_pending
                WHERE token = %s AND status = 'pending'
                """,
                (token,),
            ).fetchone()
            if not row:
                return _memory.pop(token, None)
            return {
                "session_id": row["session_id"],
                "message": row["message"],
                "draft_reply": row["draft_reply"],
                "created_at": str(row.get("created_at") or ""),
                "status": row["status"],
            }
    except Exception as e:
        logger.warning("HITL 读库失败，回退内存: %s", e)
        return _memory.pop(token, None)


def resolve(
    token: str,
    *,
    approved: bool,
    doctor_id: str,
    note: str | None,
) -> None:
    status = "approved" if approved else "rejected"
    try:
        from app.db import db_conn

        with db_conn() as conn:
            conn.execute(
                """
                UPDATE hitl_pending
                SET status = %s,
                    doctor_id = %s,
                    note = %s,
                    resolved_at = NOW()
                WHERE token = %s
                """,
                (status, doctor_id, note, token),
            )
    except Exception as e:
        logger.warning("HITL resolve 写库失败: %s", e)
    _memory.pop(token, None)
