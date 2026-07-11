"""
Supervisor编排Agent — 中央协调者
负责接收用户请求，根据意图路由到对应子Agent，汇总结果返回。
采用LangGraph StateGraph实现，支持并行调度和Human-in-the-Loop断点。

多租户支持：
- AgentState 新增 enterprise_id / user_id
- working_memory 调用时传递完整的企业+用户+会话三层 key
- SqliteSaver 持久化 checkpoint，服务重启不丢对话上下文

Gatekeeper 机制：
- 入口节点 intent_router 先判断问题质量
- 模糊/问候 → 直接返回，不走后续 Agent
- 清晰 → supervisor_route（直接从 state 读 intent，不再调 LLM）
"""

from __future__ import annotations

import operator
import os
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages

from agents.intent_router import IntentRouterAgent
from agents.knowledge_rag import KnowledgeRAGAgent
from agents.ticket_handler import TicketHandlerAgent
from agents.compliance_checker import ComplianceCheckerAgent
from memory.working_memory import WorkingMemory
from memory.short_term import ShortTermMemory
from memory.long_term import LongTermMemory
from tracing.otel_config import trace_agent_call


# ─── 状态定义 ───

class AgentState(TypedDict):
    """Supervisor编排的全局状态"""
    messages: Annotated[list[BaseMessage], add_messages]
    enterprise_id: str
    user_id: str
    session_id: str
    intent: str
    gate_decision: str          # greeting / clarify / pass_through
    sub_results: dict[str, Any]
    compliance_passed: bool
    final_response: str
    current_agent: str
    retry_count: int


# ─── Supervisor节点 ───

SUPERVISOR_SYSTEM_PROMPT = """你是一个智能客服系统的Supervisor（主管编排Agent）。
你的职责是：
1. 汇总子Agent的处理结果，生成最终回复
2. 确保所有回复都经过合规审查

注意：意图分类和路由已由前置 Gatekeeper 节点完成，你只需要基于 sub_results 合成回复。
"""


class SupervisorNode:
    """Supervisor决策节点"""

    def __init__(self, llm: ChatOpenAI, working_memory: WorkingMemory):
        self.llm = llm
        self.working_memory = working_memory

    @trace_agent_call("supervisor_route")
    async def route_decision(self, state: AgentState) -> AgentState:
        """
        路由决策节点。

        从 state 中读取 gatekeeper 已经分析好的 intent，
        不再自己做分类（省一个 LLM 调用）。
        """
        enterprise_id = state.get("enterprise_id", "")
        user_id = state.get("user_id", "anonymous")
        session_id = state.get("session_id", "default")

        context = self.working_memory.get_context(enterprise_id, user_id, session_id)

        intent = state.get("intent", "knowledge_rag")
        valid_intents = {"knowledge_rag", "ticket_handler", "compliance_checker"}
        if intent not in valid_intents:
            intent = "knowledge_rag"

        self.working_memory.update(
            enterprise_id, user_id, session_id,
            {"last_intent": intent, "context_summary": str(context)}
        )

        return {
            **state,
            "intent": intent,
            "current_agent": "supervisor",
        }

    @trace_agent_call("supervisor_synthesize")
    async def synthesize_response(self, state: AgentState) -> AgentState:
        """
        汇总子Agent结果，生成最终回复。

        如果 gatekeeper 已经设置了 final_response（greeting/clarify）则直接透传。
        """
        sub_results = state.get("sub_results", {})
        compliance_passed = state.get("compliance_passed", True)

        # gatekeeper 已生成回复 → 直接透传
        existing = state.get("final_response", "")
        if existing:
            return {
                **state,
                "messages": [AIMessage(content=existing)],
            }

        if not compliance_passed:
            final_response = (
                "抱歉，您的请求涉及敏感内容，已转交人工客服处理。"
                "工单编号已自动生成，请留意后续通知。"
            )
        else:
            result_parts = []
            for agent_name, result in sub_results.items():
                if isinstance(result, str) and result:
                    result_parts.append(result)
            final_response = "\n\n".join(result_parts) if result_parts else "抱歉，暂时无法处理您的请求，请稍后重试。"

        return {
            **state,
            "final_response": final_response,
            "messages": [AIMessage(content=final_response)],
        }


# ─── 路由函数 ───

def gatekeeper_router(state: AgentState) -> str:
    """
    Gatekeeper 条件路由。

    greeting / clarify → 直接返回（END）
    pass_through → 继续走 supervisor_route
    """
    gate_decision = state.get("gate_decision", "pass_through")
    if gate_decision in ("greeting", "clarify"):
        return "terminate"
    return "pass_through"


def route_to_agent(state: AgentState) -> str:
    """根据 intent 路由到对应 Agent 节点"""
    intent = state.get("intent", "knowledge_rag")
    route_map = {
        "knowledge_rag": "knowledge_rag",
        "ticket_handler": "ticket_handler",
        "compliance_checker": "compliance_check",
    }
    return route_map.get(intent, "knowledge_rag")


def should_check_compliance(state: AgentState) -> str:
    """所有回复都需经过合规审查"""
    return "compliance_check"


# ─── 构建 Graph ───

def create_supervisor_graph(
    llm: ChatOpenAI | None = None,
    working_memory: WorkingMemory | None = None,
    short_term_memory: ShortTermMemory | None = None,
    long_term_memory: LongTermMemory | None = None,
    checkpointer=None,
) -> StateGraph:
    """
    构建带 Gatekeeper 的 Supervisor 多 Agent StateGraph。

    入口: intent_router (Gatekeeper)
      ├─ greeting/clarify → END (直接返回)
      └─ pass_through → supervisor_route → [knowledge_rag|ticket_handler|compliance_check]
                          → compliance_check → synthesize → END

    Args:
        llm: 语言模型实例
        working_memory: 工作记忆
        short_term_memory: 短期记忆
        long_term_memory: 长期记忆
        checkpointer: LangGraph checkpointer 实例，None 表示不启用
    """
    if llm is None:
        llm = ChatOpenAI(model=os.getenv("MODEL_NAME", "deepseek-v4-flash"), temperature=0)
    if working_memory is None:
        working_memory = WorkingMemory()

    supervisor = SupervisorNode(llm, working_memory)

    # 子 Agent
    intent_router = IntentRouterAgent(llm)
    knowledge_agent = KnowledgeRAGAgent(llm, long_term_memory)
    ticket_agent = TicketHandlerAgent(llm)
    compliance_agent = ComplianceCheckerAgent(llm)

    graph = StateGraph(AgentState)

    # ── 注册节点 ──
    graph.add_node("intent_router", intent_router.process)
    graph.add_node("supervisor_route", supervisor.route_decision)
    graph.add_node("knowledge_rag", knowledge_agent.process)
    graph.add_node("ticket_handler", ticket_agent.process)
    graph.add_node("compliance_check", compliance_agent.process)
    graph.add_node("synthesize", supervisor.synthesize_response)

    # ── 入口: intent_router ──
    graph.set_entry_point("intent_router")

    # intent_router → terminate 或 pass_through
    graph.add_conditional_edges(
        "intent_router",
        gatekeeper_router,
        {"terminate": END, "pass_through": "supervisor_route"},
    )

    # supervisor_route → 子 Agent
    graph.add_conditional_edges(
        "supervisor_route",
        route_to_agent,
        {
            "knowledge_rag": "knowledge_rag",
            "ticket_handler": "ticket_handler",
            "compliance_check": "compliance_check",
        },
    )

    # 子 Agent → compliance_check → synthesize → END
    graph.add_edge("knowledge_rag", "compliance_check")
    graph.add_edge("ticket_handler", "compliance_check")
    graph.add_edge("compliance_check", "synthesize")
    graph.add_edge("synthesize", END)

    return graph.compile(checkpointer=checkpointer)
