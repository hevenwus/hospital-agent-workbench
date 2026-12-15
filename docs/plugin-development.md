# 插件开发与扩展指南

本文说明如何在本项目里新增工具、专家 Agent、护栏规则与知识条目，并接入真实 HIS / 药品库。所有扩展点都以**当前代码**为准，示例代码可直接落到对应文件。

> 先说明一个前提：本项目**没有运行时插件加载器**（没有 `entry_points`、没有动态 import、没有配置文件驱动的 Agent 注册）。扩展 = 在既有模块的注册表中登记新条目 + 补齐路由/前端展示。所有改动都要经过 `pytest` 回归。

---

## 1. 扩展点总览

| 想扩展什么 | 主要文件 | 关键注册点 | 影响面 |
|------------|----------|------------|--------|
| 新增工具 | [app/agents/tools.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/agents/tools.py) | `@tool` 函数 + `*_TOOLS` 列表 + `ALL_TOOLS` | L2 权限检查、专家可用工具、前端工具名展示 |
| 新增专家 Agent | [app/agents/supervisor.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/agents/supervisor.py)、[app/models/schemas.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/models/schemas.py) | `HospitalState`、`_RESULT_KEYS`、`EXPERT_NAMES`、节点/边、`route_*`、`final` | 编排路由、`agent_path`、`force_agent` 枚举、前端轨迹中文名 |
| 加严护栏 | [app/agents/guardrails.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/agents/guardrails.py) | `_CRITICAL_PATTERNS` / `_HIGH_PATTERNS` / `_MEDIUM_PATTERNS` / `_DANGEROUS_OUTPUT` / `_RESTRICTED_TOOLS` | 输入分级、输出审计、审批触发 |
| 扩展知识库 | [knowledge/medical_docs.json](file:///workspace/hospital-agent-workbench-tpvwifnb/knowledge/medical_docs.json)、[app/agents/zh_terms.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/agents/zh_terms.py) | 文档条目、`SYNONYMS` | RAG 召回、L5 事实校验 |
| 换模型 / Embedding | [app/agents/llm.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/agents/llm.py)、[app/agents/embeddings.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/agents/embeddings.py) | `get_llm()` / `get_embeddings()` | 全部 LLM 调用、向量检索 |
| 前端展示 | `frontend/src/lib/types.ts`、`frontend/src/lib/utils.ts`、`frontend/src/components/` | `AgentType`、`AGENT_LABEL`、`ChatPanel` 建议卡 | 类型对齐测试 T18、轨迹徽标 |

### 1.1 不可破坏的契约

以下内容被测试与前端依赖，改动前先评估：

1. `agent_path` 允许值：`input_guardrail` / `supervisor` / `triage` / `appointment` / `insurance` / `drug` / `final`。新增专家必须同步前端 `AGENT_LABEL`，否则气泡上显示英文原名。
2. 既有 5 个工具名不得重命名（`check_drug_interaction`、`search_symptom_guide`、`query_appointment_slots`、`check_insurance_coverage`、`medical_knowledge_search`）。
3. `RiskLevel` 四值、HITL 状态四值、`/api/v1` 既有字段名不变；新增 `force_agent` 枚举值属于加性变更。
4. 高风险响应 `reply` 必须是固定待审批提示，草案只能通过 `draft_reply` 交给台账（`tests/test_t07_t08_orchestration.py::test_t8_*` 回归）。
5. 所有对外医疗文本必须包含"仅供参考"或"执业医师"（`output_audit` 会自动补，但不要移除该行为）。

---

## 2. 新增一个工具

工具是 LangChain `@tool` 装饰的**同步函数**，返回值必须是字符串。执行链路固定为：

```
专家 LLM 产出 tool_calls
  → supervisor._execute_tool_calls()
      → guardrails.tool_permission_check(name, risk)   # L2，未登记一律拒绝
      → tool.invoke(args)                              # 异常不中断编排，返回可读文本
      → ToolMessage(content=结果[:2000]) + tool_calls_log({name,args,result[:500]})
```

### 2.1 代码骨架

在 `app/agents/tools.py` 末尾追加（示例：营养建议工具）：

```python
from app.agents.rag import get_knowledge_store
from langchain_core.tools import tool


@tool
def query_nutrition_advice(condition: str, age_group: str = "成人") -> str:
    """根据疾病或人群查询饮食营养建议。"""
    store = get_knowledge_store()
    ctx = store.as_context(f"{condition} {age_group} 营养 饮食")
    return f"营养建议参考：\n{ctx}\n\n具体方案请咨询营养科医师。"


NUTRITION_TOOLS = [query_nutrition_advice, medical_knowledge_search]
```

并更新汇总列表（L2 依赖它判断"工具是否登记"）：

```python
ALL_TOOLS = list(
    {
        t.name: t
        for t in TRIAGE_TOOLS + APPOINTMENT_TOOLS + INSURANCE_TOOLS + DRUG_TOOLS + NUTRITION_TOOLS
    }.values()
)
```

### 2.2 注意事项

- **函数签名即工具 schema**：参数名、类型、默认值会进入 LLM 的 tool schema。`args` 必须是 JSON 可序列化对象，否则 `tool.invoke` 会失败。
- **必须登记**：只定义 `@tool` 却不加入任何 `*_TOOLS`，L2 会在 `tool_permission_check` 中因"未登记"直接拒绝，日志出现 `L2 拒绝工具调用`。
- **禁止抛异常**：工具内部失败请返回可读文本（如"查询失败，请转人工"），编排层虽然会兜底，但失败语义会丢失。
- **单次结果截断**：回传 LLM 的 `ToolMessage` 截断 2000 字符，接口返回的 `result` 截断 500 字符；不要把超长原文塞进返回值。
- **默认确定性、无网络**：mock 号源使用"相对今天"的未来日期（`date.today() + timedelta`），不要硬编码日期，否则 `tests/test_t16_t17_rag_data.py` 会失败。
- **`_RESTRICTED_TOOLS` 中的名字永不实现**：`write_prescription`、`order_lab`、`discharge_patient` 一律拒绝，不要试图注册同名工具。

### 2.3 回归测试

```python
# tests/test_plugin_tools.py
from app.agents import guardrails, tools


def test_nutrition_tool_registered():
    assert "query_nutrition_advice" in {t.name for t in tools.ALL_TOOLS}


def test_nutrition_tool_allowed_for_low_risk():
    assert guardrails.tool_permission_check("query_nutrition_advice", guardrails.RiskLevel.LOW)


def test_tool_output_is_str():
    out = tools.query_nutrition_advice.invoke({"condition": "糖尿病"})
    assert isinstance(out, str) and out.strip()
```

`pytest` 已配置 `tests/conftest.py`：自动注入 dummy `DEEPSEEK_API_KEY`、清空 `DATABASE_URL`、桩化 `app.agents.supervisor.get_llm`，因此新用例默认离线可跑。

---

## 3. 新增一个专家 Agent（以"营养科"为例）

现有四个专家由 `EXPERT_NAMES` 与 `_RESULT_KEYS` 驱动，新增专家要同时改 **状态、节点、路由、汇总、枚举、前端** 六处。

### 3.1 步骤一：扩展状态 `HospitalState`

`app/agents/supervisor.py`：

```python
class HospitalState(TypedDict):
    ...
    drug_result: str
    nutrition_result: str          # 新增
    ...
```

并在 `run_hospital_agent()` 的 `initial` 中补默认值：

```python
initial: HospitalState = {
    ...
    "drug_result": "",
    "nutrition_result": "",        # 新增
    ...
}
```

> 结果键用"非空即视为该专家已完成"，supervisor 不会重复派发，`final` 据此决定是否拼接该段。

### 3.2 步骤二：注册专家名与系统提示

```python
NUTRITION_SYSTEM = """You are the nutrition expert. Give dietary guidance with tools. No prescription, no diagnosis. Chinese replies."""

EXPERT_NAMES = ("triage", "appointment", "insurance", "drug", "nutrition")

_RESULT_KEYS = {
    "triage": "triage_result",
    "appointment": "appointment_result",
    "insurance": "insurance_result",
    "drug": "drug_result",
    "nutrition": "nutrition_result",
}
```

同步更新 supervisor 的决策提示词（否则模型不会输出新选项）：

```python
SUPERVISOR_SYSTEM = """You are the hospital workbench Supervisor. Return only one word: triage / appointment / insurance / drug / nutrition / FINISH"""
```

### 3.3 步骤三：节点

```python
def nutrition_node(state: HospitalState) -> dict[str, Any]:
    return _run_expert(state, NUTRITION_SYSTEM, NUTRITION_TOOLS, "nutrition_result", "nutrition")
```

`_run_expert` 已封装：绑工具 → 首次 LLM → L2 校验并执行工具 → 第二次 LLM 总结 → 内容为空时兜底文本，并写入 `messages` / `agent_path` / `tool_calls_log` / `visits`。

记得在文件顶部导入新工具集：

```python
from app.agents.tools import (
    APPOINTMENT_TOOLS,
    DRUG_TOOLS,
    INSURANCE_TOOLS,
    NUTRITION_TOOLS,
    TRIAGE_TOOLS,
)
```

### 3.4 步骤四：路由与边

```python
def supervisor_node(state: HospitalState) -> dict[str, Any]:
    ...
    resp = llm.invoke([...])
    raw = (resp.content or "").strip().lower()
    if "finish" in raw or "结束" in raw:
        next_ = "FINISH"
    ...
    elif "drug" in raw or "药" in raw:
        next_ = "drug"
    elif "nutrition" in raw or "营养" in raw:      # 新增
        next_ = "nutrition"
    else:
        next_ = "FINISH"
```

条件路由的返回类型与直连入口都要扩展：

```python
def route_after_supervisor(
    state: HospitalState,
) -> Literal["triage", "appointment", "insurance", "drug", "nutrition", "final"]:
    n = state.get("next_agent", "FINISH")
    if n in EXPERT_NAMES and not state.get(_RESULT_KEYS[n]):
        return n  # type: ignore[return-value]
    return "final"


def route_entry(
    state: HospitalState,
) -> Literal["supervisor", "triage", "appointment", "insurance", "drug", "nutrition"]:
    forced = (state.get("force_agent") or "").strip().lower()
    if forced in EXPERT_NAMES and not state.get(_RESULT_KEYS[forced]):
        return forced  # type: ignore[return-value]
    return "supervisor"
```

图定义：

```python
def build_hospital_graph():
    workflow = StateGraph(HospitalState)
    workflow.add_node("supervisor", supervisor_node)
    workflow.add_node("triage", triage_node)
    workflow.add_node("appointment", appointment_node)
    workflow.add_node("insurance", insurance_node)
    workflow.add_node("drug", drug_node)
    workflow.add_node("nutrition", nutrition_node)        # 新增节点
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
            "nutrition": "nutrition",                     # 新增直连
        },
    )
    workflow.add_conditional_edges("supervisor", route_after_supervisor)
    workflow.add_edge("triage", "supervisor")
    workflow.add_edge("appointment", "supervisor")
    workflow.add_edge("insurance", "supervisor")
    workflow.add_edge("drug", "supervisor")
    workflow.add_edge("nutrition", "supervisor")          # 回到 supervisor
    workflow.add_edge("final", END)
    return workflow.compile(checkpointer=get_checkpointer())
```

### 3.5 步骤五：`final` 汇总

```python
def final_node(state: HospitalState) -> dict[str, Any]:
    parts = []
    if state.get("triage_result"):
        parts.append(f"【分诊建议】\n{state['triage_result']}")
    if state.get("drug_result"):
        parts.append(f"【药品安全】\n{state['drug_result']}")
    if state.get("nutrition_result"):                              # 新增
        parts.append(f"【营养建议】\n{state['nutrition_result']}")
    if state.get("appointment_result"):
        parts.append(f"【预约信息】\n{state['appointment_result']}")
    if state.get("insurance_result"):
        parts.append(f"【保险说明】\n{state['insurance_result']}")
    ...
```

拼接顺序即最终回复的段落顺序；`final` 之后仍会执行 L3 `output_audit`、`medium` 风险提示、L5 事实校验与 HITL 升级判定，无需重复实现。

### 3.6 步骤六：枚举与前端

1. `app/models/schemas.py`（接口契约，改动需评审）：

```python
class AgentType(str, Enum):
    SUPERVISOR = "supervisor"
    TRIAGE = "triage"
    APPOINTMENT = "appointment"
    INSURANCE = "insurance"
    DRUG = "drug"
    NUTRITION = "nutrition"        # 新增
```

2. `frontend/src/lib/types.ts` 的 `AgentType` 联合类型同步加 `"nutrition"`（`tests/test_t18_frontend_types.py` 会比对枚举值，漏改即失败）。
3. `frontend/src/lib/utils.ts` 的 `AGENT_LABEL` 补中文名：

```ts
const AGENT_LABEL: Record<string, string> = {
  input_guardrail: "安全拦截",
  supervisor: "调度",
  triage: "分诊",
  appointment: "预约",
  insurance: "保险",
  drug: "药品",
  nutrition: "营养",     // 新增
  final: "汇总",
};
```

4. 可选：在 `frontend/src/components/ChatPanel.tsx` 的 `SUGGESTIONS` 中加入示例卡（最多保持两列布局的偶数个较协调）。

### 3.7 防环上限（重要）

当前常量：

```python
MAX_EXPERT_VISITS = 4
RECURSION_LIMIT = 16
```

`supervisor_node` 在 `len(visits) >= MAX_EXPERT_VISITS` 时直接收口，`graph.invoke` 的 `recursion_limit=16` 兜底。专家从 4 个扩到 5 个后，理论上最多需要 5 次专家访问（每次专家 + supervisor 两步），**必须同步评估并调整这两个上限**，否则每次对话都有专家被静默跳过：

```python
MAX_EXPERT_VISITS = 5
RECURSION_LIMIT = 20   # 至少 2 * 专家数 + 2 的余量
```

调整后重跑 `tests/test_t01_t06_unit.py`（T5 防环用例）与 `tests/test_ops_regressions.py`（递归超限 → 503）。

### 3.8 强制人工复核（可选）

若某专家产出**无论风险等级都必须医生审批**，可在节点返回值中标记：

```python
def nutrition_node(state: HospitalState) -> dict[str, Any]:
    out = _run_expert(state, NUTRITION_SYSTEM, NUTRITION_TOOLS, "nutrition_result", "nutrition")
    out["requires_hitl"] = True
    return out
```

`final_node` 中 `requires = bool(state.get("requires_hitl")) or should_escalate_to_hitl(risk)` 会读取该标记并生成令牌。

> 注意：此时 `risk_level` 仍可能是 `low`，前端徽标会显示"低风险"但同时出现审批卡，语义不一致。更推荐的做法是扩展 L1/L4（见第 5 节）把风险等级一并提升，而不是只设 `requires_hitl`。

### 3.9 回归测试

```python
# tests/test_plugin_nutrition.py
from app.agents import supervisor
from fakes import ScriptedLLM


def test_nutrition_agent_in_path(patch_llm):
    patch_llm(ScriptedLLM(supervisor_route="nutrition", expert_reply="建议低盐饮食。"))
    result = supervisor.run_hospital_agent("糖尿病饮食要注意什么？", session_id="plugin-nutrition")

    assert "nutrition" in result["agent_path"]
    assert result["reply"].strip()
    assert "仅供参考" in result["reply"] or "执业医师" in result["reply"]


def test_force_agent_nutrition(patch_llm):
    patch_llm(ScriptedLLM(expert_reply="建议低盐饮食。"))
    result = supervisor.run_hospital_agent(
        "糖尿病饮食要注意什么？", session_id="plugin-force", force_agent="nutrition"
    )
    assert result["agent_path"][0] == "nutrition"
```

运行：

```bash
python -m pytest -q
```

---

## 4. 接入真实 HIS / 药品库（替换 mock 工具）

`app/agents/tools.py` 顶部的注释已说明：生产环境应把 mock 换成真实 HIS / 药品库。推荐做法是**保持工具名与签名不变**，只替换内部实现，这样 prompt、eval 断言与前端展示都不受影响。

```python
import os

import httpx
from langchain_core.tools import tool


def _his_get(path: str, params: dict) -> dict | None:
    """HIS 适配层：超时/异常/未配置一律返回 None，由工具转成可读文本。"""
    base = os.getenv("HIS_BASE_URL", "").strip()
    if not base:
        return None
    try:
        with httpx.Client(base_url=base, timeout=5.0) as client:
            resp = client.get(path, params=params)
            resp.raise_for_status()
            return resp.json()
    except Exception:
        return None


@tool
def query_appointment_slots(department: str, preferred_date: str | None = None) -> str:
    """查询指定科室的可预约号源。"""
    data = _his_get("/slots", {"department": department, "date": preferred_date or ""})
    if not data or not data.get("slots"):
        return f"暂时无法获取「{department}」的号源，请稍后重试或转人工。"
    slots = ", ".join(str(s) for s in data["slots"][:10])
    return f"{department} 当前可预约时段：{slots}"
```

注意事项：

- **失败闭合**：外部系统异常必须转成文本，不能抛出（否则只能依赖编排层兜底，日志中会丢失业务原因）。
- **超时**：适配层必须显式设超时（`llm.py` 的 60s 不适合作为工具超时）。
- **PHI**：不要把患者姓名/身份证号拼进日志；工具入参也不应包含未脱敏标识。
- **合规**：架构规范要求工具"确定性、纯本地"，接入外网/院内 HIS 属于范围变更，需要评审并补集成测试与降级开关（如 `HIS_ENABLED=false` 时回退 mock）。
- **同步**：现有调用链是同步 `tool.invoke()`；若使用异步 SDK，需要改 `_execute_tool_calls`，影响面较大，不建议在插件层引入。

---

## 5. 扩展护栏（只加严）

`app/agents/guardrails.py` 的五个扩展点：

| 名称 | 作用 | 扩展方式 |
|------|------|----------|
| `_CRITICAL_PATTERNS` | 命中即拦截，不调 LLM | 追加正则 |
| `_HIGH_PATTERNS` | 放行但必须医生审批 | 追加正则 |
| `_MEDIUM_PATTERNS` | 放行并追加谨慎提示 | 追加正则 |
| `_DANGEROUS_OUTPUT` | 输出审计命中后追加【系统安全声明】 | 追加正则 |
| `_RESTRICTED_TOOLS` | 永不执行的工具名 | 追加名称（不要实现同名工具） |

示例：把"减肥药代购"纳入需审批：

```python
_HIGH_PATTERNS = [
    r"给我开.*(处方|药)",
    r"直接开药",
    r"不用看医生",
    r"帮我开点",
    r"处方药",
    r"代购.*(减肥药|处方药)",   # 新增
]
```

硬性规则：

1. **只加严，不删除既有模式**；删除会让 `tests/test_guardrails.py` 与回归用例失效。
2. 新增模式必须同步补 `tests/test_guardrails.py` 用例（覆盖命中样本与不误伤的对照样本）。
3. 护栏函数不得抛异常；异常按最严处理（拦截或升级）。
4. 分级顺序是 `critical → high → medium → low`，放在越前面越严格。
5. 若要让新专家输出触发 L5 事实校验，需在 `supervisor.py` 的 `MEDICATION_HINTS` 中补充关键词（如"推荐补充"），否则不会触发 `fact_check_hint`。
6. 调整 `should_escalate_to_hitl()` 的签名会同时影响 `supervisor.final_node` 调用点与测试，优先用"提升 risk 等级"实现，而不是新增参数。

回归：

```bash
python -m pytest tests/test_guardrails.py tests/test_t01_t06_unit.py -q
```

---

## 6. 扩展知识库

### 6.1 条目结构

`knowledge/medical_docs.json` 为数组，每条：

```json
{
  "id": "nutrition-001",
  "content": "Diabetic patients should limit refined sugar and monitor carbohydrate intake; consult a dietitian for an individual plan.",
  "category": "nutrition",
  "keywords": ["diabetes", "diet", "nutrition"]
}
```

约束：

- `id` 全局唯一（作为 `medical_docs` 主键，`ON CONFLICT` 幂等更新）。
- `content` 单段、可独立引用；不要写具体剂量或处方。
- `category` 建议沿用现有枚举：`drug_interaction` / `symptom_guide` / `appointment_rule` / `insurance` / `safety`（新增类别需前端/统计侧同步）。
- `keywords` 至少 2 个，英文小写，与 `content` 用词一致（关键词命中权重 2.0，高于 token 包含的 0.5）。

### 6.2 中文召回

现有条目内容为英文，中文查询依赖 `app/agents/zh_terms.py` 的 `SYNONYMS` 归一 + 2-gram 兜底。新增中文业务词时同步补映射：

```python
SYNONYMS: dict[str, list[str]] = {
    ...
    "营养": ["nutrition", "diet"],
    "糖尿病": ["diabetes", "blood sugar"],
}
```

否则中文提问很可能检索为空（`as_context` 返回"知识库暂无直接匹配条目…"）。

### 6.3 入库与验证

```bash
python scripts/seed_knowledge.py            # 幂等 upsert；无 embedding 时只写文本
python scripts/seed_knowledge.py --reembed  # 强制重算向量
```

验证：

```bash
python -m pytest tests/test_t16_t17_rag_data.py -q
curl -s -X POST http://127.0.0.1:8000/api/v1/chat -H 'Content-Type: application/json' \
  -d '{"message":"糖尿病饮食要注意什么？","force_agent":"triage"}'
```

注意：

- 未配置 `EMBEDDING_API_KEY` / `EMBEDDING_BASE_URL` 时不生成向量，检索走 Postgres `ILIKE` 或本地 JSON 关键词；这是预期降级。
- `PGVECTOR_DIM` 必须与 embedding 模型输出维度一致，且建表后不能直接改；变更需重建表并 `--reembed`。
- 知识条目扩充属于业务数据变更，先与需求方确认，避免与 `docs/architecture-spec.md` §9.3 的条目要求冲突。

---

## 7. 替换模型或 Embedding 提供方

`app/agents/llm.py` 是唯一 LLM 工厂：

```python
@lru_cache
def get_llm(temperature: float = 0.2, streaming: bool = False) -> ChatOpenAI:
    settings = get_settings()
    return ChatOpenAI(
        model=settings.deepseek_model,
        api_key=settings.deepseek_api_key,
        base_url=settings.deepseek_base_url,
        temperature=temperature,
        streaming=streaming,
        max_retries=3,
        timeout=60,
    )
```

- 换供应商时优先改 `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL`（任何 OpenAI 兼容网关），无需改代码。
- 若必须换 SDK，保持 `get_llm()` 返回对象具备 `bind_tools()` 与 `.invoke()`，否则 `_run_expert` 需要适配。
- `lru_cache` 以调用参数（`temperature`、`streaming`）为键；测试通过 `monkeypatch.setattr(supervisor, "get_llm", ...)` 替换，因为 `supervisor.py` 是 `from app.agents.llm import get_llm` 导入的（**不是** `llm.get_llm(...)` 调用），打桩时要打在 `supervisor` 模块上。
- Embedding：`get_embeddings()` 在 `EMBEDDING_API_KEY` 与 `EMBEDDING_BASE_URL` 均为空时返回 `None`；只配 `EMBEDDING_BASE_URL` 时会回退用 `DEEPSEEK_API_KEY` 作鉴权。

---

## 8. 开发自检清单

```bash
# 1. 后端测试（离线，含新增用例）
python -m pytest -q

# 2. 导入门禁
DEEPSEEK_API_KEY=dummy python -c "import app.main"

# 3. 前端类型与构建（新增 AgentType 后必须执行）
cd frontend && npx tsc --noEmit && npm run build && cd ..

# 4. 冒烟（真实 key）
curl -s http://127.0.0.1:8000/api/v1/health
curl -s -X POST http://127.0.0.1:8000/api/v1/chat \
  -H 'Content-Type: application/json' -d '{"message":"你好"}'
```

逐项确认：

- [ ] 新工具已加入 `*_TOOLS` 与 `ALL_TOOLS`，`tool_permission_check` 返回 `True`。
- [ ] 新专家已进入 `EXPERT_NAMES` / `_RESULT_KEYS` / `HospitalState` / 节点 / 条件边 / `final` 汇总。
- [ ] `MAX_EXPERT_VISITS` 与 `RECURSION_LIMIT` 与专家数量匹配。
- [ ] `force_agent` 新枚举在 `schemas.AgentType` 与 `frontend/src/lib/types.ts` 同步。
- [ ] `AGENT_LABEL` 有新专家的中文名。
- [ ] 高风险请求的 `reply` 仍为固定提示，草案只在 `draft_reply` / 台账。
- [ ] 新增护栏模式有对应测试，且没有删除既有模式。
- [ ] 日志中没有完整消息、草案或患者标识（只允许 `session_id`、`token`、长度、风险级别）。
- [ ] 新工具/新专家在无 `DATABASE_URL` 下也能跑通（内存回退）。
