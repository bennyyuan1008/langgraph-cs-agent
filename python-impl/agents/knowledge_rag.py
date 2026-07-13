"""
知识检索Agent — RAG知识库问答
负责从向量数据库中检索相关文档，结合上下文生成准确回答。
实现完整的RAG流程：Query改写 → 向量检索 → 重排序 → 上下文注入 → 生成回答。

多租户支持：
- 检索时从 state 中提取 enterprise_id
- 调用 long_term_memory.search() 时按 enterprise_id 过滤
"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from memory.long_term import LongTermMemory
from tracing.otel_config import trace_agent_call


RAG_SYSTEM_PROMPT = """你是一个专业的知识库问答Agent，负责根据检索到的文档回答用户问题。

回答规则：
1. 严格基于检索到的文档内容回答，不要编造信息
2. 如果文档中没有相关信息，明确告知用户并建议转人工
3. 回答要简洁专业，适合客服场景
4. 对于金融产品信息，必须标注"以上信息仅供参考，具体以合同条款为准"
5. 在回答末尾标注引用的文档来源

回答格式：
- 先直接回答用户问题
- 如有必要补充相关信息
- 金融场景需添加风险提示
"""

QUERY_REWRITE_PROMPT = """请将用户的口语化问题改写为更适合向量检索的查询语句。
保留核心语义，去除口语化表达，补充专业术语。
只返回改写后的查询，不要其他内容。

用户原始问题: {query}
"""


class KnowledgeRAGAgent:
    """知识检索Agent - 实现完整RAG流程"""

    def __init__(self, llm: ChatOpenAI, long_term_memory: LongTermMemory | None = None):
        self.llm = llm
        self.long_term_memory = long_term_memory or LongTermMemory()

    @trace_agent_call("rag_query_rewrite")
    async def rewrite_query(self, original_query: str) -> str:
        """Query改写：将口语化问题转为检索友好的查询"""
        messages = [
            HumanMessage(content=QUERY_REWRITE_PROMPT.format(query=original_query)),
        ]
        response = await self.llm.ainvoke(messages)
        return response.content.strip()

    @trace_agent_call("rag_retrieve")
    async def retrieve_documents(
        self, query: str, top_k: int = 5, enterprise_id: str | None = None,
        kb_id: str | None = None,
    ) -> list[dict]:
        """从向量数据库检索相关文档，支持企业级和 KB 级过滤"""
        docs = self.long_term_memory.search(query, top_k=top_k, enterprise_id=enterprise_id, kb_id=kb_id)
        return docs

    @trace_agent_call("rag_rerank")
    async def rerank_documents(
        self, query: str, documents: list[dict], top_k: int = 3
    ) -> list[dict]:
        """对检索结果重排序，提升相关性"""
        if not documents:
            return []

        doc_summaries = "\n".join(
            f"[{i}] {doc.get('content', '')[:200]}"
            for i, doc in enumerate(documents)
        )

        messages = [
            SystemMessage(content="你是一个文档相关性排序专家。"),
            HumanMessage(content=(
                f"用户查询: {query}\n\n"
                f"候选文档:\n{doc_summaries}\n\n"
                f"请返回最相关的{top_k}个文档的索引号，用逗号分隔，如: 0,2,4"
            )),
        ]

        response = await self.llm.ainvoke(messages)

        try:
            indices = [int(i.strip()) for i in response.content.split(",")]
            reranked = [documents[i] for i in indices if i < len(documents)]
        except (ValueError, IndexError):
            reranked = documents[:top_k]

        return reranked

    @trace_agent_call("rag_generate")
    async def generate_answer(self, query: str, context_docs: list[dict]) -> str:
        """基于检索文档生成回答"""
        if not context_docs:
            return "抱歉，知识库中暂未找到与您问题相关的信息。建议您联系人工客服获取帮助。"

        context = "\n\n---\n\n".join(
            f"来源: {doc.get('source', '未知')}\n内容: {doc.get('content', '')}"
            for doc in context_docs
        )

        messages = [
            SystemMessage(content=RAG_SYSTEM_PROMPT),
            HumanMessage(content=(
                f"用户问题: {query}\n\n"
                f"检索到的参考文档:\n{context}"
            )),
        ]

        response = await self.llm.ainvoke(messages)
        return response.content

    @trace_agent_call("knowledge_rag_process")
    async def process(self, state: dict[str, Any]) -> dict[str, Any]:
        """
        RAG流程（多 KB 搜索）：
        1. 获取企业分配的 KB 列表
        2. 向量检索（按 enterprise_id + 所有分配的 kb_id）
        3. 重排序
        4. 生成回答
        """
        messages = state.get("messages", [])
        enterprise_id = state.get("enterprise_id", None)
        if not messages:
            return state

        original_query = messages[-1].content

        # 收集所有需要搜索的 ID：企业自己的 + 分配到的 KB
        try:
            from auth.kb_store import KnowledgeBaseStore
            kbs = KnowledgeBaseStore()
            assigned_kb_ids = kbs.list_for_enterprise(enterprise_id) if enterprise_id else []
        except Exception:
            assigned_kb_ids = []

        # 搜索：先搜企业自己的文档（enterprise_id），再搜每个分配的 KB（kb_id）
        all_docs = []
        seen = set()
        # 1) 企业自己的文档
        if enterprise_id:
            docs = await self.retrieve_documents(original_query, top_k=5, enterprise_id=enterprise_id)
            for d in docs:
                seen.add(d["id"])
                all_docs.append(d)
        # 2) 分配的 KB 文档
        for kbid in assigned_kb_ids:
            docs = await self.retrieve_documents(original_query, top_k=5, kb_id=kbid)
            for d in docs:
                if d["id"] not in seen:
                    seen.add(d["id"])
                    all_docs.append(d)

        # 按相似度排序取 top-5
        all_docs.sort(key=lambda d: d.get("score", 0), reverse=True)
        all_docs = all_docs[:5]

        reranked_docs = await self.rerank_documents(original_query, all_docs, top_k=3)

        answer = await self.generate_answer(original_query, reranked_docs)

        return {
            **state,
            "sub_results": {
                **state.get("sub_results", {}),
                "knowledge_rag": answer,
            },
        }
