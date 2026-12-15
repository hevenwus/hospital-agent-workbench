"""pytest 全局装配。

硬约束（规范 §13.1）：
1. 必须在**任何 `app.*` 导入之前**设置 `DEEPSEEK_API_KEY`；
2. 清空 `DATABASE_URL`，全部走内存回退，不依赖 Postgres；
3. 全程 monkeypatch LLM，不访问外部网络。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
for p in (str(ROOT), str(TESTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

# --- 必须早于 app.* 导入 ---
os.environ.setdefault("DEEPSEEK_API_KEY", "test-key")
os.environ.pop("DATABASE_URL", None)
os.environ["APP_ENV"] = "development"
os.environ["USE_POSTGRES_CHECKPOINTER"] = "false"
os.environ["USE_PGVECTOR_RAG"] = "false"
os.environ["HITL_ENABLED"] = "true"
os.environ["HITL_AUTO_APPROVE"] = "false"
# 默认关闭限流，仅 429 用例局部开启
os.environ["RATE_LIMIT_PER_MINUTE"] = "0"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

import pytest  # noqa: E402

from fakes import ScriptedLLM  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_process_state():
    """清理进程内全局状态，避免用例间串扰。"""
    from app import hitl_store
    from app.agents import checkpointer
    from app.api import routes

    hitl_store._memory.clear()
    checkpointer._sessions.clear()
    routes._rate_buckets.clear()
    yield
    hitl_store._memory.clear()
    checkpointer._sessions.clear()
    routes._rate_buckets.clear()


@pytest.fixture(autouse=True)
def fake_llm(monkeypatch) -> ScriptedLLM:
    """默认桩：supervisor 直接 FINISH，走 final 兜底。"""
    from app.agents import supervisor

    stub = ScriptedLLM()
    monkeypatch.setattr(supervisor, "get_llm", lambda *a, **k: stub)
    return stub


@pytest.fixture
def patch_llm(monkeypatch):
    """安装自定义 LLM 桩的工厂。"""

    def _install(stub) -> ScriptedLLM:
        from app.agents import supervisor

        monkeypatch.setattr(supervisor, "get_llm", lambda *a, **k: stub)
        return stub

    return _install


@pytest.fixture
def client(client_factory):
    with client_factory() as c:
        yield c


@pytest.fixture
def client_factory():
    """构造 TestClient（触发 lifespan，但不会连接外部依赖）。"""
    from fastapi.testclient import TestClient

    from app.main import app

    def _make():
        return TestClient(app)

    return _make
