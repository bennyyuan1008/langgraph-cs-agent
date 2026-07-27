# 🤖 Smart CS Agent

> A production-grade multi-agent customer service system powered by LangGraph — featuring supervisor orchestration, RAG knowledge retrieval, tiered memory, MCP tool protocol, and OpenTelemetry tracing.

[![Python](https://img.shields.io/badge/Python-3.11+-blue?logo=python)](https://www.python.org/)
[![LangGraph](https://img.shields.io/badge/LangGraph-0.2+-green)](https://github.com/langchain-ai/langgraph)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)

---

## 📋 Table of Contents

- [Overview](#-overview)
- [System Architecture](#-system-architecture)
- [Core Features](#-core-features)
- [Tech Stack](#-tech-stack)
- [Quick Start](#-quick-start)
- [Security](#-security)
- [License](#-license)

---

## 🎯 Overview

Smart CS Agent is a multi-agent intelligent customer service system designed for financial and e-commerce scenarios. It coordinates multiple specialized AI agents — intent routing, knowledge retrieval, ticket handling, and compliance checking — under a central Supervisor that orchestrates the workflow.

### Key Design Decisions

- **Supervisor pattern** over peer-to-peer agent communication — centralized routing gives you observability, debuggability, and the ability to parallelize sub-tasks
- **Tiered memory** (working → short-term → long-term) — balances latency and persistence, inspired by human cognitive models
- **MCP (Model Context Protocol)** for tool calling — standardized JSON Schema tool definitions so agents auto-discover capabilities without hardcoded dispatch logic
- **Every response passes compliance** — rule engine (fast path, <2ms) + LLM review (thorough path, ~600ms) for financial-grade safety
- **Multi-tenant** by design — data, API, and agent layers all isolate by `enterprise_id`, supporting both KB-level and enterprise-level data boundaries

---

## 🏗️ System Architecture

### High-Level Design

```
User (Web / API / SDK)
        │  HTTP + WebSocket
        ▼
┌──────────────────────┐
│   API Gateway        │  ← Auth, rate limiting, logging
│   (FastAPI)          │
└──────────┬───────────┘
           │
           ▼
┌──────────────────────────────────────────────────┐
│              Supervisor Agent                     │
│  ┌─────────────┐         ┌────────────────────┐  │
│  │ Tiered Memory │         │ OpenTelemetry       │  │
│  │ • Working     │         │ • Span-per-agent    │  │
│  │ • Short (Redis)│        │ • Token tracking    │  │
│  │ • Long (Vector)│        │ • Latency breakdown  │  │
│  └─────────────┘         └────────────────────┘  │
└──────┬──────────┬──────────┬──────────┬──────────┘
       │          │          │          │
       ▼          ▼          ▼          ▼
  ┌─────────┐┌─────────┐┌─────────┐┌─────────┐
  │ Intent   ││Knowledge ││ Ticket   ││Compliance│
  │ Router   ││Retrieval ││ Handler  ││ Checker  │
  │(classify)││(RAG)     ││(CRUD)    ││(rules+LLM)│
  └─────────┘└─────────┘└─────────┘└─────────┘
                  │              │
                  ▼              ▼
           ┌──────────────────────────────┐
           │       MCP Tool Layer          │
           │ Order Query | Ticket CRUD     │
           │ Knowledge Search | Risk Check │
           └──────────────────────────────┘
```

### Request Flow

```
① User: "Where is my order?"
        ↓
② Supervisor analyzes intent → routes
        ↓
③ Intent Router classifies: "order_query"
        ↓
④ Knowledge RAG Agent → queries order via MCP tool
        ↓
⑤ Compliance Checker → validates response safety
        ↓
⑥ Supervisor synthesizes → returns final answer
```

---

## ✨ Core Features

### 1. Supervisor Orchestration

A central Supervisor routes requests to specialized sub-agents, collects results, and synthesizes the final response. Sub-agents are single-responsibility workers — they don't call each other.

| Capability | Description |
|------------|-------------|
| Central routing | Supervisor decides which agents to invoke based on intent |
| Parallel dispatch | Independent sub-tasks run concurrently |
| Human-in-the-Loop | Sensitive operations pause for manual approval |
| Checkpoint / resume | LangGraph Checkpointer enables conversation pause-and-resume |

### 2. Tiered Memory System

| Tier | Storage | Lifetime | Latency | Purpose |
|------|---------|----------|---------|---------|
| **Working** | In-process dict | Single request | <1ms | Current reasoning context, routing state |
| **Short-term** | Redis | TTL 30 min | 1-5ms | Multi-turn conversation (last 20 turns) |
| **Long-term** | Chroma vector DB | Permanent | 10-50ms | Knowledge base, user profiles, historical tickets |

### 3. MCP Tool Protocol

Tools are defined with JSON Schema so agents discover capabilities dynamically — no hardcoded dispatch.

```json
{
  "name": "order_query",
  "description": "Query order status and shipping info",
  "inputSchema": {
    "type": "object",
    "properties": {
      "order_id": {"type": "string", "description": "Order ID, e.g. ORD-2024-001"},
      "user_id":  {"type": "string", "description": "User ID for authorization"}
    },
    "required": ["order_id", "user_id"]
  }
}
```

**Available tools:** `order_query`, `ticket_create`, `ticket_update`, `risk_check`, `kb_search`, `user_profile`

### 4. RAG Knowledge Retrieval

Retrieval-Augmented Generation pipeline prevents hallucination by grounding answers in retrieved documents:

```
User question: "How do I get a refund?"
    ↓ Query rewriting (expand keywords)
"refund policy application process timeline"
    ↓ Embedding (1536-dim vector)
    ↓ Vector search (Top-5 candidates)
    ↓ Re-rank (LLM scores relevance → Top-3)
    ↓ Context injection (documents + question)
    ↓ LLM generation (grounded answer)
Final answer + source citations
```

### 5. OpenTelemetry Tracing

Full observability into every request — which agents were called, latency per agent, token consumption:

```
[Root] user_request (total: 2.8s, tokens: 1850)
  ├── supervisor.route_decision     → 800ms,  150 tokens
  ├── knowledge_rag.process         → 1.9s
  │   ├── rag.query_rewrite         → 200ms
  │   ├── rag.vector_search         →  15ms
  │   ├── rag.rerank                → 5s
  │   └── rag.generate_answer       → 1200ms, 1200 tokens
  ├── compliance_checker.process    → 600ms,  400 tokens
  └── supervisor.synthesize         →  50ms
```

### 6. Compliance Review

Designed for financial scenarios:
- **Sensitive word detection** — pattern-based, sub-millisecond
- **PII protection** — masks ID numbers, bank cards, phone numbers
- **Access control** — prevents prompt injection and privilege escalation
- **Two-tier review** — rule engine (fast, <2ms) + LLM review (thorough, ~600ms)

### 7. Multi-Tenant Architecture

All data is isolated by `enterprise_id` across tiers:

| Layer | Isolation | Implementation |
|-------|-----------|----------------|
| **API** | JWT-scoped | `get_current_enterprise` dependency injects `enterprise_id` from token |
| **Agents** | State propagation | `enterprise_id` flows through `AgentState`, agents pass it to storage |
| **Knowledge** | KB-level | Labels with `(enterprise_id, kb_id)`, queries filtered by `where` clause |
| **Memory** | Redis/Chroma | Key prefix `{enterprise_id}:{user_id}:{session_id}` |
| **Tickets** | SQLite | `enterprise_id` column, queries filtered by tenant |
| **Checkpoints** | LangGraph | `thread_id` embeds `user_id` to separate checkpoint namespaces |

---

## 🛠️ Tech Stack

| Layer | Technology | Notes |
|-------|-----------|-------|
| **Agent framework** | LangGraph | StateGraph-based orchestration |
| **LLM** | GPT-4o / Claude 3.5 | Configurable via env |
| **API** | FastAPI | Async, WebSocket real-time push |
| **Vector DB** | Chroma | Embedding-based semantic search |
| **Cache / short-term memory** | Redis | TTL-based session storage |
| **Tracing** | OpenTelemetry + Jaeger | Span-per-agent observability |
| **Tool protocol** | MCP (Model Context Protocol) | Standardized tool definitions |
| **Container** | Docker + Docker Compose | One-command setup |

---

## 🚀 Quick Start

### Prerequisites

- Python 3.11+
- An LLM API key (OpenAI-compatible)
- Docker (optional, for Redis + Jaeger)

### Option 1: Docker Compose (recommended)

```bash
# Clone the repo
git clone https://github.com/bennyyuan1008/smart-cs-agent.git
cd smart-cs-agent

# Configure your API key
cp src/.env.example src/.env
# Edit src/.env — set OPENAI_API_KEY

# Start all services
docker compose up -d

# Register a test enterprise + admin user
docker compose exec python-agent python scripts/register_enterprise.py quick-setup \
    --enterprise-id ent-demo --name "Demo Corp" \
    --admin-username admin --admin-password admin123

# Access
# API docs:  http://localhost:8000/docs
# Jaeger UI: http://localhost:16686
```

### Option 2: Run directly

```bash
cd src

# Install dependencies
pip install -r requirements.txt

# Configure
cp .env.example .env
# Edit .env — minimum required:
#   OPENAI_API_KEY=your-key
#   OPENAI_BASE_URL=https://api.openai.com/v1

# Start the server
uvicorn api.main:app --reload --port 8000
```

### Test the API

```bash
# In a separate terminal — register a test enterprise + admin user
cd src
python scripts/register_enterprise.py quick-setup \
    --enterprise-id ent-demo --name "Demo Corp" \
    --admin-username admin --admin-password admin123

# Login to get a JWT token
TOKEN=$(curl -s http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"enterprise_id": "ent-demo", "username": "admin", "password": "admin123"}' | \
  python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

# Chat with the system
curl -X POST http://localhost:8000/api/chat \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"message": "I want to check my order status"}'
```

---

## 🔒 Security

- This project contains **no real API keys, tokens, or passwords**
- All sensitive configuration is injected via environment variables (see `.env.example`)
- Never commit `.env` files containing real credentials to version control
- `.env.example` contains placeholder values only — do not use them as-is

---

## 📄 License

[MIT License](./LICENSE) — free to use, modify, and distribute. Retain the original copyright notice.

---

<div align="center">

**If this project helps you, consider giving it a ⭐!**

</div>
