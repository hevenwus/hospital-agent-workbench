"""初始化 PostgreSQL：扩展、业务表、LangGraph checkpoint 表。

用法（Windows PowerShell）：
  .\\.venv\\Scripts\\Activate.ps1
  python scripts/init_db.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")


def main() -> int:
    from app.config import get_settings
    from app.db import init_schema, ping

    settings = get_settings()
    if not settings.postgres_ready:
        print("ERROR: 请先在 .env 中配置 DATABASE_URL")
        return 1

    print("ping ...")
    info = ping()
    print(info)
    if not info.get("ok"):
        print("ERROR: 无法连接 PostgreSQL，请检查服务与连接串")
        return 1

    print("init schema ...")
    if not init_schema():
        print("ERROR: schema 初始化失败")
        return 1

    print("setup LangGraph PostgresSaver ...")
    try:
        from app.agents.checkpointer import get_checkpointer, get_checkpointer_backend

        get_checkpointer()
        print("checkpointer backend:", get_checkpointer_backend())
    except Exception as e:
        print("WARN: checkpointer setup 失败（可稍后在启动时重试）:", e)

    print("OK — 数据库已就绪")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
