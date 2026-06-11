"""
FastAPI入口 — 提供REST API + SSE流式响应
"""

from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Literal

from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from agents.supervisor import create_supervisor_graph
from memory.working_memory import WorkingMemory
from memory.short_term import ShortTermMemory
from memory.long_term import LongTermMemory
from mcp.mcp_server import MCPToolServer, create_default_tools
from tracing.otel_config import init_tracer, metrics

load_dotenv()


working_memory = WorkingMemory()
short_term_memory = ShortTermMemory(redis_url=os.getenv("REDIS_URL", "redis://localhost:6379/0"))
long_term_memory = LongTermMemory(persist_dir=os.getenv("CHROMA_PERSIST_DIR", "./vector_store/chroma_db"))
mcp_server = create_default_tools(MCPToolServer(), long_term_memory=long_term_memory)
graph = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    global graph

    init_tracer(
        service_name=os.getenv("OTEL_SERVICE_NAME", "smart-cs-multi-agent"),
        otlp_endpoint=os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"),
    )

    graph = create_supervisor_graph(
        working_memory=working_memory,
        short_term_memory=short_term_memory,
        long_term_memory=long_term_memory,
    )

    long_term_memory.add_document(
        content="我们的理财产品A年化收益率为3.5%-5.2%，投资期限为6个月至3年，最低投资金额10000元。注意：理财非存款，产品有风险，投资须谨慎。",
        source="product_faq.md",
    )
    long_term_memory.add_document(
        content="退款政策：用户在购买后7天内可申请无理由退款，超过7天需提供合理原因。退款将在3-5个工作日内原路退回。",
        source="refund_policy.md",
    )
    long_term_memory.add_document(
        content="开户流程：1.准备身份证原件 2.填写开户申请表 3.进行视频认证 4.设置交易密码 5.完成风险评估问卷。整个流程约需15-30分钟。",
        source="account_guide.md",
    )

    yield


app = FastAPI(
    title="智能客服多Agent系统",
    description="基于LangGraph的Supervisor编排多Agent智能客服系统",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str
    user_id: str = "anonymous"
    session_id: str | None = None


class ChatResponse(BaseModel):
    response: str
    session_id: str
    intent: str
    compliance_passed: bool


@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    """主聊天接口"""
    if graph is None:
        raise HTTPException(status_code=503, detail="系统初始化中")

    session_id = request.session_id or str(uuid.uuid4())

    await short_term_memory.add_message(session_id, "user", request.message)

    from langchain_core.messages import HumanMessage

    initial_state = {
        "messages": [HumanMessage(content=request.message)],
        "user_id": request.user_id,
        "session_id": session_id,
        "intent": "",
        "sub_results": {},
        "compliance_passed": True,
        "final_response": "",
        "current_agent": "",
        "retry_count": 0,
    }

    config = {"configurable": {"thread_id": session_id}}

    try:
        result = await graph.ainvoke(initial_state, config=config)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"处理失败: {str(e)}")

    final_response = result.get("final_response", "系统处理异常，请稍后重试")

    await short_term_memory.add_message(session_id, "assistant", final_response)

    return ChatResponse(
        response=final_response,
        session_id=session_id,
        intent=result.get("intent", "unknown"),
        compliance_passed=result.get("compliance_passed", True),
    )


@app.get("/api/history/{session_id}")
async def get_history(session_id: str):
    """获取对话历史"""
    history = await short_term_memory.get_history(session_id)
    return {"session_id": session_id, "messages": history}


@app.get("/api/tools")
async def list_tools():
    """MCP工具发现接口"""
    return {"tools": mcp_server.list_tools()}


@app.post("/api/tools/call")
async def call_tool(request: dict):
    """MCP工具调用接口"""
    result = await mcp_server.call_tool(
        name=request.get("name", ""),
        arguments=request.get("arguments", {}),
    )
    return {
        "success": result.success,
        "result": result.result,
        "error": result.error,
        "duration_ms": result.duration_ms,
    }


@app.get("/api/metrics")
async def get_metrics():
    """获取系统指标"""
    return {
        "agent_metrics": metrics.get_summary(),
        "tool_call_log": mcp_server.get_call_log(last_n=20),
    }


@app.get("/health")
async def health_check():
    return {"status": "healthy", "version": "1.0.0"}


# ── 知识库管理 ──

import csv
import io
import json
import time

from pydantic import BaseModel


class KnowledgeImportResponse(BaseModel):
    total: int
    imported: int
    doc_ids: list[str]
    duration_ms: int


@app.post("/api/knowledge/import", response_model=KnowledgeImportResponse)
async def knowledge_import(
    file: UploadFile = File(...),
    format: str = Form("json"),
    content_field: str = Form("content"),
    source_field: str = Form(""),
):
    """上传文件导入知识库"""
    if format not in ("xlsx", "json", "csv", "txt"):
        raise HTTPException(status_code=400, detail=f"不支持的格式: {format}")

    raw = await file.read()

    start = time.time()
    docs = []

    if format == "json":
        data = json.loads(raw)
        if isinstance(data, dict):
            data = [data]
        for item in data:
            content = item.get("content", "")
            if content.strip():
                docs.append({
                    "content": content,
                    "source": item.get("source", file.filename or "upload"),
                    "metadata": item.get("metadata", {}),
                })

    elif format == "csv":
        text = raw.decode("utf-8")
        reader = csv.DictReader(io.StringIO(text))
        source_name = source_field or file.filename or "upload"
        for row in reader:
            content = row.get(content_field, "")
            if not content.strip():
                continue
            source = row.get(source_field, source_name) if source_field else source_name
            metadata = {k: v for k, v in row.items() if k != content_field and k != source_field and v}
            docs.append({"content": content, "source": source, "metadata": metadata})

    elif format == "txt":
        text = raw.decode("utf-8")
        chunks = long_term_memory._chunk_text(text)
        for chunk in chunks:
            docs.append({
                "content": chunk,
                "source": file.filename or "upload",
                "metadata": {},
            })

    else:
        raise HTTPException(status_code=400, detail="xlsx 格式请使用命令行导入脚本")

    if not docs:
        return KnowledgeImportResponse(total=0, imported=0, doc_ids=[], duration_ms=0)

    doc_ids = long_term_memory.add_documents_batch(docs)
    elapsed = int((time.time() - start) * 1000)

    return KnowledgeImportResponse(
        total=len(docs),
        imported=len(doc_ids),
        doc_ids=doc_ids,
        duration_ms=elapsed,
    )


@app.get("/api/knowledge/stats")
async def knowledge_stats():
    """知识库统计"""
    return {
        "collection": "long_term_memory",
        "total_documents": long_term_memory.count(),
        "embedding_dimension": 384,
        "persist_dir": str(long_term_memory.persist_dir),
    }


# ── 静态前端托管 ──────────────────────────────────────────
STATIC_DIR = Path(__file__).parent / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/")
    async def serve_frontend():
        return FileResponse(STATIC_DIR / "index.html")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "api.main:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8001")),
        reload=True,
    )
