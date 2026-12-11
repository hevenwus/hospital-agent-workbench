# Hospital Agent Workbench

Production-grade **hospital multi-agent workbench**: triage / appointment / insurance / drug safety, with 5-layer guardrails, LangGraph Supervisor, FastAPI, and LangSmith.

> Built from the 7-day Hospital Agent Workbench course. Not a demo.

## Architecture

```
User / Frontend / HIS
        |
   FastAPI  /api/v1/chat
        |
  Input guardrails
        |
 LangGraph Supervisor
   ├── Triage Agent
   ├── Appointment Agent
   ├── Insurance Agent
   └── Drug Safety Agent
        |
  Output audit + HITL
        |
   LangSmith Tracing
```

## Quick start

```bash
git clone https://github.com/hevenwus/hospital-agent-workbench.git
cd hospital-agent-workbench
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # set DEEPSEEK_API_KEY
uvicorn app.main:app --reload --port 8000
```

- Docs: http://localhost:8000/docs
- Health: http://localhost:8000/api/v1/health

```bash
curl -X POST http://localhost:8000/api/v1/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"我头痛两天了，能吃阿司匹林吗？想挂神经内科"}'
```

## Layout

- `app/agents/` — LLM, tools, RAG, guardrails, supervisor graph
- `app/api/` — FastAPI routes (`/chat`, `/hitl/decide`, `/sessions`, `/health`)
- `knowledge/` — medical knowledge JSON
- `eval/` — evaluation script
- `Dockerfile` + `docker-compose.yml`

## Safety

This system does **not** replace licensed physicians. Do not use for real diagnosis or prescriptions without proper compliance, audit logging, and clinical oversight.

## License

MIT
