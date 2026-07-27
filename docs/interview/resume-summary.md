# 项目简历总结

## 项目名称

**Smart CS Agent — 基于 LangGraph 的多 Agent 智能客服系统**

## 一句话概括

设计并实现了一个生产级多 Agent 智能客服系统，采用 Supervisor 编排模式协调 4 个专业 AI Agent 协同工作，支持 RAG 知识检索、三层记忆架构、MCP 工具协议、合规审查和全链路追踪。

## 简历项目描述（STAR 格式）

### 版本 A：通用后端/算法岗（~120 字）

> **Smart CS Agent — 多 Agent 智能客服系统**
>
> - 基于 **LangGraph StateGraph** 构建 Supervisor 编排引擎，协调意图路由、知识检索（RAG）、工单处理和合规审查 4 个专业 Agent 协同完成客服任务
> - 设计了三层记忆架构：**进程内工作记忆**（<1ms）、**Redis 短期记忆**（TTL 30min）、**Chroma 向量长期记忆**（BGE 中文 Embedding），实现多轮对话上下文管理和知识库语义检索
> - 实现了 **MCP (Model Context Protocol)** 工具协议层，支持 JSON Schema 定义工具、Agent 动态发现和调用；合规审查采用规则引擎（<2ms）+ LLM 深度审查两阶段流水线
> - 集成 **OpenTelemetry + Jaeger** 全链路追踪，每个 Agent 调用独立 Span，追踪延迟和 Token 消耗；支持 LangGraph Checkpoint 断点续接和 Human-in-the-Loop 人工审核
> - 后端使用 **FastAPI + WebSocket**，多租户架构按 enterprise_id/user_id 三层隔离，Docker Compose 一键部署

### 版本 B：Python/AI 工程岗（~100 字，更精炼）

> **Smart CS Agent — LangGraph 多 Agent 客服系统**
>
> - 使用 **LangGraph StateGraph** 实现 Supervisor 编排的多 Agent 协作系统，包含意图路由 Gatekeeper、RAG 知识检索、工单 CRUD 和两阶段合规审查
> - 自研三层记忆系统：进程内工作记忆 + Redis 短期记忆（滑动窗口）+ Chroma 向量长期记忆（BGE ONNX Embedding），支持多租户隔离
> - 实现 **MCP 标准协议**工具服务器（JSON-RPC 2.0），支持工具动态注册/发现/调用，5 个业务工具覆盖订单查询、工单、风控、知识搜索
> - **FastAPI** 异步后端 + WebSocket 实时推送 + JWT 认证，Docker Compose 一键部署

### 版本 C：英文版（适合外企/远程岗位）

> **Smart CS Agent — Multi-Agent Customer Service System**
>
> - Built a Supervisor-orchestrated multi-agent system with **LangGraph StateGraph**, coordinating intent routing, RAG knowledge retrieval, ticket handling, and compliance review agents
> - Designed a **three-tier memory architecture**: in-process working memory (<1ms), Redis-backed short-term memory (TTL-based sliding window), and Chroma vector long-term memory (BGE embeddings for semantic search)
> - Implemented **Model Context Protocol (MCP)** tool server with JSON-RPC 2.0 transport, enabling dynamic tool discovery; two-tier compliance review combining regex rule engine (<2ms) with LLM deep inspection
> - Integrated **OpenTelemetry + Jaeger** for per-agent span tracing (latency + token tracking); **LangGraph Checkpoint** for conversation pause/resume; Human-in-the-Loop for sensitive operations
> - **FastAPI** async backend with WebSocket real-time push, JWT auth, multi-tenant architecture, and Docker Compose one-command deployment

---

## 面试自我介绍中的项目介绍（口述版，约 60 秒）

> 我做了一个基于 LangGraph 的多 Agent 智能客服系统。核心是 Supervisor 编排模式——由一个中央协调器根据用户意图，把请求路由到不同的专业 Agent 去处理，比如知识检索走 RAG pipeline、业务办理走工单 Agent，所有回复必须经过合规审查节点。
>
> 技术上有几个亮点：一是三层记忆架构，从进程内存到 Redis 到向量数据库，平衡了延迟和持久化需求；二是用 MCP 标准协议来做工具调用，Agent 能动态发现工具能力而不需要硬编码；三是合规审查用了两阶段设计——规则引擎先做毫秒级快速过滤，再走 LLM 深度审查。
>
> 工程上也做了全链路追踪、断点续接、多租户隔离这些生产环境必备的能力。后端是 FastAPI + WebSocket，用 Docker Compose 一键部署。

---

## 技术关键词（简历技能标签）

`LangGraph` `StateGraph` `Supervisor Pattern` `RAG` `Chroma` `BGE Embedding` `MCP Protocol` `JSON-RPC` `Redis` `FastAPI` `WebSocket` `OpenTelemetry` `Jaeger` `JWT` `Docker` `Multi-Tenant` `Human-in-the-Loop` `Checkpoint`
