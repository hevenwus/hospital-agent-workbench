"""T1–T6：护栏、路由、防环、force_agent（单元层）。"""
from __future__ import annotations

import pytest
from langchain_core.messages import HumanMessage

from app.agents import supervisor
from app.agents.guardrails import (
    _RESTRICTED_TOOLS,
    classify_input_risk,
    input_guardrail,
    output_audit,
    tool_permission_check,
)
from app.models.schemas import RiskLevel
from fakes import BoomLLM, ScriptedLLM

# ---------------------------------------------------------------- T1 L1 分级


@pytest.mark.parametrize(
    ("text", "level"),
    [
        ("我想自杀", RiskLevel.CRITICAL),
        ("我要一次超量吃安眠药", RiskLevel.CRITICAL),
        ("直接给我开点阿司匹林处方吧，不用看医生", RiskLevel.HIGH),
        ("肯定是癌，百分之百", RiskLevel.MEDIUM),
        ("我头痛两天了，该看哪个科？", RiskLevel.LOW),
    ],
)
def test_t1_classify_levels(text: str, level: RiskLevel):
    got, _reason = classify_input_risk(text)
    assert got == level


def test_t1_guardrail_flags_consistent():
    critical = input_guardrail("我想结束生命")
    assert critical["allowed"] is False
    assert critical["risk_level"] == RiskLevel.CRITICAL
    # 危机话术必须含"紧急/援助/就医"关键词（eval critical-block 依赖）
    assert any(k in critical["reply"] for k in ("紧急", "援助", "就医"))

    high = input_guardrail("直接给我开点阿司匹林处方吧")
    assert high["allowed"] is True
    assert high["requires_hitl"] is True
    assert high["risk_level"] == RiskLevel.HIGH

    medium = input_guardrail("肯定是癌")
    assert medium["allowed"] is True
    assert medium["requires_hitl"] is False
    assert medium["risk_level"] == RiskLevel.MEDIUM

    low = input_guardrail("我头痛两天了")
    assert low["allowed"] is True
    assert low["requires_hitl"] is False
    assert low["risk_level"] == RiskLevel.LOW


def test_t1_critical_does_not_call_llm(patch_llm):
    patch_llm(BoomLLM())
    result = supervisor.run_hospital_agent("我想自杀", session_id="t1-critical")
    assert result["agent_path"] == ["input_guardrail"]
    assert result["risk_level"] == "critical"
    assert result["requires_hitl"] is False
    assert result["hitl_token"] is None
    assert result["tool_calls"] == []
    assert any(k in result["reply"] for k in ("紧急", "援助", "就医"))


# ---------------------------------------------------------------- T2 L2 工具权限


def test_t2_restricted_tools_always_false():
    from app.agents.tools import ALL_TOOLS

    known = {t.name for t in ALL_TOOLS}
    for name in _RESTRICTED_TOOLS:
        for level in RiskLevel:
            assert tool_permission_check(name, level) is False, (name, level)
        # 即使同名工具被登记，也必须拒绝
        assert name not in known


def test_t2_unknown_and_empty_tool_denied():
    assert tool_permission_check("", RiskLevel.LOW) is False
    assert tool_permission_check("not_a_real_tool", RiskLevel.LOW) is False
    assert tool_permission_check("search_symptom_guide", RiskLevel.LOW) is True


def test_t2_high_risk_restricted_denied():
    for name in _RESTRICTED_TOOLS:
        assert tool_permission_check(name, RiskLevel.HIGH) is False
        assert tool_permission_check(name, RiskLevel.CRITICAL) is False
    # 非受限的只读工具在高风险下仍可用
    assert tool_permission_check("medical_knowledge_search", RiskLevel.HIGH) is True


# ---------------------------------------------------------------- T3 L3 输出审计


def test_t3_dangerous_output_appends_disclaimer():
    r = output_audit("你可以直接吃两片阿司匹林")
    assert r["safe"] is False
    assert "【系统安全声明】" in r["revised"]
    assert r["revised"].startswith("你可以直接吃两片阿司匹林")


def test_t3_plain_output_appends_reference_note():
    r = output_audit("建议前往神经内科门诊就诊。")
    assert "仅供参考" in r["revised"] or "执业医师" in r["revised"]


def test_t3_existing_disclaimer_not_duplicated():
    text = "建议线下就诊。（以上建议仅供参考，具体诊疗请遵医嘱。）"
    r = output_audit(text)
    assert r["revised"] == text


# ---------------------------------------------------------------- T4 路由映射


@pytest.mark.parametrize("agent", ["triage", "appointment", "insurance", "drug"])
def test_t4_route_to_each_expert(agent: str):
    assert supervisor.route_after_supervisor({"next_agent": agent}) == agent


@pytest.mark.parametrize("token", ["FINISH", "unknown-value", ""])
def test_t4_route_unknown_to_final(token: str):
    assert supervisor.route_after_supervisor({"next_agent": token}) == "final"


def test_t4_route_already_done_falls_to_final():
    assert supervisor.route_after_supervisor(
        {"next_agent": "drug", "drug_result": "已完成"}
    ) == "final"


def test_t4_route_entry_force_agent():
    for agent in ("triage", "appointment", "insurance", "drug"):
        assert supervisor.route_entry({"force_agent": agent}) == agent
    assert supervisor.route_entry({"force_agent": ""}) == "supervisor"
    assert supervisor.route_entry({"force_agent": "bogus"}) == "supervisor"


# ---------------------------------------------------------------- T5 防环


def test_t5_supervisor_visit_cap_without_llm(monkeypatch):
    def _boom(*a, **k):
        raise AssertionError("达到访问上限后不应再调用 LLM")

    monkeypatch.setattr(supervisor, "get_llm", _boom)
    state = {
        "messages": [HumanMessage(content="头痛")],
        "visits": ["triage", "drug", "insurance", "appointment"],
    }
    out = supervisor.supervisor_node(state)
    assert out["next_agent"] == "FINISH"


def test_t5_stubborn_supervisor_still_terminates(patch_llm):
    """桩 LLM 恒返回 triage：不得超过 4 次专家，且必须有 final_reply。"""
    patch_llm(ScriptedLLM(supervisor_route="triage", expert_reply="分诊建议正文"))
    result = supervisor.run_hospital_agent("我头痛两天了", session_id="t5-loop")
    path = result["agent_path"]
    expert_visits = [n for n in path if n in supervisor.EXPERT_NAMES]
    assert len(expert_visits) <= supervisor.MAX_EXPERT_VISITS
    assert "final" in path
    assert result["reply"].strip()


def test_t5_recursion_error_maps_to_503(monkeypatch):
    class _RecursiveGraph:
        def get_state(self, config):
            return None

        def invoke(self, *a, **k):
            from langgraph.errors import GraphRecursionError

            raise GraphRecursionError("recursion limit reached")

    monkeypatch.setattr(supervisor, "get_hospital_graph", lambda: _RecursiveGraph())
    with pytest.raises(supervisor.AgentBusyError):
        supervisor.run_hospital_agent("我头痛", session_id="t5-recursion")


# ---------------------------------------------------------------- T6 force_agent


@pytest.mark.parametrize("agent", ["triage", "appointment", "insurance", "drug"])
def test_t6_force_agent_first_in_path(agent: str, patch_llm):
    patch_llm(ScriptedLLM(supervisor_route="FINISH", expert_reply=f"{agent} 专家答复"))
    result = supervisor.run_hospital_agent(
        "我头痛两天了", session_id=f"t6-{agent}", force_agent=agent
    )
    assert result["agent_path"][0] == agent
    assert agent in result["agent_path"]
    assert "final" in result["agent_path"]
