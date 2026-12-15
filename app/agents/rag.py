"""Medical knowledge RAG: pgvector first, keyword fallback."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from langchain_core.documents import Document

from app.agents.zh_terms import normalize_query, score_text
from app.config import get_settings

logger = logging.getLogger("hospital-agent.rag")

_KNOWLEDGE_PATH = Path(__file__).resolve().parents[2] / "knowledge" / "medical_docs.json"


class KeywordKnowledgeStore:
    def __init__(self) -> None:
        self._docs: list[dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        if not _KNOWLEDGE_PATH.exists():
            self._docs = []
            return
        with open(_KNOWLEDGE_PATH, encoding="utf-8") as f:
            self._docs = json.load(f)

    def search(self, query: str, top_k: int = 3) -> list[Document]:
        scored: list[tuple[float, dict]] = []
        for doc in self._docs:
            score = score_text(query, doc.get("keywords"), doc.get("content", ""))
            if score > 0:
                scored.append((score, doc))
        scored.sort(key=lambda x: x[0], reverse=True)
        results = []
        for score, doc in scored[:top_k]:
            results.append(
                Document(
                    page_content=doc["content"],
                    metadata={
                        "id": doc.get("id"),
                        "category": doc.get("category"),
                        "score": score,
                        "source": "keyword",
                    },
                )
            )
        return results


class PgvectorKnowledgeStore:
    def search(self, query: str, top_k: int = 3) -> list[Document]:
        from app.db import db_conn

        docs: list[Document] = []
        try:
            from app.agents.embeddings import get_embeddings

            emb = get_embeddings()
            if emb is not None:
                vector = emb.embed_query(query)
                vec_literal = "[" + ",".join(str(float(x)) for x in vector) + "]"
                with db_conn() as conn:
                    rows = conn.execute(
                        """
                        SELECT id, content, category, keywords,
                               1 - (embedding <=> %s::vector) AS score
                        FROM medical_docs
                        WHERE embedding IS NOT NULL
                        ORDER BY embedding <=> %s::vector
                        LIMIT %s
                        """,
                        (vec_literal, vec_literal, top_k),
                    ).fetchall()
                for row in rows or []:
                    docs.append(
                        Document(
                            page_content=row["content"],
                            metadata={
                                "id": row["id"],
                                "category": row.get("category"),
                                "score": float(row.get("score") or 0),
                                "source": "pgvector",
                            },
                        )
                    )
                if docs:
                    return docs
        except Exception as e:
            logger.debug("pgvector search skip: %s", e)

        try:
            normalized = normalize_query(query)
            tokens = [t for t in dict.fromkeys(normalized.lower().split()) if len(t) >= 2][:10]
            if not tokens:
                tokens = [normalized.lower()]
            patterns = [f"%{t}%" for t in tokens]
            with db_conn() as conn:
                rows = conn.execute(
                    """
                    SELECT id, content, category, keywords
                    FROM medical_docs
                    WHERE content ILIKE ANY(%s)
                       OR category ILIKE ANY(%s)
                       OR EXISTS (
                            SELECT 1 FROM unnest(keywords) kw WHERE kw ILIKE ANY(%s)
                       )
                    LIMIT %s
                    """,
                    (patterns, patterns, patterns, top_k * 3),
                ).fetchall()
            ranked: list[tuple[float, dict]] = []
            for row in rows or []:
                score = score_text(query, row.get("keywords"), row.get("content") or "")
                ranked.append((max(score, 0.1), row))
            ranked.sort(key=lambda x: x[0], reverse=True)
            for score, row in ranked[:top_k]:
                docs.append(
                    Document(
                        page_content=row["content"],
                        metadata={
                            "id": row["id"],
                            "category": row.get("category"),
                            "score": score,
                            "source": "postgres-keyword",
                        },
                    )
                )
        except Exception as e:
            logger.warning("Postgres keyword search failed: %s", e)

        return docs


class MedicalKnowledgeStore:
    def __init__(self) -> None:
        self._keyword = KeywordKnowledgeStore()
        self._pg = PgvectorKnowledgeStore()
        self._backend = "keyword"

    def search(self, query: str, top_k: int = 3) -> list[Document]:
        settings = get_settings()
        if settings.use_pgvector_rag and settings.postgres_ready:
            try:
                docs = self._pg.search(query, top_k=top_k)
                if docs:
                    self._backend = docs[0].metadata.get("source", "postgres")
                    return docs
            except Exception as e:
                logger.warning("pg RAG failed, keyword fallback: %s", e)

        self._backend = "keyword"
        return self._keyword.search(query, top_k=top_k)

    def as_context(self, query: str, top_k: int = 3) -> str:
        docs = self.search(query, top_k=top_k)
        if not docs:
            return "（知识库暂无直接匹配条目，请谨慎回答并建议就医）"
        return "\n".join(f"- {d.page_content}" for d in docs)

    @property
    def backend(self) -> str:
        return self._backend


_store: MedicalKnowledgeStore | None = None


def get_knowledge_store() -> MedicalKnowledgeStore:
    global _store
    if _store is None:
        _store = MedicalKnowledgeStore()
    return _store
