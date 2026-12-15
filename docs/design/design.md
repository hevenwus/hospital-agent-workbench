# 医院 Agent 工作台 · Web 界面设计方案

| 项 | 值 |
|----|----|
| 文档版本 | v1.0 |
| 作者 | Designer |
| 状态 | 供 Implementer / Tester / Docs 使用（视觉与交互基线） |
| 代码基线 | `hospital-agent-workbench` @ `main`（commit `e6a5480`） |
| 上游规范 | `architecture-spec.md` v1.0，尤其 §3（API）、§4.4（词表）、§11（前端规范） |
| 交付物 | 本文件 + `docs/design/prototype.html`（可直接双击打开的静态原型） |
| 编辑边界 | 仅 `docs/design/**`；不改 `app/`、`frontend/src/**`、`tests/`、`README.md` |

> 本方案只定义"怎么呈现"，不定义业务规则。规范未覆盖之处标 **TBD**，由 Docs 补 PRD 后经主 Agent 确认，Implementer 不得据本文件自行发明业务语义。

---

## 1. 设计目标

1. **安全状态一眼可辨**：风险等级、是否需审批、审批结果必须用"颜色 + 文字 + 图标"三重编码。未经医生批准的高风险内容**不得**以普通回答的样式出现。
2. **零文档上手**：首屏直接给出 4 个可点击的示例问句，覆盖四类专家；所有内部术语（`supervisor`、`input_guardrail`）在界面上都显示为中文（调度、安全拦截）。
3. **可审计、可信**：每轮回答都展示"谁参与了（AgentPath）→ 风险多高（RiskBadge）→ 耗时（latency）→ 调用了哪些工具"，医生审批留痕在气泡内可见。
4. **不惊吓使用者**：错误一律用中文人话说明"发生了什么 + 我该做什么"，不出现堆栈、英文状态码裸奔。

---

## 2. 页面结构

单页 `/`（**不新增任何前端路由**），全屏应用外壳，三段式布局：

```
┌──────────────────────────────────────────────────────────────────────────┐
│ AppHeader  h-14 (56px) border-b                                          │
│  [☰ 移动端]  [院徽] 医院 Agent 工作台            [使用说明 ?] [后端在线 v1.1.0] │
│                    Supervisor · 5 层护栏 · HITL 医生审批                  │
├───────────────┬──────────────────────────────────────────────────────────┤
│ SessionSidebar│ ChatPanel                                                │
│ w-64 (264px)  │  ┌ 消息区（可滚动，内容列 max-w-3xl 居中）──────────────┐  │
│ border-r      │  │  空态 / 消息流 / 加载占位 / 错误条 / 会话加载骨架    │  │
│               │  └──────────────────────────────────────────────────────┘  │
│ 会话           │  ┌ 编辑区（sticky 底部，border-t）─────────────────────┐  │
│ [＋ 新会话]    │  │ [textarea 自适应 1–6 行]            [发送 ⌐]        │  │
│ ─────────     │  │ Enter 发送 · Shift+Enter 换行            320 / 2000  │  │
│ · 会话项 ×N    │  │ 仅供参考，不构成诊疗建议。危急情况请立即就医…        │  │
│ ─────────     │  └──────────────────────────────────────────────────────┘  │
│ 能力图例       │                                                          │
│ 免责小字       │                                                          │
└───────────────┴──────────────────────────────────────────────────────────┘
```

| 区域 | 尺寸 | 说明 |
|------|------|------|
| AppHeader | 高 56px（移动端 52px），`border-b border-slate-200`，`bg-white` | 固定不动，主滚动只发生在消息区 |
| SessionSidebar | 桌面 264px 固定；`<1024px` 变抽屉 | 不参与主滚动，内部独立滚动（`.chat-scroll`） |
| 消息区 | 桌面内容列 `max-w-3xl`（768px）居中，左右 `px-6` | 内边距底部留 24px，避免最后一条贴住编辑区 |
| 编辑区 | 内容列同样 `max-w-3xl` 居中 | 常驻底部，含免责声明（规范 §11.3-7 要求固定展示） |
| 整页 | `h-dvh`、`overflow-hidden` | 移动端键盘弹出时用 `dvh` 而非 `vh`，避免输入框被遮挡 |

**视觉节奏**：整页只有两层底色——外壳白（header / sidebar / 编辑区）与工作区 `bg-slate-50`。消息气泡靠 `bg-white + ring` 浮起，**不使用重阴影**，保持医疗产品的克制感。

---

## 3. 组件规范

组件树与 props **严格沿用规范 §11.1（冻结）**，本方案不新增必填 props：

```
HomePage (app/page.tsx, "use client")
├── AppHeader（page.tsx 内联）: 品牌 + <HelpPopover?> + <HealthStatus/>
├── SessionSidebar({sessions, activeId, onSelect, onNew})
└── ChatPanel({sessionId, messages, onMessagesChange, onSessionMeta})
    ├── EmptyState({onPick})            // 新增展示型子组件，仅内部使用
    ├── LoadingBubble()                 // 新增展示型子组件，仅内部使用
    └── MessageBubble({message, onHitlDone}) ×N
        ├── AgentPath({path})
        ├── RiskBadge({level})
        └── HitlPanel({token, onDone})  // 条件：requires_hitl && token && hitl_status==="pending"
```

### 3.1 AppHeader

| 元素 | 规格 |
|------|------|
| 左侧：抽屉按钮 `☰` | 仅 `<1024px` 显示，`h-10 w-10` 触摸目标，`aria-label="切换会话栏"`、`aria-expanded`、`aria-controls="session-sidebar"` |
| 院徽 | `h-8 w-8 rounded-lg bg-hospital-600 text-white`，内含 `Hospital` 图标（lucide，`h-4 w-4`） |
| 主标题 | 14px / 600 / `text-slate-900`：「医院 Agent 工作台」 |
| 副标题 | 11px / `text-slate-500`：「Supervisor · 5 层护栏 · HITL 医生审批」；`<640px` 隐藏 |
| 使用说明（可选 P1） | 圆形 32px 幽灵按钮 `?`，点击弹出 HelpPopover（见 §3.1.1），`aria-expanded` + `aria-haspopup="dialog"` |
| HealthStatus | 见 §3.2，靠右 |

#### 3.1.1 HelpPopover（P1 可选，纯展示）

内容三段，解决"不看文档也能懂"：

- **四位专家**：分诊（症状与就诊科室）· 预约（号源查询）· 保险（报销测算）· 药品（相互作用与用药安全）。
- **三道关口**：低/中风险直接回答；高风险转执业医师审批后才显示；危急内容直接拦截并提示立即就医。
- **一个诚实声明**：所有内容仅供参考，不构成诊疗建议。

样式：`absolute right-0 top-12 w-80 rounded-2xl bg-white p-4 ring-1 ring-slate-200 shadow-lg`；点外部 / `Esc` 关闭；焦点回到触发按钮。

### 3.2 HealthStatus

| 状态 | 外观 | 文案 |
|------|------|------|
| 在线 | `bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200`，`Activity` 图标 14px | `后端在线 · v1.1.0`（`tracing_enabled` 为真时追加 ` · LangSmith`） |
| 离线 | `bg-slate-100 text-slate-600 ring-1 ring-slate-200` | `后端离线 · 点击重试` |
| 首次探测中 | 同离线配色 + 6px 骨架条 | `正在连接后端…` |

- 圆角 `rounded-full`，`px-2.5 py-1`，字号 12px，`gap-1.5`。
- 离线时可点击立即重试（`aria-label="重新连接后端"`）；轮询间隔 15s 不变。
- `title` 展示 `env` 与最近错误（不含堆栈）。
- **离线联动**：`<1024px` 时只显示圆点 + `离线`，节省横向空间。

### 3.3 SessionSidebar

| 元素 | 规格 |
|------|------|
| 头部 | 高 48px，`px-4`，左侧 `MessagesSquare` 图标 + 「会话」13px/600；右侧 `＋ 新会话` 按钮：`h-8 rounded-lg bg-hospital-600 px-2.5 text-xs text-white hover:bg-hospital-700` |
| 列表区 | `p-2`、`space-y-1`，独立滚动 `.chat-scroll` |
| 会话项 | `w-full rounded-xl px-3 py-2.5 text-left`；标题 14px/500 `text-slate-800` 单行省略；副行 11px `text-slate-500`：`今天 14:32 · 6 条`（`message_count` 为 P1，缺失时只显示时间） |
| 选中态 | `bg-hospital-50 ring-1 ring-hospital-100`，左侧 3px `bg-hospital-500` 竖条（`absolute left-0 top-2 bottom-2 rounded-full`），标题 `text-hospital-900` |
| 悬停态 | `hover:bg-slate-50`；`focus-visible:ring-2 ring-hospital-300` |
| 加载中（拉取 `/sessions`） | 3 条骨架项：`h-11 rounded-xl bg-slate-100 animate-pulse` |
| 空态 | 虚线框 `rounded-xl border border-dashed border-slate-200 px-3 py-6 text-center text-xs text-slate-500`：「还没有会话。在右侧输入症状或点一个示例开始。」 |
| 底部区 | `border-t border-slate-100 px-4 py-3`：能力图例（分诊/预约/保险/药品 四个 11px 胶囊）+ 12px `text-slate-500` 安全提示「高风险内容将由执业医师审批后显示。」 |

> 会话标题来源：服务端 `/sessions` 的 `title`（首条 human 消息前 28 字符）；本地新建未落库的会话标题取用户输入前 28 字符 + `…`。

### 3.4 ChatPanel

#### 3.4.1 空态（首屏，`messages.length===0`）

内容列 `max-w-xl` 居中，垂直方向 `pt-12 pb-16`：

1. 标题 20px/600 `text-slate-900`：「今天需要什么帮助？」
2. 副标题 14px/1.7 `text-slate-600`：`分诊建议 · 号源查询 · 医保测算 · 用药安全。涉及高风险内容会先转交执业医师审批。`
3. 四张建议卡（2×2，移动端 1 列，`gap-2.5`）：

| 标签 | 图标 | 示例问句 |
|------|------|----------|
| 分诊 | `Stethoscope` | 我头痛两天了，还有点低烧，该看哪个科？ |
| 药品 | `Pill` | 阿司匹林和华法林能一起吃吗？ |
| 预约 | `CalendarClock` | 神经内科明天还有号吗？ |
| 保险 | `ShieldCheck` | 职工医保看普通内科能报多少？ |

卡片样式：`rounded-xl border border-slate-200 bg-white p-3 text-left shadow-sm transition hover:border-hospital-200 hover:bg-hospital-50 hover:shadow`；内部第一行 11px/600 `text-hospital-700` 标签 + 图标，第二行 13.5px `text-slate-700` 问句。点击后**直接发送一次真实 `POST /chat`**（规范 §11.3-6）。

4. 底部虚线分隔 + 11.5px `text-slate-500`：「AI 生成内容仅供参考，不构成诊疗建议。」

#### 3.4.2 消息流

- 列表 `space-y-4`；用户消息右对齐，助手消息左对齐。
- 气泡最大宽度：桌面 85%（视觉上约 640px），移动端 88%。
- 用户气泡：`bg-hospital-600 text-white rounded-2xl rounded-br-md px-4 py-3 text-sm leading-relaxed`。
- 助手气泡：`bg-white text-slate-800 ring-1 ring-slate-200 rounded-2xl rounded-bl-md px-4 py-3 shadow-sm`。
- 正文 `whitespace-pre-wrap text-sm leading-7`（中文行高 1.75 提升可读性）。
- 角标时间：用户气泡右下 `text-[11px] text-hospital-50`（在 hospital-600 上 4.75:1，勿用 hospital-100，仅 4.1:1）；助手气泡 `text-[11px] text-slate-500`。
- 进入动效：`fade-in + translateY(4px)`，250ms `ease-out`；`prefers-reduced-motion` 下关闭。

#### 3.4.3 元信息行（助手气泡底部，顺序冻结）

```
[分诊] → [药品] → [汇总]      [高风险 · 需审批]      842 ms      工具 check_drug_interaction
```

- 上边距 `mt-2.5 border-t border-slate-100 pt-2`，`flex flex-wrap items-center gap-x-2 gap-y-1.5`。
- 顺序：`AgentPath` → `RiskBadge` → `latency_ms` → 工具名列表（仅名称，**不展示 result**）。
- 耗时为 `null` / 未返回时不渲染该节点。
- 无 `tool_calls` 时不渲染工具文本，避免出现「工具 」。

#### 3.4.4 AgentPath

- 每个节点：`rounded-md bg-hospital-50 px-1.5 py-0.5 text-[11px] font-medium text-hospital-800 ring-1 ring-inset ring-hospital-100`；节点间 `→` 为 `text-xs text-slate-300`。
- 标签映射（与 `utils.agentLabel` 一致，**必须覆盖全集**）：`input_guardrail` 安全拦截 / `supervisor` 调度 / `triage` 分诊 / `appointment` 预约 / `insurance` 保险 / `drug` 药品 / `final` 汇总；未知值原样显示。
- 节点数 > 6 时允许换行，不横向滚动。

#### 3.4.5 RiskBadge（文案冻结，不得改字）

| level | 文案 | 配色 |
|-------|------|------|
| `low` | 低风险 | `bg-emerald-50 text-emerald-700 ring-emerald-200` |
| `medium` | 中风险 | `bg-amber-50 text-amber-800 ring-amber-200` |
| `high` | 高风险 · 需审批 | `bg-orange-50 text-orange-800 ring-orange-200` |
| `critical` | 危急 · 已拦截 | `bg-rose-50 text-rose-800 ring-rose-200` |

统一：`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset`；徽标前 6px 圆点（同色系 `bg-current opacity-70`）帮助色觉障碍用户区分。`high` / `critical` 额外加图标（`ShieldAlert` / `OctagonAlert`）12px。

#### 3.4.6 危急拦截态（`risk_level==="critical"`）

- 助手气泡改用：`bg-rose-50 ring-1 ring-rose-200 border-l-[3px] border-l-rose-500`。
- 正文保留后端返回的固定危机话术（含"紧急 / 援助 / 就医"关键词），**前端不得增删医学内容**。
- 元信息行：`AgentPath=["安全拦截"]` + `危急 · 已拦截`；**不显示**工具与耗时（该路径不调 LLM）。
- 气泡下方固定一行 12px `text-rose-700`：「本次请求未调用任何专家 Agent，也未生成医疗建议。」

#### 3.4.7 加载占位（`loading===true`）

- 助手样式气泡，宽度 60%，内含 3 条骨架线（`h-3 rounded bg-slate-100 animate-pulse`，宽度 100%/92%/64%）。
- 骨架下方一行：`Loader2 h-4 w-4 animate-spin text-hospital-600` + 文案 **固定** 为「Agent 正在处理（护栏 → 调度 → 专家）…」（规范 §11.3-3）。
- P1：右侧追加客户端计时「已等待 3s」（仅陈述真实耗时，**不做假进度条**，后端非流式）。
- 无障碍：容器 `role="status" aria-live="polite"`。

#### 3.4.8 错误条

- 位置：消息流末尾（编辑区上方），`role="alert"`。
- 样式：`flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2.5 text-sm text-rose-800`。
- 内容：`AlertCircle` 图标 + 中文主文案 + 次要说明（灰色小字）+ 右侧「重试」按钮（`text-rose-700 underline underline-offset-2 text-xs`）。
- 错误文案映射见 §4.5。

#### 3.4.9 编辑区（Composer）

| 元素 | 规格 |
|------|------|
| 容器 | `border-t border-slate-200 bg-white px-4 py-3 sm:px-6`，移动端 `pb-[calc(0.75rem+env(safe-area-inset-bottom))]` |
| textarea | 自适应 1–6 行（`rows=1` + `scrollHeight` 计算），`min-h-[44px] max-h-40 resize-none rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm leading-6`；聚焦：`border-hospital-300 bg-white ring-2 ring-hospital-100`；`placeholder="描述症状、问药品相互作用、查号源或医保…"`；`aria-label="输入消息"` |
| 发送按钮 | `h-11 w-11 shrink-0 rounded-xl bg-hospital-600 text-white hover:bg-hospital-700`；禁用 `bg-slate-200 text-slate-500 cursor-not-allowed`；loading 时显示 `Loader2 animate-spin`；`aria-label="发送"`、`aria-busy` |
| 辅助行 | 左：11px `text-slate-500`「Enter 发送 · Shift + Enter 换行」；右：计数 `text-[11px] text-slate-500`，字数 ≥1500 才出现，≥1950 变 `text-amber-700`，=2000 变 `text-rose-700` 并禁用发送 |
| 免责 | 居中 11.5px `text-slate-500`：「仅供参考，不构成诊疗建议。危急情况请立即就医或拨打急救电话。」**常驻不可关闭** |

### 3.5 MessageBubble

- props 冻结为 `{message, onHitlDone}`；**不新增必填 props**。若需失败重发，用可选 `onRetry?: (msgId: string) => void`。
- 纯展示组件：唯一交互是渲染 `HitlPanel` 并把结果通过 `onHitlDone(msgId, status, reply?)` 上报。
- 渲染顺序：正文 → 元信息行 → HITL 卡 / 审批结果条 → 时间。
- 审批完成后 `requires_hitl` 置 `false`，`hitl_status` 为终态，**不再渲染 HitlPanel**（防重复提交）。

### 3.6 HitlPanel（医生审批）

容器：`mt-3 rounded-xl border border-orange-200 bg-orange-50/70 p-3.5`。

```
┌ ⛨ 医生审批 · 高风险内容                                    hitl-1a2b3c4d5e6f ┐
│ 该建议在批准前不会展示给患者。请核对后决定。                                  │
│ ┌ 医生工号 *─────────┐ ┌ 审批备注（可选）──────────────┐                  │
│ │ DR-001            │ │ 说明调整点，0/500             │                  │
│ └───────────────────┘ └───────────────────────────────┘                  │
│ [✓ 批准并发送]                                    [✕ 驳回]                │
└──────────────────────────────────────────────────────────────────────────┘
```

| 元素 | 规格 |
|------|------|
| 标题 | 12px/600 `text-orange-900`，前置 `ShieldCheck` 14px；右侧 token 短码 10.5px `text-orange-700/70 font-mono`（仅前 8 位 + `…`，避免视觉噪音；完整值放 `title`） |
| 说明 | 11.5px `text-orange-900/80`：`该建议在批准前不会展示给患者。请核对后决定。` |
| 工号输入 | `h-9 w-full rounded-lg border border-orange-200 bg-white px-2.5 text-sm`；`aria-label="医生工号"`、`required`；聚焦 `ring-2 ring-orange-300`；空值时点批准 → 行内错误「请填写医生工号」 |
| 备注输入 | 同上，`placeholder="审批说明（可选）"`，`maxlength=500`，右下角 0/500 计数 |
| 批准按钮 | `flex-1 h-9 rounded-lg bg-emerald-600 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-60`，`ShieldCheck` 图标 |
| 驳回按钮 | `flex-1 h-9 rounded-lg bg-white text-rose-700 ring-1 ring-rose-200 hover:bg-rose-50 disabled:opacity-60`，`ShieldX` 图标 |
| loading | 两按钮**同时**禁用 + `aria-busy="true"`，被点击者显示 spinner，另一个显示静态文案（规范 §11.3-4） |
| 错误 | 卡片内 12px `text-rose-700` 行内提示 + 保留输入值，可重试 |

**审批结果条**（`hitl_status` 为终态时替换 HitlPanel）：

| status | 外观 | 文案 |
|--------|------|------|
| `approved` | `mt-2.5 flex items-center gap-1.5 rounded-lg bg-emerald-50 px-2.5 py-2 text-xs text-emerald-800 ring-1 ring-emerald-200` | `✓ 审批通过 · 医生 DR-001 · 14:32` |
| `rejected` | 同上换 `rose` 系 | `✕ 已驳回 · 医生 DR-001 · 14:32` |
| `expired` | `bg-slate-100 text-slate-600 ring-slate-200` | `审批已失效（令牌已使用或过期）。如仍需该建议，请重新提问。` |

> 批准后的正文由后端返回（含「（已由医生 DR-001 确认）」尾注），前端**原样覆盖**气泡内容，不在前端拼接医学文本；结果条只做状态留痕，避免正文与状态条重复冗述。
>
> `RiskBadge` 始终按 `risk_level` 展示（文案冻结，批准后仍为「高风险 · 需审批」），审批结果由结果条表达，二者互补，不改徽标文案。

---

## 4. 状态与交互

### 4.1 消息状态机（与规范 §11.2 一致）

```
user 消息：发送即入列 ──失败──► 保留气泡 + 顶部错误条（可重试）
assistant：loading 占位 ──成功──► 追加正式气泡（hitl_status 可能为 pending）
HITL：pending ──批准──► approved（正文替换为后端 reply）
      pending ──驳回──► rejected（正文替换为拒绝话术）
      pending ──错误──► 保持 pending + 行内错误（可重试）
```

### 4.2 界面场景矩阵（Tester 可按此逐项验收）

| # | 场景 | 触发 | 界面表现 |
|---|------|------|----------|
| S1 | 首屏空态 | 无消息 | 标题 + 4 张建议卡 + 免责；编辑区可用 |
| S2 | 发送中 | `loading=true` | 骨架气泡 + 固定等待文案；textarea/发送禁用；建议卡不可点 |
| S3 | 低风险回答 | 200，`risk=low` | 白气泡 + 元信息行（路径/低风险/耗时/工具） |
| S4 | 中风险回答 | 200，`risk=medium` | 同上，徽标为中风险（琥珀） |
| S5 | 高风险待审批 | 200，`requires_hitl=true` | 气泡正文为**固定待审批提示**（不含草案）；橙色 HITL 卡展开；徽标「高风险 · 需审批」 |
| S6 | 审批通过 | `POST /hitl/decide` 200 `approved` | HITL 卡收起 → 绿色结果条；气泡正文替换为后端完整建议 |
| S7 | 驳回 | 200 `rejected` | 红色结果条；正文替换为拒绝话术 |
| S8 | 审批失效 | 200 `expired` | 灰色结果条「审批已失效…」，无按钮 |
| S9 | 危急拦截 | 200，`risk=critical` | 玫红左边框气泡 + 「危急 · 已拦截」+ 未调用专家说明；无 HITL、无工具、无耗时 |
| S10 | 参数错误 | 400 / 422 | 错误条：`消息过长，请精简到 2000 字以内。` / `输入不合法，请检查后重试。` |
| S11 | 上游不可用 | 502 / 503 | 错误条：`智能助手暂时不可用，请稍后重试或联系人工。` + 重试按钮 |
| S12 | 后端离线 | `/health` 失败 | 头部"后端离线"；错误条提示启动后端；发送按钮禁用 |
| S13 | 加载历史 | 选中会话 | 消息区骨架（3 条气泡占位）；完成后渲染历史 |
| S14 | 历史不存在 | `/sessions/{id}` 404 | 空态 + 行内提示「该会话不存在或已过期，已为你新建会话。」 |

### 4.3 键盘与输入

| 操作 | 行为 |
|------|------|
| `Enter` | 发送（**必须**判断 `e.nativeEvent.isComposing !== true`，中文输入法选词中不发送） |
| `Shift + Enter` | 换行 |
| 发送后 | `focus()` 回到 textarea（规范 §11.3-1） |
| `Esc` | 关闭移动端侧栏 / HelpPopover；焦点回到触发元素 |
| 移动端侧栏 | 打开时焦点移入侧栏，遮罩点击 / `Esc` 关闭 |

### 4.4 滚动

- 发送与开始 loading 时滚到底部（`behavior:"smooth"`）。
- 新助手消息到达时：若用户当前距底部 `<120px` 则自动滚动；否则保持位置（P1 可选：右下角「↓ 新回复」浮动按钮）。

### 4.5 错误文案映射

| HTTP / 情况 | 主文案 | 次要说明 |
|-------------|--------|----------|
| 400 `消息过长` | 消息太长，无法发送 | 请精简到 2000 字以内再试 |
| 422 | 输入不合法 | 消息不能为空，请检查后重试 |
| 404（会话） | 该会话不存在或已过期 | 已为你新建一个会话 |
| 429（P1） | 请求过于频繁 | 请稍等片刻再试 |
| 502 | 智能助手暂时不可用 | 上游模型无响应，请稍后重试或联系人工 |
| 503 | 服务繁忙 | 依赖服务暂不可用，请稍后重试 |
| 500 | 服务异常 | 请稍后重试；若持续出现请联系信息科 |
| 网络失败（fetch reject） | 无法连接后端 | 请确认后端已启动（uvicorn :8000）且代理配置正确 |

实现要求：`lib/api.ts` 抛出的 `Error` 只带中文可读信息；`ChatPanel` 做码→文案映射，**不得**直接显示 `API 500: Internal Server Error` 之类原文（规范 §3.0 禁止泄漏内部细节）。

---

## 5. 视觉规范

### 5.1 色板（唯一色种子：现有 `hospital` 色板）

| Token | Hex | 用途 |
|-------|-----|------|
| `hospital-50` | `#f0f7ff` | 选中背景、芯片底色、hover 底 |
| `hospital-100` | `#e0effe` | 芯片描边、聚焦环底色 |
| `hospital-200` | `#b9dffd` | hover 描边 |
| `hospital-300` | `#7cc5fc` | 聚焦描边、focus ring |
| `hospital-400` | `#36a7f8` | 图标点缀（慎用） |
| `hospital-500` | `#0c8ce9` | 选中竖条 |
| `hospital-600` | `#006fc7` | **主操作**：发送按钮、用户气泡、新会话按钮 |
| `hospital-700` | `#0159a1` | 主操作 hover |
| `hospital-800` | `#064b85` | 芯片文字 |
| `hospital-900` | `#0b3f6e` | 强调文字 |
| `hospital-950` | `#072849` | 标题强调（少用） |
| `slate-50/100/200/300` | — | 工作区底、分隔线、描边、箭头 |
| `slate-500/600/700/800/900` | — | 辅助文字 / 正文 / 标题 |

**语义色（唯一例外，且仅用于风险与审批，不得挪作他用）**：

| 语义 | 底 | 描边 | 文字 | 用于 |
|------|----|------|------|------|
| 低风险 / 成功 | `emerald-50` | `emerald-200` | `emerald-700` | 低风险徽标、在线状态、批准按钮、通过结果条 |
| 中风险 / 提醒 | `amber-50` | `amber-200` | `amber-800` | 中风险徽标、字数接近上限 |
| 高风险 / 待审批 | `orange-50` | `orange-200` | `orange-800` | 高风险徽标、HITL 卡 |
| 危急 / 错误 | `rose-50` | `rose-200` | `rose-800` | 危急徽标、错误条、驳回 |

**硬性约束**：不引入第二套品牌色（禁止 purple/indigo/teal 等），不引入渐变与玻璃拟态；除上述语义色外，所有彩色只能来自 `hospital-*`。

### 5.2 字号与行高

| 层级 | 字号/行高 | 字重 | 用途 |
|------|-----------|------|------|
| Display | 20px / 28px | 600 | 空态主标题 |
| Section | 16px / 24px | 600 | 区块标题（如"会话"可降为 13px） |
| Body | 14px / 26px | 400 | 气泡正文、输入框 |
| Body-strong | 14px / 22px | 500 | 会话标题 |
| Meta | 12px / 18px | 400–500 | 徽标、按钮小字、卡片标签 |
| Caption | 11px / 16px | 400–500 | 时间、耗时、免责、token 短码（`font-mono`） |

禁止使用 10px 及以下；11px 仅用于非关键辅助信息且颜色不得浅于 `slate-500`。

### 5.3 间距

4px 基准：`1 / 1.5 / 2 / 2.5 / 3 / 3.5 / 4 / 6 / 8`（即 4/6/8/10/12/14/16/24/32px）。

- 气泡内边距 12×16；气泡间距 16；元信息行上边距 10、内边距上 8。
- 卡片内边距 12–14，卡片间距 10。
- 区块左右留白：桌面 24，移动 16。

### 5.4 圆角 / 描边 / 阴影

| 元素 | 圆角 | 描边 | 阴影 |
|------|------|------|------|
| 气泡 | `rounded-2xl`（16px），靠说话人一侧下角 `rounded-br-md / rounded-bl-md` | `ring-1 ring-slate-200`（助手） | `shadow-sm` |
| 卡片 / HITL / 输入框 / 建议卡 | `rounded-xl`（12px） | `ring-1` 或 `border` | `shadow-sm` 或无 |
| 芯片 / 徽标 | `rounded-md` / `rounded-full` | `ring-1 ring-inset` | 无 |
| 按钮 | `rounded-lg` / `rounded-xl` | 主按钮无描边，次按钮 `ring-1` | 无（hover 仅改底色） |

阴影只用 `shadow-sm`；禁止 `shadow-lg` 以上（HelpPopover 可用 `shadow-lg`，属浮层）。

### 5.5 图标

- 统一 `lucide-react`，尺寸：正文内 14px，按钮内 16px，空态标签 14px；`stroke-width` 默认（2）。
- 图标必须与文字同时出现，禁止仅用图标表达状态（`☰` 抽屉按钮除外，需 `aria-label`）。

### 5.6 动效

| 场景 | 动效 |
|------|------|
| 新气泡 | `fade-in`（opacity 0→1，translateY 4px→0），250ms `ease-out` |
| 骨架 / spinner | `animate-pulse` / `animate-spin` |
| 侧栏抽屉（移动端） | `transform` 200ms `ease-out` + 遮罩 `bg-slate-900/30` |
| 按钮 hover | 仅颜色过渡 150ms |
| 全局 | `@media (prefers-reduced-motion: reduce)` 关闭位移与淡入 |

---

## 6. 响应式

| 断点 | 布局 |
|------|------|
| `≥1024px` | 侧栏常驻 264px；消息列 `max-w-3xl` 居中；HITL 双列输入 |
| `768–1023px` | 侧栏为抽屉（`fixed left-0 top-14 bottom-0 w-72`）+ 遮罩；消息列占满，左右 20px |
| `<768px` | 单列；header 52px、副标题隐藏；消息最大宽 88%；元信息行允许换行；HITL 输入与按钮**纵向堆叠**、按钮高 40px；编辑区 `pb-safe`；建议卡 1 列；免责文案 11px 居中 |

细节：
- 抽屉打开时 `body` 锁定滚动，`aria-modal="true"`、`role="dialog"`、初始焦点在「新会话」按钮。
- 触控目标 ≥44×44（移动端发送按钮 44×44，`h-11`）。
- 横屏高度 <520px 时，空态改为紧凑模式（隐藏副标题，卡片横向滚动）。

---

## 7 可访问性

1. **地标**：`<header>`、`<nav aria-label="会话列表">`（侧栏）、`<main>`、编辑区 `<form aria-label="发送消息">`。
2. **动态区域**：消息列表 `role="log" aria-live="polite" aria-relevant="additions text"`；加载占位 `role="status"`；错误 `role="alert"`。
3. **对比度**（WCAG AA 4.5:1）：
   - `hospital-600` 白字：**5.1:1** ✓（用户气泡、主按钮）
   - `slate-500` on white：**4.8:1** ✓（辅助文字，取代现状的 `slate-400` 3.0:1 ✗）
   - `slate-400` #94a3b8：**3.0:1** —— **仅允许**做装饰性箭头/分隔线，不得承载信息
   - `emerald-700` on `emerald-50`：**5.2:1** ✓；`orange-800`/`rose-800`/`amber-800` 均 >7:1 ✓
4. **焦点**：所有可交互元素 `focus-visible:ring-2 focus-visible:ring-hospital-300 focus-visible:ring-offset-2`；禁止 `outline:none` 无替代。
5. **不只靠颜色**：风险同时用文案 + 图标 + 圆点编码；审批状态同时用图标（✓/✕）+ 文案。
6. **表单**：`label` 显式关联（工号/备注），错误用 `aria-describedby` 指向提示；`aria-invalid`。
7. **语义**：徽标用 `<span>` + 文本，不用纯 emoji；`title` 仅作补充，不承载必需信息。
8. **语言**：`<html lang="zh-CN">`；时间用 `toLocaleTimeString("zh-CN")`。

---

## 8. 文案清单（前端常量，可直接照抄）

| 位置 | 文案 |
|------|------|
| 空态标题 | 今天需要什么帮助？ |
| 空态副标题 | 分诊建议 · 号源查询 · 医保测算 · 用药安全。涉及高风险内容会先转交执业医师审批。 |
| 输入占位 | 描述症状、问药品相互作用、查号源或医保… |
| 发送中 | Agent 正在处理（护栏 → 调度 → 专家）… |
| 高风险待审批 | 该请求涉及高风险医疗内容，已转交执业医师审批。审批通过后将在此处显示完整建议。（**后端返回，前端不硬编码**） |
| HITL 说明 | 该建议在批准前不会展示给患者。请核对后决定。 |
| 工号缺失 | 请填写医生工号 |
| 审批通过条 | ✓ 审批通过 · 医生 {doctor_id} · {HH:MM} |
| 驳回条 | ✕ 已驳回 · 医生 {doctor_id} · {HH:MM} |
| 失效条 | 审批已失效（令牌已使用或过期）。如仍需该建议，请重新提问。 |
| 危急补充 | 本次请求未调用任何专家 Agent，也未生成医疗建议。 |
| 免责 | 仅供参考，不构成诊疗建议。危急情况请立即就医或拨打急救电话。 |
| 会话空态 | 还没有会话。在右侧输入症状或点一个示例开始。 |
| 离线提示 | 后端未连接，暂时无法发送。请确认后端已启动（uvicorn app.main:app --port 8000）。 |

---

## 9 空态 / 加载 / 错误态汇总

| 区域 | 空态 | 加载态 | 错误态 |
|------|------|--------|--------|
| 会话列表 | 虚线框提示 + 引导语 | 3 条骨架 | 12px 内联提示「会话列表加载失败」+ 重试文字按钮；不影响聊天 |
| 消息区 | 标题 + 4 建议卡 + 免责 | 骨架气泡 + 固定文案（+ 可选计时） | 错误条（role=alert）+ 重试 |
| 历史会话 | S14 文案 | 3 条气泡骨架 | 提示后自动回落空态 |
| HITL 卡 | 不适用 | 双按钮禁用 + spinner | 行内错误 + 保留输入 |
| 健康状态 | 骨架胶囊 | 同左 | 灰色"后端离线 · 点击重试" |
| 发送按钮 | 空输入禁用 | spinner + 禁用 | 恢复可用（错误条说明原因） |

---

## 10 给 Implementer 的实现注意事项

### 10.1 必须遵守

1. **不新增路由、不新增必填 props**；`ChatPanel` 仍是唯一发送入口，`MessageBubble` 保持纯展示 + 审批回调。
2. **不引入第二套色板**，只用 `hospital-*` + `slate-*` + 既定语义色；不新增 CSS 变量体系（可沿用 Tailwind 类）。
3. **术语映射**必须在 `utils.agentLabel` 覆盖 `input_guardrail / supervisor / triage / appointment / insurance / drug / final` 七个值。
4. **不渲染 `tool_calls[].result`**；工具只显示名称，超 3 个折叠为「工具 a, b 等 3 个」（`title` 展示全集）。
5. **高风险正文不可自造**：`requires_hitl=true` 时直接用后端 `reply`（固定提示），批准后用 `/hitl/decide` 返回的 `reply` 覆盖。
6. **审批一次性**：`hitl_status` 一旦终态即不再渲染 `HitlPanel`，避免重复点击拿到 `expired`。
7. 单页数据一致性（G-10/G-11/G-12）：发送前不要用本地 `sess-xxx` 预置 store key；收到响应后以 `res.session_id` 落 store，并对 `sessions` 去重（同 id 只保留一条、置顶）。选中会话时调 `getSession` 回填并转为 `ChatMessage`（`type: "human"→user`、`"ai"→assistant`），回填的历史消息不带 `agent_path`/`risk_level`，元信息行自动隐藏（组件已有判空）。

### 10.2 与现状代码的差异清单（建议同 PR 修正）

| # | 位置 | 现状 | 目标 |
|---|------|------|------|
| 1 | `MessageBubble` 时间/耗时/工具文本 | `text-slate-400`（3.0:1） | `text-slate-500`（4.8:1） |
| 2 | `ChatPanel` onKeyDown | 未判断输入法合成 | 增加 `e.nativeEvent.isComposing` 守卫，避免中文选词误发送 |
| 3 | `MessageBubble` 审批后 | 显示英文 `审批状态：approved` | 换为中文结果条（§3.6 表格） |
| 4 | 错误展示 | 直接显示 `API 500: ...` | 按 §4.5 映射中文文案 + 重试 |
| 5 | 消息列表 | 无 `aria-live` | `role="log" aria-live="polite"` |
| 6 | 移动端侧栏 | `hidden/block` 硬切，无遮罩 | 抽屉 + 遮罩 + Esc + 焦点管理 |
| 7 | 空态建议卡 | 无分类标签 | 加"分诊/药品/预约/保险"标签与图标 |
| 8 | 发送按钮 | 仅 `disabled` | 追加 `aria-busy`，禁用态用 `bg-slate-200 text-slate-500` |
| 9 | 离线 | 只显示 header 胶囊 | 追加编辑区上方提示并禁用发送 |
| 10 | 危急态 | 与普通气泡同款 | 玫红左边框 + 未调用专家说明 |

### 10.3 不做（避免过度设计）

- 不做流式输出（后端未提供，规范 §3.1 明确不新增流式接口）。
- 不做暗色模式（`:root{color-scheme:light}` 保持）。
- 不做前端 markdown 渲染（后端返回纯文本 + 换行，用 `whitespace-pre-wrap`）。
- 不做患者 ID 输入（`patient_id` 语义 TBD-1，本期不暴露）。
- 不做 `/hitl` 医生台页面（P2）。

### 10.4 自检清单

- [ ] 520px / 768px / 1024px / 1440px 四个宽度无横向滚动、无文字截断丢义。
- [ ] 键盘 Tab 可走完：抽屉 → 新会话 → 会话项 → textarea → 发送 → HITL 输入 → 批准 → 驳回。
- [ ] 四类风险徽标与三种审批结果条均用示例消息验证过。
- [ ] `npx tsc --noEmit` 通过；无新增依赖。

---

## 11 原型说明

文件：`docs/design/prototype.html`（**零依赖单文件**，双击即可在浏览器打开，无需 npm / 网络）。

- 顶部虚线工具条为**原型专用**，用于切换 7 个界面场景，不属于产品界面，Implementer 不要实现：

| 场景 | 覆盖内容 |
|------|----------|
| 空态 | S1 首屏 + 4 建议卡 |
| 低风险对话 | S3 白气泡 + 元信息行 + 会话列表选中态 |
| 高风险·待审批 | S5 固定待审批提示 + 橙色 HITL 卡（可点击批准/驳回，验证按钮态） |
| 已批准 | S6 绿色结果条 + 完整建议正文 |
| 危急拦截 | S9 玫红左边框 + 已拦截徽标 |
| 加载中 | S2 骨架 + 禁用编辑区 |
| 后端离线 | S12 头部离线 + 错误提示 + 禁用发送 |

- 交互演示：点击建议卡 → 填入输入框并演示"加载 → 回答"；点击 `?` 打开使用说明；HITL 卡填工号后点批准/驳回 → 切换为结果条；`<1024px` 宽度下侧栏变为抽屉（`☰` 打开）。
- 便捷入口：URL 加 `?scene=empty|chat|hitl|approved|critical|loading|offline` 可直接打开指定场景（便于评审、截图与 Tester 对照）。
- 原型中的对话内容为**演示数据**，不代表后端真实话术；风险徽标文案与 §3.4.5 完全一致。

---

## 12 待确认（TBD，不阻塞实现）

| # | 项 | 依赖 | 本期处理 |
|---|----|------|----------|
| 1 | `patient_id` 是否在界面呈现、是否脱敏 | Docs PRD（TBD-1） | 不呈现 |
| 2 | `/sessions` 的 `message_count` 是否展示 | 后端 §3.7 是否落地 | 有则显示，无则省略 |
| 3 | `doctor_id` 的真实来源与鉴权 | 规范 R-02 / G-13 | 保留输入框默认 `DR-001`（仅留痕） |
| 4 | 审批超时（TTL）文案与倒计时 | 规范 §5.1 P1 `expires_at` | 仅准备 `expired` 文案，不做倒计时 |
| 5 | 免责声明最终合规版本 | Docs §0.2-5 | 使用规范 §11.3-7 给定文案 |
