# 面试问答 — Smart CS Agent 多 Agent 智能客服系统

> 基于真实代码的深度面试准备。每个问题都来自面试官的常见追问，答案基于项目实际实现。

---

## 目录

1. [架构设计](#1-架构设计)
2. [LangGraph & Supervisor 编排](#2-langgraph--supervisor-编排)
3. [记忆系统](#3-记忆系统)
4. [RAG 知识检索](#4-rag-知识检索)
5. [MCP 工具协议](#5-mcp-工具协议)
6. [合规审查](#6-合规审查)
7. [工程实践](#7-工程实践)
8. [开放性问题](#8-开放性问题)

---

## 1. 架构设计

### Q1: 为什么选择 Supervisor 编排模式而不是让 Agent 之间直接互相调用？

**答：** Supervisor 模式有四个关键优势：

1. **集中可控**：所有路由决策在 Supervisor 一个节点完成，出问题时容易定位。如果 Agent 之间互相调用会形成网状依赖，调试极其困难。
2. **避免循环依赖**：在 peer-to-peer 模式下，Agent A 调用 Agent B，B 又可能调回 A，形成无限循环。Supervisor 的 DAG 拓扑天然避免。
3. **并行调度**：Supervisor 可以同时派发多个子 Agent 并行执行。比如一个请求同时需要查知识库和创建工单，两个 Agent 可以并发跑。
4. **统一拦截点**：所有回复强制经过合规审查——这个约束是图拓扑保证的，不是代码里 if-else 实现的，不可能被遗漏。

实际代码中图结构是：
```
intent_router → supervisor_route → [knowledge_rag | ticket_handler | compliance_check]
                                      ↓
                                 compliance_check → synthesize → END
```
所有子 Agent 的出边都指向 `compliance_check`，从拓扑上保证了"不审查不出站"。

---

### Q2: Gatekeeper 是什么？为什么要在 Supervisor 前面加这一层？

**答：** Gatekeeper（入口守门人）是 Supervisor 前面的过滤节点，做三件事：

- **问候拦截**："你好"、"在吗" 直接回复，不浪费后续 LLM 调用
- **追问引导**：用户输入太模糊（如只发"退款"），直接追问澄清，不走完整流程
- **意图分类 + 放行**：清晰的问题才进入完整的 Agent 链路

**为什么需要？** 主要是省 Token 和延迟。每个经过完整链路的请求消耗 1500+ Token，Gatekeeper 一次 LLM 调用（~300 Token）就能判断值不值得走。实测可以拦截 30-40% 的无效请求。

关键代码在 [intent_router.py](../../src/agents/intent_router.py)：
```python
def gatekeeper_router(state: AgentState) -> str:
    gate_decision = state.get("gate_decision", "pass_through")
    if gate_decision in ("greeting", "clarify"):
        return "terminate"   # 直接 END
    return "pass_through"
```

---

### Q3: 从头到尾描述一次完整的请求处理流程。

**答：** 以用户说"我的订单 ORD-2024-001 什么时候到？"为例：

1. **API 层**（FastAPI）：接收 POST `/chat`，提取 `user_id`、`enterprise_id`、`message`，构造初始 `AgentState`
2. **Gatekeeper**：LLM 分析 → `gate_decision: "pass_through"`, `intent: "knowledge_rag"`, `confidence: 0.92`
3. **Supervisor route_decision**：读 state 的 intent，写入 working_memory，透传
4. **条件路由** → 进入 KnowledgeRAGAgent
5. **KnowledgeRAGAgent**：Query 改写 → Chroma 向量检索（按 enterprise_id 过滤）→ LLM 重排序 → 基于文档生成回答
6. **Compliance Checker**：规则引擎扫 PII/敏感词 → LLM 深度审查 → 通过
7. **Supervisor synthesize**：汇总 sub_results，生成 final_response
8. **返回**：`graph.ainvoke()` 一次性返回结果 + 持久化到 checkpoint

全程 OpenTelemetry 记录 7 个 Span，可在 Jaeger UI 查看火焰图。

---

## 2. LangGraph & Supervisor 编排

### Q4: LangGraph 的 StateGraph 是怎么工作的？

**答：** StateGraph 是一个**有向有环图的状态机**，三个核心概念：

1. **State**：共享字典（本项目用 `TypedDict`），所有节点可读写。`messages` 字段使用 `add_messages` reducer 自动追加而非覆盖。
2. **Node**：处理函数，签名是 `(State) -> State`。本项目有 6 个节点。
3. **Edge**：普通边（`add_edge`）无条件跳转；条件边（`add_conditional_edges`）根据 State 动态选下一个节点。

```python
graph = StateGraph(AgentState)
graph.add_node("intent_router", intent_router.process)
graph.set_entry_point("intent_router")
graph.add_conditional_edges("intent_router", gatekeeper_router, {
    "terminate": END, "pass_through": "supervisor_route"
})
return graph.compile(checkpointer=checkpointer)
```

---

### Q5: Checkpoint 是什么？你们怎么用的？

**答：** Checkpoint 是 LangGraph 的状态快照机制。图执行到每个节点后自动保存当前 State。

本项目用 `AsyncSqliteSaver` 持久化到 SQLite：
```python
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
async with AsyncSqliteSaver.from_conn_string(db_path) as checkpointer:
    graph = create_supervisor_graph(..., checkpointer=checkpointer)
```

**两个核心价值：**
1. **断点续接**：用户刷新页面后能从中断的节点继续，不丢上下文
2. **Human-in-the-Loop**：敏感操作可 interrupt 暂停，人工确认后 resume

实际代码还做了旧格式兼容——早期 `MemorySaver` 和新的 `AsyncSqliteSaver` 都能正确恢复状态。

---

### Q6: Agent 之间怎么通信？State 里放了什么？

**答：** Agent 不直接通信，通过共享 `AgentState` 完成——**黑板模式（Blackboard Pattern）**。

```python
class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]  # 对话历史
    enterprise_id: str       # 多租户
    user_id: str             # 用户 ID
    session_id: str          # 会话 ID
    intent: str              # 路由意图
    gate_decision: str       # Gatekeeper 决策
    sub_results: dict        # 各 Agent 的处理结果
    compliance_passed: bool  # 合规状态
    final_response: str      # 最终回复
    current_agent: str       # 当前 Agent（追踪用）
    retry_count: int         # 重试计数
```

每个子 Agent 的 `process()` 方法从 state 读输入，把自己的结果写入 `state["sub_results"][agent_name]`，Supervisor 最后汇总。通用模式：

```python
return {
    **state,
    "sub_results": {
        **state.get("sub_results", {}),
        "agent_name": result,
    },
}
```

用 `**` 展开保证不丢其他 Agent 的数据。

---

## 3. 记忆系统

### Q7: 为什么设计三层记忆？

**答：** 灵感来自人类认知模型，核心思路是**热数据近计算、冷数据近存储**：

| 层 | 存储 | 延迟 | 生命周期 | 用途 |
|---|------|------|---------|------|
| 工作记忆 | 进程 dict | <1ms | 单次请求 | 推理中间状态、路由决策上下文 |
| 短期记忆 | Redis | 1-5ms | TTL 30min | 多轮对话连续性，最近 20 轮 |
| 长期记忆 | Chroma 向量库 | 10-50ms | 永久 | 知识库语义检索、用户画像 |

**为什么不能只用一层？** 全放进程内存 → 重启丢失；全放 Redis → 不支持语义搜索且成本高；全放向量库 → 每次读对话历史要走向量检索，延迟太高。

---

### Q8: 工作记忆怎么保证线程安全？

**答：** `defaultdict` + `threading.Lock`：

```python
class WorkingMemory:
    def __init__(self):
        self._store: dict[str, list[dict]] = defaultdict(list)
        self._context: dict[str, dict] = defaultdict(dict)
        self._lock = threading.Lock()
```

- `update()` 加 `with self._lock:` 保护并发写
- Key 按 `{enterprise_id}:{user_id}:{session_id}` 三层隔离
- 每个 session 最多 50 条，防内存泄漏
- `get_context()` 返回 dict 副本，避免外部修改污染内部

---

### Q9: 短期记忆 Redis 不可用时怎么办？

**答：** 代码有完整的内存 fallback：

```python
async def add_message(self, ...):
    r = await self._get_redis()
    if r is not None:
        # Redis 路径：rpush + ltrim + expire
        ...
    else:
        # 内存 fallback：dict 存储
        self._fallback_store[fkey].append(message)
```

Redis 不可用时自动切到进程内 `_fallback_store`，系统不会崩溃。失去持久化和分布式能力，但功能可用。

---

### Q10: 长期记忆为什么选 Chroma 而不是 Pinecone/Weaviate/Milvus？

**答：**
1. **轻量级**：`pip install chromadb` 就能用，不需要单独部署服务
2. **持久化**：`PersistentClient` 自动持久化，重启不丢
3. **自定义 Embedding**：接入 BGE 中文 ONNX 模型，CPU 推理
4. **元数据过滤**：`where` 条件天然支持 enterprise_id 和 kb_id 过滤

生产环境百万级以上可迁 Milvus。`LongTermMemory` 是独立抽象，换底层只改一个类。

---

## 4. RAG 知识检索

### Q11: 描述 RAG pipeline 的完整流程。

**答：** 5 个阶段：

1. **Query 改写**：LLM 把口语化问题改写为检索友好的查询（"怎么退款" → "退款申请流程 政策 条件 时限"）
2. **多源向量检索**：按 enterprise_id + kb_id 多路检索，去重合并，相似度排序 Top-5
3. **LLM 重排序**：Top-5 向量距离排序不一定准，再用 LLM 评估相关性选出 Top-3
4. **上下文注入**：Top-3 文档片段拼接 prompt，标注来源
5. **生成回答**：严格基于文档，没有的信息明确告知；金融场景强制附加风险提示

---

### Q12: 文档分块为什么要有 overlap？

**答：** 如果严格切分不重叠，完整语义可能被切到两个块里。比如"退款条件：1. xxx 2. xxx 3. xxx"，条件 3 可能落在下一个块，单独检索时上下文不完整。128 字符的重叠窗口确保关键信息不会在边界丢失。

实现中优先按段落分割，段落过长再按句子分，最大限度保持语义完整性。

---

### Q13: RAG 的"幻觉"问题怎么处理？

**答：** 三个机制：

1. **强制来源标注**：回答末尾必须标注引用来源，编造的内容来源标注不上
2. **不确定性声明**：文档不包含相关信息时，明确说"知识库中暂未找到相关信息，建议转人工"
3. **合规审查兜底**：即使 RAG 生成了不准确的回答，合规节点的规则引擎会拦截违规表述

---

## 5. MCP 工具协议

### Q14: 什么是 MCP？为什么不用直接函数调用？

**答：** MCP（Model Context Protocol）用 JSON Schema 自描述工具，Agent 动态发现和调用。

| 维度 | 直接函数调用 | MCP 协议 |
|------|-----------|---------|
| 新增工具 | 改 Agent 代码 + 重部署 | 注册到 MCP Server，Agent 自动发现 |
| 参数校验 | 手动实现 | JSON Schema 自动校验 |
| 调用追踪 | 手动埋点 | 协议层统一记录 |
| 跨语言 | Python 函数只能 Python 调 | JSON-RPC 跨语言通用 |
| 权限控制 | 散落各处 | 协议层统一控制 |

项目实现了三层：**工具定义层**（ToolDefinition）、**服务端**（MCPToolServer，注册/发现/调用/日志）、**传输层**（JSON-RPC 2.0）。

---

### Q15: 工具注册为什么用装饰器模式？

**答：** 装饰器让工具定义和实现放一起，可读性好：

```python
@server.register(
    name="risk_check",
    description="风控接口 — 检查交易/操作的风险等级",
    input_schema={
        "type": "object",
        "properties": {
            "user_id": {"type": "string"},
            "action": {"type": "string"},
            "amount": {"type": "number"},
        },
        "required": ["user_id", "action"],
    },
    category="compliance",
)
async def risk_check(user_id: str, action: str, amount: float = 0.0) -> dict:
    ...
```

一个函数上同时包含：工具描述（给 LLM 看的）、参数 Schema（JSON Schema 校验）、分类标签（按类别过滤）。比配置文件或远程注册更直观。

---

## 6. 合规审查

### Q16: 两阶段合规审查的设计思路？

**答：** 按延迟和深度分工：

**第一层：规则引擎（<2ms）**
- 敏感金融词检测（"保证收益"、"零风险"等）
- PII 正则匹配（手机号、身份证、银行卡、邮箱）

**第二层：LLM 深度审查（~600ms）**
- 越权承诺、歧视性内容、监管合规用语等规则引擎覆盖不了的场景

**调度策略：**
```python
async def full_check(self, content: str) -> ComplianceResult:
    rule_result = await self.rule_check(content)
    # 规则引擎发现高/严重风险 → 直接返回，不调 LLM
    if not rule_result.passed and rule_result.risk_level in ("high", "critical"):
        return rule_result
    # 规则通过或低风险 → LLM 深度审查
    llm_result = await self.llm_check(content)
    # 取两者中更严重的风险等级
```

核心思想：**快速路径 + 深度路径**。能确定的事用确定性方法，边界 case 才用 LLM。

---

### Q17: PII 脱敏怎么做的？

**答：** 正则匹配 + 中间掩码：

```python
def _mask_match(match):
    text = match.group()
    if len(text) <= 4:
        return "****"
    return text[:3] + "*" * (len(text) - 6) + text[-3:]

for pii_type, pattern in SENSITIVE_PATTERNS.items():
    masked = re.sub(pattern, _mask_match, masked)
```

手机号 `13812345678` → `138*****678`。保留头尾字符用于业务上下文，中间掩码保护隐私。

**为什么不用 LLM？** PII 是模式匹配问题，正则完美解决。LLM 可能漏检（输出有随机性）且延迟高。确定性任务用确定性方法。

---

## 7. 工程实践

### Q18: 全链路追踪能看到什么？

**答：** OpenTelemetry + Jaeger。每个 Agent 方法用 `@trace_agent_call` 装饰器：

```
[Root] user_request (total: 2.8s, tokens: 1850)
  ├── gatekeeper                → 200ms,  80 tokens
  ├── supervisor_route          → 800ms, 150 tokens
  ├── knowledge_rag_process     → 1.9s
  │   ├── rag_query_rewrite     → 200ms
  │   ├── rag_retrieve          →  15ms
  │   ├── rag_rerank            → 500ms
  │   └── rag_generate          → 1200ms, 1200 tokens
  ├── compliance_process        → 600ms,  400 tokens
  │   ├── compliance_rule_check →   2ms
  │   └── compliance_llm_check  → 598ms
  └── supervisor_synthesize     →  50ms
```

三个关键指标：**延迟分布**（哪个 Agent 是瓶颈）、**Token 消耗**（成本归因）、**错误定位**（Span status 标记成败）。

---

### Q19: 多租户怎么隔离？

**答：** 三层隔离：

1. **数据层**：所有存储（SQLite、Chroma metadata、Redis key、WorkingMemory key）都带 `enterprise_id`，查询强制过滤
2. **API 层**：JWT token 携带 `enterprise_id`，FastAPI 依赖注入自动解析
3. **Agent 层**：`AgentState` 携带 `enterprise_id`，Agent 调用存储时透传

工单查询示例：
```python
def query_by_user(self, enterprise_id: str, user_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM tickets WHERE enterprise_id = ? AND user_id = ?",
        (enterprise_id, user_id),
    )
```

旧数据（`enterprise_id = "legacy"`）有迁移兼容，不会因加字段导致旧数据不可见。

---

### Q20: 为什么用 SQLite 而不是 PostgreSQL？

**答：**
1. **零部署**：Python 标准库自带，不需要额外服务
2. **够用**：十万级数据下性能完全没问题，且开启了 WAL 模式
3. **可迁移**：访问逻辑封装在 Store 类里，换 PostgreSQL 只改 Store 实现

---

### Q21: WebSocket 在项目中怎么用的？

**答：** 两套通道：

1. **用户端** `/ws/chat/{session_id}`：对话实时推送，Agent 处理完成后通过 WebSocket 推送结果
2. **管理端** `/ws/admin/tickets/{ticket_id}`：工单状态变更实时通知客服

`ConnectionManager` 自动清理断开连接、支持同一 session 多设备（手机 + PC 同时在线）。

---

## 8. 开放性问题

### Q22: 如果要扩展到每天百万级请求，哪些地方会先成为瓶颈？

**答：** 按优先级：

1. **LLM 调用**（最大瓶颈）：答案缓存（相似问题直接返回缓存）+ Gatekeeper 拦截 + 低优先级请求用便宜模型
2. **Chroma 单机**：迁移到 Milvus 分布式集群
3. **SQLite 写入**：迁移到 PostgreSQL 读写分离
4. **FastAPI 单进程**：Gunicorn + Uvicorn workers + Nginx 负载均衡
5. **Redis 单机**：Redis Cluster 或加本地缓存层

---

### Q23: 如果重新设计，会改变什么？

**答：** 三点：

1. **配置管理**：从 `.env` 迁移到 Pydantic Settings，类型安全 + 启动时校验
2. **可观测性**：加 Prometheus Metrics 和结构化日志，三维观测能力
3. **测试**：加端到端集成测试——用 `graph.invoke()` 验证完整图执行

---

### Q24: 跟 AutoGPT / CrewAI 的设计有什么不同？

**答：**

| 维度 | AutoGPT / CrewAI | 本项目 |
|------|-----------------|--------|
| 编排 | Agent 自主决策（ReAct loop），自由度高 | Supervisor DAG，确定性路由 |
| 场景 | 开放式探索任务 | 客服（确定性 + 合规约束） |
| Token 消耗 | 不可控循环 | 每个请求 Agent 调用次数有上界 |
| 合规 | 难以强制 | 图拓扑保证所有回复必经审查 |

不同场景选不同范式，不存在谁更好。

---

### Q25: 实现过程中最大的技术挑战是什么？

**答：** **状态管理的一致性**。

`AgentState` 在所有节点间共享，每个节点返回新 dict。挑战在于：
- `sub_results` 要在多个节点间合并，不小心会覆盖前面 Agent 的结果
- `messages` 用 `add_messages` reducer 自动追加，但 gatekeeper 的问候回复需要显式写入
- checkpoint 的 `thread_id` 和 session_id 需要对齐

解决方案：每个 Agent 遵循统一的状态更新模式——`**state` 展开 + `**sub_results` 展开 + 写入自己的结果。简单但容易被忽略的工程细节。

---

## 附录：高频追问速查

| 追问 | 一句话回答 |
|------|----------|
| 为什么用 LangGraph 不用 CrewAI？ | 客服需要确定性路由 + 合规强制约束，DAG 拓扑比自由度的 ReAct loop 更适合 |
| Chroma 能支撑多少文档？ | 十万级无压力，百万级建议迁 Milvus |
| 怎么保证 LLM 输出 JSON？ | prompt 强约束 + `json.loads` + 解析失败有默认值 fallback |
| 向量模型为什么选 BGE？ | 中文语义理解 SOTA，ONNX 格式 CPU 推理够快 |
| 工作记忆 50 条限制够吗？ | 只存推理中间状态，不是对话历史，50 步远超过单次实际需要的 5-10 步 |
| 为什么不做流式输出？ | 当前用 `graph.ainvoke()` 一次性返回。原因是图执行涉及多节点编排，流式输出需要等所有子 Agent 完成后才能合成最终结果。后续可以在 synthesize 节点加 token-level streaming |
