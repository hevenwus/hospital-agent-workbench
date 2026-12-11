"""Lightweight medical knowledge RAG. Swap for Chroma/PGVector in production."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from langchain_core.documents import Document

_KNOWLEDGE_PATH = Path(__file__).resolve().parents[2] / "knowledge" / "medical_docs.json"


class MedicalKnowledgeStore:
    """Keyword retrieval without embedding dependency."""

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
        query_lower = query.lower()
        scored: list[tuple[float, dict]] = []
        for doc in self._docs:
            score = 0.0
            content = doc.get("content", "")
            keywords = doc.get("keywords", [])
            for kw in keywords:
                if kw.lower() in query_lower:
                    score += 2.0
            for token in query_lower.split():
                if token and token in content.lower():
                    score += 0.5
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
                    },
                )
            )
        return results

    def as_context(self, query: str, top_k: int = 3) -> str:
        docs = self.search(query, top_k=top_k)
        if not docs:
            return "（知识库暂无直接匹配条目，请谨慎回答并建议就医）"
        return "\n".join(f"- {d.page_content}" for d in docs)


_store: MedicalKnowledgeStore | None = None


def get_knowledge_store() -> MedicalKnowledgeStore:
    global _store
    if _store is None:
        _store = MedicalKnowledgeStore()
    return _store
