"""T9–T10：HITL 内存回退与审批一次性（并发）。"""
from __future__ import annotations

import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import hitl_store


def _save(token: str, session_id: str = "sess-1", draft: str = "草案正文") -> None:
    hitl_store.save_pending(
        token=token,
        session_id=session_id,
        message="直接给我开点阿司匹林处方吧",
        draft_reply=draft,
    )


def test_t9_save_pop_resolve_roundtrip():
    token = "hitl-000000000001"
    _save(token)

    pending = hitl_store.pop_pending(token)
    assert pending is not None
    assert pending["session_id"] == "sess-1"
    assert pending["draft_reply"] == "草案正文"
    assert pending["status"] == "pending"

    # 二次 pop：已被消费
    assert hitl_store.pop_pending(token) is None

    hitl_store.resolve(token, approved=True, doctor_id="doc-1", note="同意")
    stored = hitl_store._memory[token]
    assert stored["status"] == "approved"
    assert stored["doctor_id"] == "doc-1"
    assert stored["note"] == "同意"
    assert hitl_store.claim_pending(token, approved=True, doctor_id="doc-2") is None


def test_t9_list_pending_preview_truncated():
    token = "hitl-000000000002"
    _save(token, draft="长" * 200)
    rows = hitl_store.list_pending(status="pending")
    assert [r["hitl_token"] for r in rows] == [token]
    assert len(rows[0]["draft_preview"]) <= 81
    assert len(rows[0]["message_preview"]) <= 81


def test_t9_claim_pending_once_then_none():
    token = "hitl-000000000003"
    _save(token)
    first = hitl_store.claim_pending(token, approved=True, doctor_id="doc-1")
    assert first is not None and first["status"] == "approved"
    assert hitl_store.claim_pending(token, approved=False, doctor_id="doc-2") is None
    assert hitl_store._memory[token]["status"] == "approved"


def test_t10_concurrent_claim_only_one_wins():
    token = "hitl-00000000000a"
    _save(token)

    workers = 8
    barrier = threading.Barrier(workers)

    def _claim(idx: int):
        barrier.wait(timeout=10)
        return hitl_store.claim_pending(
            token, approved=idx % 2 == 0, doctor_id=f"doc-{idx}"
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(_claim, range(workers)))

    winners = [r for r in results if r is not None]
    assert len(winners) == 1, f"同 token 只能成功一次，实际 {len(winners)}"
    final = hitl_store._memory[token]
    assert final["status"] in ("approved", "rejected")
    assert final["doctor_id"] == f"doc-{results.index(winners[0])}"


def test_t10_api_double_decide_second_expired(client):
    token = "hitl-00000000000b"
    _save(token, session_id="sess-t10", draft="草案正文")

    first = client.post(
        "/api/v1/hitl/decide",
        json={"hitl_token": token, "approved": True, "doctor_id": "王医生"},
    )
    second = client.post(
        "/api/v1/hitl/decide",
        json={"hitl_token": token, "approved": True, "doctor_id": "李医生"},
    )

    assert first.status_code == 200
    assert first.json()["status"] == "approved"
    assert second.status_code == 200
    assert second.json()["status"] == "expired"
    assert second.json()["reply"] is None
    assert second.json()["session_id"] == ""


@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="需 TEST_DATABASE_URL 才能覆盖 Postgres 行级原子领取（G-05）",
)
def test_t10_postgres_atomic_claim(monkeypatch):
    """可选：真实 Postgres 上验证 `UPDATE ... WHERE status='pending'` 只成功一次。"""
    from app import db
    from app.config import get_settings

    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    get_settings.cache_clear()
    db._pool = None
    db._pool_failed = False
    try:
        assert db.init_schema() is True
        token = f"hitl-{uuid.uuid4().hex[:12]}"
        _save(token)
        barrier = threading.Barrier(4)

        def _claim(idx: int):
            barrier.wait(timeout=10)
            return hitl_store.claim_pending(
                token, approved=idx % 2 == 0, doctor_id=f"pg-doc-{idx}"
            )

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(_claim, range(4)))
        assert len([r for r in results if r is not None]) == 1
    finally:
        if db._pool is not None:
            db._pool.close()
        db._pool = None
        db._pool_failed = False
        monkeypatch.delenv("DATABASE_URL", raising=False)
        get_settings.cache_clear()
