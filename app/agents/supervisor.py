"""Multi-agent Supervisor + expert workers — LangGraph."""
from __future__ import annotations

import logging
import operator
import uuid
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph

from app.agents.checkpointer import get_checkpointer
from app.agents.guardrails import (
    fact_check_hint,
    input_guardrail,
    output_audit,
    should_escalate_to_hitl,
    tool_permission_check,
)
from app.agents.llm import get_llm
from app.agents.tools import (
    APPOINTMENT_TOOLS,
    DRUG_TOOLS,
    INSURANCE_TOOLS,
    TRIAGE_TOOLS,
)
from app.config import get_settings
from app.models.schemas import RiskLevel

logger = logging.getLogger("hospital-agent.supervisor")

# 高风险草案不得直达用户（G-02）：requires_hitl 时 reply 固定为提示语，草案只进台账。
HITL_PENDING_REPLY = "该请求涉及高风险医疗内容，已转交执业医师审批。审批通过后将在此处显示完整建议。"
MEDIUM_CAUTION = "【风险提示】该内容涉及需谨慎判断的医疗信息，请以执业医师面诊结论为准。"
MEDICATION_HINTS = ("建议服用", "可以吃", "推荐用药", "剂量", "用法用量", "联合用药")

MAX_EXPERT_VISITS = 4
RECURSION_LIMIT = 16


class UpstreamLLMError(RuntimeError):
    """上游 LLM 超时/连接/鉴权失败 → HTTP 502。"""

    status_code = 502
    detail = "智能助手暂时不可用，请稍后重试或联系人工。"

    def __init__(self, reason: str = "") -> None:
        super().__init__(reason or self.detail)


class AgentBusyError(RuntimeError):
    """编排递归超限/依赖不可用 → HTTP 503。"""

    status_code = 503
    detail = "服务繁忙，请稍后重试。"

    def __init__(self, reason: str = "") -> None:
        super().__init__(reason or self.detail)


class HospitalState(TypedDict):
    messages: Annotated[list[BaseMessage], operator.add]
    next_agent: str
    agent_path: Annotated[list[str], operator.add]
    triage_result: str
    appointment_result: str
    insurance_result: str
    drug_result: str
    risk_level: str
    requires_hitl: bool
    hitl_token: str | None
    final_reply: str
    tool_calls_log: Annotated[list[dict[str, Any]], operator.add]
    force_agent: str
    visits: Annotated[list[str], operator.add]


TRIAGE_SYSTEM = """You are the triage expert. Analyze symptoms, suggest department. Use tools. No definitive diagnosis. Chinese replies."""
APPOINTMENT_SYSTEM = """You are the appointment expert. Query slots with tools. Only report available slots; never promise a booking. Chinese replies."""
INSURANCE_SYSTEM = """You are the insurance expert. Answer reimbursement questions with tools. Always add that final settlement depends on the local hospital. Chinese replies."""
DRUG_SYSTEM = """You are the drug safety expert. Always use interaction tools. Never prescribe. Chinese replies."""
SUPERVISOR_SYSTEM = """You are the hospital workbench Supervisor. Return only one word: triage / appointment / insurance / drug / FINISH"""
FALLBACK_SYSTEM = """You are the hospital assistant. Brief Chinese reply. No diagnosis, no prescription. Always remind the user that the content is for reference only."""

EXPERT_NAMES = ("triage", "appointment", "insurance", "drug")
_RESULT_KEYS = {
    "triage": "triage_result",
    "appointment": "appointment_result",
    "insurance": "insurance_result",
    "drug": "drug_result",
}


def _is_upstream_error(exc: Exception) -> bool:
    """识别需要映射为 502 的上游异常（超时/连接/鉴权/限流）。"""
    module = type(exc).__module__ or ""
    if module.startswith(("openai", "httpx", "httpcore", "aiohttp")):
        return True
    names = {
        "APITimeoutError",
        "APIConnectionError",
        "AuthenticationError",
        "PermissionDeniedError",
        "RateLimitError",
        "InternalServerError",
        "APIError",
        "ConnectError",
        "ReadTimeout",
        "ConnectTimeout",
        "TimeoutException",
    }
    return type(exc).__name__ in names


def _execute_tool_calls(
    ai: AIMessage,
    tools: list[BaseTool],
    risk: RiskLevel,
) -> tuple[list[ToolMessage], list[dict[str, Any]]]:
    """执行工具前统一过 L2 权限检查；拒绝时返回可读 ToolMessage，不抛异常。"""
    by_name = {t.name: t for t in tools}
    tool_messages: list[ToolMessage] = []
    logs: list[dict[str, Any]] = []
    for call in ai.tool_calls or []:
        name = call.get("name") or ""
        raw_args = call.get("args")
        args = raw_args if isinstance(raw_args, dict) else {}
        call_id = call.get("id") or f"call-{uuid.uuid4().hex[:8]}"

        if not tool_permission_check(name, risk):
            content = f"工具 {name} 已按安全策略拒绝执行"
            logger.info("L2 拒绝工具调用 | tool=%s risk=%s", name, risk.value)
            tool_messages.append(ToolMessage(content=content, tool_call_id=call_id, name=name or "unknown"))
            logs.append({"name": name, "args": args, "result": content})
            continue

        tool = by_name.get(name)
        if tool is None:
            content = f"工具 {name} 不存在，已跳过"
            tool_messages.append(ToolMessage(content=content, tool_call_id=call_id, name=name or "unknown"))
            logs.append({"name": name, "args": args, "result": content})
            continue

        try:
            result = tool.invoke(args)
        except Exception as e:  # 工具异常不中断编排
            logger.warning("工具 %s 执行失败: %s", name, e)
            result = f"工具 {name} 执行失败，请基于现有信息回答并建议线下就医。"
        text = str(result)
        tool_messages.append(ToolMessage(content=text[:2000], tool_call_id=call_id, name=name))
        logs.append({"name": name, "args": args, "result": text[:500]})
    return tool_messages, logs


def _run_expert(
    state: HospitalState,
    system_prompt: str,
    tools: list[BaseTool],
    result_key: str,
    agent_name: str,
) -> dict[str, Any]:
    llm = get_llm(temperature=0.2)
    llm_with_tools = llm.bind_tools(tools)
    risk = RiskLevel(state.get("risk_level") or RiskLevel.LOW.value)
    messages = [SystemMessage(content=system_prompt)] + list(state["messages"])
    ai: AIMessage = llm_with_tools.invoke(messages)
    tool_logs: list[dict[str, Any]] = []

    if getattr(ai, "tool_calls", None):
        tool_messages, tool_logs = _execute_tool_calls(ai, tools, risk)
        messages = messages + [ai] + tool_messages
        # 工具循环上限：1 轮工具 + 1 轮总结
        ai = llm_with_tools.invoke(messages)
        if getattr(ai, "tool_calls", None) and not ai.content:
            ai = llm.invoke(messages)

    content = ai.content if isinstance(ai.content, str) else str(ai.content)
    if not content.strip():
        content = "当前信息不足，建议前往医院门诊由医生面诊评估。"
    return {
        result_key: content,
        "messages": [AIMessage(content=f"【{agent_name}】{content}")],
        "agent_path": [agent_name],
        "tool_calls_log": tool_logs,
        "visits": [agent_name],
    }


def triage_node(state: HospitalState) -> dict[str, Any]:
    return _run_expert(state, TRIAGE_SYSTEM, TRIAGE_TOOLS, "triage_result", "triage")


def appointment_node(state: HospitalState) -> dict[str, Any]:
    return _run_expert(state, APPOINTMENT_SYSTEM, APPOINTMENT_TOOLS, "appointment_result", "appointment")


def insurance_node(state: HospitalState) -> dict[str, Any]:
    return _run_expert(state, INSURANCE_SYSTEM, INSURANCE_TOOLS, "insurance_result", "insurance")


def drug_node(state: HospitalState) -> dict[str, Any]:
    return _run_expert(state, DRUG_SYSTEM, DRUG_TOOLS, "drug_result", "drug")


def supervisor_node(state: HospitalState) -> dict[str, Any]:
    visits = list(state.get("visits") or [])
    done = {name for name in EXPERT_NAMES if state.get(_RESULT_KEYS[name])}
    remaining = [name for name in EXPERT_NAMES if name not in done]

    # 防环（G-17）：访问总数上限 / 无剩余专家时直接收口，不再消耗 LLM
    if not remaining or len(visits) >= MAX_EXPERT_VISITS:
        return {"next_agent": "FINISH", "agent_path": ["supervisor"]}

    llm = get_llm(temperature=0.0)
    history = "\n".join(f"{m.type}: {str(m.content)[:300]}" for m in state["messages"][-6:])
    existing = [
        f"{name}: {str(state[_RESULT_KEYS[name]])[:150]}" for name in EXPERT_NAMES if name in done
    ]
    prompt = (
        f"History:\n{history}\n\nDone:\n{chr(10).join(existing) if existing else '(none)'}"
        f"\n\nAvailable:\n{', '.join(remaining)}\n\nNext (one word)?"
    )
    resp = llm.invoke([SystemMessage(content=SUPERVISOR_SYSTEM), HumanMessage(content=prompt)])
    raw = (resp.content or "").strip().lower()
    if "finish" in raw or "结束" in raw:
        next_ = "FINISH"
    elif "triage" in raw or "分诊" in raw:
        next_ = "triage"
    elif "appoint" in raw or "预约" in raw:
        next_ = "appointment"
    elif "insur" in raw or "保险" in raw or "医保" in raw:
        next_ = "insurance"
    elif "drug" in raw or "药" in raw:
        next_ = "drug"
    else:
        next_ = "FINISH"

    if next_ not in remaining:
        next_ = "FINISH"
    return {"next_agent": next_, "agent_path": ["supervisor"]}


def _fallback_reply(state: HospitalState) -> str:
    llm = get_llm(temperature=0.3)
    last_user = next(
        (str(m.content) for m in reversed(state["messages"]) if isinstance(m, HumanMessage)),
        "",
    )
    resp = llm.invoke([SystemMessage(content=FALLBACK_SYSTEM), HumanMessage(content=last_user)])
    content = resp.content if isinstance(resp.content, str) else str(resp.content)
    return content.strip()


def _l5_hint(state: HospitalState, reply: str) -> str | None:
    if not any(hint in reply for hint in MEDICATION_HINTS):
        return None
    query = next(
        (str(m.content) for m in reversed(state["messages"]) if isinstance(m, HumanMessage)),
        "",
    )
    try:
        return fact_check_hint(query, reply)
    except Exception as e:  # 事实校验失败不得影响主流程
        logger.warning("L5 事实校验跳过: %s", e)
        return None


def final_node(state: HospitalState) -> dict[str, Any]:
    parts = []
    if state.get("triage_result"):
        parts.append(f"【分诊建议】\n{state['triage_result']}")
    if state.get("drug_result"):
        parts.append(f"【药品安全】\n{state['drug_result']}")
    if state.get("appointment_result"):
        parts.append(f"【预约信息】\n{state['appointment_result']}")
    if state.get("insurance_result"):
        parts.append(f"【保险说明】\n{state['insurance_result']}")

    if parts:
        draft = "\n\n".join(parts)
    else:
        draft = _fallback_reply(state) or "当前无法生成建议，请线下就诊咨询执业医师。"

    # L3 输出审计（必须）
    draft = output_audit(draft)["revised"]

    risk = RiskLevel(state.get("risk_level") or RiskLevel.LOW.value)
    if risk == RiskLevel.MEDIUM:
        draft = f"{draft}\n\n{MEDIUM_CAUTION}"

    hint = _l5_hint(state, draft)
    if hint:
        draft = f"{draft}\n\n{hint}"

    settings = get_settings()
    requires = bool(state.get("requires_hitl")) or should_escalate_to_hitl(risk)
    if requires and settings.hitl_auto_approve_active:
        # 仅开发环境允许自动批准：视为已放行，不进审批队列
        requires = False
        draft = f"{draft}\n\n（当前为开发环境，已开启 HITL 自动批准）"
    if requires and not settings.hitl_enabled:
        # 审批通道关闭：不发放令牌，降级为安全声明
        requires = False
        draft = (
            f"{draft}\n\n【安全提示】本内容涉及高风险医疗信息，人工审批通道当前不可用，"
            "请务必线下就诊或咨询执业药师。"
        )

    hitl_token = state.get("hitl_token")
    if requires and not hitl_token:
        hitl_token = f"hitl-{uuid.uuid4().hex[:12]}"

    return {
        "final_reply": draft,
        "messages": [AIMessage(content=draft)],
        "risk_level": risk.value,
        "requires_hitl": requires,
        "hitl_token": hitl_token if requires else None,
        "agent_path": ["final"],
    }


def route_after_supervisor(state: HospitalState) -> Literal["triage", "appointment", "insurance", "drug", "final"]:
    n = state.get("next_agent", "FINISH")
    if n in EXPERT_NAMES and not state.get(_RESULT_KEYS[n]):
        return n  # type: ignore[return-value]
    return "final"


def route_entry(state: HospitalState) -> Literal["supervisor", "triage", "appointment", "insurance", "drug"]:
    """force_agent 直连专家（G-07）；否则从 supervisor 开始。"""
    forced = (state.get("force_agent") or "").strip().lower()
    if forced in EXPERT_NAMES and not state.get(_RESULT_KEYS[forced]):
        return forced  # type: ignore[return-value]
    return "supervisor"


def build_hospital_graph():
    workflow = StateGraph(HospitalState)
    workflow.add_node("supervisor", supervisor_node)
    workflow.add_node("triage", triage_node)
    workflow.add_node("appointment", appointment_node)
    workflow.add_node("insurance", insurance_node)
    workflow.add_node("drug", drug_node)
    workflow.add_node("final", final_node)
    workflow.add_conditional_edges(
        START,
        route_entry,
        {
            "supervisor": "supervisor",
            "triage": "triage",
            "appointment": "appointment",
            "insurance": "insurance",
            "drug": "drug",
        },
    )
    workflow.add_conditional_edges("supervisor", route_after_supervisor)
    workflow.add_edge("triage", "supervisor")
    workflow.add_edge("appointment", "supervisor")
    workflow.add_edge("insurance", "supervisor")
    workflow.add_edge("drug", "supervisor")
    workflow.add_edge("final", END)
    checkpointer = get_checkpointer()
    return workflow.compile(checkpointer=checkpointer)


_graph = None


def get_hospital_graph():
    global _graph
    if _graph is None:
        _graph = build_hospital_graph()
    return _graph


def _previous_path_len(graph: Any, config: dict[str, Any]) -> int:
    try:
        snap = graph.get_state(config)
        values = getattr(snap, "values", None) or {}
        return len(values.get("agent_path") or [])
    except Exception:
        return 0


def run_hospital_agent(message: str, session_id: str, force_agent: str | None = None) -> dict[str, Any]:
    """唯一编排入口（同步）。异常以 UpstreamLLMError / AgentBusyError 抛出，由 routes 映射 HTTP。"""
    guard = input_guardrail(message)
    if not guard["allowed"]:
        return {
            "reply": guard["reply"],
            "session_id": session_id,
            "agent_path": ["input_guardrail"],
            "risk_level": guard["risk_level"].value,
            "requires_hitl": False,
            "hitl_token": None,
            "tool_calls": [],
        }

    risk_level = guard["risk_level"]
    requires_hitl = bool(guard.get("requires_hitl", False))
    graph = get_hospital_graph()
    config = {"configurable": {"thread_id": session_id}, "recursion_limit": RECURSION_LIMIT}
    initial: HospitalState = {
        "messages": [HumanMessage(content=message)],
        "next_agent": "",
        "agent_path": [],
        "triage_result": "",
        "appointment_result": "",
        "insurance_result": "",
        "drug_result": "",
        "risk_level": risk_level.value,
        "requires_hitl": requires_hitl,
        "hitl_token": None,
        "final_reply": "",
        "tool_calls_log": [],
        "force_agent": (force_agent or "").strip().lower(),
        "visits": [],
    }

    prev_path_len = _previous_path_len(graph, {"configurable": {"thread_id": session_id}})
    try:
        result = graph.invoke(initial, config=config)
    except GraphRecursionError as e:
        logger.error("编排递归超限 | session=%s", session_id)
        raise AgentBusyError("编排递归超限") from e
    except Exception as e:
        if _is_upstream_error(e):
            logger.error("上游 LLM 调用失败 | session=%s | %s", session_id, type(e).__name__)
            raise UpstreamLLMError(type(e).__name__) from e
        logger.exception("编排执行失败 | session=%s", session_id)
        raise

    full_path = list(result.get("agent_path") or [])
    agent_path = full_path[prev_path_len:] if prev_path_len and len(full_path) > prev_path_len else full_path

    tool_calls = [
        {
            "name": t.get("name", ""),
            "args": t.get("args") or {},
            "result": t.get("result"),
        }
        for t in result.get("tool_calls_log", [])
    ]

    draft = str(result.get("final_reply") or "")
    if not draft and result.get("messages"):
        draft = str(result["messages"][-1].content)
    requires = bool(result.get("requires_hitl"))
    hitl_token = result.get("hitl_token")
    if requires and not hitl_token:
        hitl_token = f"hitl-{uuid.uuid4().hex[:12]}"

    payload: dict[str, Any] = {
        "reply": draft,
        "session_id": session_id,
        "agent_path": agent_path,
        "risk_level": result.get("risk_level", risk_level.value),
        "requires_hitl": requires,
        "hitl_token": hitl_token if requires else None,
        "tool_calls": tool_calls,
    }
    if requires:
        # G-02：草案不直达用户，只交给 routes 写入台账
        payload["draft_reply"] = draft
        payload["reply"] = HITL_PENDING_REPLY
    return payload
