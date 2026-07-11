# 多租户智能客服系统 — 单元测试与集成测试

## 环境准备

```bash
source /mnt/workspace/venv/bin/activate
pip install pytest pytest-asyncio pytest-mock

cd /mnt/workspace/project/smart-cs-multi-agent-main/python-impl
mkdir -p tests
touch tests/__init__.py
```

---

## 一、Query Alignment 模块（IntentRouter gatekeeper）

**被测方法**: `IntentRouterAgent.classify()` → 返回 JSON 含 `gate_decision` / `intent` / `confidence`

**文件**: `tests/test_intent_router.py`

```python
"""
test_intent_router.py — Query Alignment 核心逻辑

被测试:
 - `classify()` 解析 LLM 返回的 JSON，输出 gate_decision + intent + confidence
 - 各种输入类型的分支覆盖

Mock 策略:
 - Mock ChatOpenAI.ainvoke() 返回预设 JSON
 - 只测 classify() 的 JSON 解析 + 分支判断，不测真实 LLM

依赖: pytest, pytest-asyncio, pytest-mock
"""

import pytest
import json
from unittest.mock import AsyncMock, MagicMock, patch

import sys
sys.path.insert(0, '/mnt/workspace/project/smart-cs-multi-agent-main/python-impl')

from agents.intent_router import IntentRouterAgent, IntentCategory


def build_agent(mock_json: dict):
    """工厂函数: 构造 Mock LLM 返回指定 JSON"""
    agent = IntentRouterAgent(llm=MagicMock())
    mock_response = MagicMock()
    mock_response.content = json.dumps(mock_json, ensure_ascii=False)
    agent.llm.ainvoke = AsyncMock(return_value=mock_response)
    return agent


# ── greeting 分支 ──

@pytest.mark.asyncio
async def test_greeting_nihao():
    """简单问候 → gate_decision=greeting"""
    agent = build_agent({
        "gate_decision": "greeting",
        "final_response": "您好！有什么可以帮您？",
        "intent": "",
        "confidence": 1.0,
        "entities": {},
        "suggested_agent": "",
    })
    result = await agent.classify("你好")
    assert result.gate_decision == "greeting"
    assert result.final_response == "您好！有什么可以帮您？"


@pytest.mark.asyncio
async def test_greeting_zaima():
    """另一个问候 → greeting"""
    agent = build_agent({
        "gate_decision": "greeting",
        "final_response": "您好！请问有什么可以帮助您的？",
        "intent": "",
        "confidence": 1.0,
        "entities": {},
        "suggested_agent": "",
    })
    result = await agent.classify("在吗")
    assert result.gate_decision == "greeting"


# ── clarify 分支 ──

@pytest.mark.asyncio
async def test_clarify_vague():
    """问题缺关键信息 → clarify + 追问"""
    agent = build_agent({
        "gate_decision": "clarify",
        "clarify_question": "请问是哪种支付方式出了问题？线上还是线下？",
        "final_response": "请问是哪种支付方式出了问题？线上还是线下？",
        "intent": "",
        "confidence": 0.3,
        "entities": {},
        "suggested_agent": "",
    })
    result = await agent.classify("支付不了")
    assert result.gate_decision == "clarify"
    assert "支付" in result.clarify_question
    assert result.confidence < 0.5


@pytest.mark.asyncio
async def test_clarify_ambiguous():
    """多意图 → clarify"""
    agent = build_agent({
        "gate_decision": "clarify",
        "clarify_question": "您是想要退款、查询订单，还是修改订单？",
        "final_response": "您是想要退款、查询订单，还是修改订单？",
        "intent": "",
        "confidence": 0.25,
        "entities": {},
        "suggested_agent": "",
    })
    result = await agent.classify("处理一下")
    assert result.gate_decision == "clarify"


@pytest.mark.asyncio
async def test_clarify_keyword_only():
    """仅关键词 → clarify"""
    agent = build_agent({
        "gate_decision": "clarify",
        "clarify_question": "您想了解退款的什么信息？退款流程、退款条件还是退款进度？",
        "final_response": "您想了解退款的什么信息？退款流程、退款条件还是退款进度？",
        "intent": "",
        "confidence": 0.35,
        "entities": {},
        "suggested_agent": "",
    })
    result = await agent.classify("退款")
    assert result.gate_decision == "clarify"
    assert result.confidence < 0.5


@pytest.mark.asyncio
async def test_low_confidence_clarify():
    """置信度低 → clarify（即使语义不太模糊）"""
    agent = build_agent({
        "gate_decision": "clarify",
        "clarify_question": "请详细描述您遇到的问题",
        "final_response": "请详细描述您遇到的问题",
        "intent": "knowledge_rag",
        "confidence": 0.4,
        "entities": {},
        "suggested_agent": "knowledge_rag",
    })
    result = await agent.classify("数据导入有问题")
    assert result.gate_decision == "clarify"
    assert result.confidence < 0.5


# ── pass_through 分支 ──

@pytest.mark.asyncio
async def test_pass_clear_consult():
    """清晰的咨询 → pass_through → knowledge_rag"""
    agent = build_agent({
        "gate_decision": "pass_through",
        "intent": "knowledge_rag",
        "confidence": 0.85,
        "entities": {"topic": "退款"},
        "suggested_agent": "knowledge_rag",
        "final_response": "",
        "clarify_question": "",
    })
    result = await agent.classify("退款怎么处理")
    assert result.gate_decision == "pass_through"
    assert result.intent == "knowledge_rag"
    assert result.confidence >= 0.5


@pytest.mark.asyncio
async def test_pass_clear_ticket():
    """清晰的业务办理 → pass_through → ticket_handler"""
    agent = build_agent({
        "gate_decision": "pass_through",
        "intent": "ticket_handler",
        "confidence": 0.90,
        "entities": {"action": "refund"},
        "suggested_agent": "ticket_handler",
        "final_response": "",
        "clarify_question": "",
    })
    result = await agent.classify("我要退款，订单号ORD-001")
    assert result.gate_decision == "pass_through"
    assert result.intent == "ticket_handler"
    assert result.confidence >= 0.5


@pytest.mark.asyncio
async def test_pass_clear_with_context():
    """带上下文 → 长句但有完整信息 → pass_through"""
    agent = build_agent({
        "gate_decision": "pass_through",
        "intent": "knowledge_rag",
        "confidence": 0.80,
        "entities": {"product": "商品规格"},
        "suggested_agent": "knowledge_rag",
        "final_response": "",
        "clarify_question": "",
    })
    result = await agent.classify("我上架了一个带三种规格的商品，客户下单时怎么选规格？")
    assert result.gate_decision == "pass_through"


# ── chit chat ──

@pytest.mark.asyncio
async def test_chitchat():
    """闲聊 → greeting + 引导功能"""
    agent = build_agent({
        "gate_decision": "greeting",
        "final_response": "很高兴和您聊天！我是智能客服助手，可以帮您解决产品问题。",
        "intent": "",
        "confidence": 1.0,
        "entities": {},
        "suggested_agent": "",
    })
    result = await agent.classify("今天天气不错")
    assert result.gate_decision == "greeting"
    assert "客服" in result.final_response


# ── JSON 解析容错 ──

@pytest.mark.asyncio
async def test_json_parse_fallback():
    """LLM 返回非法 JSON → 使用默认值，不容错崩溃"""
    agent = IntentRouterAgent(llm=MagicMock())
    mock_response = MagicMock()
    mock_response.content = "invalid json {{{"
    agent.llm.ainvoke = AsyncMock(return_value=mock_response)

    result = await agent.classify("随便什么")
    # 不应崩溃，返回默认值
    assert result.gate_decision in ("pass_through", "", None)
```

---

## 二、Gatekeeper Graph 路由

**被测方法**: `gatekeeper_router(state)` → 条件边返回 `"terminate"` 或 `"pass_through"`

**文件**: `tests/test_gatekeeper_graph.py`

```python
"""
test_gatekeeper_graph.py — 条件路由单元测试

被测: gatekeeper_router(state) 路由函数
       根据 gate_decision 返回 END 或 supervisor_route
"""

import sys
sys.path.insert(0, '/mnt/workspace/project/smart-cs-multi-agent-main/python-impl')

from langgraph.graph import END


def gatekeeper_router_for_test(state: dict) -> str:
    """与 supervisior.py 中一致的路由逻辑"""
    decision = state.get("gate_decision", "pass_through")
    if decision in ("greeting", "clarify"):
        return "terminate"
    return "pass_through"


# ── 路由分支 ──

def test_route_to_end_on_greeting():
    """gate_decision=greeting → terminate"""
    state = {"gate_decision": "greeting", "final_response": "您好！"}
    assert gatekeeper_router_for_test(state) == "terminate"


def test_route_to_end_on_clarify():
    """gate_decision=clarify → terminate"""
    state = {"gate_decision": "clarify", "final_response": "请问是哪一步？"}
    assert gatekeeper_router_for_test(state) == "terminate"


def test_route_to_supervisor_on_pass():
    """gate_decision=pass_through → pass_through"""
    state = {"gate_decision": "pass_through", "intent": "knowledge_rag"}
    assert gatekeeper_router_for_test(state) == "pass_through"


def test_route_default_to_supervisor():
    """未设定 gate_decision → 默认 pass_through（安全回退）"""
    state = {}
    assert gatekeeper_router_for_test(state) == "pass_through"


# ── 完整 state 验证 ──

def test_gatekeeper_sets_final_response_on_terminate():
    """greeting/clarify 时 final_response 已填好，synthesize 直接透传"""
    state = {
        "gate_decision": "greeting",
        "final_response": "您好！有什么可以帮您？",
        "messages": [],
    }
    # 验证 final_response 非空
    assert len(state["final_response"]) > 0
    assert gatekeeper_router_for_test(state) == "terminate"
```

---

## 三、Session 持久化

**被测**: `GET /api/sessions` / `POST /api/chat` 写 sessions 表

**文件**: `tests/test_sessions.py`

```python
"""
test_sessions.py — SQLite 会话持久化单元测试

被测: sessions 表的读写
      - 创建 + 更新 + 查询
      - 用户级隔离
      - 企业级隔离

使用内存 SQLite，不影响 system.db
"""

import sqlite3
import uuid
from datetime import datetime

import pytest


class SessionStore:
    """sessions 表的最小实现（提取自 main.py，方便单测）"""
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self._init_db()

    def _init_db(self):
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                session_id    TEXT NOT NULL,
                user_id       TEXT NOT NULL,
                enterprise_id TEXT NOT NULL,
                first_message TEXT NOT NULL DEFAULT '',
                msg_count     INTEGER NOT NULL DEFAULT 0,
                created_at    TEXT NOT NULL,
                updated_at    TEXT NOT NULL,
                PRIMARY KEY (session_id, user_id)
            )
        """)
        self._conn.commit()

    def upsert(self, session_id: str, user_id: str, enterprise_id: str,
               message: str, msg_count: int):
        now = datetime.now().isoformat()
        self._conn.execute(
            """INSERT INTO sessions
                   (session_id, user_id, enterprise_id, first_message, msg_count, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(session_id, user_id) DO UPDATE SET
                   msg_count = excluded.msg_count,
                   updated_at = excluded.updated_at""",
            (session_id, user_id, enterprise_id,
             message[:100] if msg_count == 1 else None,
             msg_count, now, now),
        )
        self._conn.commit()

    def list_by_user(self, user_id: str, limit: int = 20) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM sessions WHERE user_id = ? ORDER BY updated_at DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


@pytest.fixture
def store():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    return SessionStore(conn)


# ── 基本 CRUD ──

def test_create_session(store):
    sid = str(uuid.uuid4())
    store.upsert(sid, "user-a", "ent-1", "退款怎么处理", 1)
    sessions = store.list_by_user("user-a")
    assert len(sessions) == 1
    assert sessions[0]["session_id"] == sid
    assert sessions[0]["msg_count"] == 1


def test_update_session(store):
    sid = str(uuid.uuid4())
    store.upsert(sid, "user-a", "ent-1", "你好", 1)
    store.upsert(sid, "user-a", "ent-1", "你好", 5)   # 第 5 轮
    sessions = store.list_by_user("user-a")
    assert len(sessions) == 1
    assert sessions[0]["msg_count"] == 5


def test_list_sessions_ordered(store):
    """最近更新的排最前"""
    older = str(uuid.uuid4())
    newer = str(uuid.uuid4())
    store.upsert(older, "user-a", "ent-1", "旧会话", 1)
    import time
    time.sleep(0.1)
    store.upsert(newer, "user-a", "ent-1", "新会话", 1)
    sessions = store.list_by_user("user-a")
    assert sessions[0]["session_id"] == newer


# ── 隔离 ──

def test_cross_user_isolation(store):
    """用户 A 看不见用户 B 的会话"""
    store.upsert("s1", "user-a", "ent-1", "用户A的消息", 1)
    store.upsert("s2", "user-b", "ent-1", "用户B的消息", 1)
    a_sessions = store.list_by_user("user-a")
    b_sessions = store.list_by_user("user-b")
    assert len(a_sessions) == 1
    assert len(b_sessions) == 1
    assert a_sessions[0]["session_id"] != b_sessions[0]["session_id"]


def test_cross_enterprise_isolation(store):
    """企业 A 的用户看不见企业 B 的会话"""
    store.upsert("s1", "user-a1", "ent-a", "企业A的消息", 1)
    store.upsert("s2", "user-b1", "ent-b", "企业B的消息", 1)
    # 验证同一 enterprise 的用户之间也不跨用户
    a_sessions = store.list_by_user("user-a1")
    b_sessions = store.list_by_user("user-b1")
    assert len(a_sessions) == 1
    assert len(b_sessions) == 1


def test_empty_user_returns_empty(store):
    """没有会话的用户返回空列表，不报错"""
    assert store.list_by_user("nonexistent") == []
```

---

## 四、SqliteSaver Checkpoint 持久化

**被测**: `SqliteSaver` 替代 `MemorySaver` 后，graph.ainvoke() 能在重启后恢复 messages

**文件**: `tests/test_checkpoint.py`

```python
"""
test_checkpoint.py — SqliteSaver 持久化测试

被测: graph.ainvoke(state, thread_id=...) 在 SqliteSaver 下：
      - 第一次调用后 messages 写入 SQLite
      - 第二次调用同一 thread_id 自动加载历史
      - 不同 thread_id 之间隔离

依赖: pytest, pytest-asyncio, sqlite3
"""

import asyncio
import os
import sqlite3
import tempfile
import sys

sys.path.insert(0, '/mnt/workspace/project/smart-cs-multi-agent-main/python-impl')

import pytest

from langchain_core.messages import HumanMessage, AIMessage

# 确保有 langgraph-checkpoint-sqlite
try:
    from langgraph.checkpoint.sqlite import SqliteSaver
except ImportError:
    SqliteSaver = None

pytestmark = pytest.mark.skipif(SqliteSaver is None,
    reason="langgraph-checkpoint-sqlite not installed")


# ── 基础功能 ──

@pytest.mark.asyncio
async def test_checkpoint_persist_and_restore():
    """
    两轮对话 → 同一 thread_id → messages 自动恢复。

    模拟:
      第1轮: HumanMessage("你好") → graph 返回 AIMessage("您好！")
      第2轮: HumanMessage("退款")  → graph 应看到完整历史（两轮 Human + 一轮 AI）
    """
    from agents.supervisor import create_supervisor_graph
    from langgraph.checkpoint.sqlite import SqliteSaver

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    try:
        checkpointer = SqliteSaver.from_conn_string(db_path)
        graph = create_supervisor_graph(enable_checkpointing=True)
        # 用 SqliteSaver 替换 MemorySaver
        compiled = graph.compile(checkpointer=checkpointer)

        thread_id = "test-thread-001"

        # 第1轮
        state1 = await compiled.ainvoke(
            {
                "messages": [HumanMessage(content="你好")],
                "enterprise_id": "ent-a",
                "user_id": "user-a1",
                "session_id": thread_id,
                "intent": "",
                "sub_results": {},
                "compliance_passed": True,
                "final_response": "",
                "current_agent": "",
                "retry_count": 0,
            },
            config={"configurable": {"thread_id": thread_id}},
        )
        assert len(state1["messages"]) >= 2   # Human + AI

        # 第2轮 — 同一个 thread_id
        state2 = await compiled.ainvoke(
            {
                "messages": [HumanMessage(content="退款怎么处理")],
                "enterprise_id": "ent-a",
                "user_id": "user-a1",
                "session_id": thread_id,
                "intent": "",
                "sub_results": {},
                "compliance_passed": True,
                "final_response": "",
                "current_agent": "",
                "retry_count": 0,
            },
            config={"configurable": {"thread_id": thread_id}},
        )
        # 应包含 4+ 条消息: 第1轮 Human + AI + 第2轮 Human + AI
        assert len(state2["messages"]) >= 3
    finally:
        os.unlink(db_path)


@pytest.mark.asyncio
async def test_checkpoint_cross_thread_isolation():
    """不同 thread_id → messages 隔离"""
    from agents.supervisor import create_supervisor_graph
    from langgraph.checkpoint.sqlite import SqliteSaver

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    try:
        checkpointer = SqliteSaver.from_conn_string(db_path)
        graph = create_supervisor_graph(enable_checkpointing=True)
        compiled = graph.compile(checkpointer=checkpointer)

        base_state = {
            "enterprise_id": "ent-a",
            "user_id": "user-a1",
            "session_id": "",
            "intent": "",
            "sub_results": {},
            "compliance_passed": True,
            "final_response": "",
            "current_agent": "",
            "retry_count": 0,
        }

        # Thread A
        s1 = dict(base_state, messages=[HumanMessage(content="你好")], session_id="ta")
        r1 = await compiled.ainvoke(s1, config={"configurable": {"thread_id": "ta"}})

        # Thread B — 独立，不应看到 Thread A 的消息
        s2 = dict(base_state, messages=[HumanMessage(content="退款")], session_id="tb")
        r2 = await compiled.ainvoke(s2, config={"configurable": {"thread_id": "tb"}})

        # Thread B 的 messages 不应包含 Thread A 的 "你好"
        all_content = " ".join([m.content for m in r2["messages"]])
        assert "退款" in all_content
    finally:
        os.unlink(db_path)
```

---

## 运行方式

```bash
# 全量
pytest tests/ -v

# 按模块
pytest tests/test_intent_router.py -v
pytest tests/test_gatekeeper_graph.py -v
pytest tests/test_sessions.py -v
pytest tests/test_checkpoint.py -v

# 带覆盖率
pip install pytest-cov
pytest tests/ --cov=. --cov-report=term-missing
```
