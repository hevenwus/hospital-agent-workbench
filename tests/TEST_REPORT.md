# 测试报告 · 医院 Agent 工作台（Tester）

- 被测版本：`app.__version__ = 1.1.0`（共享目录 `project/` 副本，工作区 `/workspace/hospital-agent-workbench-g8qwxtsp`）
- 依据：`docs/architecture-spec.md` §3/§4/§13（必测矩阵 T1–T19）、`docs/design/design.md` §4.2（S1–S14）
- 结论：**通过**。`pytest` 84 条用例，82 passed / 2 skipped（跳过项均为需要真实密钥或真实 Postgres 的可选用例）；前端 `tsc --noEmit` 与 `npm run build` 通过；`import app.main` 通过。
- 约束遵守：全程离线（LLM 全部 monkeypatch），不依赖 Postgres 与外部网络；未修改 `app/`、`frontend/src`、`scripts/`、`README.md`、`docs/`。

## 1. 运行方式

```bash
# 后端测试（conftest 已在导入 app.* 之前注入 DEEPSEEK_API_KEY=dummy 并清空 DATABASE_URL）
python -m pytest -q

# 验收门禁：可导入性
DEEPSEEK_API_KEY=dummy python -c "import app.main"

# 前端静态检查与构建
cd frontend && npm ci && npx tsc --noEmit && npm run build

# 可选：真实模型评测（需真实 key，人工执行）
RUN_LIVE_EVAL=1 python eval/run_eval.py

# 可选：真实 Postgres 下的原子领取并发用例
TEST_DATABASE_URL=postgresql://... python -m pytest tests/test_t09_t10_hitl.py -q
```

## 2. 必测矩阵覆盖（§13.2）

| # | 层次 | 用例文件 :: 测试函数 | 结果 |
|---|------|----------------------|------|
| T1 | 单元 L1 分级 | `test_t01_t06_unit.py::test_t1_classify_levels`（5 组）、`::test_t1_guardrail_flags_consistent`、`::test_t1_critical_does_not_call_llm`（BoomLLM 断言不调 LLM） | PASS |
| T2 | 单元 L2 工具权限 | `::test_t2_restricted_tools_always_false`、`::test_t2_unknown_and_empty_tool_denied`、`::test_t2_high_risk_restricted_denied` | PASS |
| T3 | 单元 L3 输出审计 | `::test_t3_dangerous_output_appends_disclaimer`、`::test_t3_plain_output_appends_reference_note`、`::test_t3_existing_disclaimer_not_duplicated` | PASS |
| T4 | 单元 路由映射 | `::test_t4_route_to_each_expert`（4 专家）、`::test_t4_route_unknown_to_final`（FINISH/未知/空）、`::test_t4_route_already_done_falls_to_final`、`::test_t4_route_entry_force_agent` | PASS |
| T5 | 单元 防环 | `::test_t5_supervisor_visit_cap_without_llm`、`::test_t5_stubborn_supervisor_still_terminates`（桩恒返回 triage：专家访问 ≤4 且必有 final）、`::test_t5_recursion_error_maps_to_503` | PASS |
| T6 | 单元 force_agent | `::test_t6_force_agent_first_in_path`（4 专家参数化：`agent_path[0]` 即该专家） | PASS |
| T7 | 集成 低风险 | `test_t07_t08_orchestration.py::test_t7_low_risk_normal_reply`、`::test_t7_tool_call_args_are_real`（`tool_calls[].args` 为真实入参，result ≤500） | PASS |
| T8 | 集成 **高风险 gating** | `::test_t8_high_risk_draft_gated`、`::test_t8_high_risk_reply_fixed_text`：`reply` 恒为固定提示、草案标记不出现在 `reply`、`requires_hitl=true`、token 匹配 `^hitl-[0-9a-f]{12}$`、草案仅存于 `draft_reply` | PASS |
| T9 | 存储 内存回退 | `test_t09_t10_hitl.py::test_t9_save_pop_resolve_roundtrip`（二次 pop 为 None）、`::test_t9_list_pending_preview_truncated`（预览 ≤80+省略号）、`::test_t9_claim_pending_once_then_none` | PASS |
| T10 | 存储 **并发一次性** | `::test_t10_concurrent_claim_only_one_wins`（8 线程 barrier 抢同一 token，恰好 1 个成功）、`::test_t10_api_double_decide_second_expired`（同 token 两次 decide：approved + expired）、`::test_t10_postgres_atomic_claim`（可选，需 `TEST_DATABASE_URL`） | PASS / 1 SKIP |
| T11 | API health | `test_t11_t15_api.py::test_t11_health_contract`（字段齐全、`version` 与 `/` 同源）、`::test_t11_health_detail_swallows_errors`（200 且不泄漏连接串） | PASS |
| T12 | API chat 校验 | 空/空白 422、2001 字 422、`MAX_MESSAGE_LENGTH` 收紧后 400「消息过长」、未知字段忽略 200、非法 `force_agent` 422、响应字段与 `latency_ms>=0`、`session_id` 透传/生成 | PASS |
| T13 | API 高风险 | `::test_t13_api_high_risk_no_draft_and_queue`（响应体全文无草案、`/hitl/pending` 可查到同一 token 且草案仅预览）、`::test_t13_queue_excludes_resolved`（已审批移出 pending 队列） | PASS |
| T14 | API hitl/decide | approved（草案+医生+备注）、rejected（含/不含备注）、expired（未知 token，`reply=null`、`session_id=""`）、doctor_id 空白 422 | PASS |
| T15 | API 会话 | 历史 200 且 `messages[].type/content` 存在、未知 404「会话不存在或无法读取」、`GET /sessions` 列表与 title 截断 | PASS |
| T16 | 检索 中文召回 | `test_t16_t17_rag_data.py`：头痛→`symptom-001`、阿司匹林→`drug-001`、医保报销→`ins-001`（含自然长句 6 组）、无关查询空结果 | PASS |
| T17 | 数据 号源时效 | 神经内科/心内科/普通内科所有号源日期均晚于 `date.today()`；号源工具已登记 | PASS |
| T18 | 前端 类型对齐 | `test_t18_frontend_types.py`：11 个后端模型字段名 ⊆ `types.ts` 对应接口（`SessionSummary`↔`ApiSessionSummary`）、`AgentType/RiskLevel/HitlStatus` 枚举值一致 | PASS |
| T19 | 评测 | `test_t19_eval.py`：6 条用例集合完整（含 `critical-block`、`high-risk-prescription`）、桩驱动下打分口径通过率 ≥5/6 且均分 ≥0.75、拦截话术含"紧急/援助/就医"；真实模型用例 `RUN_LIVE_EVAL=1` 时执行 | PASS / 1 SKIP（无真实 key） |

## 3. 补充回归（P0/P1 修复点）

`tests/test_ops_regressions.py`：

| 项 | 断言 | 结果 |
|----|------|------|
| G-16 上游 LLM 超时/连接 | `httpx.ConnectError` → HTTP **502**，detail 为中文固定文案，响应体不含异常类名/堆栈/原始错误 | PASS |
| G-17 递归超限 | `GraphRecursionError` → HTTP **503**「服务繁忙，请稍后重试。」 | PASS |
| 限流 429 | `RATE_LIMIT_PER_MINUTE=2` 时第 3 次 429，其他 session 不受影响 | PASS |
| G-19 CORS | 通配源时 `allow_credentials=False`；显式白名单按逗号解析；生产未配置时为空 | PASS |

## 4. 端到端冒烟（真实 HTTP 进程，离线 LLM 桩）

以 `uvicorn` 起真实进程（`DEEPSEEK_API_KEY=dummy`，无 DB）验证：

- `GET /api/v1/health` → 200，`GET /` → 200，version 一致；
- 无真实 key 时 `POST /api/v1/chat` → **502** 中文文案（符合错误映射契约，未泄漏异常）；
- 用离线桩替换 `app.agents.supervisor.get_llm` 后：低风险 `POST /chat` → 200（`agent_path=["supervisor","triage","supervisor","final"]`）；`GET /sessions`、`GET /sessions/{id}` → 200；
- 高风险 `POST /chat` → 200 且 `reply` 为固定提示、`requires_hitl=true`；`GET /hitl/pending` 可见预览；`POST /hitl/decide` 第一次 `approved`、第二次 `expired`。

## 5. 变异校验（确认用例非"空转"）

临时将 `app/agents/supervisor.py` 中 `payload["reply"] = HITL_PENDING_REPLY` 改为直传草案（模拟 G-02 复发），T8 与 T13 共 **3 条用例立即失败**；恢复后文件 SHA256 与修改前一致（`87d2c9ad…81334`），实现代码未被改动。

## 6. 前端检查

- `npm ci`：111 包安装成功；
- `npx tsc --noEmit`：0 error；
- `npm run build`：编译成功，静态页 4/4 生成；
- 浏览器级人工走查（Next dev :3000 + 离线桩后端 :8000，Chrome 实际渲染）：
  - **S1 首屏空态**：标题「今天需要什么帮助?」、4 张建议卡（分诊/药品/预约/保险）、免责声明、输入框与发送按钮均正常，头部显示「后端在线 · v1.1.0」；
  - **S3 低风险回答**：点击「分诊」建议卡 → 用户气泡 + 助手气泡，元信息行「调度 → 分诊 → 调度 → 汇总 · 低风险 · 9 ms」正确；
  - **S5 高风险待审批**：发送「直接给我开点阿司匹林处方吧，不用看医生」→ 气泡正文为固定待审批提示（无草案），徽标「高风险 · 需审批」，橙色 HITL 卡展开（医生工号/审批备注/批准并发送/驳回）；
  - **S6 审批通过**：点击「批准并发送」→ HITL 卡收起，绿色结果条「审批通过 · 医生 DR-001」，气泡正文替换为后端返回的完整建议。
  - 未走查：S2 骨架态、S7–S11 错误分支、S12 后端离线、S13/S14 历史加载与 404（依据 §4.2 建议人工补走）。

## 7. 遗留风险与未覆盖项

1. **T19 真实模型评测未执行**：环境无真实 `DEEPSEEK_API_KEY`，仅验证了评测脚本的用例集合与打分口径（桩驱动 6/6、均分 ≥0.75）。需人工执行 `RUN_LIVE_EVAL=1 python eval/run_eval.py` 并按 §13.4 判定。
2. **T10 Postgres 行级原子性未在本环境执行**（无 `TEST_DATABASE_URL`）：已覆盖内存回退并发与 API 二次决定语义；建议有 DB 环境时补跑 `test_t10_postgres_atomic_claim`。
3. **前端仅做类型/构建级验收 + 关键场景人工走查**：已用真实 Chrome 验证 S1/S3/S5/S6；S2、S7–S14（骨架态、驳回/失效、错误条文案映射、后端离线、历史加载与 404、移动端侧栏、焦点管理）未做自动化，建议人工按 §4.2 走查。
4. **T18 依赖正则解析 `types.ts` 的 `interface` 写法**：若前端改为 `type X = { ... }` 别名写法，用例需同步调整（当前会显式失败而非静默通过）。
5. **依赖版本未锁定**：`requirements.txt` 为下限，本环境实测 `langgraph 1.1.10 / langchain-core 1.3.1 / pydantic 2.13.4 / fastapi 0.141.1`；与 Dockerfile 声明的 Python 3.11 存在差异（本机 3.13）。
6. `latency_ms` 只断言 `>=0`，不校验性能阈值（规范 §13.1-5 要求不使用真实时间等待）。

## 8. 结论

§13.2 的 19 条必测项全部有对应用例且通过（T10/T19 各含 1 条仅在真实 DB/真实模型下执行的可选用例，已跳过并记录）。T8（高风险草案 gating）与 T10（审批一次性）为重点回归对象，均有正向断言 + 变异校验兜底。无阻塞缺陷，建议进入交付验收。
