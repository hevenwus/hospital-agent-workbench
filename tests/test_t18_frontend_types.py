"""T18：前后端类型对齐（schemas.py 字段名 ⊆ types.ts）。"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.models import schemas

TYPES_TS = Path(__file__).resolve().parents[1] / "frontend" / "src" / "lib" / "types.ts"

# 后端模型 → 前端接口名（SessionSummary 在前端以免与 UI 态同名而加 Api 前缀）
INTERFACE_MAP = {
    "ChatRequest": "ChatRequest",
    "ToolCallInfo": "ToolCallInfo",
    "ChatResponse": "ChatResponse",
    "HITLDecision": "HITLDecision",
    "HITLResponse": "HITLResponse",
    "HealthResponse": "HealthResponse",
    "SessionHistory": "SessionHistory",
    "SessionSummary": "ApiSessionSummary",
    "SessionList": "SessionList",
    "PendingHITLItem": "PendingHITLItem",
    "PendingHITLList": "PendingHITLList",
}


def _parse_interfaces(source: str) -> dict[str, dict[str, str]]:
    """解析 `export interface X { field?: type; ... }`，返回 {接口: {字段: 类型}}。"""
    result: dict[str, dict[str, str]] = {}
    for match in re.finditer(r"export interface (\w+)\s*\{([\s\S]*?)\n\}", source):
        name, body = match.group(1), match.group(2)
        fields: dict[str, str] = {}
        for line in body.splitlines():
            field = re.match(r"\s{2}(\w+)\??\s*:\s*(.+?);?\s*$", line)
            if field:
                fields[field.group(1)] = field.group(2).strip()
        result[name] = fields
    return result


@pytest.fixture(scope="module")
def ts_interfaces() -> dict[str, dict[str, str]]:
    if not TYPES_TS.exists():
        pytest.skip(f"types.ts 不存在: {TYPES_TS}")
    return _parse_interfaces(TYPES_TS.read_text(encoding="utf-8"))


def test_t18_backend_fields_present_in_types(ts_interfaces):
    missing: list[str] = []
    for model_name, interface in INTERFACE_MAP.items():
        model = getattr(schemas, model_name)
        ts_fields = ts_interfaces.get(interface)
        assert ts_fields is not None, f"types.ts 缺少接口 {interface}"
        for field in model.model_fields:
            if field not in ts_fields:
                missing.append(f"{interface}.{field}")
    assert not missing, f"types.ts 缺少后端字段: {missing}"


def test_t18_enums_aligned(ts_interfaces):
    source = TYPES_TS.read_text(encoding="utf-8")

    agent_block = re.search(r"export type AgentType\s*=([\s\S]*?);", source)
    assert agent_block, "types.ts 缺少 AgentType"
    for value in schemas.AgentType:
        assert f'"{value.value}"' in agent_block.group(1)

    risk_block = re.search(r"export type RiskLevel\s*=([\s\S]*?);", source)
    assert risk_block, "types.ts 缺少 RiskLevel"
    for value in schemas.RiskLevel:
        assert f'"{value.value}"' in risk_block.group(1)

    status_block = re.search(r"export type HitlStatus\s*=([\s\S]*?);", source)
    assert status_block, "types.ts 缺少 HitlStatus"
    for value in ("pending", "approved", "rejected", "expired"):
        assert f'"{value}"' in status_block.group(1)


def test_t18_types_compile_source_sanity(ts_interfaces):
    """接口定义非空，防止正则解析静默失效。"""
    assert len(ts_interfaces) >= 8
    assert "reply" in ts_interfaces["ChatResponse"]
    assert "hitl_token" in ts_interfaces["ChatResponse"]
