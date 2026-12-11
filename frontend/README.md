# 医院 Agent 工作台 · 前端

Next.js 15 + TypeScript + Tailwind CSS。对接后端 FastAPI `/api/v1`。

## 启动

```bash
# 终端 1：后端
cd .. && uvicorn app.main:app --reload --port 8000

# 终端 2：前端
cd frontend
cp .env.example .env.local
npm install
npm run dev
```

打开 http://localhost:3000

开发环境通过 Next rewrites 将 `/backend/*` 代理到 FastAPI。
