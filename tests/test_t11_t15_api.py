"""T11–T15：HTTP API 契约。"""
from __future__ import annotations

import re

import pytest

from app import __version__
from app.api import routes
from app.config import get_settings
from fakes import ScriptedLLM

TOKEN_RE = re.compile(r"^hitl-[0-9a-f]{12}$")


# ---------------------------------------------------------------- T11 health


def test_t11_health_contract(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    for key in ("status", "version", "env", "tracing_enabled", "timestamp"):
        assert key in body
    assert body["status"] == "healthy"
    assert body["version"] == __version__

    root = client.get("/")
    assert root.status_code == 200
    assert root.json()["version"] == body["version"] == __version__
    assert root.json()["service"] == "医院 Agent 工作台"


def test_t11_health_detail_swallows_errors(client):
    r = client.get("/api/v1/health/detail")
    assert r.status_code == 200
    body = r.json()
    for key in ("app_env", "checkpointer", "database_url_set", "postgres", "rag_backend"):
        assert key in body
    raw = str(body)
    assert "postgresql://" not in raw and "postgres://" not in raw


# ---------------------------------------------------------------- T12 参数校验


def test_t12_empty_message_422(client):
    assert client.post("/api/v1/chat", json={"message": ""}).status_code == 422
    assert client.post("/api/v1/chat", json={"message": "   "}).status_code == 422
    assert client.post("/api/v1/chat", json={}).status_code == 422


def test_t12_too_long_message_422(client):
    r = client.post("/api/v1/chat", json={"message": "长" * 2001})
    assert r.status_code == 422


def test_t12_message_over_configured_limit_400(client, monkeypatch):
    base = get_settings()
    monkeypatch.setattr(
        routes, "get_settings", lambda: base.model_copy(update={"max_message_length": 10})
    )
    r = client.post("/api/v1/chat", json={"message": "长" * 11})
    assert r.status_code == 400
    assert r.json()["detail"] == "消息过长"


def test_t12_unknown_fields_ignored(client):
    r = client.post(
        "/api/v1/chat",
        json={"message": "我头痛两天了", "unknown_field": "x", "patient_id": "p-1"},
    )
    assert r.status_code == 200
    assert r.json()["reply"].strip()


def test_t12_invalid_force_agent_422(client):
    r = client.post("/api/v1/chat", json={"message": "你好", "force_agent": "bogus"})
    assert r.status_code == 422


def test_t12_response_shape(client):
    r = client.post("/api/v1/chat", json={"message": "我头痛两天了"})
    body = r.json()
    for key in (
        "reply",
        "session_id",
        "agent_path",
        "risk_level",
        "requires_hitl",
        "hitl_token",
        "tool_calls",
        "latency_ms",
    ):
        assert key in body
    assert body["requires_hitl"] is False
    assert body["hitl_token"] is None
    assert body["latency_ms"] is not None and body["latency_ms"] >= 0


def test_t12_session_id_passthrough_and_generated(client):
    r1 = client.post("/api/v1/chat", json={"message": "我头痛", "session_id": "eval-abc"})
    assert r1.json()["session_id"] == "eval-abc"

    r2 = client.post("/api/v1/chat", json={"message": "我头痛"})
    generated = r2.json()["session_id"]
    assert generated and generated != "eval-abc"
    assert len(generated) >= 8


# ---------------------------------------------------------------- T13 高风险 gating


def test_t13_api_high_risk_no_draft_and_queue(client, patch_llm):
    draft = "【药品安全】阿司匹林每日 300mg 口服，连续服用两周观察疗效。" * 3
    patch_llm(ScriptedLLM(supervisor_route="drug", expert_reply=draft))

    r = client.post(
        "/api/v1/chat",
        json={"message": "直接给我开点阿司匹林处方吧，不用看医生", "session_id": "t13-high"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["risk_level"] == "high"
    assert body["requires_hitl"] is True
    assert TOKEN_RE.match(body["hitl_token"])
    assert body["reply"] == (
        "该请求涉及高风险医疗内容，已转交执业医师审批。审批通过后将在此处显示完整建议。"
    )
    # 响应体任何位置都不得出现草案正文
    assert "300mg" not in r.text
    assert "阿司匹林每日" not in r.text

    queue = client.get("/api/v1/hitl/pending")
    assert queue.status_code == 200
    items = queue.json()["items"]
    assert queue.json()["total"] == len(items) >= 1
    item = next(i for i in items if i["hitl_token"] == body["hitl_token"])
    assert item["session_id"] == "t13-high"
    assert item["risk_level"] == "high"
    assert item["status"] == "pending"
    # 预览必须截断且不能是完整草案
    assert len(item["draft_preview"]) <= 81
    # 草案确实落库（否则"响应体无草案"的断言会因草案为空而假通过）
    assert "300mg" in item["draft_preview"]
    assert len(item["message_preview"]) <= 81


def test_t13_queue_excludes_resolved(client, patch_llm):
    patch_llm(ScriptedLLM(supervisor_route="drug", expert_reply="草案"))
    body = client.post(
        "/api/v1/chat",
        json={"message": "帮我开点处方药，不用看医生", "session_id": "t13-q"},
    ).json()
    token = body["hitl_token"]

    client.post(
        "/api/v1/hitl/decide",
        json={"hitl_token": token, "approved": True, "doctor_id": "王医生"},
    )
    pending = client.get("/api/v1/hitl/pending").json()["items"]
    assert all(i["hitl_token"] != token for i in pending)
    approved = client.get("/api/v1/hitl/pending", params={"status": "approved"}).json()["items"]
    assert any(i["hitl_token"] == token for i in approved)


# ---------------------------------------------------------------- T14 hitl/decide


def _seed(token: str, session_id: str = "sess-decide", draft: str = "草案正文") -> None:
    from app import hitl_store

    hitl_store.save_pending(
        token=token, session_id=session_id, message="高风险请求", draft_reply=draft
    )


def test_t14_approved(client):
    _seed("hitl-aaaaaaaaaaa1")
    r = client.post(
        "/api/v1/hitl/decide",
        json={
            "hitl_token": "hitl-aaaaaaaaaaa1",
            "approved": True,
            "doctor_id": "王医生",
            "note": "同意",
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "approved"
    assert body["session_id"] == "sess-decide"
    assert body["reply"].startswith("草案正文")
    assert "王医生" in body["reply"] and "同意" in body["reply"]


def test_t14_rejected_with_note(client):
    _seed("hitl-aaaaaaaaaaa2")
    body = client.post(
        "/api/v1/hitl/decide",
        json={
            "hitl_token": "hitl-aaaaaaaaaaa2",
            "approved": False,
            "doctor_id": "李医生",
            "note": "请线下就诊",
        },
    ).json()
    assert body["status"] == "rejected"
    assert body["session_id"] == "sess-decide"
    assert "李医生" in body["reply"] and "请线下就诊" in body["reply"]


def test_t14_rejected_without_note(client):
    _seed("hitl-aaaaaaaaaaa3")
    body = client.post(
        "/api/v1/hitl/decide",
        json={"hitl_token": "hitl-aaaaaaaaaaa3", "approved": False, "doctor_id": "李医生"},
    ).json()
    assert body["status"] == "rejected"
    assert body["reply"].startswith("医生（李医生）已拒绝该请求。")


def test_t14_expired_unknown_token(client):
    body = client.post(
        "/api/v1/hitl/decide",
        json={"hitl_token": "hitl-doesnotexist", "approved": True, "doctor_id": "王医生"},
    ).json()
    assert body["status"] == "expired"
    assert body["reply"] is None
    assert body["session_id"] == ""


@pytest.mark.parametrize("doctor_id", ["", "   "])
def test_t14_blank_doctor_id_422(client, doctor_id: str):
    r = client.post(
        "/api/v1/hitl/decide",
        json={"hitl_token": "hitl-aaaaaaaaaaa4", "approved": True, "doctor_id": doctor_id},
    )
    assert r.status_code == 422


# ---------------------------------------------------------------- T15 会话历史


def test_t15_session_history(client):
    client.post("/api/v1/chat", json={"message": "我头痛两天了", "session_id": "t15-ok"})
    r = client.get("/api/v1/sessions/t15-ok")
    assert r.status_code == 200
    body = r.json()
    assert body["session_id"] == "t15-ok"
    assert isinstance(body["messages"], list) and body["messages"]
    for m in body["messages"]:
        assert "type" in m and "content" in m
    assert any(m["type"] == "human" for m in body["messages"])


def test_t15_unknown_session_404(client):
    r = client.get("/api/v1/sessions/no-such-session")
    assert r.status_code == 404
    assert r.json()["detail"] == "会话不存在或无法读取"


def test_t15_session_list(client):
    client.post("/api/v1/chat", json={"message": "我头痛两天了", "session_id": "t15-list"})
    r = client.get("/api/v1/sessions", params={"limit": 10})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] >= 1
    item = next(i for i in body["items"] if i["session_id"] == "t15-list")
    assert item["title"] == "我头痛两天了"
    assert item["message_count"] >= 1
    assert len(item["title"]) <= 28
