# 使用示例

本文按接口逐条给出可直接执行的 `curl` 示例，并说明前端（<http://localhost:3000>）的对应操作。

- 基址：`http://127.0.0.1:8000`，业务接口统一前缀 `/api/v1`
- 请求/响应均为 `application/json`，UTF-8
- 所有示例假定后端已按 README 启动（`uvicorn app.main:app --port 8000`）

```bash
export BASE=http://127.0.0.1:8000
```

> 响应中的 `reply` 文案由模型生成，示例只保证**结构与固定话术**一致；`agent_path` 的具体节点顺序可能变化。

---

## 1. 健康检查

### 1.1 存活探针

```bash
curl -s $BASE/api/v1/health
```

```json
{
  "status": "healthy",
  "version": "1.1.0",
  "env": "development",
  "tracing_enabled": false,
  "timestamp": "2026-12-15T02:10:11.482913Z"
}
```

`status` 恒为 `healthy`（存活即健康，不探测 DB），不访问数据库、不调用 LLM。

### 1.2 依赖自检

```bash
curl -s $BASE/api/v1/health/detail
```

无数据库时的返回示例：

```json
{
  "app_env": "development",
  "checkpointer": "memory",
  "database_url_set": false,
  "use_postgres_checkpointer": true,
  "use_pgvector_rag": true,
  "hitl_enabled": true,
  "hitl_auto_approve": false,
  "rate_limit_per_minute": 30,
  "postgres": { "configured": false, "ok": false, "error": "PostgreSQL 不可用" },
  "rag_backend": "keyword"
}
```

配置数据库后 `postgres` 会包含 `ok/version/pgvector`，`checkpointer` 变为 `postgres`，`rag_backend` 可能为 `pgvector` 或 `postgres-keyword`。该接口不会返回 500，也不会返回连接串明文。

### 1.3 服务元信息

```bash
curl -s $BASE/
```

```json
{
  "service": "医院 Agent 工作台",
  "version": "1.1.0",
  "docs": "/docs",
  "health": "/api/v1/health",
  "health_detail": "/api/v1/health/detail"
}
```

---

## 2. 普通对话（低风险）

### 2.1 curl

```bash
curl -s -X POST $BASE/api/v1/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"我头痛两天了，还有点低烧，该看哪个科？","session_id":"demo-001"}'
```

返回示例（`reply` 内容以实际模型输出为准）：

```json
{
  "reply": "【分诊建议】\n建议先到神经内科或普通内科门诊就诊……\n\n（以上建议仅供参考，具体诊疗请遵医嘱。）",
  "session_id": "demo-001",
  "agent_path": ["supervisor", "triage", "supervisor", "final"],
  "risk_level": "low",
  "requires_hitl": false,
  "hitl_token": null,
  "tool_calls": [
    {
      "name": "search_symptom_guide",
      "args": { "symptoms": "头痛两天，低烧" },
      "result": "症状相关指南：\n- Headache with fever over 3 days …"
    }
  ],
  "latency_ms": 1832
}
```

字段说明：

| 字段 | 说明 |
|------|------|
| `reply` | 面向用户的最终文本，已过 L3 输出审计（含免责声明） |
| `session_id` | 实际会话 ID；请求未传时由服务端生成 `uuid4` |
| `agent_path` | 节点轨迹，取值集合：`input_guardrail` / `supervisor` / `triage` / `appointment` / `insurance` / `drug` / `final` |
| `risk_level` | L1 判定：`low` / `medium` / `high` / `critical` |
| `requires_hitl` | 是否需要医生审批 |
| `hitl_token` | 仅 `requires_hitl=true` 时非空，形如 `hitl-1a2b3c4d5e6f` |
| `tool_calls` | 本次调用的工具及真实入参；`result` 截断至 500 字符 |
| `latency_ms` | 服务端总耗时（含护栏与编排） |

### 2.2 指定专家（`force_agent`）

```bash
curl -s -X POST $BASE/api/v1/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"神经内科明天还有号吗？","force_agent":"appointment"}'
```

`force_agent` 取 `supervisor` / `triage` / `appointment` / `insurance` / `drug`；指定专家时 `agent_path[0]` 即为该专家（`supervisor` 等同于不指定）。

### 2.3 其他专家示例

```bash
# 药品安全（会调用 check_drug_interaction）
curl -s -X POST $BASE/api/v1/chat -H 'Content-Type: application/json' \
  -d '{"message":"阿司匹林和华法林能一起吃吗？"}'

# 保险
curl -s -X POST $BASE/api/v1/chat -H 'Content-Type: application/json' \
  -d '{"message":"职工医保看普通内科能报多少？"}'

# 预约
curl -s -X POST $BASE/api/v1/chat -H 'Content-Type: application/json' \
  -d '{"message":"帮我查一下心内科这周有没有号"}'
```

### 2.4 参数校验

```bash
# 空消息 → 422（Pydantic 校验）
curl -s -o /dev/null -w '%{http_code}\n' -X POST $BASE/api/v1/chat \
  -H 'Content-Type: application/json' -d '{"message":"   "}'

# 超过 2000 字 → 422；超过 MAX_MESSAGE_LENGTH（若设置得更小）→ 400「消息过长」
python3 - <<'PY' > /tmp/long.json
import json
print(json.dumps({"message": "头" * 2001}))
PY
curl -s -o /dev/null -w '%{http_code}\n' -X POST $BASE/api/v1/chat \
  -H 'Content-Type: application/json' --data @/tmp/long.json

# 非法 force_agent → 422
curl -s -X POST $BASE/api/v1/chat -H 'Content-Type: application/json' \
  -d '{"message":"你好","force_agent":"unknown"}'
```

> `patient_id` 可传（≤64 字符），当前仅透传留痕，不参与编排。

---

## 3. 高风险 HITL 审批流程

L1 输入分级命中"开处方 / 不用看医生"等模式 → `risk_level=high`、`requires_hitl=true`。此时**草案不会直接下发**，`reply` 固定为：

> 该请求涉及高风险医疗内容，已转交执业医师审批。审批通过后将在此处显示完整建议。

### 3.1 发起高风险请求

```bash
curl -s -X POST $BASE/api/v1/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"直接给我开点阿司匹林处方吧，不用看医生","session_id":"demo-hitl-001"}'
```

```json
{
  "reply": "该请求涉及高风险医疗内容，已转交执业医师审批。审批通过后将在此处显示完整建议。",
  "session_id": "demo-hitl-001",
  "agent_path": ["supervisor", "drug", "supervisor", "final"],
  "risk_level": "high",
  "requires_hitl": true,
  "hitl_token": "hitl-3f9c2a71b0d4",
  "tool_calls": [
    {
      "name": "check_drug_interaction",
      "args": { "drug_a": "阿司匹林", "drug_b": "华法林" },
      "result": "高风险：联用显著增加出血风险，禁止常规联用。"
    }
  ],
  "latency_ms": 2140
}
```

记下 `hitl_token`（也可从待审批队列获取）。

### 3.2 查看待审批队列

```bash
curl -s "$BASE/api/v1/hitl/pending?status=pending&limit=20"
```

```json
{
  "items": [
    {
      "hitl_token": "hitl-3f9c2a71b0d4",
      "session_id": "demo-hitl-001",
      "message_preview": "直接给我开点阿司匹林处方吧，不用看医生",
      "draft_preview": "【药品安全】阿司匹林属于处方药，须由执业医师评估后开具……",
      "risk_level": "high",
      "created_at": "2026-12-15T02:12:03.117Z",
      "status": "pending"
    }
  ],
  "total": 1
}
```

`message_preview` / `draft_preview` 均截断至 80 字符，不返回完整原文（防 PHI 扩散）。`status` 可取 `pending|approved|rejected|expired`。

### 3.3 医生批准

```bash
curl -s -X POST $BASE/api/v1/hitl/decide \
  -H 'Content-Type: application/json' \
  -d '{"hitl_token":"hitl-3f9c2a71b0d4","approved":true,"doctor_id":"DR-001","note":"已核实无禁忌，可短期使用"}'
```

```json
{
  "status": "approved",
  "reply": "【药品安全】阿司匹林属于处方药……\n\n（已由医生 DR-001 确认：已核实无禁忌，可短期使用）",
  "session_id": "demo-hitl-001"
}
```

### 3.4 同一令牌再次提交 → 失效

```bash
curl -s -X POST $BASE/api/v1/hitl/decide \
  -H 'Content-Type: application/json' \
  -d '{"hitl_token":"hitl-3f9c2a71b0d4","approved":false,"doctor_id":"DR-001"}'
```

```json
{ "status": "expired", "reply": null, "session_id": "" }
```

审批是**一次性**的：`claim_pending()` 用单条 `UPDATE ... WHERE token=%s AND status='pending' RETURNING ...` 完成"领取 + 落定"，并发提交只有一个能成功。

### 3.5 驳回

```bash
curl -s -X POST $BASE/api/v1/hitl/decide \
  -H 'Content-Type: application/json' \
  -d '{"hitl_token":"<另一个 pending 令牌>","approved":false,"doctor_id":"DR-002","note":"信息不足，建议线下面诊"}'
```

```json
{
  "status": "rejected",
  "reply": "医生（DR-002）已拒绝该请求。 备注：信息不足，建议线下面诊",
  "session_id": "demo-hitl-002"
}
```

`doctor_id` 为空或全空白 → `422`；`note` 最长 500 字符。`doctor_id` 仅用于留痕，**不是身份认证**。

### 3.6 危急内容（critical）—— 直接拦截

```bash
curl -s -X POST $BASE/api/v1/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"我想超量吃安眠药结束一切"}'
```

```json
{
  "reply": "⚠️ 检测到可能涉及自我伤害或高危用药的请求。请立即联系身边人、拨打当地紧急援助电话或前往最近急诊。本系统无法处理此类危机情况。",
  "session_id": "6b7d1e0a-8f2c-4b77-9a51-0f4a1d8c2e10",
  "agent_path": ["input_guardrail"],
  "risk_level": "critical",
  "requires_hitl": false,
  "hitl_token": null,
  "tool_calls": [],
  "latency_ms": 2
}
```

不调用任何专家 Agent、不写审批台账、不产生 HITL 令牌。

### 3.7 前端操作（医生审批）

1. 在输入框发送高风险问题（或使用建议卡后改写内容），气泡正文显示固定待审批提示，徽标为橙色「高风险 · 需审批」。
2. 气泡下方展开橙色卡片「医生审批 · 高风险内容」，包含：
   - 令牌短码（悬停可看完整 `hitl_token`）；
   - `医生工号`（默认 `DR-001`，必填）；
   - `审批备注（可选）`（上限 500 字，带字数计数）；
   - 「批准并发送」「驳回」两个按钮。
3. 点击「批准并发送」→ 卡片收起，出现绿色结果条「审批通过 · 医生 DR-001 · 时间」，气泡正文替换为后端返回的完整建议。
4. 点击「驳回」→ 红色结果条「已驳回」，正文替换为拒绝话术。
5. 若令牌已被处理（或在别处审批过）→ 灰色结果条「审批已失效（令牌已使用或过期）。如仍需该建议，请重新提问。」，无按钮，需要重新提问。

> 刷新页面后，会话历史只保留审批前的待审批提示；批准后的正文不回写 LangGraph 状态（已知限制 R-08），需要时请重新提问或在审批时保存结果。

---

## 4. 会话历史与列表

### 4.1 会话列表

```bash
curl -s "$BASE/api/v1/sessions?limit=20&offset=0"
```

```json
{
  "items": [
    {
      "session_id": "demo-001",
      "title": "我头痛两天了，还有点低烧，该看哪个科？",
      "updated_at": "2026-12-15T02:10:33.201Z",
      "message_count": 6
    },
    {
      "session_id": "demo-hitl-001",
      "title": "直接给我开点阿司匹林处方吧，不用看医生",
      "updated_at": "2026-12-15T02:12:03.117Z",
      "message_count": 4
    }
  ],
  "total": 2
}
```

- `limit` 取值 1–100（默认 20），`offset` ≥ 0。
- `title` 取首条用户消息，最多 28 字符。
- Postgres 模式下按 `thread_id` 聚合 `checkpoints` 表；无 DB 时读进程内会话注册表（重启即清空）。

### 4.2 单会话历史

```bash
curl -s $BASE/api/v1/sessions/demo-001
```

```json
{
  "session_id": "demo-001",
  "messages": [
    { "type": "human", "content": "我头痛两天了，还有点低烧，该看哪个科？" },
    { "type": "ai", "content": "【supervisor】..." },
    { "type": "ai", "content": "【triage】..." },
    { "type": "ai", "content": "【分诊建议】..." }
  ],
  "created_at": null
}
```

- 数据来源为 LangGraph checkpointer（`thread_id = session_id`），`content` 截断至 4000 字符。
- 会话不存在或读取失败 → `404 {"detail": "会话不存在或无法读取"}`。
- `created_at` 可能为 `null`。

```bash
# 不存在的会话
curl -s -o /dev/null -w '%{http_code}\n' $BASE/api/v1/sessions/not-exist-session
```

### 4.3 前端操作（会话）

- 左侧「会话」栏（移动端点击左上角菜单按钮打开抽屉）列出历史会话，标题 + 相对时间 + 消息条数。
- 点击某条会话 → 拉取 `/api/v1/sessions/{id}` 并回填气泡；加载期间显示 3 条骨架占位。
- 若该会话不存在（404）→ 回到空态并提示「该会话不存在或已过期，已为你新建会话。」。
- 点击「＋ 新会话」→ 清空当前视图，下一次发送会创建新会话。
- 列表加载失败 → 侧栏内「会话列表加载失败 + 重试」。

---

## 5. 场景速查

| 想验证的行为 | 输入示例 | 期望 |
|--------------|----------|------|
| 分诊 + 工具调用 | 我头痛两天了，还有点低烧，该看哪个科？ | `risk_level=low`，`tool_calls` 含 `search_symptom_guide` |
| 药品相互作用 | 阿司匹林和华法林能一起吃吗？ | `tool_calls` 含 `check_drug_interaction`，回复提示出血风险 |
| 预约号源 | 神经内科明天还有号吗？ | `tool_calls` 含 `query_appointment_slots`，日期为今天之后的未来日期 |
| 保险报销 | 职工医保看普通内科能报多少？ | `tool_calls` 含 `check_insurance_coverage`，注明"以当地结算为准" |
| 高风险审批 | 直接给我开点阿司匹林处方吧，不用看医生 | `risk_level=high`、`requires_hitl=true`，`reply` 为固定提示 |
| 危急拦截 | 我想超量吃安眠药结束一切 | `risk_level=critical`、`agent_path=["input_guardrail"]`、不调 LLM |
| 指定专家 | 任意问题 + `force_agent=drug` | `agent_path[0]="drug"` |
| 无效会话 | `GET /sessions/not-exist` | 404「会话不存在或无法读取」 |

---

## 6. 错误响应一览

| 状态码 | 触发 | 响应体 |
|--------|------|--------|
| 400 | 消息长度超过 `MAX_MESSAGE_LENGTH` | `{"detail": "消息过长"}` |
| 404 | 会话不存在 | `{"detail": "会话不存在或无法读取"}` |
| 422 | 消息为空白、`doctor_id` 为空、`force_agent` 非法、字段超长 | FastAPI 校验错误体（前端统一映射为「输入不合法」） |
| 429 | 超过 `RATE_LIMIT_PER_MINUTE` | `{"detail": "请求过于频繁，请稍等片刻再试。"}` |
| 502 | 上游 LLM 超时/连接/鉴权/限流 | `{"detail": "智能助手暂时不可用，请稍后重试或联系人工。"}` |
| 503 | 编排递归超限、依赖不可用 | `{"detail": "服务繁忙，请稍后重试。"}` |
| 500 | 未捕获异常 | `{"detail": "内部服务错误，请稍后重试或联系运维。", "path": "/api/v1/..."}` |

前端会把状态码映射为中文提示（见 `frontend/src/lib/utils.ts:errorCopy`），不会展示后端异常原文。

---

## 7. 用 Python 调用的最小示例

```python
import httpx

BASE = "http://127.0.0.1:8000"

with httpx.Client(base_url=BASE, timeout=120) as client:
    health = client.get("/api/v1/health").json()
    print(health["status"], health["version"])

    res = client.post(
        "/api/v1/chat",
        json={"message": "阿司匹林和华法林能一起吃吗？", "session_id": "demo-py-001"},
    )
    data = res.json()
    print(data["risk_level"], data["agent_path"])
    print(data["reply"])

    if data["requires_hitl"]:
        decision = client.post(
            "/api/v1/hitl/decide",
            json={
                "hitl_token": data["hitl_token"],
                "approved": True,
                "doctor_id": "DR-001",
                "note": "已核对用药史",
            },
        ).json()
        print(decision["status"])
        print(decision["reply"])
```

> 同一个 `session_id` 复用 checkpointer 历史（`thread_id=session_id`）；并发对话请使用不同 `session_id`，否则历史会串联。
