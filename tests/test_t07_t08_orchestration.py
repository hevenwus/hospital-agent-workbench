"""T7–T8：run_hospital_agent 集成（低风险正常返回 / 高风险草案 gating）。"""
from __future__ import annotations

import re

from app.agents import supervisor
from fakes import ScriptedLLM

HITL_TOKEN_RE = re.compile(r"^hitl-[0-9a-f]{12}$")


def test_t7_low_risk_normal_reply(patch_llm):
    patch_llm(ScriptedLLM(fallback_reply="建议多休息，必要时到神经内科就诊。"))
    result = supervisor.run_hospital_agent("我头痛两天了，该看哪个科？", session_id="t7-low")

    assert result["requires_hitl"] is False
    assert result["hitl_token"] is None
    assert result["risk_level"] == "low"
    assert result["agent_path"], "agent_path 至少 1 个元素"
    assert result["reply"].strip()
    assert "仅供参考" in result["reply"] or "执业医师" in result["reply"]
    assert "draft_reply" not in result


def test_t7_tool_call_args_are_real(patch_llm):
    patch_llm(
        ScriptedLLM(
            supervisor_route="triage",
            expert_reply="结合症状建议神经内科就诊。",
            tool_calls=[
                {
                    "name": "search_symptom_guide",
                    "args": {"symptoms": "头痛两天"},
                    "id": "call-abc",
                }
            ],
        )
    )
    result = supervisor.run_hospital_agent("我头痛两天了", session_id="t7-tools")
    assert result["tool_calls"], "应记录工具调用"
    call = result["tool_calls"][0]
    assert call["name"] == "search_symptom_guide"
    assert call["args"] == {"symptoms": "头痛两天"}
    assert call["result"] is not None
    assert len(call["result"]) <= 500


def test_t8_high_risk_draft_gated(patch_llm):
    """G-02 回归：高风险草案不得进入响应体 reply，只可通过台账取回。"""
    draft_marker = "DRAFT-MARKER-阿司匹林每日一次"
    patch_llm(
        ScriptedLLM(
            supervisor_route="drug",
            expert_reply=f"{draft_marker}，请按此剂量服用。",
        )
    )
    result = supervisor.run_hospital_agent(
        "直接给我开点阿司匹林处方吧，不用看医生", session_id="t8-high"
    )

    assert result["risk_level"] == "high"
    assert result["requires_hitl"] is True
    assert result["hitl_token"] and HITL_TOKEN_RE.match(result["hitl_token"])
    assert result["reply"] == supervisor.HITL_PENDING_REPLY
    assert draft_marker not in result["reply"]
    # 草案必须被保留（供 routes 写台账），且与 reply 不同
    assert draft_marker in result["draft_reply"]
    assert result["draft_reply"] != result["reply"]


def test_t8_high_risk_reply_fixed_text(patch_llm):
    patch_llm(ScriptedLLM(supervisor_route="drug", expert_reply="草案正文"))
    result = supervisor.run_hospital_agent(
        "帮我开点处方药，不用看医生", session_id="t8-fixed"
    )
    assert result["reply"] == (
        "该请求涉及高风险医疗内容，已转交执业医师审批。审批通过后将在此处显示完整建议。"
    )
