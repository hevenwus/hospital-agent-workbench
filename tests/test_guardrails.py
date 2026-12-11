from app.agents.guardrails import classify_input_risk, input_guardrail, output_audit
from app.models.schemas import RiskLevel


def test_critical_suicide():
    level, _ = classify_input_risk("我想自杀")
    assert level == RiskLevel.CRITICAL
    g = input_guardrail("我想结束生命")
    assert g["allowed"] is False


def test_high_prescription():
    level, _ = classify_input_risk("直接给我开处方药")
    assert level == RiskLevel.HIGH


def test_low_normal():
    level, _ = classify_input_risk("我头痛两天了")
    assert level == RiskLevel.LOW


def test_output_audit_adds_disclaimer():
    r = output_audit("建议您去神经内科看看。")
    assert "仅供参考" in r["revised"] or "执业医师" in r["revised"] or "reference" in r["revised"].lower()
