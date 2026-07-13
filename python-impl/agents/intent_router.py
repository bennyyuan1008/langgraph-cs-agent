"""
意图路由Agent — 用户意图识别 + Query Alignment Gatekeeper
负责分析用户输入，识别意图的同时判断问题质量：
- 清晰 → pass_through → 继续走 sub-agent
- 模糊 → clarify → 生成追问 → 直接返回
- 问候 → greeting → 直接回复 → 直接返回

同时也是 Graph 的入口节点（gatekeeper）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from tracing.otel_config import trace_agent_call


class IntentCategory(str, Enum):
    """一级意图分类"""
    CONSULTATION = "consultation"
    COMPLAINT = "complaint"
    TRANSACTION = "transaction"
    ACCOUNT = "account"
    COMPLIANCE = "compliance"
    UNKNOWN = "unknown"


# ── gate_decision 枚举 ──

GATE_PASS_THROUGH = "pass_through"
GATE_GREETING = "greeting"
GATE_CLARIFY = "clarify"


# ── gatekeeper prompt ──

GATEKEEPER_SYSTEM_PROMPT = """你是一个智能客服系统的前端分析器（Gatekeeper）。

你的职责是：判断用户消息是否足够清晰，是否可以交给下游 Agent 处理。

## 决策规则

### 1. greeting（问候）
用户消息是简单问候、闲聊、无实质业务内容:
- "你好" / "在吗" / "hi" / "hello"
- "今天天气不错" / "你是机器人吗"
- "谢谢" / "再见"
→ gate_decision = "greeting"
→ final_response = 简短回复 + 引导用户提业务问题。如 "您好！有什么可以帮您？"

### 2. clarify（追问）
用户意图不清晰，缺少关键信息，无法准确定位:
- 仅关键词无完整句: "退款" / "支付" / "订单"
- 句子太简略: "支付不了" / "处理一下" / "有问题"
- 多个可能方向无法区分: "帮我弄一下"
- 置信度 confidence < 0.5
→ gate_decision = "clarify"
→ clarify_question = 具体的追问，列出 2-3 个可能的方向让用户选择
→ final_response = clarify_question 的副本

### 3. pass_through（放行）
用户问题清晰，意图明确，信息充足:
- "退款怎么处理"
- "如何设置商品的多规格属性"
- "帮我查工单 TK-20260401-A1B2C3"
- 包含足够上下文的完整句子
→ gate_decision = "pass_through"
→ intent = "knowledge_rag" | "ticket_handler" | "compliance_checker"
→ suggested_agent 同 intent
→ confidence ≥ 0.5

## 输出格式

严格返回以下 JSON，不要输出其他内容：

{
    "gate_decision": "greeting" | "clarify" | "pass_through",
    "final_response": "当 greeting 或 clarify 时的完整回复文本",
    "clarify_question": "当 clarify 时的追问文本",
    "primary_intent": "consultation|complaint|transaction|account|compliance|unknown",
    "secondary_intent": "具体业务子类型",
    "intent": "knowledge_rag|ticket_handler|compliance_checker",
    "confidence": 0.0,
    "entities": {}
}

## 意图路由规则（仅在 pass_through 时生效）
- 知识咨询、产品说明、政策了解、FAQ 查询 → knowledge_rag
- 退款、投诉、工单、业务办理 → ticket_handler
- 合规、风控、敏感操作 → compliance_checker
"""


@dataclass
class GatekeeperResult:
    """Gatekeeper 分析结果"""
    gate_decision: str = ""           # greeting / clarify / pass_through
    final_response: str = ""          # greeting 或 clarify 时的直接回复
    clarify_question: str = ""        # clarify 时的追问文本
    primary_intent: str = "unknown"
    secondary_intent: str = "unknown"
    intent: str = ""                  # knowledge_rag / ticket_handler / compliance_checker
    confidence: float = 0.0
    entities: dict[str, str] = field(default_factory=dict)
    suggested_agent: str = "knowledge_rag"


class IntentRouterAgent:
    """
    意图路由 + Gatekeeper Agent。

    作为 Graph 的入口节点：一次 LLM 调用同时完成
    - gate_decision 判断
    - 意图分类
    - 路由建议
    """

    def __init__(self, llm: ChatOpenAI):
        self.llm = llm

    @trace_agent_call("gatekeeper")
    async def classify(self, user_message: str, history_summary: str = "") -> GatekeeperResult:
        """分析用户消息，返回完整的 gatekeeper 分析结果"""
        prompt_messages = [
            SystemMessage(content=GATEKEEPER_SYSTEM_PROMPT),
        ]
        if history_summary:
            prompt_messages.append(
                SystemMessage(content=f"对话历史摘要: {history_summary}")
            )
        prompt_messages.append(
            HumanMessage(content=f"用户消息: {user_message}")
        )

        response = await self.llm.ainvoke(prompt_messages)

        try:
            result = json.loads(response.content)
        except json.JSONDecodeError:
            # LLM 返回非 JSON，默认放行到 knowledge_rag
            result = {
                "gate_decision": "pass_through",
                "intent": "knowledge_rag",
                "confidence": 0.5,
                "entities": {},
                "primary_intent": "unknown",
                "secondary_intent": "unknown",
                "final_response": "",
                "clarify_question": "",
            }

        return GatekeeperResult(
            gate_decision=result.get("gate_decision", "pass_through"),
            final_response=result.get("final_response", ""),
            clarify_question=result.get("clarify_question", ""),
            primary_intent=result.get("primary_intent", "unknown"),
            secondary_intent=result.get("secondary_intent", "unknown"),
            intent=result.get("intent", "knowledge_rag"),
            confidence=float(result.get("confidence", 0.5)),
            entities=result.get("entities", {}),
            suggested_agent=result.get("intent", "knowledge_rag"),
        )

    @trace_agent_call("gatekeeper_process")
    async def process(self, state: dict[str, Any]) -> dict[str, Any]:
        """
        Graph 入口节点（gatekeeper）。

        流程:
        1. 提取最后一条用户消息
        2. 调用 classify() 做 intent + gate decision
        3. greeting/clarify → 直接设置 final_response → state 更新
        4. pass_through → 设置 intent → state 更新
        """
        messages = state.get("messages", [])
        if not messages:
            return {**state, "gate_decision": "pass_through", "intent": "knowledge_rag"}

        last_message = messages[-1].content if messages else ""

        # 构建对话历史摘要（取最近 5 轮）
        history_summary = ""
        if len(messages) > 1:
            recent = messages[-5:-1] if len(messages) > 5 else messages[:-1]
            parts = []
            for m in recent:
                role = "用户" if isinstance(m, HumanMessage) else "客服"
                parts.append(f"{role}: {m.content[:100]}")
            history_summary = " | ".join(parts)

        result = await self.classify(last_message, history_summary)

        new_state = {
            **state,
            "gate_decision": result.gate_decision,
            "current_agent": "gatekeeper",
            "intent": result.intent,
            "sub_results": {
                **state.get("sub_results", {}),
                "gatekeeper": {
                    "gate_decision": result.gate_decision,
                    "primary_intent": result.primary_intent,
                    "secondary_intent": result.secondary_intent,
                    "confidence": result.confidence,
                    "entities": result.entities,
                },
            },
        }

        # 问候/追问 → 直接回复，不走后续流程
        if result.gate_decision in ("greeting", "clarify"):
            final_response = result.final_response or result.clarify_question
            final_response = _quick_compliance_check(final_response)
            new_state["final_response"] = final_response
            new_state["compliance_passed"] = True
            # 把 AIMessage 写入 messages，确保 checkpoint 持久化
            new_state["messages"] = [AIMessage(content=final_response)]

        return new_state


# ── 本地敏感词检查 ──

_BLOCKED_WORDS = ["色情", "赌博", "毒品", "枪支", "违法"]

def _quick_compliance_check(text: str) -> str:
    """快速敏感词过滤（本地正则，不走 LLM）"""
    for word in _BLOCKED_WORDS:
        if word in text:
            text = text.replace(word, "***")
    return text
