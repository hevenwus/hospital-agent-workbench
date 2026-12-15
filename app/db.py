"""PostgreSQL 连接与业务表（HITL / 知识库元数据）。

开发环境：Windows 本机 PostgreSQL 18 + pgvector，不用 Docker。
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Any, Generator

from app.config import get_settings

logger = logging.getLogger("hospital-agent.db")

_pool = None
_pool_failed = False

SCHEMA_SQL = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS hitl_pending (
    token       TEXT PRIMARY KEY,
    session_id  TEXT NOT NULL,
    message     TEXT NOT NULL,
    draft_reply TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at TIMESTAMPTZ,
    status      TEXT NOT NULL DEFAULT 'pending',
    doctor_id   TEXT,
    note        TEXT
);

CREATE INDEX IF NOT EXISTS idx_hitl_pending_status ON hitl_pending (status);

CREATE INDEX IF NOT EXISTS idx_hitl_pending_status_created
    ON hitl_pending (status, created_at DESC);

CREATE TABLE IF NOT EXISTS medical_docs (
    id          TEXT PRIMARY KEY,
    content     TEXT NOT NULL,
    category    TEXT,
    keywords    TEXT[] DEFAULT '{}',
    embedding   vector({dim}),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_medical_docs_category ON medical_docs (category);
"""


def schema_sql() -> str:
    """业务表 DDL。向量维度来自配置（PGVECTOR_DIM），保证与 embedding 维度一致。"""
    dim = int(get_settings().pgvector_dim or 1536)
    return SCHEMA_SQL.replace("{dim}", str(dim))


def _conninfo() -> str | None:
    s = get_settings()
    if not s.postgres_ready:
        return None
    return s.database_url.strip()


def get_pool():
    """进程级 ConnectionPool；失败则返回 None（调用方回退内存）。"""
    global _pool, _pool_failed
    if _pool_failed:
        return None
    if _pool is not None:
        return _pool

    conninfo = _conninfo()
    if not conninfo:
        _pool_failed = True
        logger.warning("DATABASE_URL 未配置，数据库功能关闭")
        return None

    try:
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        _pool = ConnectionPool(
            conninfo=conninfo,
            min_size=1,
            max_size=10,
            kwargs={
                "autocommit": True,
                "row_factory": dict_row,
                "prepare_threshold": 0,
            },
            open=True,
        )
        logger.info("PostgreSQL connection pool ready")
        return _pool
    except Exception as e:
        _pool_failed = True
        logger.exception("无法创建 PostgreSQL 连接池: %s", e)
        return None


@contextmanager
def db_conn() -> Generator[Any, None, None]:
    pool = get_pool()
    if pool is None:
        raise RuntimeError("PostgreSQL 不可用")
    with pool.connection() as conn:
        yield conn


def init_schema() -> bool:
    """创建业务表与 vector 扩展。成功 True，不可用 False。"""
    pool = get_pool()
    if pool is None:
        return False
    try:
        with pool.connection() as conn:
            conn.execute(schema_sql())
        logger.info("业务表 schema 已就绪 (hitl_pending, medical_docs)")
        return True
    except Exception as e:
        logger.exception("init_schema 失败: %s", e)
        return False


def ping() -> dict[str, Any]:
    """健康检查用。"""
    info: dict[str, Any] = {"configured": bool(_conninfo()), "ok": False}
    try:
        with db_conn() as conn:
            row = conn.execute("SELECT version() AS v").fetchone()
            info["ok"] = True
            info["version"] = (row or {}).get("v", "")[:80]
            try:
                conn.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
                info["pgvector"] = True
            except Exception:
                info["pgvector"] = False
    except Exception as e:
        info["error"] = str(e)
    return info
