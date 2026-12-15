"""HITL 待审批存储：优先 PostgreSQL，失败回退进程内存。

并发语义（G-05）：审批必须一次成功——`claim_pending` 用单条
`UPDATE ... WHERE token=%s AND status='pending' RETURNING ...` 完成"领取 + 落定"，
同 token 第二次调用必然拿不到行（返回 None → 接口回 `expired`）。
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger("hospital-agent.hitl")

_memory: dict[str, dict[str, Any]] = {}
_memory_lock = threading.Lock()

_PREVIEW_LIMIT = 80
_ALLOWED_STATUS = ("pending", "approved", "rejected", "expired")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _preview(text: str, limit: int = _PREVIEW_LIMIT) -> str:
    text = (text or "").strip().replace("\n", " ")
    return text if len(text) <= limit else text[:limit] + "…"


def _normalize_status(value: str | None) -> str:
    status = (value or "").strip().lower()
    return status if status in _ALLOWED_STATUS else "pending"


def save_pending(
    token: str,
    session_id: str,
    message: str,
    draft_reply: str,
) -> None:
    """写入/重置为 pending。失败降级内存。"""
    payload = {
        "session_id": session_id,
        "message": message,
        "draft_reply": draft_reply,
        "created_at": _now_iso(),
        "status": "pending",
        "doctor_id": None,
        "note": None,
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
    with _memory_lock:
        _memory[token] = payload


def _row_to_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "session_id": row.get("session_id"),
        "message": row.get("message"),
        "draft_reply": row.get("draft_reply"),
        "created_at": str(row.get("created_at") or ""),
        "status": _normalize_status(row.get("status")),
        "doctor_id": row.get("doctor_id"),
        "note": row.get("note"),
    }


def _memory_claim(
    token: str,
    *,
    approved: bool | None,
    doctor_id: str | None,
    note: str | None,
) -> dict[str, Any] | None:
    with _memory_lock:
        item = _memory.get(token)
        if not item or item.get("status") != "pending":
            return None
        if approved is None:
            # 仅领取（兼容 pop_pending）：内部标记 expired 防重复消费，对外仍报 pending
            item["status"] = "expired"
        else:
            item["status"] = "approved" if approved else "rejected"
        item["resolved_at"] = _now_iso()
        if doctor_id is not None:
            item["doctor_id"] = doctor_id
        if note is not None:
            item["note"] = note
        claimed = dict(item)
        if approved is None:
            claimed["status"] = "pending"
        return claimed


def claim_pending(
    token: str,
    *,
    approved: bool,
    doctor_id: str,
    note: str | None = None,
) -> dict[str, Any] | None:
    """原子领取并落定审批结论；已被处理/不存在返回 None。"""
    status = "approved" if approved else "rejected"
    try:
        from app.db import db_conn

        with db_conn() as conn:
            row = conn.execute(
                """
                UPDATE hitl_pending
                SET status = %s,
                    doctor_id = %s,
                    note = %s,
                    resolved_at = NOW()
                WHERE token = %s AND status = 'pending'
                RETURNING session_id, message, draft_reply, created_at, status, doctor_id, note
                """,
                (status, doctor_id, note, token),
            ).fetchone()
        if row:
            return _row_to_dict(row)
        # DB 中无 pending 行：可能该 token 落在内存回退里
        return _memory_claim(token, approved=approved, doctor_id=doctor_id, note=note)
    except Exception as e:
        logger.warning("HITL 审批写库失败，回退内存: %s", e)
        return _memory_claim(token, approved=approved, doctor_id=doctor_id, note=note)


def pop_pending(token: str) -> dict[str, Any] | None:
    """兼容入口：原子领取（不落定终态）。已被处理返回 None。

    新代码请使用 `claim_pending`，它能在一次 SQL 中完成领取 + 落定。
    """
    try:
        from app.db import db_conn

        with db_conn() as conn:
            row = conn.execute(
                """
                UPDATE hitl_pending
                SET status = 'expired', resolved_at = NOW()
                WHERE token = %s AND status = 'pending'
                RETURNING session_id, message, draft_reply, created_at, status, doctor_id, note
                """,
                (token,),
            ).fetchone()
        if row:
            claimed = _row_to_dict(row)
            claimed["status"] = "pending"
            return claimed
    except Exception as e:
        logger.warning("HITL 读库失败，回退内存: %s", e)
    return _memory_claim(token, approved=None, doctor_id=None, note=None)


def resolve(
    token: str,
    *,
    approved: bool,
    doctor_id: str,
    note: str | None,
) -> None:
    """兼容入口：写入终态（幂等）。新代码请用 `claim_pending`。"""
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
    with _memory_lock:
        item = _memory.get(token)
        if item is not None:
            item["status"] = status
            item["doctor_id"] = doctor_id
            item["note"] = note
            item["resolved_at"] = _now_iso()


def list_pending(status: str = "pending", limit: int = 50) -> list[dict[str, Any]]:
    """审批队列（预览截断 80 字符，禁止返回全文）。"""
    wanted = _normalize_status(status)
    limit = max(1, min(int(limit or 50), 200))
    items: list[dict[str, Any]] = []
    try:
        from app.db import db_conn

        with db_conn() as conn:
            rows = conn.execute(
                """
                SELECT token, session_id, message, draft_reply, created_at, status
                FROM hitl_pending
                WHERE status = %s
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (wanted, limit),
            ).fetchall()
        for row in rows or []:
            items.append(
                {
                    "hitl_token": row.get("token"),
                    "session_id": row.get("session_id"),
                    "message_preview": _preview(row.get("message") or ""),
                    "draft_preview": _preview(row.get("draft_reply") or ""),
                    "created_at": row.get("created_at"),
                    "status": _normalize_status(row.get("status")),
                }
            )
        return items
    except Exception as e:
        logger.warning("HITL 队列读库失败，回退内存: %s", e)
    with _memory_lock:
        snapshot = list(_memory.items())
    for token, item in snapshot:
        if _normalize_status(item.get("status")) != wanted:
            continue
        items.append(
            {
                "hitl_token": token,
                "session_id": item.get("session_id"),
                "message_preview": _preview(item.get("message") or ""),
                "draft_preview": _preview(item.get("draft_reply") or ""),
                "created_at": item.get("created_at"),
                "status": _normalize_status(item.get("status")),
            }
        )
    items.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
    return items[:limit]
