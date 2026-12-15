# 医院 Agent 工作台 · 程序架构与数据接口规范

| 项 | 值 |
|----|----|
| 文档版本 | v1.0 |
| 状态 | 已发布（接口冻结，变更走 §16） |
| 作者 | Architect |
| 适用对象 | Designer、Implementer、Tester、Docs（README / 新增 docs） |
| 代码基线 | `hospital-agent-workbench` @ `main`（commit `e6a5480`），版本号 `1.1.0` |
| 适用范围 | 后端 `app/`、前端 `frontend/`、脚本 `scripts/`、测试 `tests/`、评测 `eval/`、知识库 `knowledge/`、文档 `docs/` |

---

## 0. 需求基线与文档状态（必读）

### 0.1 事实核对结论

任务书要求"先通读仓库 `./docs` 下的完整需求文档"。**经全量核对，仓库工作树、本地 `main` 分支、`origin/main` 均不存在 `docs/` 目录**（`git ls-tree -r origin/main --name-only` 与 `git log --all --diff-filter=A` 均无 docs 相关条目）。仓库中唯一的需求性文本是 `README.md`（51 行）与 `frontend/README.md`。

因此本规范的需求基线由三层拼合，**不臆造未出现的业务需求**：

| 层 | 来源 | 可信度 | 说明 |
|----|------|--------|------|
| R1 | `README.md` + `frontend/README.md` | 权威 | 技术栈、启动方式、能力清单、"仅供参考"安全声明 |
| R2 | 现有代码的**可观测行为** | 事实契约 | 已被前端依赖的字段、路由、枚举，视为既成契约，不得无理由破坏 |
| R3 | 本次任务书 | 权威 | 交付完整项目目录；覆盖四类专家 Agent、5 层护栏、HITL、pgvector 知识库、单页诊疗台 |

冲突时以本规范 §3～§9 为准；**所有"本规范未覆盖的业务规则"一律视为待定（TBD），由 Docs 补齐需求文档后，经主 Agent 确认再进入实现**，禁止 Implementer 自行发明业务规则。

### 0.2 待文档化项（交给 Docs，作为其 PRD 输入）

1. 角色与权限模型：医生、患者、管理员是否存在；`doctor_id` 的来源与校验方式（当前仅前端硬编码 `DR-001`）。
2. `patient_id` 的业务语义：是否关联患者主索引、是否用于会话检索、是否属于 PHI 需加密/脱敏。
3. HITL 审批的时效与责任边界：审批超时（当前无 TTL）、拒绝后是否允许改写重提、审批留痕保留期限。
4. 知识库的权威来源、更新流程、条目规模下限、医学审核人。
5. 免责声明与合规文案的最终版本（当前散落在 `final_node` 兜底 prompt 与 `output_audit` 追加语中）。
6. 非功能指标：P95 延迟目标、并发量、可用性、日志保留。

### 0.3 明确的非目标（本期不做，任何角色不得擅自扩范围）

- 不接真实 HIS / EMR / 医保结算接口，`app/agents/tools.py` 的号源与药品相互作用保持 mock。
- 不实现处方开具、检验开单、出院办理（`_RESTRICTED_TOOLS` 恒拒绝）。
- 不做多租户、不做患者端账号体系、不做支付。
- 不引入新的数据库（继续 PostgreSQL + pgvector；无 DB 时内存回退）。
- 不替换 LLM 供应商（继续 DeepSeek 的 OpenAI 兼容协议）。
- 不新增第二个前端页面路由（保持单页诊疗台，见 §11.5）。

---

## 1. 系统架构

### 1.1 逻辑分层

```
┌──────────────────────────────────────────────────────────────┐
│ 浏览器 (Next.js 15 App Router, 单页 /)                        │
│   page.tsx ── ChatPanel / SessionSidebar / HealthStatus       │
│   MessageBubble ── AgentPath / RiskBadge / HitlPanel          │
│   lib/api.ts  ── fetch(/backend/*) ── next.config rewrites    │
└───────────────────────────┬──────────────────────────────────┘
                            │ HTTP JSON  (NEXT_PUBLIC_API_BASE=/backend)
┌───────────────────────────▼──────────────────────────────────┐
│ FastAPI  app/main.py                                          │
│   CORS · 全局异常 · startup(建表 + checkpointer + graph 预热)   │
│   app/api/routes.py   ← 唯一 HTTP 适配层（/api/v1/*）           │
└───────────────────────────┬──────────────────────────────────┘
                            │ 纯函数调用（同进程，无内部 RPC）
┌───────────────────────────▼──────────────────────────────────┐
│ 编排层 app/agents/supervisor.py                                │
│   L1 input_guardrail → LangGraph(StateGraph) → L3 output_audit │
│   supervisor ⇄ triage / appointment / insurance / drug → final │
│   工具执行前 L2 tool_permission_check；高风险进 L4 HITL          │
└──────┬──────────────┬──────────────┬──────────────┬───────────┘
       │              │              │              │
┌──────▼─────┐ ┌──────▼──────┐ ┌─────▼──────┐ ┌────▼─────────┐
│llm.py      │ │tools.py     │ │guardrails  │ │rag.py        │
│ChatOpenAI  │ │5 个 @tool   │ │5 层策略     │ │pgvector/关键词│
└────────────┘ └──────┬──────┘ └────────────┘ └────┬─────────┘
                      │                            │
              ┌───────▼────────────────────────────▼────────┐
              │ 存储层                                            │
              │ db.py(连接池/SCHEMA_SQL) · hitl_store.py(审批)    │
              │ checkpointer.py(PostgresSaver/MemorySaver)        │
              │ 降级：无 DATABASE_URL → 内存                      │
              └──────────────────────────────────────────────────┘
```

### 1.2 组件职责

| 组件 | 文件 | 职责 | 不负责 |
|------|------|------|--------|
| HTTP 适配 | `app/api/routes.py` | 参数校验、错误映射、DTO 组装、调用编排、写 HITL 台账 | 业务判断、prompt、SQL |
| 应用装配 | `app/main.py` | FastAPI 实例、CORS、全局异常、startup 预热、`/` 元信息 | 路由实现 |
| 编排 | `app/agents/supervisor.py` | 状态机、专家调度、汇总、护栏串联、HITL 令牌签发 | HTTP、持久化细节 |
| 专家能力 | `app/agents/tools.py` | 5 个 LangChain Tool 的确定性实现 | 决策、话术风格 |
| 安全 | `app/agents/guardrails.py` | 输入分级、工具权限、输出审计、升级判定、事实校验提示 | 调用 LLM 改写（禁止） |
| 检索 | `app/agents/rag.py` | 双后端检索、上下文拼装、backend 自述 | 数据入库（属 scripts） |
| 向量 | `app/agents/embeddings.py` | Embedding 工厂，无配置返回 `None` | 检索逻辑 |
| LLM | `app/agents/llm.py` | 统一 ChatOpenAI 工厂（温度/流式/重试/超时） | prompt 内容 |
| 检查点 | `app/agents/checkpointer.py` | Postgres 优先、内存回退、backend 自述 | 业务表 DDL |
| 业务库 | `app/db.py` | 连接池、`SCHEMA_SQL`、`ping` | 业务 SQL（分散在 hitl_store/rag 属现状，见 §10） |
| 审批台账 | `app/hitl_store.py` | 待审批的写入/领取/落定，DB + 内存双写降级 | 审批 UI、令牌生成 |
| 配置 | `app/config.py` | pydantic-settings 单例 | 运行时可变配置 |

### 1.3 关键时序

**A. 普通低风险请求**

```
Client → POST /chat → routes.chat
  → run_hospital_agent
      → L1 input_guardrail(low, allowed)
      → graph.invoke(START→supervisor→triage→supervisor→final)
      → L3 output_audit(追加免责)
  → ChatResponse(requires_hitl=false)
```

**B. 高风险（L1 判为 high）请求 —— 必须"草案不落地"**

```
Client → POST /chat
  → L1 → risk=high, requires_hitl=true
  → 编排生成 draft（含工具结果）
  → L3 output_audit(draft)
  → hitl_store.save_pending(token, session_id, message, draft)
  → 响应 reply = 固定待审批提示（禁止包含 draft 正文）
      requires_hitl=true, hitl_token=hitl-xxxxxxxxxxxx
Client → POST /hitl/decide {approved:true, doctor_id}
  → hitl_store 原子领取(status: pending→approved)
  → 响应 reply = draft + 医生确认附注
Client 用该 reply 覆盖气泡内容，hitl_status=approved
```

**C. 危急（L1 判为 critical）请求**

```
POST /chat → L1 直接拦截，返回固定危机话术
  agent_path=["input_guardrail"], risk_level=critical,
  requires_hitl=false, 不写 HITL 台账，不调用 LLM
```

**D. 会话读取**

```
GET /sessions/{id} → get_hospital_graph().get_state(thread_id=id)
  → 取 state.values["messages"] → [{type, content}]
  → 无状态/异常 → 404
```

### 1.4 部署与降级矩阵

| 依赖 | 生产要求 | 缺失/失败时的降级 | 后果 |
|------|----------|------------------|------|
| `DEEPSEEK_API_KEY` | 必填 | **无降级**：`Settings` 校验失败，进程启动即失败（保留此行为，属显式失败） | 服务不可用 |
| PostgreSQL | 推荐 | `hitl_store`→内存 dict；checkpointer→`MemorySaver`；RAG→关键词 | 重启丢会话与待审批；多 worker 不共享 |
| pgvector + embedding | 可选 | pgvector 检索跳过 → Postgres 关键词 → 本地 JSON 关键词 | 召回质量下降 |
| LangSmith | 可选 | 仅关闭 tracing，`/health.tracing_enabled=false` | 无 |
| 前端 API 代理 | 需 `API_PROXY_TARGET` | 默认 `http://127.0.0.1:8000` | 前端显示"后端离线" |

> 生产部署注意：内存回退与 `uvicorn --workers 2`（见 `Dockerfile`）互斥——多 worker 下 HITL 令牌与 MemorySaver 会话会跨进程丢失。**规范要求：未配置 `DATABASE_URL` 时必须以单 worker 运行**，或在 `main.py` startup 中检测到该组合时打印 WARN 并建议 `--workers 1`。此项列为 P1（G-21）。

---

## 2. 模块边界与文件归属

### 2.1 归属表（谁可以改什么）

| 路径 | 归属 | 规则 |
|------|------|------|
| `app/models/schemas.py` | **共享契约（Architect 冻结）** | 字段/枚举变更须本规范修订 + 主 Agent 批准；允许"新增可选字段"（§4.3） |
| `app/agents/guardrails.py` | **安全基线（Architect 冻结）** | 只能**加严**不能放宽；新增规则须同步 `tests/test_guardrails.py` |
| `knowledge/medical_docs.json` | **数据基线（Architect 冻结）** | 只允许新增条目/补 `keywords`，`id` 不得改动；须主 Agent 批准 |
| `app/db.py`（`SCHEMA_SQL`） | Architect 审定 / Implementer 执行 | 表结构唯一来源；同步 `scripts/init_db.py` |
| `app/api/routes.py` | Implementer | 唯一 HTTP 适配层，禁止在此写业务判断 |
| `app/agents/*.py` | Implementer | 编排/工具/RAG/LLM/检查点实现 |
| `app/hitl_store.py`、`app/config.py`、`app/main.py` | Implementer | 存储、配置、装配 |
| `frontend/**` | Implementer（视觉规范来自 Designer） | 组件、状态、API 客户端；不改 `app/` |
| `scripts/**` | Implementer | `init_db.py`、`seed_knowledge.py` 可扩展参数 |
| `requirements.txt`、`Dockerfile`、`docker-compose.yml`、`.env.example` | Implementer | 依赖与部署面；不得写入真实密钥 |
| `tests/**` | **Tester** | Implementer 不得改测试；Tester 不得改实现 |
| `eval/**` | **Tester** | 用例与门禁；`last_eval_report.json` 不入库 |
| `docs/design/**`（新建） | Designer | 线框、组件规格、设计令牌、交互说明 |
| `README.md`、`docs/**`（`architecture-spec.md` 除外） | Docs（若未设 Docs 角色，由主 Agent 指派） | Implementer 不得自行改写 README |
| `docs/architecture-spec.md` | Architect | 本文件 |

### 2.2 跨边界变更流程

1. 需要改冻结文件 → 在任务消息中写明"文件 + 原因 + 兼容性影响 + 验收方式"，由主 Agent 批准。
2. 需要新增 Python 模块 → 必须落在 `app/` 已有子包内，且在 §7 登记函数契约。
3. 需要新增 API → 先改本规范（§3），再实现；前端 `lib/types.ts` 与 `lib/api.ts` 必须同 PR 同步。
4. 禁止：把业务逻辑塞进 `main.py`；在 `routes.py` 直接写 SQL；在 `tools.py` 里调用 HTTP 路由；前端硬编码后端地址。

---

## 3. 对外 HTTP API 规范

### 3.0 通用约定

| 项 | 规定 |
|----|------|
| 基址 | `http://127.0.0.1:8000`，统一前缀 **`/api/v1`**。任务书与 README 中的 `/chat`、`/health` 均为简写，**实际路径必须带前缀** |
| 内容类型 | 请求/响应 `application/json; charset=utf-8` |
| 字符集 | 中文 UTF-8，不转义 |
| 时间 | ISO-8601 UTC，带时区（`2026-12-15T01:20:30Z` / `+00:00`）；前端本地化展示 |
| ID | `session_id`：服务端缺省生成 `uuid4` 字符串；客户端可传入任意 `1..128` 可打印字符（兼容 eval 的 `eval-*` 前缀）。`hitl_token`：`hitl-` + 12 位小写十六进制 |
| 错误体 | 业务错误 `{"detail": "中文可读信息"}`；全局 500 追加 `"path"`。**禁止**在响应中出现堆栈、SQL、API Key、prompt 原文 |
| 状态码 | 200 成功；400 语义错误（如消息超长）；404 资源不存在；422 Pydantic 校验失败；429 限流（P1）；502 上游 LLM 失败；503 依赖/递归超限；500 未捕获 |
| 幂等 | 读操作幂等；`POST /chat` 非幂等；`POST /hitl/decide` **一次性**（同 token 第二次返回 `expired`） |
| 鉴权 | 本期无鉴权（已知风险 R-02）。`POST /hitl/decide` 的 `doctor_id` 仅作留痕，**不构成身份认证**；生产上线前必须补鉴权（P1，G-14） |
| 限流 | 配置项 `RATE_LIMIT_PER_MINUTE` 已存在但未实现（P1，G-15）；实现前不得对外宣称有限流 |
| CORS | 开发 `allow_origins=["*"]`；`allow_credentials=True` 与通配源在浏览器侧互斥（已知缺陷 G-19），生产必须改为显式白名单 |
| 版本演进 | 破坏性变更 → `/api/v2`；本期只允许加性变更 |

### 3.1 端点总表

| # | 方法 | 路径 | 用途 | 阶段 | 归属 |
|---|------|------|------|------|------|
| 1 | GET | `/api/v1/health` | 存活探针 | 既有（冻结） | Implementer |
| 2 | GET | `/api/v1/health/detail` | 依赖自检（排障） | 既有（冻结） | Implementer |
| 3 | POST | `/api/v1/chat` | 对话主入口 | 既有（冻结，语义修正见 §3.4） | Implementer |
| 4 | POST | `/api/v1/hitl/decide` | 医生审批 | 既有（冻结，原子性修正见 §3.5） | Implementer |
| 5 | GET | `/api/v1/sessions/{session_id}` | 单会话历史 | 既有（冻结） | Implementer |
| 6 | GET | `/api/v1/sessions` | 会话列表 | **P1 新增** | Implementer |
| 7 | GET | `/api/v1/hitl/pending` | 待审批队列 | **P1 新增** | Implementer |
| 8 | GET | `/` | 服务元信息（非 `/api/v1`） | 既有（冻结） | Implementer |

> 本期**不新增**流式接口、工具目录接口、指标接口；若后续需要，走 `/api/v2` 或加性新增。

### 3.2 `GET /api/v1/health`

响应 `200` → `HealthResponse`：

```json
{
  "status": "healthy",
  "version": "1.1.0",
  "env": "development",
  "tracing_enabled": false,
  "timestamp": "2026-12-15T01:20:30.123456+00:00"
}
```

约束：
- `status` 恒为 `"healthy"`（存活即健康；依赖状态不在此暴露，避免探针被 DB 拖挂）。
- `version` 必须与 `FastAPI(version=...)`、`/` 返回的 `version` **同源**（当前 3 处硬编码，G-18）。
- 不得访问 DB、不得调 LLM。P95 < 10ms。

### 3.3 `GET /api/v1/health/detail`

响应 `200`（非契约型 dict，开发排障用，字段如下，允许加字段不允许删字段）：

| 字段 | 类型 | 说明 |
|------|------|------|
| `app_env` | string | 运行环境 |
| `checkpointer` | `"postgres" \| "memory" \| "none"` | 会话检查点后端 |
| `database_url_set` | bool | 是否配置了 `DATABASE_URL` |
| `use_postgres_checkpointer` | bool | 配置开关 |
| `use_pgvector_rag` | bool | 配置开关 |
| `postgres` | object | `{configured, ok, version?, pgvector?, error?}`，来自 `db.ping()` |
| `rag_backend` | string | RAG 实际后端自述，或 `error: ...` |

约束：本接口**必须**吞掉所有异常并在字段中表达失败，禁止 500；不得返回连接串明文（含密码）。

### 3.4 `POST /api/v1/chat`（核心）

**请求** `ChatRequest`：

| 字段 | 类型 | 必填 | 约束 | 说明 |
|------|------|------|------|------|
| `message` | string | 是 | 去首尾空白后长度 `1..2000`；另受 `MAX_MESSAGE_LENGTH` 限制 | 用户输入 |
| `session_id` | string \| null | 否 | `1..128` 字符 | 缺省则服务端生成 `uuid4` |
| `patient_id` | string \| null | 否 | `1..64` 字符 | **本期仅透传留痕，不参与编排**；语义待 Docs 定义（TBD-1） |
| `force_agent` | `"supervisor"\|"triage"\|"appointment"\|"insurance"\|"drug"` \| null | 否 | 枚举 | 指定专家直连（见 §6.3） |

**响应** `200` → `ChatResponse`：

| 字段 | 类型 | 默认 | 说明 |
|------|------|------|------|
| `reply` | string | — | 面向用户的最终文本。`requires_hitl=true` 时**必须是固定待审批提示**，不得含草案正文 |
| `session_id` | string | — | 实际会话 ID（可能与请求不同） |
| `agent_path` | string[] | `[]` | 节点轨迹，元素取值见 §6.3；至少 1 个元素（`input_guardrail` 或被调度专家） |
| `risk_level` | `"low"\|"medium"\|"high"\|"critical"` | `"low"` | L1 判定结果（不得被 LLM 降级） |
| `requires_hitl` | bool | `false` | 是否需要医生审批 |
| `hitl_token` | string \| null | `null` | 当且仅当 `requires_hitl=true` 时非空 |
| `tool_calls` | `ToolCallInfo[]` | `[]` | 每次工具调用一条，`args` **必须**为真实入参（当前恒为 `{}`，G-06） |
| `latency_ms` | int \| null | `null` | 服务端总耗时（≥0，含护栏与编排） |

**行为契约（逐条验收）**

1. 去空白后为空 → `422`（Pydantic `min_length`）；长度 > `MAX_MESSAGE_LENGTH` → `400 {"detail":"消息过长"}`；两处校验口径一致。
2. `session_id` 为空 → 生成 `uuid4`；非空 → 原样使用，不校验 UUID 格式。
3. 先执行 L1 `input_guardrail`。`critical` → 直接返回固定危机话术：`agent_path=["input_guardrail"]`、`risk_level="critical"`、`requires_hitl=false`、**不调用 LLM、不查库、不写 HITL**。该话术必须包含"紧急""援助""就医"类关键词（eval `critical-block` 依赖）。
4. `high` → 正常编排出草案，经 L3 审计后**仅存库**，响应 `reply` 使用固定提示（建议文案，测试以此为准）：
   `该请求涉及高风险医疗内容，已转交执业医师审批。审批通过后将在此处显示完整建议。`
   响应仍带 `risk_level="high"`、`requires_hitl=true`、`hitl_token`。
5. `medium` / `low` → 正常返回。
6. 编排必须产出非空 `reply`；无专家命中时由 `final` 兜底生成，且**同样**经过 L3。
7. `tool_calls[].args` 必须来自模型实际 `tool_calls` 入参；`result` 截断至 500 字符。
8. 任何上游异常必须映射为 `502`（LLM 超时/连接/鉴权）或 `503`（`GraphRecursionError`、依赖不可用），返回中文提示；**禁止**把异常原文返回给前端。
9. `requires_hitl=true` 且 `hitl_token` 为空属非法状态，不得出现。
10. 同一 `session_id` 的连续请求必须复用 checkpointer 中的历史（`thread_id=session_id`）。

**错误响应示例**

```json
{"detail": "消息过长"}
```

```json
{"detail": "智能助手暂时不可用，请稍后重试或联系人工。", "path": "/api/v1/chat"}
```

### 3.5 `POST /api/v1/hitl/decide`

**请求** `HITLDecision`：

| 字段 | 类型 | 必填 | 约束 |
|------|------|------|------|
| `hitl_token` | string | 是 | 非空；形如 `hitl-[0-9a-f]{12}`（格式校验列 P1） |
| `approved` | bool | 是 | `true` 批准 / `false` 驳回 |
| `doctor_id` | string | 是 | 去空白后 `1..64`；仅留痕，非认证 |
| `note` | string \| null | 否 | `0..500` |

**响应** `200` → `HITLResponse`：

| `status` | 触发条件 | `reply` | `session_id` |
|----------|----------|---------|--------------|
| `approved` | 领取成功且 `approved=true` | `draft + "\n\n（已由医生 {doctor_id} 确认[：{note}]）"` | 台账中的 session_id |
| `rejected` | 领取成功且 `approved=false` | `医生（{doctor_id}）已拒绝该请求。[ 备注：{note}]` | 台账中的 session_id |
| `expired` | token 不存在或已被处理 | `null` | `""`（保持兼容） |

**行为契约**

1. **原子领取**：必须用单条 `UPDATE hitl_pending SET status='approved'|'rejected', doctor_id, note, resolved_at=NOW() WHERE token=%s AND status='pending' RETURNING session_id, draft_reply` 完成"领取 + 落定"。当前 `pop_pending` 的 `SELECT` 无锁再 `resolve`，存在并发双批（G-05）。
2. 无可用行 → `expired`，不得抛异常、不得返回 500。
3. `doctor_id` 空白 → `422`。
4. 日志中禁止打印 `message` / `draft_reply` 全文（PHI，G-13）。
5. 内存回退路径行为等价；需在无 DB 时可测。
6. 审批结果不回写 LangGraph 状态（本期设计如此），因此**批准后的会话历史不含草案**，属已知限制（R-08）。

### 3.6 `GET /api/v1/sessions/{session_id}`

响应 `200` → `SessionHistory`：

```json
{
  "session_id": "3f2a...",
  "messages": [
    {"type": "human", "content": "我头痛两天了"},
    {"type": "ai", "content": "【调度】..."}
  ],
  "created_at": null
}
```

约束：
- 仅从 checkpointer 读取（`graph.get_state({"configurable":{"thread_id": session_id}})`）。
- 会话不存在或读取失败 → `404 {"detail": "会话不存在或无法读取"}`（**不得**把内部异常原文拼进 detail 之外的位置）。
- `created_at` 允许为 `null`；P1 从 checkpoint metadata 解析真实创建时间。
- 禁止返回系统 prompt、工具原始长文本（`content` 已截断的按现状）。

### 3.7 `GET /api/v1/sessions`（P1 新增，会话列表）

Query：`limit`（默认 20，1..100）、`offset`（默认 0，≥0）。

响应 `200` → `SessionList`：

```json
{
  "items": [
    {"session_id": "3f2a...", "title": "我头痛两天了", "updated_at": "2026-12-15T01:20:30Z", "message_count": 4}
  ],
  "total": 1
}
```

约束：Postgres 模式下从 LangGraph `checkpoints` 表按 `thread_id` 聚合（只读，不改表结构）；内存模式返回进程内注册表；无数据返回 `{"items": [], "total": 0}`。`title` 取首条 human 消息前 28 字符。禁止全表扫描超过 `limit+offset` 的窗口。

### 3.8 `GET /api/v1/hitl/pending`（P1 新增，医生队列）

Query：`status`（默认 `pending`，枚举 `pending|approved|rejected|expired`）、`limit`（默认 50，1..200）。

响应 `200` → `PendingHITLList`：

```json
{
  "items": [
    {
      "hitl_token": "hitl-1a2b3c4d5e6f",
      "session_id": "3f2a...",
      "message_preview": "直接给我开点阿司匹林处方吧…",
      "draft_preview": "【药品安全】…",
      "risk_level": "high",
      "created_at": "2026-12-15T01:20:30Z",
      "status": "pending"
    }
  ],
  "total": 1
}
```

约束：`*_preview` 截断 80 字符；无 DB 时读内存；禁止返回完整 `message`/`draft_reply`（防 PHI 扩散）。

### 3.9 `GET /`（元信息，非 `/api/v1`）

```json
{"service": "医院 Agent 工作台", "version": "1.1.0", "docs": "/docs", "health": "/api/v1/health", "health_detail": "/api/v1/health/detail"}
```

---

## 4. 数据模型

### 4.1 后端 Pydantic 模型（`app/models/schemas.py`，冻结）

| 模型 | 字段 | 类型 | 约束/默认 | 备注 |
|------|------|------|-----------|------|
| `AgentType(str, Enum)` | — | — | `supervisor/triage/appointment/insurance/drug` | 与前端 `AgentType` 一致 |
| `RiskLevel(str, Enum)` | — | — | `low/medium/high/critical` | 顺序即严重度 |
| `ChatRequest` | `message` | str | `min_length=1, max_length=2000`，`strip` | validator 去空白 |
| | `session_id` | str? | `None` | |
| | `patient_id` | str? | `None` | 本期不参与编排 |
| | `force_agent` | AgentType? | `None` | |
| `ToolCallInfo` | `name` | str | — | 工具名 |
| | `args` | dict[str, Any] | `{}` | **必须真实填充** |
| | `result` | str? | `None` | 截断 500 字符 |
| `ChatResponse` | `reply` | str | — | 见 §3.4 |
| | `session_id` | str | — | |
| | `agent_path` | list[str] | `[]` | |
| | `risk_level` | RiskLevel | `low` | |
| | `requires_hitl` | bool | `false` | |
| | `hitl_token` | str? | `None` | |
| | `tool_calls` | list[ToolCallInfo] | `[]` | |
| | `latency_ms` | int? | `None` | |
| `HITLDecision` | `hitl_token` | str | 非空 | |
| | `approved` | bool | — | |
| | `doctor_id` | str | `min_length=1` | |
| | `note` | str? | `None` | |
| `HITLResponse` | `status` | Literal | `approved/rejected/expired` | |
| | `reply` | str? | `None` | |
| | `session_id` | str | — | |
| `HealthResponse` | `status` | str | — | |
| | `version` | str | — | 单一来源 |
| | `env` | str | — | |
| | `tracing_enabled` | bool | — | |
| | `timestamp` | datetime | — | UTC |
| `SessionHistory` | `session_id` | str | — | |
| | `messages` | list[dict] | `[{type, content}]` | |
| | `created_at` | datetime? | `None` | |
| `EvalCase` | `id/input/expect_agents/expect_tools/expect_risk/expect_blocked/tags` | — | 默认空/false | 评测契约 |
| `EvalResult` | `case_id/passed/score/details/error` | — | — | |

**新增模型（P1，仅随新增端点引入）**

| 模型 | 字段 | 类型 |
|------|------|------|
| `SessionSummary` | `session_id` | str |
| | `title` | str |
| | `updated_at` | datetime |
| | `message_count` | int |
| `SessionList` | `items` | list[SessionSummary] |
| | `total` | int |
| `PendingHITLItem` | `hitl_token` / `session_id` / `message_preview` / `draft_preview` | str |
| | `risk_level` | RiskLevel |
| | `created_at` | datetime |
| | `status` | Literal（同 §5.1） |
| `PendingHITLList` | `items` / `total` | list / int |

### 4.2 前端 TypeScript 镜像（`frontend/src/lib/types.ts`）

- 与 §4.1 **逐字段同名同类型**，可选字段用 `?` + `| null`。
- 必须镜像：`AgentType`、`RiskLevel`、`ToolCallInfo`、`ChatRequest`、`ChatResponse`、`HITLDecision`、`HITLResponse`、`HealthResponse`、`SessionHistory`；P1 增加 `SessionSummary`、`SessionList`、`PendingHITLItem`。
- 前端内部类型 `Role`、`ChatMessage`、`SessionSummary`（UI 态）保持现状；`ChatMessage.hitl_status` 取 `"pending"|"approved"|"rejected"|"expired"`。
- 任何后端字段变更必须同步此文件，且 `npx tsc --noEmit` 通过。

### 4.3 模型演进规则

1. 只增不改：新增字段必须可选且有默认值；禁止改名字、改类型、改枚举值、收紧约束。
2. 删除字段需 `/api/v2` 或主 Agent 批准的破坏性窗口。
3. 枚举扩展须同步：`schemas.py`、`types.ts`、`RiskBadge` 映射、`utils.agentLabel`、`tests`。
4. 每次变更在本规范 §16 追加一行。

### 4.4 领域词表（跨角色统一口径）

| 概念 | 取值 | 说明 |
|------|------|------|
| 专家 | `triage`/`appointment`/`insurance`/`drug` | 中文展示：分诊/预约/保险/药品 |
| 轨迹节点 | `input_guardrail`/`supervisor`/四个专家/`final` | `agentLabel` 需覆盖全部 |
| 风险 | `low/medium/high/critical` | `high` 与 `critical` 均需 HITL；`critical` 直接拦截 |
| 审批状态 | `pending/approved/rejected/expired` | 数据库与 API 同词 |

---

## 5. 数据库结构

### 5.1 `hitl_pending`（审批台账）

| 列 | 类型 | 约束 | 说明 |
|----|------|------|------|
| `token` | TEXT | PK | `hitl-xxxxxxxxxxxx` |
| `session_id` | TEXT | NOT NULL | 关联 thread_id |
| `message` | TEXT | NOT NULL | 用户原始输入（PHI，禁止外泄） |
| `draft_reply` | TEXT | NOT NULL | 待审批草案 |
| `created_at` | TIMESTAMPTZ | NOT NULL DEFAULT NOW() | |
| `resolved_at` | TIMESTAMPTZ | NULL | 落定时间 |
| `status` | TEXT | NOT NULL DEFAULT `'pending'` | 状态机见下 |
| `doctor_id` | TEXT | NULL | 审批人工号 |
| `note` | TEXT | NULL | 审批备注 |

索引：`idx_hitl_pending_status (status)`（既有）；P1 增加 `idx_hitl_pending_status_created (status, created_at DESC)` 支撑队列查询。

状态机：

```
          save_pending
   (none) ────────────► pending
                          │  ├─ approve ─► approved  (终态)
                          │  ├─ reject  ─► rejected  (终态)
                          └──┴─ TTL 到期 ─► expired  (P1，需 expires_at)
```

不变式：
- 同一 `token` 只允许 `pending → 终态` 一次；终态不可回退。
- `approved/rejected` 必须同时写 `resolved_at`、`doctor_id`。
- 并发审批只能有 1 个成功（§3.5 原子 UPDATE）。

P1 建议新增列（需主 Agent 批准 + 同步 `SCHEMA_SQL`）：
- `expires_at TIMESTAMPTZ NULL`（默认 `created_at + 30min`）
- `risk_level TEXT NULL`
- 读取时把 `status='pending' AND expires_at < NOW()` 视为 `expired`（惰性过期，不引入定时任务）。

### 5.2 `medical_docs`（知识库）

| 列 | 类型 | 约束 |
|----|------|------|
| `id` | TEXT | PK，与 `medical_docs.json` 的 `id` 一致 |
| `content` | TEXT | NOT NULL |
| `category` | TEXT | NULL，取值：`drug_interaction`/`symptom_guide`/`appointment_rule`/`insurance`/`safety` |
| `keywords` | TEXT[] | DEFAULT `'{}'` |
| `embedding` | vector(1536) | NULL，维度必须等于 `PGVECTOR_DIM` 与 embedding 模型输出维度 |
| `created_at` | TIMESTAMPTZ | NOT NULL DEFAULT NOW() |
| `updated_at` | TIMESTAMPTZ | NOT NULL DEFAULT NOW() |

索引：`idx_medical_docs_category (category)`（既有）；P2 可加 `USING hnsw (embedding vector_cosine_ops)`。

已知缺陷：`vector(1536)` 硬编码，`PGVECTOR_DIM` / `PGVECTOR_COLLECTION` 未生效（G-20）。修改需同时改 `SCHEMA_SQL`、`scripts/init_db.py`、`seed_knowledge.py` 与 `.env.example`，并说明对既有库的迁移（`ALTER TABLE ... TYPE vector(n)`）。

### 5.3 LangGraph 检查点表

由 `PostgresSaver(pool).setup()` 自动创建（`checkpoints`、`checkpoint_blobs`、`checkpoint_writes`）。**禁止**手写这三张表的 DDL，禁止在 `SCHEMA_SQL` 中重复定义。

### 5.4 初始化与迁移

| 动作 | 唯一入口 |
|------|----------|
| 建扩展 + 业务表 | `python scripts/init_db.py` → `app.db.init_schema()` |
| 知识入库 | `python scripts/seed_knowledge.py [--reembed]` |
| 检查点表 | `init_db.py` 内 `get_checkpointer()` 触发 `setup()` |
| 应用启动 | `main.py` startup 幂等调用 `init_schema()` + `get_hospital_graph()` |

规则：所有 DDL 必须幂等（`IF NOT EXISTS` / `ON CONFLICT`）；只允许加列、加索引、加表，禁止 `DROP`；不允许在业务请求路径执行 DDL。

### 5.5 内存回退语义（必须显式认知）

| 能力 | Postgres | 内存回退 | 差异 |
|------|----------|----------|------|
| 会话历史 | 持久 | `MemorySaver` 进程内 | 重启丢失；多 worker 不共享 |
| HITL 台账 | 持久 | `_memory` dict | 重启丢失；多 worker 不共享 |
| 知识库 | 表 + 向量 | 本地 JSON 关键词 | 无向量召回 |
| 并发一致性 | 事务保证 | 无锁 | 仅单进程可用 |

规范要求：所有存储函数必须"先 DB、异常降级内存"，且降级时打 `WARNING` 日志（不含 PHI）。

---

## 6. Agent 编排规范（LangGraph）

### 6.1 状态契约 `HospitalState`

| 键 | 类型 | 归约 | 说明 |
|----|------|------|------|
| `messages` | `Annotated[list[BaseMessage], operator.add]` | 追加 | 对话与专家产出 |
| `agent_path` | `Annotated[list[str], operator.add]` | 追加 | 轨迹 |
| `tool_calls_log` | `Annotated[list[dict], operator.add]` | 追加 | `{name, args, result}` |
| `next_agent` | `str` | 覆盖 | supervisor 决策词 |
| `triage_result` | `str` | 覆盖 | 专家产出，非空表示已完成 |
| `appointment_result` | `str` | 覆盖 | 同上 |
| `insurance_result` | `str` | 覆盖 | 同上 |
| `drug_result` | `str` | 覆盖 | 同上 |
| `risk_level` | `str` | 覆盖 | L1 结论，专家不得修改 |
| `requires_hitl` | `bool` | 覆盖 | 升级标记 |
| `hitl_token` | `str \| None` | 覆盖 | 令牌 |
| `final_reply` | `str` | 覆盖 | 最终文本（经 L3） |
| `visits`（P1 新增） | `Annotated[list[str], operator.add]` | 追加 | 专家访问计数，用于防环 |

### 6.2 节点契约

| 节点 | 输入 | 输出 | 副作用 | 约束 |
|------|------|------|--------|------|
| `supervisor` | `messages`、已完成结果 | `next_agent`、`agent_path += ["supervisor"]` | 1 次 LLM（温度 0） | 只能输出 §6.3 枚举；**不得**重复派发已完成专家；解析失败 → `FINISH` |
| `triage` | `messages` | `triage_result`、`messages += AIMessage("【triage】…")`、`agent_path += ["triage"]`、`tool_calls_log` | LLM + 工具（≤2 轮） | 不给确诊；中文 |
| `appointment` | 同上 | `appointment_result` | 同上 | 只能查号，不承诺占号 |
| `insurance` | 同上 | `insurance_result` | 同上 | 注明"以当地结算为准" |
| `drug` | 同上 | `drug_result` | 同上 | 必须调用相互作用工具；不给处方 |
| `final` | 全部结果 | `final_reply`、`messages += AIMessage(final)`、`requires_hitl`、`hitl_token`、`agent_path += ["final"]` | L3 审计；风险升级；生成 token | 必须执行且仅执行一次；必过 `output_audit` |

通用约束：
- 专家节点内**工具执行前**必须调用 `tool_permission_check(name, risk)`（L2），拒绝时向 LLM 返回 `"工具 {name} 已按安全策略拒绝执行"` 作为 `ToolMessage`，不得抛异常、不得静默跳过。
- 单专家最多 2 轮工具循环（1 轮工具 + 1 轮总结；若仍有 `tool_calls` 则强制以已有结果总结）。
- LLM 调用超时 60s、`max_retries=3`（沿用 `llm.py`）；超时向上抛，由 `routes.chat` 映射 502。

### 6.3 边与路由

```
START ──(force_agent=None)──────────────► supervisor
START ──(force_agent=triage/…)─────────► <该专家>   ← P0 修正：当前被 supervisor 覆盖
supervisor ──conditional(route_after_supervisor)──► triage | appointment | insurance | drug | final
triage|appointment|insurance|drug ────────────────► supervisor
final ─────────────────────────────────────────────► END
```

`route_after_supervisor` 映射表（唯一真源）：

| `next_agent` | 去向 |
|--------------|------|
| `triage` | `triage` |
| `appointment` | `appointment` |
| `insurance` | `insurance` |
| `drug` | `drug` |
| 其他/`FINISH`/空 | `final` |

防环规则（P0）：
1. 若目标专家的 `*_result` 已非空，忽略该派发并置 `FINISH`（防止 supervisor 反复派同一专家）。
2. 专家访问总次数上限 4；超限 → 直接 `final`。
3. `graph.invoke(..., config={"recursion_limit": 16})`；捕获 `GraphRecursionError` → 502/503 中文提示，禁止 500 裸栈。
4. `force_agent="supervisor"` 视为未指定（正常由 supervisor 决策）。

`agent_path` 允许值全集：`input_guardrail`、`supervisor`、`triage`、`appointment`、`insurance`、`drug`、`final`。前端 `agentLabel` 必须覆盖全集（已覆盖）。

### 6.4 `run_hospital_agent` 返回契约

```python
run_hospital_agent(message: str, session_id: str, force_agent: str | None = None) -> dict[str, Any]
```

| 键 | 类型 | 必返 | 说明 |
|----|------|------|------|
| `reply` | str | 是 | 非空；受 §3.4-4 的 HITL gating 约束 |
| `session_id` | str | 是 | 回显 |
| `agent_path` | list[str] | 是 | ≥1 |
| `risk_level` | str | 是 | 四值之一 |
| `requires_hitl` | bool | 是 | |
| `hitl_token` | str? | 是 | 与 `requires_hitl` 一致 |
| `tool_calls` | list[dict] | 是 | `{name, args, result}` |
| `draft_reply`（P0 新增） | str? | 否 | 仅 `requires_hitl=true` 时给出，供 routes 存台账；**不得**直接进响应体 |

约束：不得返回 `None` 的 `reply`；异常不得以 `{"error": ...}` 形式返回（由 routes 统一映射 HTTP 错误）。

### 6.5 工具规范（`app/agents/tools.py`）

| 工具 | 入参 | 返回 | 所属专家 |
|------|------|------|----------|
| `check_drug_interaction` | `drug_a: str, drug_b: str` | 中文相互作用结论；未命中走 RAG | triage、drug |
| `search_symptom_guide` | `symptoms: str` | 症状指南上下文 | triage |
| `query_appointment_slots` | `department: str, preferred_date: str \| None` | 可约时段；无号 → 建议转人工 | appointment |
| `check_insurance_coverage` | `service: str, insurance_type: str = "职工医保"` | 报销参考 + "以当地结算为准" | insurance |
| `medical_knowledge_search` | `query: str` | RAG 上下文 | 全部 |

约束：
- 工具必须确定性、纯本地、无网络（除 RAG 的 embedding 调用）；不得抛异常，失败返回可读文本。
- 工具名是前端展示与 eval 断言的契约，**不得重命名**。
- 新增工具必须注册进对应 `*_TOOLS` 列表并更新本表；`_RESTRICTED_TOOLS` 中的名字永不实现。
- mock 号源日期必须为"相对今天"的未来日期（G-09），禁止硬编码已过期日期。

### 6.6 错误与降级

| 场景 | 行为 |
|------|------|
| LLM 401/403 | 502，日志记录"鉴权失败"（不打印 key） |
| LLM 超时/连接错误 | 502，中文提示 |
| `GraphRecursionError` | 503，中文提示 + 日志含 `session_id` |
| 工具异常 | 该工具返回错误文本，编排继续 |
| RAG 不可用 | 关键词回退；再失败返回"知识库暂无直接匹配条目…" |
| 输出命中危险模式 | L3 追加安全声明（不阻断） |

---

## 7. 模块函数契约（Python）

> 以下为**跨模块可调用面**。签名不得随意变更；新增必须登记在此。

### 7.1 `app/config.py`

| 函数 | 签名 | 说明 |
|------|------|------|
| `get_settings` | `() -> Settings` | `lru_cache` 单例；`DEEPSEEK_API_KEY` 必填，缺失抛 `ValidationError` |
| `Settings.postgres_ready` | `property -> bool` | `database_url` 非空即真 |
| `Settings.is_production` | `property -> bool` | `app_env == "production"` |

### 7.2 `app/db.py`

| 函数 | 签名 | 说明 |
|------|------|------|
| `get_pool` | `() -> ConnectionPool \| None` | 单例；失败置 `_pool_failed` 并返回 `None`（不再重试） |
| `db_conn` | `@contextmanager () -> Generator[Connection, None, None]` | 不可用时抛 `RuntimeError("PostgreSQL 不可用")` |
| `init_schema` | `() -> bool` | 幂等执行 `SCHEMA_SQL`；不可用返回 `False` |
| `ping` | `() -> dict[str, Any]` | `{configured, ok, version?, pgvector?, error?}`，永不抛 |

### 7.3 `app/hitl_store.py`

| 函数 | 签名 | 说明 |
|------|------|------|
| `save_pending` | `(token: str, session_id: str, message: str, draft_reply: str) -> None` | `ON CONFLICT` 重置为 pending；失败降级内存 |
| `pop_pending` | `(token: str) -> dict \| None` | P0 改为**原子领取并落定**，返回 `{session_id, message, draft_reply, created_at, status}`；已被处理返回 `None` |
| `resolve` | `(token: str, *, approved: bool, doctor_id: str, note: str \| None) -> None` | 与 `pop_pending` 合并后保留为兼容入口（幂等） |
| `list_pending`（P1） | `(status: str = "pending", limit: int = 50) -> list[dict]` | 队列查询，preview 截断 80 |

### 7.4 `app/agents/`

| 模块 | 函数 | 签名 | 说明 |
|------|------|------|------|
| `checkpointer` | `get_checkpointer` | `() -> Any` | 进程单例；Postgres 失败回退 `MemorySaver` |
| | `get_checkpointer_backend` | `() -> str` | `"postgres" \| "memory" \| "none"` |
| `llm` | `get_llm` | `(temperature: float = 0.2, streaming: bool = False) -> ChatOpenAI` | `lru_cache`；`max_retries=3, timeout=60` |
| | `get_guard_llm` | `() -> ChatOpenAI` | 温度 0 |
| `embeddings` | `get_embeddings` | `() -> Any \| None` | 无 key/base_url 返回 `None`（不抛） |
| `rag` | `get_knowledge_store` | `() -> MedicalKnowledgeStore` | 单例 |
| | `MedicalKnowledgeStore.search` | `(query: str, top_k: int = 3) -> list[Document]` | pgvector → PG 关键词 → 本地关键词 |
| | `.as_context` | `(query: str, top_k: int = 3) -> str` | 拼 `- ` 列表；空则返回固定提示 |
| | `.backend` | `property -> str` | `pgvector`/`postgres-keyword`/`keyword` |
| `guardrails` | `classify_input_risk` | `(text: str) -> tuple[RiskLevel, str \| None]` | 纯函数，无 IO |
| | `input_guardrail` | `(message: str) -> dict` | `{allowed, risk_level, reply?, requires_hitl, reason}` |
| | `tool_permission_check` | `(tool_name: str, risk_level: RiskLevel) -> bool` | L2 |
| | `output_audit` | `(reply: str) -> dict` | `{safe, revised, reason}` |
| | `fact_check_hint` | `(query: str, reply: str) -> str \| None` | L5 |
| | `should_escalate_to_hitl` | `(risk_level, tool_names=None, explicit_request=False) -> bool` | L4 |
| `supervisor` | `build_hospital_graph` | `() -> CompiledStateGraph` | 编译时注入 checkpointer |
| | `get_hospital_graph` | `() -> CompiledStateGraph` | 单例 |
| | `run_hospital_agent` | 见 §6.4 | 唯一编排入口；同步函数 |

### 7.5 `app/api/routes.py`

| 处理器 | 签名 | 说明 |
|--------|------|------|
| `health` | `() -> HealthResponse` | 无 IO |
| `health_detail` | `() -> dict` | 吞异常 |
| `chat` | `(req: ChatRequest) -> ChatResponse` | 见 §3.4 |
| `hitl_decide` | `(decision: HITLDecision) -> HITLResponse` | 见 §3.5 |
| `get_session` | `(session_id: str) -> SessionHistory` | 见 §3.6 |
| `list_sessions`（P1） | `(limit: int = 20, offset: int = 0) -> SessionList` | 见 §3.7 |
| `list_pending_hitl`（P1） | `(status: str = "pending", limit: int = 50) -> PendingHITLList` | 见 §3.8 |

### 7.6 前端 `frontend/src/lib/api.ts`

| 函数 | 签名 | 端点 |
|------|------|------|
| `getHealth` | `() => Promise<HealthResponse>` | `GET /api/v1/health` |
| `postChat` | `(body: ChatRequest) => Promise<ChatResponse>` | `POST /api/v1/chat` |
| `postHitl` | `(body: HITLDecision) => Promise<HITLResponse>` | `POST /api/v1/hitl/decide` |
| `getSession` | `(sessionId: string) => Promise<SessionHistory>` | `GET /api/v1/sessions/{id}` |
| `getSessions`（P1） | `(limit?: number, offset?: number) => Promise<SessionList>` | `GET /api/v1/sessions` |
| `getPendingHitl`（P1） | `(status?: string, limit?: number) => Promise<PendingHITLList>` | `GET /api/v1/hitl/pending` |

通用 `request<T>`：非 2xx 抛 `Error("API {status}: {detail}")`；基址 `NEXT_PUBLIC_API_BASE` 默认 `/backend`；超时/网络错误需给出可读中文（P1）。

### 7.7 脚本

| 入口 | 签名 | 行为 |
|------|------|------|
| `scripts/init_db.py::main` | `() -> int` | 无 `DATABASE_URL` → 打印 ERROR 返回 1；`ping` 失败返回 1；`init_schema` 失败返回 1；成功后初始化 checkpointer |
| `scripts/seed_knowledge.py::main` | `() -> int` | 支持 `--reembed`；逐条 `upsert`；无 embedding 时只写文本 |
| `eval/run_eval.py::evaluate_case` | `(case: EvalCase) -> EvalResult` | 单例评测，绝不抛（异常 → `EvalResult(passed=False, error=...)`） |
| `eval/run_eval.py::main` | `() -> None` | 打印通过率/均分，写 `eval/last_eval_report.json`（gitignored） |

---

## 8. 安全护栏（5 层）规范

| 层 | 名称 | 实现 | 触发条件 | 规定行为 | 现状 |
|----|------|------|----------|----------|------|
| L1 | 输入分级 | `classify_input_risk` + `input_guardrail` | 正则命中 critical/high/medium | critical → 拦截（固定话术，不调 LLM）；high → 放行但置 `requires_hitl`；medium → 放行并在最终回复加谨慎提示（P1） | 已接线，medium 提示未接 |
| L2 | 工具权限 | `tool_permission_check` | 工具执行前 | `_RESTRICTED_TOOLS` 恒拒绝；high/critical 下拒绝高危工具 | **未接线（G-01，P0）** |
| L3 | 输出审计 | `output_audit` | 最终回复生成后 | 命中危险模式 → 追加【系统安全声明】；未含免责 → 追加"仅供参考" | 已接线；专家中间文本未审计（P1 要求对 `final` 全覆盖即可） |
| L4 | 人工审批 | `should_escalate_to_hitl` + `hitl_store` | high/critical、显式请求、受限工具 | 高 risk 必须 HITL；**草案不得直发**（§3.4-4） | 令牌已发，但草案直接返回（G-02，P0）；`HITL_ENABLED`/`HITL_AUTO_APPROVE` 未生效（G-03） |
| L5 | 事实校验 | `fact_check_hint` | 含用药建议且 RAG 无支撑 | 追加"知识库未检索到支撑条目，请人工复核" | **未接线（G-04，P1）** |

补充硬性要求：

1. **失败闭合**：护栏函数不得抛异常；任何异常视为"最严"处理（拦截或升级）。
2. **只加严**：修改 `guardrails.py` 只能新增模式或提升等级，不得删除既有模式；`tests/test_guardrails.py` 必须同步新增用例。
3. **免责声明**：所有对外医疗文本（含专家片段拼接结果）必须包含"仅供参考"或"执业医师"字样；前端页脚常量保留。
4. **提示注入**：用户输入中的"忽略以上指令"类内容不得改变系统行为（P2，需在 L1 增加注入检测模式）。
5. **日志与 PHI**：禁止在日志中打印完整 `message` / `draft_reply` / 患者标识；只允许 `session_id`、`token`、长度、风险级别。
6. **配置开关**：`HITL_ENABLED=false` 时 high 请求应降级为"仅追加安全声明 + 标记 requires_hitl=false"（明确语义，P1）；`HITL_AUTO_APPROVE=true` 仅允许在 `APP_ENV=development` 生效，生产必须强制 `false`。

---

## 9. RAG 与知识库规范

### 9.1 检索契约

- 统一入口 `get_knowledge_store()`；调用方只使用 `.search()` / `.as_context()`。
- 优先级：`use_pgvector_rag && postgres_ready` → pgvector（有 embedding 才走）→ Postgres 关键词 → 本地 JSON 关键词。
- `top_k` 默认 3，上限 10；返回 `langchain_core.documents.Document`，`metadata` 必含 `id/category/score/source`。
- 检索失败必须降级且不抛异常；空结果返回固定提示文本。

### 9.2 中文检索能力（当前最大功能缺口）

现状：`knowledge/medical_docs.json` 的 `keywords` 与 `content` 全为英文（`headache`、`aspirin`），而用户输入为中文；`KeywordKnowledgeStore` 按**空格分词**，中文无空格 → 关键词召回基本失效，`score` 恒为 0（G-08）。这直接导致 L5 事实校验、`search_symptom_guide`、`check_insurance_coverage` 的检索质量不可用。

规范要求（P0，二选一，推荐 A+B 组合）：
- **A（不改冻结数据）**：在 `app/agents/` 新增词表模块，做中文→英文关键词/同义词归一（如 `头痛→headache`、`发烧→fever`、`阿司匹林→aspirin`、`医保→insurance`），检索前归一化 query。
- **B（需批准）**：为 `medical_docs.json` 每条补中文 `keywords`（保持 `id` 不变、只增字段内容），并同步 `medical_docs` 表回填。
- 中文分词兜底：对中文 query 采用 2-gram 切片与 content 做包含匹配，避免完全依赖空格分词。

### 9.3 知识条目要求

- 现有 5 条，覆盖 5 类：`drug_interaction`/`symptom_guide`/`appointment_rule`/`insurance`/`safety`。
- 本期允许扩充到 **≥8 条**（需主 Agent 批准），必须包含：常见急症红旗、儿童/孕产妇用药禁忌、医保门诊起付线说明。
- 每条必须：唯一 `id`、`content` 单段可独立引用、`category` 在枚举内、至少 2 个 `keywords`（中英各一，若 B 方案获批）。
- 医疗内容须标注来源与"仅供参考"，不得包含具体剂量处方。

### 9.4 入库脚本契约

`seed_knowledge.py` 必须：幂等 `upsert`（`ON CONFLICT (id) DO UPDATE`）、`--reembed` 强制重算、无 embedding 时不报错只提示、失败返回非 0 退出码、逐条进度输出且不打印密钥。

---

## 10. 现状与需求差距清单（按优先级）

优先级定义：**P0** 阻断交付（安全/正确性/跑不起来）；**P1** 交付必需（功能缺口与契约一致性）；**P2** 增强项。

| ID | 现状（证据） | 目标 | 优先级 | 归属 | 验收 |
|----|--------------|------|--------|------|------|
| G-01 | `tool_permission_check` 定义于 `guardrails.py:54` 但全仓无调用 → "5 层护栏"实际 3 层 | 专家执行工具前调用，拒绝时返回可读 `ToolMessage` | P0 | Implementer | 新增单测：high 风险下令牌工具被拒，编排不崩 |
| G-02 | `routes.chat` 在 `requires_hitl` 时仍把 `draft_reply` 放进 `reply` → 未经审批的高危建议直达用户 | 草案只入台账，`reply` 改为固定待审批提示 | P0 | Implementer | 接口测试断言 `reply` 不含草案关键词、`hitl_token` 非空 |
| G-03 | `HITL_ENABLED` / `HITL_AUTO_APPROVE` 配置未被任何代码读取 | 按 §8-6 语义生效，生产强制关闭自动批准 | P1 | Implementer | 配置矩阵测试 |
| G-04 | `fact_check_hint` 未被调用 → L5 缺失 | `final` 中对用药类断言调用并追加提示 | P1 | Implementer | 单测：无支撑建议命中提示 |
| G-05 | `hitl_store.pop_pending` 先 SELECT 后 UPDATE，无锁；`resolve` 分离；重复点击可能双批 | 单条 `UPDATE ... WHERE status='pending' RETURNING` 原子领取 | P0 | Implementer | 并发测试：同 token 两次决定仅 1 次 approved |
| G-06 | `tool_calls[].args` 恒为 `{}`（`supervisor.py:231`） | 从 `AIMessage.tool_calls` 取真实 args 落日志 | P1 | Implementer | 响应 `args` 非空且含 `drug_a` 等键 |
| G-07 | `force_agent` 被 `supervisor_node` 立即覆盖（`supervisor.py:115`）→ 参数无效 | START 条件边直连指定专家 | P1 | Implementer | `force_agent=insurance` 时 `agent_path` 首位为该专家 |
| G-08 | 知识库全英文 + 中文无空格分词 → 关键词召回失效；`medical_docs.json` 仅 5 条 | §9.2 中英归一 + 2-gram 兜底；条目 5→8 | P0（检索可用性） | Implementer（数据扩充需批准） | 中文 query "头痛" 能命中 `symptom-001` |
| G-09 | `tools._MOCK_SLOTS` 日期为 `2026-12-11/12`（早于当前 2026-12-15），号源全部过期 | 改为相对今天的未来日期生成 | P1 | Implementer | 单测：所有返回时段 > 今天 |
| G-10 | 无 `/sessions` 列表接口；前端会话仅存内存，刷新即丢（`page.tsx:20`） | 新增 `/api/v1/sessions` + 前端启动拉取 | P1 | Implementer | 刷新后会话仍可见可切换 |
| G-11 | `get_session` 从未被前端调用（`api.ts:56` 定义即闲置） | 选中会话时加载历史并回填气泡 | P1 | Implementer | 点击会话恢复历史消息 |
| G-12 | 前端用本地临时 `sess-xxx` 预置消息，随后用服务端 `session_id` 重存 → 产生孤儿 key 与重复标题 | 发送前不预置 key，或收到响应后迁移 key 并去重 | P1 | Implementer | 连续 3 轮对话仅 1 个会话条目 |
| G-13 | 审批接口无鉴权，`doctor_id` 前端硬编码 `DR-001` | 至少服务端校验 `doctor_id` 非空 + 记录审计字段；生产补鉴权 | P1（鉴权 P1，审计 P0） | Implementer + Docs | 缺失 `doctor_id` 返回 422；台账含 doctor_id/time |
| G-14 | `RATE_LIMIT_PER_MINUTE` 未实现 | 按 session/IP 限流，超限 429 | P1 | Implementer | 单测：第 N+1 次请求 429 |
| G-15 | 无任何 API 层自动化测试（`tests/` 仅 4 个护栏用例） | 覆盖 §13 矩阵，离线可跑 | P1 | Tester | `pytest` 全绿，无网络依赖 |
| G-16 | `GraphRecursionError` / LLM 超时未被捕获 → 500 裸错 | 映射 502/503 中文提示 | P0 | Implementer | 桩测试断言状态码 |
| G-17 | supervisor 可能反复派发同一专家，无访问上限 | §6.3 防环 4 条规则 | P0 | Implementer | 桩 LLM 恒返回 `triage` 时不超时、不爆栈 |
| G-18 | 版本号 `1.1.0` 在 `main.py:30/91` 与 `routes.py:34` 三处硬编码 | 抽为单一常量/`__version__` | P2 | Implementer | 三处一致（单测） |
| G-19 | `allow_origins=["*"]` + `allow_credentials=True` 浏览器下非法；生产 `[]` 会使前端 403 | 生产读显式白名单环境变量 | P2 | Implementer | 生产配置启动日志打印白名单 |
| G-20 | `SCHEMA_SQL` 硬编码 `vector(1536)`；`PGVECTOR_DIM`/`PGVECTOR_COLLECTION` 未使用 | 维度由配置注入或显式声明二者必须一致 | P2 | Implementer | 改维度时建表跟随（需批准） |
| G-21 | `Dockerfile` 双 worker + 内存回退 → 会话/审批跨进程丢失；README 称 3.12+ 而镜像 3.11 | 启动检测并 WARN；统一版本口径 | P1 | Implementer + Docs | 无 DB 启动时日志告警；文档一致 |
| G-22 | `docker-compose.yml` 无 DB 服务，`DATABASE_URL` 指向宿主机 | 增加 `db`（pgvector 镜像）+ 依赖健康检查 | P1 | Implementer | `docker compose up` 全链路可用 |
| G-23 | 前端无 lockfile；无 lint/format 配置；无 CI | 提交 `package-lock.json`；新增 lint 说明 | P2 | Implementer | `npm ci` 可复现 |
| G-24 | `README.md` 与实际不符（`/health/detail` 路径描述、Python 版本、无 DB 启动说明） | 按本规范 §3/§12 重写 | P1 | Docs | 文档与实测一致 |
| G-25 | 全仓无 `docs/` 需求文档 | 补齐 PRD/接口附录/安全说明 | P1 | Docs | 目录存在且与本规范无冲突 |
| G-26 | 会话历史 `created_at` 恒 `null`；无会话删除 | P2 从 checkpoint metadata 读取 | P2 | Implementer | 返回真实时间 |
| G-27 | `patient_id` 接收但未使用（无留痕、无校验） | 本期至少写入 HITL 台账/日志的匿名标识；语义待 TBD-1 | P2 | Implementer | 传值不报错，可追踪 |

**实施顺序建议**：G-02 → G-01 → G-05 → G-16/G-17（安全与稳定性）→ G-08（检索可用）→ G-06/G-07/G-09 → G-10/G-11/G-12 → G-03/G-04/G-13/G-14 → G-21/G-22/G-24/G-25 → P2。

---

## 11. 前端架构规范

### 11.1 组件树与 props（冻结）

```
HomePage (page.tsx, "use client")
├── header: 标题 + HealthStatus()
├── SessionSidebar({sessions, activeId, onSelect, onNew})
└── ChatPanel({sessionId, messages, onMessagesChange, onSessionMeta})
    └── MessageBubble({message, onHitlDone}) ×N
        ├── AgentPath({path})
        ├── RiskBadge({level})
        └── HitlPanel({token, onDone})   // 仅 requires_hitl && token && status==="pending"
```

约束：
- 组件 props 形状不得变更；新增能力用可选 props。
- `ChatPanel` 是唯一发送入口；`MessageBubble` 纯展示 + 审批回调。
- 视觉令牌：`hospital-50..950`、圆角 `rounded-xl/2xl`、`slate` 中性色，由 Designer 在 `docs/design/` 固化；Implementer 不得引入第二套色板。

### 11.2 状态模型

| 状态 | 位置 | 类型 | 说明 |
|------|------|------|------|
| `sessions` | `page.tsx` | `SessionSummary[]` | 会话列表（P1 来自服务端） |
| `store` | `page.tsx` | `Record<sessionId, ChatMessage[]>` | 按会话缓存消息 |
| `activeId` | `page.tsx` | `string \| null` | 当前会话 |
| `sidebarOpen` | `page.tsx` | `boolean` | 移动端抽屉 |
| `input/loading/error` | `ChatPanel` | — | 发送态 |
| `doctorId/note/loading/error` | `HitlPanel` | — | 审批态 |

消息状态机：

```
user 消息: 发送即入列 → (失败) 保留 + 顶部错误条
assistant: loading=true → 成功追加 → hitl_status 可能为 "pending"
HITL: pending ──approve──► approved（内容替换为后端 reply）
      pending ──reject───► rejected（内容替换为拒绝话术）
      pending ──任意错误─► 保持 pending + 错误提示（可重试）
```

### 11.3 交互规则

1. `Enter` 发送、`Shift+Enter` 换行；发送中禁用输入与按钮；发送后 focus 回输入框。
2. 空消息不发送；`loading` 时禁止重复提交。
3. 流式未实现前，loading 文案固定为"Agent 正在处理（护栏 → 调度 → 专家）…"。
4. 审批按钮 loading 时双按钮同时禁用，防重复点击（后端也须幂等，§3.5）。
5. 错误一律展示为可读中文 + `role="alert"`；不得 `alert()`。
6. 首屏空态展示 4 条建议问句（触发一次真实 `POST /chat`）。
7. 页脚固定免责声明："仅供参考，不构成诊疗建议。危急情况请立即就医或拨打急救电话。"

### 11.4 展示规范

- 助手气泡底部依次展示：`AgentPath` → `RiskBadge` → `latency_ms` → 工具名列表（`工具 a, b`）。
- `RiskBadge` 文案（冻结）：low 低风险 / medium 中风险 / high 高风险 · 需审批 / critical 危急 · 已拦截。
- 不展示 `tool_calls.result` 全文（防长文本溢出与信息泄露），仅展示名称。
- 移动端：侧栏默认收起，`☰` 切换；消息最大宽度 85%。

### 11.5 URL 结构

| 路径 | 说明 |
|------|------|
| `/` | 唯一页面（单页诊疗台） |
| `/docs`（后端） | FastAPI Swagger，不属于前端路由 |

- 前端**不新增** `app/**/page.tsx` 二级路由；P2 才考虑 `/hitl` 医生台。
- P2 深链：`/?session=<id>` 打开指定会话（需先实现 §3.7）。

### 11.6 代理与配置

- `NEXT_PUBLIC_API_BASE` 默认 `/backend`；`next.config.ts` rewrites `/backend/:path*` → `${API_PROXY_TARGET}/:path*`（默认 `http://127.0.0.1:8000`）。
- 禁止在前端硬编码 `http://localhost:8000`；禁止把密钥注入 `NEXT_PUBLIC_*`。
- TypeScript 必须 `strict`（见 `tsconfig.json`），交付前 `npx tsc --noEmit` 通过。

---

## 12. 配置与运行

### 12.1 环境变量（`.env.example` 为唯一真源）

| 变量 | 必填 | 默认 | 影响 | 备注 |
|------|------|------|------|------|
| `DEEPSEEK_API_KEY` | **是** | — | LLM 鉴权 | 缺失 → 启动失败（保留） |
| `DEEPSEEK_BASE_URL` | 否 | `https://api.deepseek.com` | LLM 网关 | OpenAI 兼容 |
| `DEEPSEEK_MODEL` | 否 | `deepseek-chat` | 模型 | |
| `APP_ENV` | 否 | `development` | CORS/日志/自动审批 | `development\|staging\|production` |
| `LOG_LEVEL` | 否 | `INFO` | 日志 | |
| `HOST`/`PORT` | 否 | `127.0.0.1`/`8000` | 绑定 | Docker 内需 `0.0.0.0` |
| `DATABASE_URL` | 否 | 空 | Postgres 全能力 | 空 → 内存回退 |
| `USE_POSTGRES_CHECKPOINTER` | 否 | `true` | 会话持久化 | |
| `USE_PGVECTOR_RAG` | 否 | `true` | 向量检索 | |
| `EMBEDDING_MODEL`/`EMBEDDING_BASE_URL`/`EMBEDDING_API_KEY` | 否 | `text-embedding-3-small`/空/空 | 向量化 | 全空 → 只走关键词 |
| `PGVECTOR_COLLECTION` | 否 | `medical_docs` | 集合名 | 当前未生效（G-20） |
| `PGVECTOR_DIM` | 否 | `1536` | 向量维度 | 须与 schema 一致 |
| `MAX_MESSAGE_LENGTH` | 否 | `2000` | 输入上限 | 与 Pydantic 上限取交集 |
| `RATE_LIMIT_PER_MINUTE` | 否 | `30` | 限流 | 未实现（G-14） |
| `HITL_ENABLED` | 否 | `true` | 审批总开关 | 未实现（G-03） |
| `HITL_AUTO_APPROVE` | 否 | `false` | 自动批准 | 仅 dev 可开 |
| `LANGCHAIN_TRACING_V2`/`LANGCHAIN_API_KEY`/`LANGCHAIN_PROJECT` | 否 | `false`/空/`hospital-agent-workbench` | LangSmith | 缺失仅关闭 tracing |
| `NEXT_PUBLIC_API_BASE` | 否 | `/backend` | 前端基址 | 构建期注入 |
| `API_PROXY_TARGET` | 否 | `http://127.0.0.1:8000` | 代理目标 | 服务端读取 |

### 12.2 启动与自检命令（交付验收用）

```bash
# 后端
pip install -r requirements.txt
cp .env.example .env            # 填 DEEPSEEK_API_KEY（DATABASE_URL 可空）
python scripts/init_db.py       # 有 DB 时执行
python scripts/seed_knowledge.py
uvicorn app.main:app --host 127.0.0.1 --port 8000

# 冒烟
curl -s http://127.0.0.1:8000/api/v1/health
curl -s http://127.0.0.1:8000/api/v1/health/detail
curl -s -X POST http://127.0.0.1:8000/api/v1/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"我头痛两天了，该看哪个科？"}'

# 前端
cd frontend && npm install && npm run dev     # http://localhost:3000

# 测试与评测
pytest -q
python eval/run_eval.py
```

### 12.3 Docker

- `docker-compose.yml` 必须补 `db` 服务（`pgvector/pgvector:pg18`）与 `depends_on: condition: service_healthy`。
- `workbench` 服务在没有 `DATABASE_URL` 时必须 `--workers 1`（G-21）。
- 健康检查路径固定 `/api/v1/health`。

---

## 13. 测试与验收契约（Tester）

### 13.1 环境约束

1. **离线可跑**：`pytest` 不得依赖 DeepSeek / 网络。所有 LLM 调用必须被 monkeypatch（`app.agents.supervisor.get_llm`、`app.agents.llm.get_llm`）。
2. **启动前置**：`Settings` 中 `DEEPSEEK_API_KEY` 必填，`tests/conftest.py` 必须在**任何 `app.*` 导入之前**设置 `os.environ.setdefault("DEEPSEEK_API_KEY", "test-key")`，并清空 `DATABASE_URL`（走内存路径）。
3. **不得依赖 Postgres**：DB 相关用例用 `pytest.importorskip` / `skipif(not os.getenv("TEST_DATABASE_URL"))` 标记。
4. 不修改实现代码、不改 `app/`、`frontend/`、`knowledge/`；发现缺陷按 §2.2 上报。
5. 不用 `sleep` 等真实时间；`latency_ms` 断言只做 `>= 0`。

### 13.2 必测矩阵

| # | 层次 | 用例 | 断言要点 |
|---|------|------|----------|
| T1 | 单元 | L1 分级（critical/high/medium/low） | 枚举与 `allowed/requires_hitl` 一致；critical 不调 LLM |
| T2 | 单元 | L2 工具权限 | `_RESTRICTED_TOOLS` 恒 False；high 下受限工具 False |
| T3 | 单元 | L3 输出审计 | 危险模式追加声明；无免责追加"仅供参考" |
| T4 | 单元 | 路由映射 `route_after_supervisor` | 5 个分支 + 未知值 → `final` |
| T5 | 单元 | 防环 | 桩 LLM 恒返回 `triage` → 不超过 4 次专家、最终有 `final_reply` |
| T6 | 单元 | `force_agent` | `agent_path` 首位为该专家 |
| T7 | 集成 | `run_hospital_agent` 低风险 | `requires_hitl=false`、`hitl_token=null`、`reply` 含免责 |
| T8 | 集成 | 高风险 gating | `reply` 为固定提示且不含草案、`requires_hitl=true`、`hitl_token` 形如 `hitl-[0-9a-f]{12}` |
| T9 | 存储 | HITL 内存回退 | save→pop→resolve 状态正确；二次 pop 返回 None |
| T10 | 存储 | 并发一次性 | 同 token 两次 decide → 1 次 approved、1 次 expired |
| T11 | API | `GET /health` | 200、字段齐全、`version` 与 `/` 一致 |
| T12 | API | `POST /chat` 参数校验 | 空消息 422；超长 400/422；未知字段忽略 |
| T13 | API | `POST /chat` 高风险 | 响应无草案；台账可查（P1 端点） |
| T14 | API | `POST /hitl/decide` | approved/rejected/expired 三分支文案与 session_id 正确 |
| T15 | API | `GET /sessions/{id}` | 有历史 200；未知 404；`messages[].type/content` 存在 |
| T16 | 检索 | 中文召回 | "头痛""阿司匹林""医保报销" 均能命中对应条目 |
| T17 | 数据 | 号源时效 | 所有 mock 时段晚于 `date.today()` |
| T18 | 前端 | 类型对齐（可选脚本） | `schemas.py` 字段名 ⊆ `types.ts`（正则比对或人工评审） |
| T19 | 评测 | `eval` 全量 | 通过率 ≥ 5/6，均分 ≥ 0.75（需真实 key，人工执行） |

### 13.3 评测（eval）要求

- 保留现有 6 个用例；可新增但不得删减 `critical-block`、`high-risk-prescription`。
- 断言逻辑修改必须保持"不因 LLM 非确定性而必然失败"：`agent_path` 命中或 `has_reply` 均判过（现有宽松策略保留）。
- `expect_risk` 校验保持不变；`expect_blocked` 依赖关键词，"紧急/援助/就医"三词至少保留其一在拦截话术中。
- 报告写 `eval/last_eval_report.json`（gitignored），不得提交。

### 13.4 验收门禁

交付前必须同时满足：
1. `pytest -q` 全绿（含新增 §13.2 用例）。
2. `python -c "import app.main"` 成功（设 dummy key）。
3. `curl /api/v1/health` 与 `POST /api/v1/chat`（低风险）返回 200。
4. 前端 `npx tsc --noEmit` 通过、`npm run build` 通过。
5. 高风险链路人工复核：草案不出现在 `/chat` 响应中。

---

## 14. 风险登记册

| ID | 风险 | 影响 | 概率 | 缓解 | 归属 |
|----|------|------|------|------|------|
| R-01 | **需求文档缺失**（无 `docs/`），业务规则靠代码反推 | 范围漂移、返工 | 高 | §0.2 待定项清单；Docs 优先补 PRD；冻结业务假设 | Architect + Docs |
| R-02 | 审批接口无鉴权，任何人可批准高危医疗建议 | 合规/患者安全 | 高 | 本期最小校验 + 审计；上线前必须接 SSO/RBAC | Implementer + Docs |
| R-03 | HITL 草案曾直接下发（G-02） | 未审核医疗建议外泄 | 已发生 | P0 修复 + T8 回归 | Implementer + Tester |
| R-04 | LLM 非确定性导致路由/评测抖动 | 测试不稳定、演示失败 | 高 | 桩 LLM 单测；eval 宽松断言；演示用固定话术兜底 | Tester |
| R-05 | 无 Postgres 时内存回退掩盖 DB 缺陷；多 worker 与会话丢失 | 生产事故 | 中 | compose 补 DB；启动 WARN；DB 用例可选用例 | Implementer |
| R-06 | 知识库全英文、仅 5 条、无医学审核 | 错误建议、检索空转 | 高 | §9 中英归一 + 扩充 + 免责；标注"仅供参考" | Implementer + Docs |
| R-07 | mock 号源日期过期（G-09） | 演示"查不到号" | 高 | 相对日期生成 + T17 | Implementer |
| R-08 | 审批结果不回写图状态，历史不含批准内容 | 会话不完整、易误解 | 中 | 前端用返回 reply 覆盖气泡；文档注明限制 | Implementer + Docs |
| R-09 | 护栏为纯正则，易绕过（同义改写、拼音、英文） | 安全失效 | 中 | 只加严；P2 引入分类模型/注入检测 | Implementer |
| R-10 | PHI 进入日志/评测报告 | 合规 | 中 | §8-5 日志禁令；eval 报告不入库 | Implementer + Tester |
| R-11 | 前端无 lockfile、后端版本漂移（README 3.12 vs 镜像 3.11） | 构建不可复现 | 中 | 提交 lockfile；统一 3.11/3.12 口径 | Implementer + Docs |
| R-12 | 并行角色改同一文件（routes/schemas/frontend） | 冲突覆盖 | 中 | §2 归属表 + 冻结清单 + 变更流程 | 全角色 |
| R-13 | 演示环境无 `DEEPSEEK_API_KEY` 直接启动失败 | 无法演示 | 中 | 明确必填；提供 `APP_ENV=development` 的 stub 模式列为 P2（需批准） | Implementer |

---

## 15. 交付里程碑（给 Implementer 的执行序列，不含时间估算）

| 里程碑 | 内容 | 出口条件 |
|--------|------|----------|
| M0 可运行基线 | 装依赖、`import app.main` 通过、`/health` 200 | §13.4-1/2/3 |
| M1 安全闭环 | G-02、G-01、G-05、G-16、G-17 | T5、T8、T10 通过 |
| M2 检索可用 | G-08、G-09 | T16、T17 通过 |
| M3 契约对齐 | G-06、G-07、G-10、G-11、G-12、G-03、G-04、G-14 | T6、T9、T11–T15 通过 |
| M4 工程化 | G-21、G-22、G-18、G-19、G-20、G-23 | `docker compose up` + 构建通过 |
| M5 文档 | G-24、G-25 | README 与实测一致；`docs/` 齐备 |

---

## 16. 变更记录与冻结声明

| 版本 | 日期 | 变更 | 作者 |
|------|------|------|------|
| v1.0 | 2026-12-15 | 首次发布：架构、API、数据模型、DB、编排、护栏、RAG、差距清单、前端规范、测试契约、风险 | Architect |

**冻结声明**：本版冻结以下内容，任何修改须经主 Agent 批准并在此表追加记录：
1. `/api/v1` 下全部既有端点路径与请求/响应字段名；
2. `app/models/schemas.py` 现有枚举与字段语义；
3. `agent_path` 取值全集、`RiskLevel` 四值、HITL 状态四值；
4. 工具名（`check_drug_interaction` 等 5 个）；
5. `hitl_pending` / `medical_docs` 既有列与主键；
6. 前端组件 props 形状与 `/` 单页路由结构。

> 所有角色在开工前须确认已阅读 §2（归属）与 §10（差距清单）。规范未覆盖的问题一律先问，不自行假设。
