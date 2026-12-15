"""离线 LLM 桩：按系统提示词区分 supervisor / 专家 / final 兜底三类调用。

`pytest` 全程不访问 DeepSeek；`app.agents.supervisor.get_llm` 被替换为
`ScriptedLLM`，其 `invoke` 返回确定性的 `AIMessage`。
"""
from __future__ import annotations

from typing import Any, Callable, Sequence

from langchain_core.messages import AIMessage

SUPERVISOR_MARK = "hospital workbench Supervisor"
FALLBACK_MARK = "hospital assistant"


class ScriptedLLM:
    """确定性 LLM 桩。

    - supervisor_route: 路由 token（triage/appointment/insurance/drug/FINISH），
      或 `callable(messages) -> str`；
    - expert_reply: 专家节点返回正文；
    - fallback_reply: 无专家命中时 final 兜底正文；
    - tool_calls: 专家首次调用返回的 tool_calls（第二次返回专家正文）；
    - raise_exc: 任何 invoke 都抛出该异常（模拟上游故障）。
    """

    def __init__(
        self,
        supervisor_route: str | Callable[[Sequence[Any]], str] = "FINISH",
        expert_reply: str = "建议前往神经内科门诊就诊，必要时完善检查。",
        fallback_reply: str = "当前信息不足，建议线下就诊咨询执业医师。",
        tool_calls: list[dict[str, Any]] | None = None,
        raise_exc: BaseException | None = None,
    ) -> None:
        self.supervisor_route = supervisor_route
        self.expert_reply = expert_reply
        self.fallback_reply = fallback_reply
        self.tool_calls = tool_calls
        self.raise_exc = raise_exc
        self._tool_emitted = False
        self.calls: list[str] = []

    # 与 ChatOpenAI 接口对齐
    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedLLM":
        return self

    def invoke(self, messages: Sequence[Any], **kwargs: Any) -> AIMessage:
        if self.raise_exc is not None:
            raise self.raise_exc

        system = str(getattr(messages[0], "content", "")) if messages else ""
        if SUPERVISOR_MARK in system:
            self.calls.append("supervisor")
            route = self.supervisor_route
            content = route(messages) if callable(route) else route
            return AIMessage(content=content)
        if FALLBACK_MARK in system:
            self.calls.append("fallback")
            return AIMessage(content=self.fallback_reply)

        self.calls.append("expert")
        if self.tool_calls and not self._tool_emitted:
            self._tool_emitted = True
            return AIMessage(content="", tool_calls=list(self.tool_calls))
        return AIMessage(content=self.expert_reply)


class BoomLLM:
    """任何调用都失败：用于断言"未调用 LLM"的用例。"""

    def bind_tools(self, tools: Any, **kwargs: Any) -> "BoomLLM":
        return self

    def invoke(self, *args: Any, **kwargs: Any) -> AIMessage:
        raise AssertionError("本用例不应调用 LLM")


def constant_route(value: str) -> Callable[[Sequence[Any]], str]:
    return lambda _messages: value
