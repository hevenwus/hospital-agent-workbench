# 医院 Agent 工作台（Hospital Agent Workbench）

面向医院场景的多 Agent 诊疗工作台：后端用 **FastAPI + LangGraph Supervisor** 编排分诊、预约、保险、药品安全四类专家 Agent，叠加 **5 层医疗安全护栏**、**高风险内容 HITL（医生审批）** 与 **Postgres + pgvector 知识库**；前端为 **Next.js 15** 单页诊疗台，展示调度轨迹、风险等级与医生审批卡片。

> 免责声明：本系统输出仅供参考，不构成诊断或处方。危急情况请立即就医或拨打急救电话。

- 当前版本：`1.1.0`（唯一来源 `app/__init__.py:__version__`）
- API 前缀：`/api/v1`（`/` 为服务元信息，非 `/api/v1`）
- 在线接口文档：`http://127.0.0.1:8000/docs`、`/redoc`

---

## 1. 核心功能

| 能力 | 说明 |
|------|------|
| 多专家 Agent | `triage`（分诊）、`appointment`（预约）、`insurance`（保险）、`drug`（药品安全）；由 `supervisor` 决定下一个专家，专家执行完回到 supervisor，全部完成后进入 `final` 汇总 |
| 工具调用 | 5 个本地工具：`check_drug_interaction`、`search_symptom_guide`、`query_appointment_slots`、`check_insurance_coverage`、`medical_knowledge_search`；工具执行前统一过 L2 权限检查 |
| 5 层护栏 | L1 输入分级、L2 工具权限、L3 输出审计、L4 人工审批（HITL）、L5 用药事实校验 |
| 高风险 HITL | L1 判定 `high` 时先产出草案，草案**只写入审批台账**，响应 `reply` 固定为待审批提示；医生调用 `/api/v1/hitl/decide` 批准后才返回完整建议 |
| 危急拦截 | L1 判定 `critical`（自我伤害、超量服药等）时直接返回危机话术，不调用 LLM、不写台账 |
| 会话持久化 | LangGraph Checkpointer：配置 `DATABASE_URL` 用 `PostgresSaver`，否则回退 `MemorySaver`；`GET /api/v1/sessions` 提供会话列表 |
| 知识库 RAG | pgvector 向量检索 → Postgres 关键词检索 → 本地 JSON 关键词检索，逐级回退；中文查询经 `app/agents/zh_terms.py` 归一为英文关键词 + 2-gram 兜底 |
| 可观测 | `/api/v1/health` 存活探针、`/api/v1/health/detail` 依赖自检；可选 LangSmith tracing（`LANGCHAIN_TRACING_V2`） |
| 前端工作台 | 会话侧栏、建议卡、气泡元信息（调度轨迹 / 风险徽标 / 耗时 / 工具）、医生审批面板、后端在线状态轮询（15s） |

---

## 2. 架构

### 2.1 总览

```
┌──────────────────────────────┐        ┌───────────────────────────────────────────┐
│ Next.js 15 (frontend/)       │        │ FastAPI (app/)                            │
│  :3000                       │        │  :8000                                    │
│  page.tsx / ChatPanel        │  HTTP  │  api/routes.py  → /api/v1/*               │
│  SessionSidebar / HitlPanel  │ ─────► │      │                                    │
│  lib/api.ts  /backend/*      │ rewrite│      ▼                                    │
│  (next.config.ts rewrites)   │        │  agents/supervisor.py (LangGraph)         │
└──────────────────────────────┘        │   L1 guardrails → supervisor ⇄ experts    │
                                        │        → final (L3/L5/HITL token)         │
                                        │      │                    │               │
                                        │      ▼                    ▼               │
                                        │  hitl_store.py        agents/rag.py      │
                                        │  (hitl_pending)       (medical_docs)     │
                                        └──────────┬─────────────────┬─────────────┘
                                                   ▼                 ▼
                                        PostgreSQL 18 + pgvector（可选；未配置则内存回退）
```

### 2.2 单次对话链路

1. `POST /api/v1/chat` → `routes.chat` 校验消息长度、解析/生成 `session_id`、按会话限流。
2. `run_hospital_agent()` 先执行 **L1 `input_guardrail`**：
   - `critical`：直接返回固定危机话术，`agent_path=["input_guardrail"]`，不调 LLM。
   - `high`：放行编排并标记 `requires_hitl=true`。
3. 进入 LangGraph（`thread_id = session_id`）：`START → supervisor → 专家 → supervisor → … → final → END`。
   - `supervisor` 温度 0，只输出 `triage/appointment/insurance/drug/FINISH`；不做重复派发，专家访问上限 4 次，`recursion_limit=16`。
   - 专家节点内工具调用前执行 **L2 `tool_permission_check`**，被拒时把可读文本作为 `ToolMessage` 返回，不中断编排。
4. `final` 汇总各专家结果，执行 **L3 `output_audit`**（危险输出追加安全声明、缺免责追加"仅供参考"），`medium` 追加风险提示，命中用药建议时执行 **L5 `fact_check_hint`**，最后判定是否升级 **L4 HITL** 并生成 `hitl-<12位十六进制>` 令牌。
5. `routes.chat` 若 `requires_hitl=true`：把草案写入 HITL 台账（DB 优先、内存回退），响应 `reply` 固定为待审批提示。
6. 前端 `MessageBubble` 展示轨迹与风险徽标；待审批消息展开 `HitlPanel`，医生提交后 `POST /api/v1/hitl/decide` 返回最终文本并替换气泡正文。

### 2.3 组件职责

| 模块 | 职责 |
|------|------|
| [app/main.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/main.py) | FastAPI 入口、lifespan（DB schema 初始化、Graph/Checkpointer 预热）、CORS、全局异常处理 |
| [app/api/routes.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/api/routes.py) | 唯一 HTTP 适配层：校验、限流、错误映射、DTO 组装 |
| [app/agents/supervisor.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/agents/supervisor.py) | `HospitalState`、节点与条件边、`run_hospital_agent()` 编排入口 |
| [app/agents/guardrails.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/agents/guardrails.py) | L1 分级 / L2 工具权限 / L3 输出审计 / L4 升级判定 / L5 事实校验 |
| [app/agents/tools.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/agents/tools.py) | 5 个 LangChain 工具与按专家分组的 `*_TOOLS` 列表 |
| [app/agents/rag.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/agents/rag.py) | 知识库检索门面（pgvector / Postgres 关键词 / 本地 JSON） |
| [app/agents/zh_terms.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/agents/zh_terms.py) | 中文→英文关键词归一、2-gram 分词、确定性打分 |
| [app/agents/checkpointer.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/agents/checkpointer.py) | PostgresSaver / MemorySaver 选择、会话注册表与列表 |
| [app/agents/llm.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/agents/llm.py) | DeepSeek（OpenAI 兼容）LLM 工厂，超时 60s、重试 3 次 |
| [app/agents/embeddings.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/agents/embeddings.py) | Embedding 工厂；未配置时返回 `None`，RAG 自动走关键词 |
| [app/config.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/config.py) | `pydantic-settings` 配置与派生属性（CORS、HITL 自动批准等） |
| [app/db.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/db.py) | 连接池、`SCHEMA_SQL`、`init_schema()`、`ping()` |
| [app/hitl_store.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/hitl_store.py) | 审批台账读写；`claim_pending()` 单条 UPDATE 原子领取 |
| [app/models/schemas.py](file:///workspace/hospital-agent-workbench-tpvwifnb/app/models/schemas.py) | Pydantic 请求/响应模型（接口契约） |
| [frontend/src](file:///workspace/hospital-agent-workbench-tpvwifnb/frontend/src) | Next.js 单页：`page.tsx` + `components/` + `lib/api.ts` |

---

## 3. 目录结构

```
.
├── app/                          # Python 后端
│   ├── main.py                   # FastAPI 入口 / lifespan / CORS / 全局异常
│   ├── config.py                 # Settings（DEEPSEEK_API_KEY 必填）
│   ├── db.py                     # 连接池 + SCHEMA_SQL（hitl_pending / medical_docs）
│   ├── hitl_store.py             # HITL 台账（Postgres 优先，内存回退）
│   ├── __init__.py               # __version__ = "1.1.0"
│   ├── agents/
│   │   ├── supervisor.py         # LangGraph 图、节点、路由、run_hospital_agent
│   │   ├── tools.py              # 5 个工具 + TRIAGE/APPOINTMENT/INSURANCE/DRUG_TOOLS
│   │   ├── guardrails.py         # L1–L5 护栏
│   │   ├── rag.py                # MedicalKnowledgeStore（pgvector / keyword）
│   │   ├── zh_terms.py           # 中文查询归一与打分
│   │   ├── embeddings.py         # OpenAIEmbeddings 工厂（可空）
│   │   ├── llm.py                # ChatOpenAI → DeepSeek
│   │   └── checkpointer.py       # PostgresSaver / MemorySaver + 会话注册表
│   ├── api/routes.py             # /api/v1 路由
│   └── models/schemas.py         # Pydantic 模型（冻结契约）
├── frontend/                     # Next.js 15 + React 19 + TypeScript + Tailwind
│   ├── src/app/                  # layout.tsx / page.tsx / globals.css
│   ├── src/components/           # ChatPanel / MessageBubble / HitlPanel / SessionSidebar
│   │                             # AgentPath / RiskBadge / HealthStatus
│   ├── src/lib/                  # api.ts / types.ts / utils.ts / useHealth.ts
│   ├── next.config.ts            # /backend/* → API_PROXY_TARGET rewrite
│   ├── .env.example              # NEXT_PUBLIC_API_BASE / API_PROXY_TARGET
│   └── package-lock.json
├── knowledge/medical_docs.json   # 知识库唯一数据源（5 条）
├── scripts/
│   ├── init_db.py                # 建表 + LangGraph checkpoint 表
│   └── seed_knowledge.py         # 知识入库（--reembed 强制重算向量）
├── tests/                        # pytest（离线可跑，LLM 全部桩化）
├── eval/run_eval.py              # 6 条评测用例（需真实 key）
├── docs/
│   ├── architecture-spec.md      # 架构与接口规范（既有，勿改）
│   ├── design/                   # 界面设计稿与原型（既有，勿改）
│   ├── usage.md                  # 使用示例（curl + 前端操作）
│   └── plugin-development.md     # 插件/新专家 Agent 开发指南
├── Dockerfile                    # python:3.11-slim，单 worker 默认
├── docker-compose.yml            # db(pgvector/pg18) + workbench
├── requirements.txt
├── .env.example
└── README.md
```

---

## 4. 本地运行

### 4.1 前置条件

- Python 3.11+（Docker 镜像基于 `python:3.11-slim`；`requirements.txt` 只给下限）
- Node.js 18+（Next.js 15 要求）、npm
- 可选：PostgreSQL 18 + pgvector（不配置 `DATABASE_URL` 也能启动，走内存回退）
- 必填：`DEEPSEEK_API_KEY`（缺失时 `Settings` 校验失败，服务无法启动）

### 4.2 后端

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

cp .env.example .env
# 编辑 .env：至少填 DEEPSEEK_API_KEY；DATABASE_URL 可留空（内存回退）

# 仅当配置了 DATABASE_URL 时执行：
python scripts/init_db.py          # 建 vector 扩展、hitl_pending、medical_docs、checkpoint 表
python scripts/seed_knowledge.py   # 写入 knowledge/medical_docs.json
# 已入库后需要重算向量：python scripts/seed_knowledge.py --reembed

uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

自检：

```bash
curl -s http://127.0.0.1:8000/api/v1/health
curl -s http://127.0.0.1:8000/api/v1/health/detail
```

- `GET /` 返回服务名、版本与文档地址。
- Swagger：<http://127.0.0.1:8000/docs>

> 无 `DATABASE_URL` 时：会话与审批台账都存进程内存，**必须单 worker**（`--workers 1`）。启动日志会打印告警；若 `WEB_CONCURRENCY>1` 会额外提示。

### 4.3 前端

```bash
cd frontend
cp .env.example .env.local   # 可选；默认已是 /backend + http://127.0.0.1:8000
npm install                  # 或 npm ci（仓库含 package-lock.json）
npm run dev                  # http://localhost:3000
```

`next.config.ts` 把 `/backend/:path*` 代理到 `API_PROXY_TARGET`（默认 `http://127.0.0.1:8000`），因此浏览器端只需要访问 3000 端口，无跨域问题。若前端直连后端（不做代理），设置 `NEXT_PUBLIC_API_BASE=http://127.0.0.1:8000`，并在后端配置 `CORS_ALLOW_ORIGINS=http://localhost:3000`。

---

## 5. 环境变量

后端读取 `.env`（`pydantic-settings`，`extra="ignore"`）。`.env.example` 为唯一真源模板。

| 变量 | 必填 | 默认 | 说明 |
|------|:----:|------|------|
| `DEEPSEEK_API_KEY` | ✅ | — | DeepSeek API Key；缺失启动即失败 |
| `DEEPSEEK_BASE_URL` | | `https://api.deepseek.com` | OpenAI 兼容网关 |
| `DEEPSEEK_MODEL` | | `deepseek-chat` | 模型名 |
| `APP_ENV` | | `development` | `development` / `staging` / `production`；影响 CORS 回退与 HITL 自动批准 |
| `LOG_LEVEL` | | `INFO` | 日志级别 |
| `HOST` / `PORT` | | `127.0.0.1` / `8000` | 配置项；实际绑定地址由 uvicorn 命令决定（容器内用 `0.0.0.0`） |
| `DATABASE_URL` | | 空 | `postgresql://user:pass@host:5432/db`；空则全部内存回退 |
| `USE_POSTGRES_CHECKPOINTER` | | `true` | 为 `true` 且有 `DATABASE_URL` 时用 `PostgresSaver` |
| `USE_PGVECTOR_RAG` | | `true` | 为 `true` 且有 `DATABASE_URL` 时优先 pgvector 检索 |
| `EMBEDDING_MODEL` | | `text-embedding-3-small` | 向量模型 |
| `EMBEDDING_BASE_URL` | | 空 | Embedding 服务地址；与 `EMBEDDING_API_KEY` 同时为空时**不启用向量检索** |
| `EMBEDDING_API_KEY` | | 空 | Embedding Key；未填时回退用 `DEEPSEEK_API_KEY` |
| `PGVECTOR_COLLECTION` | | `medical_docs` | 预留配置项；当前检索固定读写 `medical_docs` 表 |
| `PGVECTOR_DIM` | | `1536` | 向量维度；`medical_docs.embedding` 建表维度取自该值，必须与 embedding 模型输出一致 |
| `MAX_MESSAGE_LENGTH` | | `2000` | 消息上限；与 Pydantic 的 `max_length=2000` 取交集（超限返回 400） |
| `RATE_LIMIT_PER_MINUTE` | | `30` | 进程内滑窗限流（按 `session_id` 计数）；`≤0` 关闭 |
| `HITL_ENABLED` | | `true` | `false` 时不发审批令牌，改为在回复末尾追加"人工审批通道不可用"安全提示 |
| `HITL_AUTO_APPROVE` | | `false` | 仅 `APP_ENV != production` 时生效；生效时高风险请求直接放行、不进审批队列 |
| `CORS_ALLOW_ORIGINS` | | 空 | 逗号分隔白名单；留空时 `development` 回退 `*`、`production` 回退空（需显式配置） |
| `LANGCHAIN_TRACING_V2` | | `false` | 开启 LangSmith tracing |
| `LANGCHAIN_API_KEY` | | 空 | LangSmith Key |
| `LANGCHAIN_PROJECT` | | `hospital-agent-workbench` | LangSmith 项目名 |
| `WEB_CONCURRENCY` | | `1` | 仅 Docker 使用（`Dockerfile` CMD / compose 传入）；无 DB 时必须为 1 |

前端（`frontend/.env.local`）：

| 变量 | 默认 | 说明 |
|------|------|------|
| `NEXT_PUBLIC_API_BASE` | `/backend` | 浏览器请求基址；构建期注入 |
| `API_PROXY_TARGET` | `http://127.0.0.1:8000` | Next rewrite 的后端目标（服务端读取） |

---

## 6. Docker Compose

`docker-compose.yml` 定义两个服务：

- `db`：`pgvector/pgvector:pg18`，端口 `5432`，数据卷 `pgdata`，带 `pg_isready` 健康检查。
- `workbench`：构建当前目录镜像，端口 `8000`，`depends_on: db(service_healthy)`，注入 `APP_ENV=production`、指向 `db` 的 `DATABASE_URL`、`WEB_CONCURRENCY=2`，健康检查 `GET /api/v1/health`。

```bash
cp .env.example .env      # 至少填 DEEPSEEK_API_KEY
docker compose up --build
curl -s http://127.0.0.1:8000/api/v1/health
```

说明与注意：

- 后端启动时 `lifespan` 会自动执行 `init_schema()`，**无需**手工建表。
- 镜像只 `COPY app` 与 `COPY knowledge`，**不含 `scripts/`**。若需导入知识库，可在宿主机对同一数据库执行 `python scripts/seed_knowledge.py`，或自行扩展镜像后再执行。
- 前端未包含在 compose 中：本机 `cd frontend && npm run dev` 即可（默认代理到 `127.0.0.1:8000`）。
- `APP_ENV=production` 时 `CORS_ALLOW_ORIGINS` 必须显式配置（如 `http://localhost:3000`），否则浏览器侧跨域请求会被拒绝。
- 可用 `POSTGRES_PASSWORD` / `POSTGRES_DB` 覆盖默认库名与密码；数据库端口对外暴露 5432，生产环境建议移除该端口映射。

---

## 7. 测试与评测

```bash
# 后端单元/接口测试（离线：conftest 注入 dummy key、清空 DATABASE_URL、桩化 LLM）
python -m pytest -q

# 可导入性门禁
DEEPSEEK_API_KEY=dummy python -c "import app.main"

# 前端类型检查与构建
cd frontend && npm ci && npx tsc --noEmit && npm run build

# 真实模型评测（需真实 DEEPSEEK_API_KEY 与网络，会写 eval/last_eval_report.json）
python eval/run_eval.py

# 可选：真实 Postgres 下的原子领取并发用例
TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5432/hospital_agent \
  python -m pytest tests/test_t09_t10_hitl.py -q

# 可选：T19 真实模型评测用例
RUN_LIVE_EVAL=1 python -m pytest tests/test_t19_eval.py -q
```

当前测试规模：84 条用例，离线环境 **82 passed / 2 skipped**（跳过项分别需要 `TEST_DATABASE_URL` 与 `RUN_LIVE_EVAL=1` + 真实 key），详见 [tests/TEST_REPORT.md](file:///workspace/hospital-agent-workbench-tpvwifnb/tests/TEST_REPORT.md)。

---

## 8. API 速览

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/` | 服务元信息（service / version / docs / health） |
| GET | `/api/v1/health` | 存活探针：`status/version/env/tracing_enabled/timestamp` |
| GET | `/api/v1/health/detail` | 依赖自检：checkpointer、DB ping、rag_backend、限流与 HITL 开关 |
| POST | `/api/v1/chat` | 对话主入口（`message` 必填；`session_id`/`patient_id`/`force_agent` 可选） |
| POST | `/api/v1/hitl/decide` | 医生审批（`hitl_token`/`approved`/`doctor_id`/`note`），同 token 仅成功一次 |
| GET | `/api/v1/hitl/pending` | 待审批队列（`status`、`limit`；预览截断 80 字符） |
| GET | `/api/v1/sessions` | 会话列表（`limit` 1–100、`offset` ≥0） |
| GET | `/api/v1/sessions/{session_id}` | 单会话历史（来自 checkpointer；不存在返回 404） |

错误约定：业务错误 `{"detail": "中文可读信息"}`；`400` 消息过长、`404` 会话不存在、`422` 参数校验、`429` 限流、`502` 上游 LLM 失败、`503` 编排繁忙/递归超限、`500` 未捕获异常。示例与完整字段见 [docs/usage.md](file:///workspace/hospital-agent-workbench-tpvwifnb/docs/usage.md)。

---

## 9. 数据与存储

| 对象 | 位置 | 说明 |
|------|------|------|
| `hitl_pending` | `app/db.py:SCHEMA_SQL` | 审批台账：`token`(PK)、`session_id`、`message`、`draft_reply`、`created_at`、`resolved_at`、`status`、`doctor_id`、`note` |
| `medical_docs` | `app/db.py:SCHEMA_SQL` | 知识库：`id`(PK)、`content`、`category`、`keywords TEXT[]`、`embedding vector(PGVECTOR_DIM)` |
| LangGraph checkpoints | `PostgresSaver.setup()` | 会话状态，`thread_id = session_id` |
| 会话注册表 | `app/agents/checkpointer.py` | 进程内字典，用于内存模式下 `GET /sessions` |
| 知识源文件 | `knowledge/medical_docs.json` | 5 条：`drug_interaction` / `symptom_guide` / `appointment_rule` / `insurance` / `safety` |

表结构只由 `app/db.py` 与 `scripts/init_db.py` 定义，不要手工修改线上 schema。

---

## 10. 常见问题（FAQ）

**启动报 `deepseek_api_key Field required`**
`.env` 未创建或未填 `DEEPSEEK_API_KEY`。执行 `cp .env.example .env` 后填入真实 Key（测试时可任意非空字符串）。

**`POST /chat` 返回 502「智能助手暂时不可用」**
上游 LLM 调用失败：检查 `DEEPSEEK_API_KEY` 是否有效、`DEEPSEEK_BASE_URL` 是否可达、是否超时。该错误不会把异常原文返回给前端。

**`POST /chat` 返回 503「服务繁忙，请稍后重试。」**
编排递归超限（`recursion_limit=16`）或依赖不可用。检查日志中 `编排递归超限`，必要时确认 supervisor 路由是否被异常桩驱动。

**返回 429「请求过于频繁」**
触发了 `RATE_LIMIT_PER_MINUTE`（默认 30/分钟，按 `session_id` 独立计数）。调大该值或设为 `0` 关闭。限流是进程内滑窗，多 worker 各自计数。

**高风险问题只看到「已转交执业医师审批」**
这是设计行为：草案只进台账、不下发。调用 `GET /api/v1/hitl/pending` 取令牌，再 `POST /api/v1/hitl/decide` 批准。前端对应卡片为橙色「医生审批 · 高风险内容」。

**批准后刷新页面，会话历史里没有批准后的正文**
审批结果不回写 LangGraph 状态（已知限制 R-08）。前端在审批成功时用 `/hitl/decide` 返回的 `reply` 覆盖当前气泡；刷新后历史只含审批前的待审批提示。

**多 worker 下会话/审批丢失**
未配置 `DATABASE_URL` 时二者都在进程内存。请用 `--workers 1`（容器内设置 `WEB_CONCURRENCY=1`），或配置数据库。

**知识库检索不到内容**
`knowledge/medical_docs.json` 仅 5 条英文条目，中文查询依赖 `app/agents/zh_terms.py` 的同义词归一。先确认 `python scripts/seed_knowledge.py` 已执行；未配置 embedding 时走 Postgres/本地关键词检索，属预期行为。

**前端提示「后端未连接」**
后端未启动或代理目标错误。确认 `uvicorn app.main:app --port 8000` 已运行，且 `frontend/.env.local` 的 `API_PROXY_TARGET` 指向正确地址；顶部状态徽标每 15 秒轮询 `/api/v1/health`。

**`npm run lint` 不可用**
仓库未配置 ESLint 配置文件，`next lint` 会进入交互式初始化。当前以前端 `npx tsc --noEmit` 与 `npm run build` 作为静态校验。

**`PGVECTOR_DIM` 改了但检索报维度错误**
`medical_docs.embedding` 维度在建表时取自 `PGVECTOR_DIM`，已有表不会自动迁移；需重建表并 `python scripts/seed_knowledge.py --reembed`，且维度必须与 embedding 模型输出一致。

---

## 11. 已知限制

1. **无鉴权**：所有接口开放；`doctor_id` 仅用于留痕，不构成身份认证。上线前必须接入 SSO/RBAC。
2. **护栏基于正则**：同义改写、拼音、英文可能绕过（只加严、不删除既有模式）。
3. **HITL 不回写图状态**：批准后的正文不进入会话历史（R-08）。
4. **无 DB 即内存态**：不支持多 worker，重启丢会话与审批。
5. **知识库规模小且为英文原文**：仅 5 条，中文召回靠同义词表与 2-gram 兜底，不代表真实医学知识覆盖。
6. **`PGVECTOR_COLLECTION` 未生效**：检索固定使用 `medical_docs` 表。
7. **`patient_id` 仅接收**：不参与编排，仅用于日志中标记是否传入。
8. **无 CI、无 ESLint/格式化配置**：本地以 `pytest`、`tsc --noEmit`、`npm run build` 为准。

---

## 12. 文档索引

- [docs/usage.md](file:///workspace/hospital-agent-workbench-tpvwifnb/docs/usage.md)：普通对话、高风险 HITL 审批、会话历史、健康检查的 curl 与前端操作说明
- [docs/plugin-development.md](file:///workspace/hospital-agent-workbench-tpvwifnb/docs/plugin-development.md)：新增工具 / 专家 Agent / 护栏规则 / 知识条目的扩展点与代码骨架
- [docs/architecture-spec.md](file:///workspace/hospital-agent-workbench-tpvwifnb/docs/architecture-spec.md)：架构与接口规范（既有）
- [docs/design/design.md](file:///workspace/hospital-agent-workbench-tpvwifnb/docs/design/design.md)：界面设计与场景矩阵（既有）
- [tests/TEST_REPORT.md](file:///workspace/hospital-agent-workbench-tpvwifnb/tests/TEST_REPORT.md)：测试报告
