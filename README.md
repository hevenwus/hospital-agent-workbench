# Hospital Agent Workbench

生产级**医院多 Agent 工作台**：分诊 / 预约 / 保险 / 药品安全，带 5 层安全护栏、LangGraph Supervisor、FastAPI 与 LangSmith 可观测，并附带 Next.js 前端工作台。

> 基于「医院 Agent 工作台 · 7 天实战课程」完整落地，不是 demo。

## 架构

```
浏览器 (Next.js frontend/)
        ↓  /backend → rewrite
   FastAPI  /api/v1/chat
        ↓
  ① 输入护栏
        ↓
 LangGraph Supervisor
   ├── 分诊 / 预约 / 保险 / 药品
        ↓
  ② 输出审计 + HITL 医生审批
```

## 后端快速开始

```bash
git clone https://github.com/hevenwus/hospital-agent-workbench.git
cd hospital-agent-workbench
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # 填 DEEPSEEK_API_KEY
uvicorn app.main:app --reload --port 8000
```

- Docs: http://localhost:8000/docs
- Health: http://localhost:8000/api/v1/health

## 前端工作台

```bash
cd frontend
cp .env.example .env.local
npm install
npm run dev
```

打开 http://localhost:3000

功能：多会话聊天 · Agent 路径 · 风险徽章 · HITL 审批 · 后端探活。  
开发期 `/backend/*` 由 Next rewrite 代理到 FastAPI。

## 目录

```
app/           FastAPI + LangGraph agents
frontend/      Next.js 15 + TS + Tailwind 工作台
eval/          评估脚本
knowledge/     医疗知识 JSON
```

## 安全声明

本系统仅供参考，不构成诊疗建议。危急情况请立即就医。
