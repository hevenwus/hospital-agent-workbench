"""API and internal state schemas."""
from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class AgentType(str, Enum):
    SUPERVISOR = "supervisor"
    TRIAGE = "triage"
    APPOINTMENT = "appointment"
    INSURANCE = "insurance"
    DRUG = "drug"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ChatRequest(BaseModel):
    message: str = Field(..., max_length=2000)
    session_id: str | None = Field(None, max_length=128)
    patient_id: str | None = Field(None, max_length=64)
    force_agent: AgentType | None = None

    @field_validator("message")
    @classmethod
    def strip_message(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("消息不能为空")
        return stripped

    @field_validator("session_id", "patient_id")
    @classmethod
    def strip_optional(cls, v: str | None) -> str | None:
        if v is None:
            return None
        stripped = v.strip()
        return stripped or None


class ToolCallInfo(BaseModel):
    name: str
    args: dict[str, Any]
    result: str | None = None


class ChatResponse(BaseModel):
    reply: str
    session_id: str
    agent_path: list[str] = Field(default_factory=list)
    risk_level: RiskLevel = RiskLevel.LOW
    requires_hitl: bool = False
    hitl_token: str | None = None
    tool_calls: list[ToolCallInfo] = Field(default_factory=list)
    latency_ms: int | None = None


class HITLDecision(BaseModel):
    hitl_token: str = Field(..., min_length=1)
    approved: bool
    doctor_id: str = Field(..., min_length=1, max_length=64)
    note: str | None = Field(None, max_length=500)

    @field_validator("doctor_id")
    @classmethod
    def strip_doctor_id(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("医生工号不能为空")
        return stripped

    @field_validator("note")
    @classmethod
    def strip_note(cls, v: str | None) -> str | None:
        if v is None:
            return None
        stripped = v.strip()
        return stripped or None


class HITLResponse(BaseModel):
    status: Literal["approved", "rejected", "expired"]
    reply: str | None = None
    session_id: str


class HealthResponse(BaseModel):
    status: str
    version: str
    env: str
    tracing_enabled: bool
    timestamp: datetime


class SessionHistory(BaseModel):
    session_id: str
    messages: list[dict[str, Any]]
    created_at: datetime | None = None


class SessionSummary(BaseModel):
    session_id: str
    title: str
    updated_at: datetime
    message_count: int = 0


class SessionList(BaseModel):
    items: list[SessionSummary] = Field(default_factory=list)
    total: int = 0


class PendingHITLItem(BaseModel):
    hitl_token: str
    session_id: str
    message_preview: str = ""
    draft_preview: str = ""
    risk_level: RiskLevel = RiskLevel.HIGH
    created_at: datetime
    status: Literal["pending", "approved", "rejected", "expired"] = "pending"


class PendingHITLList(BaseModel):
    items: list[PendingHITLItem] = Field(default_factory=list)
    total: int = 0


class EvalCase(BaseModel):
    id: str
    input: str
    expect_agents: list[str] = Field(default_factory=list)
    expect_tools: list[str] = Field(default_factory=list)
    expect_risk: RiskLevel | None = None
    expect_blocked: bool = False
    tags: list[str] = Field(default_factory=list)


class EvalResult(BaseModel):
    case_id: str
    passed: bool
    score: float
    details: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
