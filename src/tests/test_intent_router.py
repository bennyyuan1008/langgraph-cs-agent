"""test_intent_router.py — Query Alignment 核心逻辑"""
import json
import pathlib
import sys
from unittest.mock import AsyncMock, MagicMock

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from agents.intent_router import IntentRouterAgent


def build_agent(mock_json: dict):
    agent = IntentRouterAgent(llm=MagicMock())
    mock_response = MagicMock()
    mock_response.content = json.dumps(mock_json, ensure_ascii=False)
    agent.llm.ainvoke = AsyncMock(return_value=mock_response)
    return agent


@pytest.mark.asyncio
async def test_greeting_nihao():
    agent = build_agent({
        "gate_decision": "greeting", "final_response": "您好！有什么可以帮您？",
        "intent": "", "confidence": 1.0, "entities": {}, "suggested_agent": "",
        "primary_intent": "unknown", "secondary_intent": "", "clarify_question": "",
    })
    r = await agent.classify("你好")
    assert r.gate_decision == "greeting"
    assert "您好" in r.final_response


@pytest.mark.asyncio
async def test_clarify_vague():
    agent = build_agent({
        "gate_decision": "clarify",
        "clarify_question": "请问是哪种支付方式出了问题？",
        "final_response": "请问是哪种支付方式出了问题？",
        "intent": "", "confidence": 0.3, "entities": {}, "suggested_agent": "",
        "primary_intent": "unknown", "secondary_intent": "",
    })
    r = await agent.classify("支付不了")
    assert r.gate_decision == "clarify"
    assert r.confidence < 0.5


@pytest.mark.asyncio
async def test_pass_clear_consult():
    agent = build_agent({
        "gate_decision": "pass_through", "intent": "knowledge_rag",
        "confidence": 0.85, "entities": {"topic": "退款"},
        "suggested_agent": "knowledge_rag",
        "final_response": "", "clarify_question": "",
        "primary_intent": "consultation", "secondary_intent": "product_inquiry",
    })
    r = await agent.classify("退款怎么处理")
    assert r.gate_decision == "pass_through"
    assert r.intent == "knowledge_rag"
    assert r.confidence >= 0.5


@pytest.mark.asyncio
async def test_pass_clear_ticket():
    agent = build_agent({
        "gate_decision": "pass_through", "intent": "ticket_handler",
        "confidence": 0.90, "entities": {},
        "suggested_agent": "ticket_handler",
        "final_response": "", "clarify_question": "",
        "primary_intent": "complaint", "secondary_intent": "refund",
    })
    r = await agent.classify("我要退款，订单号ORD-001")
    assert r.gate_decision == "pass_through"
    assert r.intent == "ticket_handler"


@pytest.mark.asyncio
async def test_chitchat():
    agent = build_agent({
        "gate_decision": "greeting",
        "final_response": "很高兴和您聊天！",
        "intent": "", "confidence": 1.0, "entities": {}, "suggested_agent": "",
        "primary_intent": "unknown", "secondary_intent": "", "clarify_question": "",
    })
    r = await agent.classify("今天天气不错")
    assert r.gate_decision == "greeting"


@pytest.mark.asyncio
async def test_json_parse_fallback():
    agent = IntentRouterAgent(llm=MagicMock())
    mock_response = MagicMock()
    mock_response.content = "invalid json {{{"
    agent.llm.ainvoke = AsyncMock(return_value=mock_response)

    r = await agent.classify("随便什么")
    assert r.gate_decision == "pass_through"


@pytest.mark.asyncio
async def test_gatekeeper_process_greeting():
    agent = build_agent({
        "gate_decision": "greeting", "final_response": "您好！",
        "intent": "", "confidence": 1.0, "entities": {}, "suggested_agent": "",
        "primary_intent": "unknown", "secondary_intent": "", "clarify_question": "",
    })
    from langchain_core.messages import HumanMessage
    state = {"messages": [HumanMessage(content="你好")], "sub_results": {}}
    result = await agent.process(state)
    assert result["gate_decision"] == "greeting"
    assert result["final_response"] == "您好！"


@pytest.mark.asyncio
async def test_gatekeeper_process_pass_through():
    agent = build_agent({
        "gate_decision": "pass_through", "intent": "knowledge_rag",
        "confidence": 0.85, "entities": {}, "suggested_agent": "knowledge_rag",
        "final_response": "", "clarify_question": "",
        "primary_intent": "consultation", "secondary_intent": "product_inquiry",
    })
    from langchain_core.messages import HumanMessage
    state = {"messages": [HumanMessage(content="退款怎么处理")], "sub_results": {}}
    result = await agent.process(state)
    assert result["gate_decision"] == "pass_through"
    assert result["intent"] == "knowledge_rag"


@pytest.mark.asyncio
async def test_empty_messages():
    agent = build_agent({})
    state = {"messages": [], "sub_results": {}}
    result = await agent.process(state)
    assert result["gate_decision"] == "pass_through"
