"""LangGraph Checkpointer：Postgres 优先，失败回退 MemorySaver。"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("hospital-agent.checkpointer")

_checkpointer: Any = None
_backend: str = "none"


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
