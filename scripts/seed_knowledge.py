"""将 knowledge/medical_docs.json 写入 PostgreSQL medical_docs。

若配置了 EMBEDDING_API_KEY，会写入 embedding 列以启用向量检索；
否则仅写入文本 + keywords（ILIKE / 关键词检索仍可用）。

用法：
  python scripts/seed_knowledge.py
  python scripts/seed_knowledge.py --reembed
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

DOCS_PATH = ROOT / "knowledge" / "medical_docs.json"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--reembed",
        action="store_true",
        help="即使已有 embedding 也重新计算",
    )
    args = parser.parse_args()

    from app.config import get_settings
    from app.db import db_conn, init_schema

    settings = get_settings()
    if not settings.postgres_ready:
        print("ERROR: DATABASE_URL 未配置")
        return 1

    init_schema()

    docs = json.loads(DOCS_PATH.read_text(encoding="utf-8"))
    print(f"加载 {len(docs)} 条知识 → medical_docs")

    emb = None
    try:
        from app.agents.embeddings import get_embeddings

        emb = get_embeddings()
    except Exception as e:
        print("embedding 不可用:", e)

    with db_conn() as conn:
        for doc in docs:
            doc_id = doc["id"]
            content = doc["content"]
            category = doc.get("category")
            keywords = doc.get("keywords") or []

            embedding = None
            if emb is not None:
                existing = conn.execute(
                    "SELECT embedding IS NOT NULL AS has_emb FROM medical_docs WHERE id = %s",
                    (doc_id,),
                ).fetchone()
                need = args.reembed or not (existing and existing.get("has_emb"))
                if need:
                    print(f"  embed {doc_id} ...")
                    vec = emb.embed_query(content)
                    embedding = "[" + ",".join(str(float(x)) for x in vec) + "]"

            if embedding is not None:
                conn.execute(
                    """
                    INSERT INTO medical_docs (id, content, category, keywords, embedding, updated_at)
                    VALUES (%s, %s, %s, %s, %s::vector, NOW())
                    ON CONFLICT (id) DO UPDATE SET
                        content = EXCLUDED.content,
                        category = EXCLUDED.category,
                        keywords = EXCLUDED.keywords,
                        embedding = EXCLUDED.embedding,
                        updated_at = NOW()
                    """,
                    (doc_id, content, category, keywords, embedding),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO medical_docs (id, content, category, keywords, updated_at)
                    VALUES (%s, %s, %s, %s, NOW())
                    ON CONFLICT (id) DO UPDATE SET
                        content = EXCLUDED.content,
                        category = EXCLUDED.category,
                        keywords = EXCLUDED.keywords,
                        updated_at = NOW()
                    """,
                    (doc_id, content, category, keywords),
                )
            print(f"  upsert {doc_id}")

    print("OK — 知识库已写入")
    if emb is None:
        print("提示: 未配置 embedding，仅文本检索。配置 EMBEDDING_API_KEY 后加 --reembed 可补向量。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
