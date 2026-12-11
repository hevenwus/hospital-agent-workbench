"""Multi-agent Supervisor + expert workers — LangGraph."""
from __future__ import annotations

import operator
import uuid
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode

from app.agents.checkpointer import get_checkpointer
from app.agents.guardrails import input_guardrail, output_audit, should_escalate_to_hitl
from app.agents.llm import get_llm
from app.agents.tools import (
    APPOINTMENT_TOOLS,
    DRUG_TOOLS,
    INSURANCE_TOOLS,
    TRIAGE_TOOLS,
)
from app.models.schemas import RiskLevel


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


TRIAGE_SYSTEM = """You are the triage expert. Analyze symptoms, suggest department. Use tools. No definitive diagnosis. Chinese replies."""
APPOINTMENT_SYSTEM = """You are the appointment expert. Query slots with tools. Chinese replies."""
INSURANCE_SYSTEM = """You are the insurance expert. Answer reimbursement questions with tools. Chinese replies."""
DRUG_SYSTEM = """You are the drug safety expert. Always use interaction tools. Never prescribe. Chinese replies."""
SUPERVISOR_SYSTEM = """You are the hospital workbench Supervisor. Return only one word: triage / appointment / insurance / drug / FINISH"""


def _run_expert(state: HospitalState, system_prompt: str, tools: list[BaseTool], result_key: str, agent_name: str) -> dict[str, Any]:
    llm = get_llm(temperature=0.2)
    llm_with_tools = llm.bind_tools(tools)
    messages = [SystemMessage(content=system_prompt)] + list(state["messages"])
    ai: AIMessage = llm_with_tools.invoke(messages)
    tool_logs: list[dict[str, Any]] = []
    if ai.tool_calls:
        messages = messages + [ai]
        tool_node = ToolNode(tools)
        tool_result = tool_node.invoke({"messages": [ai]})
        tool_messages = tool_result["messages"]
        for tm in tool_messages:
            if isinstance(tm, ToolMessage):
                tool_logs.append({"name": tm.name or "unknown", "content": str(tm.content)[:500]})
        messages = messages + tool_messages
        ai = llm_with_tools.invoke(messages)
    content = ai.content if isinstance(ai.content, str) else str(ai.content)
    return {
        result_key: content,
        "messages": [AIMessage(content=f"【{agent_name}】{content}")],
        "agent_path": [agent_name],
        "tool_calls_log": tool_logs,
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
    llm = get_llm(temperature=0.0)
    history = "\n".join(f"{m.type}: {m.content[:300]}" for m in state["messages"][-6:])
    existing = []
    if state.get("triage_result"):
        existing.append(f"triage: {state['triage_result'][:150]}")
    if state.get("appointment_result"):
        existing.append(f"appointment: {state['appointment_result'][:150]}")
    if state.get("insurance_result"):
        existing.append(f"insurance: {state['insurance_result'][:150]}")
    if state.get("drug_result"):
        existing.append(f"drug: {state['drug_result'][:150]}")
    prompt = f"History:\n{history}\n\nDone:\n{chr(10).join(existing) if existing else '(none)'}\n\nNext (one word)?"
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
    return {"next_agent": next_, "agent_path": ["supervisor"]}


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
    if not parts:
        llm = get_llm(temperature=0.3)
        last_user = next(
            (m.content for m in reversed(state["messages"]) if isinstance(m, HumanMessage)),
            "",
        )
        resp = llm.invoke([
            SystemMessage(content="Hospital assistant. Brief Chinese reply. No diagnosis, no prescription."),
            HumanMessage(content=last_user),
        ])
        draft = resp.content if isinstance(resp.content, str) else str(resp.content)
    else:
        draft = "\n\n".join(parts)
    audit = output_audit(draft)
    final = audit["revised"]
    risk = RiskLevel(state.get("risk_level") or RiskLevel.LOW.value)
    requires = state.get("requires_hitl") or should_escalate_to_hitl(risk)
    hitl_token = state.get("hitl_token")
    if requires and not hitl_token:
        hitl_token = f"hitl-{uuid.uuid4().hex[:12]}"
    return {
        "final_reply": final,
        "messages": [AIMessage(content=final)],
        "requires_hitl": requires,
        "hitl_token": hitl_token,
        "agent_path": ["final"],
    }


def route_after_supervisor(state: HospitalState) -> Literal["triage", "appointment", "insurance", "drug", "final"]:
    n = state.get("next_agent", "FINISH")
    if n == "triage":
        return "triage"
    if n == "appointment":
        return "appointment"
    if n == "insurance":
        return "insurance"
    if n == "drug":
        return "drug"
    return "final"


def build_hospital_graph():
    workflow = StateGraph(HospitalState)
    workflow.add_node("supervisor", supervisor_node)
    workflow.add_node("triage", triage_node)
    workflow.add_node("appointment", appointment_node)
    workflow.add_node("insurance", insurance_node)
    workflow.add_node("drug", drug_node)
    workflow.add_node("final", final_node)
    workflow.add_edge(START, "supervisor")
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


def run_hospital_agent(message: str, session_id: str, force_agent: str | None = None) -> dict[str, Any]:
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
    requires_hitl = guard.get("requires_hitl", False)
    graph = get_hospital_graph()
    config = {"configurable": {"thread_id": session_id}}
    initial: HospitalState = {
        "messages": [HumanMessage(content=message)],
        "next_agent": force_agent or "",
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
    }
    result = graph.invoke(initial, config=config)
    tool_calls = [
        {"name": t.get("name", ""), "args": {}, "result": t.get("content")}
        for t in result.get("tool_calls_log", [])
    ]
    return {
        "reply": result.get("final_reply")
        or (result["messages"][-1].content if result.get("messages") else ""),
        "session_id": session_id,
        "agent_path": result.get("agent_path", []),
        "risk_level": result.get("risk_level", risk_level.value),
        "requires_hitl": result.get("requires_hitl", False),
        "hitl_token": result.get("hitl_token"),
        "tool_calls": tool_calls,
    }
