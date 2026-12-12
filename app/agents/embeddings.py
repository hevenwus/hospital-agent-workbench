"""Embedding 工厂。无可用 API 时返回 None，RAG 自动走关键词。"""
from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any

logger = logging.getLogger("hospital-agent.embeddings")


@lru_cache
def get_embeddings() -> Any | None:
    from app.config import get_settings

    settings = get_settings()
    api_key = (settings.embedding_api_key or settings.deepseek_api_key or "").strip()
    base_url = (settings.embedding_base_url or "").strip() or None

    if not settings.embedding_api_key and not settings.embedding_base_url:
        logger.info("未配置 EMBEDDING_API_KEY/BASE_URL，向量检索关闭（关键词 RAG 仍可用）")
        return None

    try:
        from langchain_openai import OpenAIEmbeddings

        emb = OpenAIEmbeddings(
            model=settings.embedding_model,
            api_key=api_key,
            base_url=base_url,
            dimensions=settings.pgvector_dim
            if "text-embedding-3" in settings.embedding_model
            else None,
        )
        logger.info("Embeddings ready: model=%s", settings.embedding_model)
        return emb
    except Exception as e:
        logger.warning("Embeddings 初始化失败: %s", e)
        return None
