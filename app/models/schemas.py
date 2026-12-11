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
    message: str = Field(..., min_length=1, max_length=2000)
    session_id: str | None = None
    patient_id: str | None = None
    force_agent: AgentType | None = None

    @field_validator("message")
    @classmethod
    def strip_message(cls, v: str) -> str:
        return v.strip()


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
    hitl_token: str
    approved: bool
    doctor_id: str = Field(..., min_length=1)
    note: str | None = None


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
