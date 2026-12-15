"""T16–T17：中文检索召回与号源时效（数据层）。"""
from __future__ import annotations

import re
from datetime import date

import pytest

from app.agents.rag import get_knowledge_store
from app.agents.tools import ALL_TOOLS, query_appointment_slots

DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


@pytest.mark.parametrize(
    ("query", "expected_id"),
    [
        ("头痛", "symptom-001"),
        ("阿司匹林", "drug-001"),
        ("医保报销", "ins-001"),
        ("我头痛两天了，还有点低烧", "symptom-001"),
        ("阿司匹林和华法林能一起吃吗？", "drug-001"),
        ("职工医保看普通内科能报多少？", "ins-001"),
    ],
)
def test_t16_chinese_recall(query: str, expected_id: str):
    docs = get_knowledge_store().search(query, top_k=3)
    assert docs, f"中文查询未召回任何条目: {query}"
    ids = [d.metadata.get("id") for d in docs]
    assert expected_id in ids, f"{query} 期望命中 {expected_id}，实际 {ids}"


def test_t16_unrelated_query_returns_nothing():
    assert get_knowledge_store().search("qzxqzxv", top_k=3) == []


def test_t17_slots_are_future():
    today = date.today()
    for dept in ("神经内科", "心内科", "普通内科"):
        text = query_appointment_slots.invoke({"department": dept})
        found = DATE_RE.findall(text)
        assert found, f"{dept} 未返回任何带日期的号源: {text}"
        for raw in found:
            assert date.fromisoformat(raw) > today, f"{dept} 号源已过期: {raw}"


def test_t17_slot_tool_registered():
    names = {t.name for t in ALL_TOOLS}
    assert "query_appointment_slots" in names
