"""Medical tools. Swap mocks for real HIS / drug DB in production."""
from __future__ import annotations

from datetime import date, timedelta

from langchain_core.tools import tool

from app.agents.rag import get_knowledge_store

# 相对日期生成（G-09）：号源永远是"今天之后"的未来日期，避免演示时全部过期。
_SLOT_TEMPLATE = {
    "神经内科": [(1, "09:00"), (1, "14:30"), (2, "10:00")],
    "心内科": [(1, "08:30"), (1, "15:00"), (2, "09:30")],
    "急诊": [],
    "普通内科": [(1, "09:30"), (1, "11:00"), (2, "09:00")],
}

_ALWAYS_OPEN = {"急诊": "随时可挂号（24 小时急诊）"}


def _slot_dates(department: str) -> list[str]:
    if department in _ALWAYS_OPEN:
        return [_ALWAYS_OPEN[department]]
    return [
        f"{(date.today() + timedelta(days=days)).isoformat()} {hhmm}"
        for days, hhmm in _SLOT_TEMPLATE.get(department, [])
    ]


_MOCK_DRUG_INTERACTIONS = {
    frozenset(["阿司匹林", "华法林"]): "高风险：联用显著增加出血风险，禁止常规联用。",
    frozenset(["布洛芬", "阿司匹林"]): "中风险：可能削弱阿司匹林心血管保护作用，建议间隔服用。",
    frozenset(["二甲双胍", "造影剂"]): "高风险：造影前后需停用二甲双胍，防止乳酸酸中毒。",
    frozenset(["aspirin", "warfarin"]): "高风险：阿司匹林与华法林联用显著增加出血风险，禁止常规联用。",
}


@tool
def check_drug_interaction(drug_a: str, drug_b: str) -> str:
    """检查两种药品之间是否存在已知相互作用。"""
    a, b = drug_a.strip(), drug_b.strip()
    key = frozenset([a, b])
    if key in _MOCK_DRUG_INTERACTIONS:
        return _MOCK_DRUG_INTERACTIONS[key]
    store = get_knowledge_store()
    ctx = store.as_context(f"{a} {b} 相互作用")
    return f"知识库检索结果：\n{ctx}\n\n（如无明确高风险记录，仍建议咨询药师或医生）"


@tool
def search_symptom_guide(symptoms: str) -> str:
    """根据症状描述检索分诊与就诊建议指南。"""
    store = get_knowledge_store()
    ctx = store.as_context(symptoms)
    return f"症状相关指南：\n{ctx}"


@tool
def query_appointment_slots(department: str, preferred_date: str | None = None) -> str:
    """查询指定科室的可预约号源。"""
    dept = department.strip()
    slots = _slot_dates(dept)
    if not slots:
        for k in _SLOT_TEMPLATE:
            if dept and (dept in k or k in dept):
                dept = k
                slots = _slot_dates(k)
                break
    if not slots:
        return f"未找到「{department}」的号源信息，请确认科室名称或转人工。"
    if preferred_date:
        filtered = [s for s in slots if preferred_date in s]
        if filtered:
            return f"{dept} 在 {preferred_date} 附近可用时段：{', '.join(filtered)}"
        return f"{dept} 在 {preferred_date} 暂无匹配号源。其他可用：{', '.join(slots)}"
    return f"{dept} 当前可预约时段：{', '.join(slots)}"


@tool
def check_insurance_coverage(service: str, insurance_type: str = "职工医保") -> str:
    """查询某项服务在指定医保类型下的大致报销情况。"""
    store = get_knowledge_store()
    ctx = store.as_context(f"{insurance_type} {service} 报销")
    return f"保险政策参考：\n{ctx}\n\n具体以当地定点医院结算为准。"


@tool
def medical_knowledge_search(query: str) -> str:
    """通用医疗知识库检索。"""
    store = get_knowledge_store()
    return store.as_context(query)


TRIAGE_TOOLS = [search_symptom_guide, medical_knowledge_search, check_drug_interaction]
APPOINTMENT_TOOLS = [query_appointment_slots, medical_knowledge_search]
INSURANCE_TOOLS = [check_insurance_coverage, medical_knowledge_search]
DRUG_TOOLS = [check_drug_interaction, medical_knowledge_search]
ALL_TOOLS = list({t.name: t for t in TRIAGE_TOOLS + APPOINTMENT_TOOLS + INSURANCE_TOOLS + DRUG_TOOLS}.values())
