"""补充回归：上游错误映射（502/503）、限流 429、CORS 白名单（G-16/17/19、P1 限流）。"""
from __future__ import annotations

import httpx
from fastapi.middleware.cors import CORSMiddleware
from langgraph.errors import GraphRecursionError

from app.agents import supervisor
from app.api import routes
from app.config import get_settings
from app.main import app as fastapi_app


def test_upstream_llm_error_maps_502(client, monkeypatch):
    def _boom(*a, **k):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(supervisor, "get_llm", _boom)
    r = client.post("/api/v1/chat", json={"message": "我头痛两天了"})
    assert r.status_code == 502
    body = r.json()
    assert body["detail"] == "智能助手暂时不可用，请稍后重试或联系人工。"
    raw = r.text
    assert "ConnectError" not in raw and "Traceback" not in raw and "connection refused" not in raw


def test_recursion_error_maps_503(client, monkeypatch):
    class _RecursiveGraph:
        def get_state(self, config):
            return None

        def invoke(self, *a, **k):
            raise GraphRecursionError("recursion limit reached")

    monkeypatch.setattr(supervisor, "get_hospital_graph", lambda: _RecursiveGraph())
    r = client.post("/api/v1/chat", json={"message": "我头痛两天了"})
    assert r.status_code == 503
    assert r.json()["detail"] == "服务繁忙，请稍后重试。"
    assert "GraphRecursionError" not in r.text


def test_rate_limit_429(client, monkeypatch):
    base = get_settings()
    monkeypatch.setattr(
        routes, "get_settings", lambda: base.model_copy(update={"rate_limit_per_minute": 2})
    )
    payload = {"message": "我头痛两天了", "session_id": "rl-sess"}

    assert client.post("/api/v1/chat", json=payload).status_code == 200
    assert client.post("/api/v1/chat", json=payload).status_code == 200
    third = client.post("/api/v1/chat", json=payload)
    assert third.status_code == 429
    assert "频繁" in third.json()["detail"]

    # 其他会话不受影响
    other = client.post("/api/v1/chat", json={"message": "我头痛", "session_id": "rl-other"})
    assert other.status_code == 200


def test_cors_wildcard_disables_credentials():
    options = [m.kwargs for m in fastapi_app.user_middleware if m.cls is CORSMiddleware]
    assert options, "未注册 CORSMiddleware"
    kw = options[0]
    assert kw["allow_origins"] == ["*"]
    assert kw["allow_credentials"] is False


def test_cors_explicit_whitelist_setting():
    base = get_settings()
    cfg = base.model_copy(update={"cors_allow_origins": "https://a.example, https://b.example"})
    assert cfg.cors_origins == ["https://a.example", "https://b.example"]

    prod = base.model_copy(update={"app_env": "production", "cors_allow_origins": ""})
    assert prod.cors_origins == []
