"""
FastAPI入口 — 提供REST API + SSE流式响应
"""

from __future__ import annotations

import os

# 关闭 ChromaDB 遥测（必须在 import chromadb 之前设置）
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")

import uuid
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Literal

from pathlib import Path

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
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

from auth.enterprise_store import EnterpriseStore
from auth.user_store import UserStore
from auth.jwt_handler import create_access_token
from auth.dependencies import get_current_enterprise, optional_current_enterprise, require_admin
from auth.kb_store import KnowledgeBaseStore

import sqlite3
from datetime import datetime

load_dotenv()


working_memory = WorkingMemory()
short_term_memory = ShortTermMemory(redis_url=os.getenv("REDIS_URL", "redis://localhost:6379/0"))
long_term_memory = LongTermMemory(persist_dir=os.getenv("CHROMA_PERSIST_DIR", "./vector_store/chroma_db"))
mcp_server = create_default_tools(MCPToolServer(), long_term_memory=long_term_memory)
enterprise_store = EnterpriseStore()
user_store = UserStore()
graph = None


# ── Session 持久化 ──

_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "system.db"


class SessionStore:
    """会话元数据持久化（SQLite）"""

    def __init__(self, db_path: str = ""):
        self._db_path = db_path or str(_DB_PATH)

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def init_table(self):
        conn = self._get_conn()
        try:
            conn.execute("""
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
            conn.commit()
        finally:
            conn.close()

    def upsert(self, session_id: str, user_id: str, enterprise_id: str,
               message: str, msg_count: int):
        now = datetime.now().isoformat()
        conn = self._get_conn()
        try:
            conn.execute(
                """INSERT INTO sessions
                       (session_id, user_id, enterprise_id, first_message, msg_count, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(session_id, user_id) DO UPDATE SET
                       msg_count = excluded.msg_count,
                       updated_at = excluded.updated_at""",
                (session_id, user_id, enterprise_id,
                 message[:100] if msg_count == 1 else "",
                 msg_count, now, now),
            )
            conn.commit()
        finally:
            conn.close()

    def list_by_user(self, user_id: str, limit: int = 20) -> list[dict]:
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT * FROM sessions WHERE user_id = ? ORDER BY updated_at DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


session_store = SessionStore()
kb_store = KnowledgeBaseStore()


# ── WebSocket 连接管理 ──────────────────────────────────

class ConnectionManager:
    """管理用户 session 和管理员 ticket 的 WebSocket 连接"""

    def __init__(self):
        self._sessions: dict[str, list[WebSocket]] = {}   # session_id → 用户连接
        self._tickets: dict[str, list[WebSocket]] = {}    # ticket_id → 管理员连接

    async def connect_user(self, ws: WebSocket, session_id: str):
        # 清理已断开的旧连接，防止重复推送
        from starlette.websockets import WebSocketState
        self._sessions[session_id] = [w for w in self._sessions.get(session_id, [])
                                       if w.state != WebSocketState.DISCONNECTED]
        self._sessions.setdefault(session_id, []).append(ws)

    async def connect_admin(self, ws: WebSocket, ticket_id: str):
        from starlette.websockets import WebSocketState
        self._tickets[ticket_id] = [w for w in self._tickets.get(ticket_id, [])
                                     if w.state != WebSocketState.DISCONNECTED]
        self._tickets.setdefault(ticket_id, []).append(ws)

    def disconnect(self, ws: WebSocket):
        for k, lst in list(self._sessions.items()):
            if ws in lst:
                lst.remove(ws)
                if not lst:
                    del self._sessions[k]
                return
        for k, lst in list(self._tickets.items()):
            if ws in lst:
                lst.remove(ws)
                if not lst:
                    del self._tickets[k]

    async def push_to_admin(self, ticket_id: str, data: dict):
        conns = self._tickets.get(ticket_id, [])
        for ws in conns:
            try:
                await ws.send_json(data)
            except Exception:
                pass

    async def push_to_user(self, session_id: str, data: dict):
        conns = self._sessions.get(session_id, [])
        for ws in conns:
            try:
                await ws.send_json(data)
            except Exception:
                pass

    def session_ticket_map(self, session_id: str) -> str | None:
        """查 session 对应的 escalated ticket_id"""
        from agents.ticket_handler import TicketStore
        ts = TicketStore(db_path=str(_DB_PATH))
        tickets = ts.list_all(status="escalated", limit=1000)
        for t in tickets:
            if t.get("session_id") == session_id:
                return t["ticket_id"]
        return None


ws_mgr = ConnectionManager()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    global graph

    init_tracer(
        service_name=os.getenv("OTEL_SERVICE_NAME", "smart-cs-multi-agent"),
        otlp_endpoint=os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"),
    )

    session_store.init_table()
    kb_store.init_table()

    # 自动创建默认知识库（如果不存在）并分配给所有已有企业
    existing = kb_store.list_all()
    if not existing:
        default_kb = kb_store.create("通用FAQ", "系统默认知识库")
        for ent in enterprise_store.list_all():
            kb_store.assign(default_kb["kb_id"], ent["enterprise_id"])

    # AsyncSqliteSaver — 异步调用 + 持久化，生命周期 = app 生命周期
    db_path = str(Path(__file__).resolve().parent.parent / "data" / "system.db")
    try:
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
        async with AsyncSqliteSaver.from_conn_string(db_path) as checkpointer:
            graph = create_supervisor_graph(
                working_memory=working_memory,
                short_term_memory=short_term_memory,
                long_term_memory=long_term_memory,
                checkpointer=checkpointer,
            )
            yield
    except Exception:
        from langgraph.checkpoint.memory import MemorySaver
        graph = create_supervisor_graph(
            working_memory=working_memory,
            short_term_memory=short_term_memory,
            long_term_memory=long_term_memory,
            checkpointer=MemorySaver(),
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
    session_id: str | None = None


class ChatResponse(BaseModel):
    response: str
    session_id: str
    intent: str
    compliance_passed: bool


class LoginRequest(BaseModel):
    enterprise_id: str
    username: str
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    enterprise_id: str
    user_id: str
    username: str
    display_name: str
    role: str
    expires_in: int


@app.post("/api/auth/login", response_model=LoginResponse)
async def login(request: LoginRequest):
    """企业用户登录"""
    # 验证企业存在
    ent = enterprise_store.get_by_id(request.enterprise_id)
    if ent is None:
        raise HTTPException(status_code=401, detail="企业ID或密码错误")

    # 验证用户身份
    ok, user = user_store.authenticate(
        request.enterprise_id, request.username, request.password
    )
    if not ok:
        raise HTTPException(status_code=401, detail="企业ID或密码错误")

    # 签发 JWT
    expiry_hours = int(os.getenv("JWT_EXPIRY_HOURS", "24"))
    token = create_access_token(
        data={
            "sub": user["user_id"],
            "enterprise_id": user["enterprise_id"],
            "user_id": user["user_id"],
            "username": user["username"],
            "display_name": user["display_name"],
            "role": user["role"],
        },
    )
    return LoginResponse(
        access_token=token,
        enterprise_id=user["enterprise_id"],
        user_id=user["user_id"],
        username=user["username"],
        display_name=user["display_name"],
        role=user["role"],
        expires_in=expiry_hours * 3600,
    )


@app.post("/api/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    enterprise: dict = Depends(get_current_enterprise),
):
    """主聊天接口"""
    if graph is None:
        raise HTTPException(status_code=503, detail="系统初始化中")

    enterprise_id = enterprise["enterprise_id"]
    user_id = enterprise["user_id"]
    session_id = request.session_id or str(uuid.uuid4())

    await short_term_memory.add_message(enterprise_id, user_id, session_id, "user", request.message)

    from langchain_core.messages import HumanMessage

    initial_state = {
        "messages": [HumanMessage(content=request.message)],
        "enterprise_id": enterprise_id,
        "user_id": user_id,
        "session_id": session_id,
        "intent": "",
        "gate_decision": "",
        "sub_results": {},
        "compliance_passed": True,
        "final_response": "",
        "current_agent": "",
        "retry_count": 0,
    }

    config = {"configurable": {"thread_id": f"{user_id}:{session_id}"}}

    try:
        result = await graph.ainvoke(initial_state, config=config)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"处理失败: {str(e)}")

    final_response = result.get("final_response", "系统处理异常，请稍后重试")
    gate_decision = result.get("gate_decision", "")

    await short_term_memory.add_message(enterprise_id, user_id, session_id, "assistant", final_response)

    # 持久化会话元数据
    try:
        msg_count = len(result.get("messages", [])) // 2 + 1
        session_store.upsert(session_id, user_id, enterprise_id, request.message, msg_count)
    except Exception:
        pass

    return ChatResponse(
        response=final_response,
        session_id=session_id,
        intent=gate_decision or result.get("intent", "unknown"),
        compliance_passed=result.get("compliance_passed", True),
    )


@app.get("/api/history/{session_id}")
async def get_history(
    session_id: str,
    enterprise: dict = Depends(get_current_enterprise),
):
    """
    获取对话历史 — 从 AsyncSqliteSaver checkpoint 读取。
    服务重启后历史不丢。
    """
    if graph is None:
        raise HTTPException(status_code=503, detail="系统初始化中")

    user_id = enterprise["user_id"]
    # 先试新格式 user_id:session_id，再试旧格式 session_id（兼容旧数据）
    for tid in (f"{user_id}:{session_id}", session_id):
        try:
            config = {"configurable": {"thread_id": tid}}
            state = await graph.aget_state(config)
            if state.values:
                messages = state.values.get("messages", [])
                history = []
                for msg in messages:
                    role = "user" if msg.type == "human" else "assistant"
                    history.append({"role": role, "content": msg.content})
                if history:
                    return {"session_id": session_id, "messages": history}
        except Exception:
            continue

    # checkpoint 都没有，回退到 ShortTermMemory
    history = await short_term_memory.get_history(
        enterprise["enterprise_id"], user_id, session_id
    )
    return {"session_id": session_id, "messages": history}


@app.get("/api/sessions")
async def list_sessions(
    enterprise: dict = Depends(get_current_enterprise),
):
    """列出当前用户的历史会话"""
    sessions = session_store.list_by_user(enterprise["user_id"])
    return {"sessions": sessions}


@app.put("/api/sessions/{session_id}")
async def rename_session(
    session_id: str,
    data: dict,
    enterprise: dict = Depends(get_current_enterprise),
):
    """重命名会话"""
    import sqlite3
    conn = sqlite3.connect(str(_DB_PATH))
    conn.execute("UPDATE sessions SET first_message=? WHERE session_id=? AND user_id=?",
                 (data.get("name", "")[:100], session_id, enterprise["user_id"]))
    conn.commit(); conn.close()
    return {"updated": True}


@app.delete("/api/sessions/{session_id}")
async def delete_session(
    session_id: str,
    enterprise: dict = Depends(get_current_enterprise),
):
    """删除会话"""
    import sqlite3
    conn = sqlite3.connect(str(_DB_PATH))
    conn.execute("DELETE FROM sessions WHERE session_id=? AND user_id=?",
                 (session_id, enterprise["user_id"]))
    conn.commit(); conn.close()
    return {"deleted": True}


@app.get("/api/tools")
async def list_tools():
    """MCP工具发现接口"""
    return {"tools": mcp_server.list_tools()}


@app.post("/api/tools/call")
async def call_tool(
    request: dict,
    enterprise: dict = Depends(get_current_enterprise),
):
    """MCP工具调用接口"""
    arguments = request.get("arguments", {})
    # 注入企业上下文
    if "enterprise_id" not in arguments:
        arguments["enterprise_id"] = enterprise["enterprise_id"]
    if "user_id" not in arguments:
        arguments["user_id"] = enterprise["user_id"]

    result = await mcp_server.call_tool(
        name=request.get("name", ""),
        arguments=arguments,
    )
    return {
        "success": result.success,
        "result": result.result,
        "error": result.error,
        "duration_ms": result.duration_ms,
    }


# ── 转人工 ──────────────────────────────────────────────

class EscalateRequest(BaseModel):
    session_id: str = ""
    reason: str = ""


@app.post("/api/chat/escalate")
async def escalate_to_human(
    request: EscalateRequest,
    enterprise: dict = Depends(get_current_enterprise),
):
    """用户转人工 — 创建 escalated 工单"""
    from agents.ticket_handler import TicketStore
    ts = TicketStore(db_path=str(_DB_PATH))

    # 检查是否已有进行中的转人工工单（同一 session）
    sid = request.session_id
    if sid:
        existing = ts.list_all(
            enterprise_id=enterprise["enterprise_id"], limit=1000)
        active = [t for t in existing
                  if t.get("session_id") == sid
                  and t.get("status") in ("escalated", "processing")]
        if active:
            t = active[0]
            return {"ticket_id": t["ticket_id"], "status": t["status"],
                    "message": f"已有进行中的工单 {t['ticket_id']}，请耐心等待人工客服回复"}

    ticket = ts.create(
        ticket_type="complaint",
        priority="urgent",
        summary=request.reason or "用户请求转人工",
        details=f"用户 {enterprise['username']} ({enterprise['user_id']}) 请求转人工客服",
        user_id=enterprise["user_id"],
        enterprise_id=enterprise["enterprise_id"],
        session_id=request.session_id,
    )
    ts.update_status(ticket["ticket_id"], "escalated")

    # 同步写 sessions 表（仅当该 session 尚未存在时）
    if sid:
        import sqlite3
        conn = sqlite3.connect(str(_DB_PATH))
        existing = conn.execute("SELECT 1 FROM sessions WHERE session_id=? AND user_id=?", (sid, enterprise["user_id"])).fetchone()
        if not existing:
            conn.execute(
                "INSERT INTO sessions (session_id,user_id,enterprise_id,first_message,msg_count,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                (sid, enterprise["user_id"], enterprise["enterprise_id"], (request.reason or "转人工")[:100], 1, datetime.now().isoformat(), datetime.now().isoformat()))
            conn.commit()
        conn.close()

    return {
        "ticket_id": ticket["ticket_id"],
        "status": "escalated",
        "message": "已为您转接人工客服，工单号: " + ticket["ticket_id"],
    }


@app.get("/api/metrics")
async def get_metrics():
    """获取系统指标"""
    return {
        "agent_metrics": metrics.get_summary(),
        "tool_call_log": mcp_server.get_call_log(last_n=20),
    }


# ── WebSocket 实时聊天 ──────────────────────────────────────

@app.websocket("/ws/chat")
async def ws_chat(websocket: WebSocket, token: str = "", session_id: str = ""):
    """用户端 WebSocket —— 转人工后实时收发"""
    await websocket.accept()
    from auth.jwt_handler import decode_access_token
    payload = decode_access_token(token)
    if not payload or not session_id:
        await websocket.close(code=4001)
        return
    user_id = payload["user_id"]
    thread_id = f"{user_id}:{session_id}"
    await ws_mgr.connect_user(websocket, session_id)
    try:
        while True:
            data = await websocket.receive_json()
            content = (data.get("content", "") or "").strip()
            if not content: continue

            # 写 checkpoint（无论有没有工单都写）
            if graph:
                try:
                    from langchain_core.messages import HumanMessage
                    await graph.aupdate_state(
                        {"configurable": {"thread_id": thread_id}},
                        {"messages": [HumanMessage(content=content)]},
                        as_node="intent_router",
                    )
                except Exception as e:
                    import logging
                    logging.getLogger("ws").error(f"写 checkpoint 失败: {e}")

            ticket_id = ws_mgr.session_ticket_map(session_id)
            if ticket_id:
                await ws_mgr.push_to_admin(ticket_id, {"type": "chat", "content": content, "ticket_id": ticket_id})
            await websocket.send_json({"type": "sent", "content": content})
    except WebSocketDisconnect: pass
    finally: ws_mgr.disconnect(websocket)


@app.websocket("/ws/admin/ticket/{ticket_id}")
async def ws_admin_ticket(websocket: WebSocket, ticket_id: str, token: str = ""):
    """管理端 WebSocket —— 工单详情页实时收发"""
    await websocket.accept()
    from auth.jwt_handler import decode_access_token
    payload = decode_access_token(token)
    if not payload or payload.get("role") != "admin":
        await websocket.close(code=4001)
        return
    # 连接时查出对应的 session_id + user_id
    from agents.ticket_handler import TicketStore
    _ts = TicketStore(db_path=str(_DB_PATH))
    _ticket = _ts.query(ticket_id)
    _sid = _ticket.get("session_id", "") if _ticket else ""
    _uid = _ticket.get("user_id", "") if _ticket else ""

    await ws_mgr.connect_admin(websocket, ticket_id)
    try:
        while True:
            data = await websocket.receive_json()
            content = (data.get("content", "") or "").strip()
            if not content: continue
            if _sid and graph:
                try:
                    from langchain_core.messages import AIMessage
                    await graph.aupdate_state(
                        {"configurable": {"thread_id": f"{_uid}:{_sid}"}},
                        {"messages": [AIMessage(content=f"🎧 [人工客服] {content}")]},
                        as_node="intent_router",
                    )
                except Exception as e:
                    import logging
                    logging.getLogger("ws").error(f"写 checkpoint 失败: {e}")
            await ws_mgr.push_to_user(_sid, {"type": "reply", "content": f"🎧 [人工客服] {content}"})
            await websocket.send_json({"type": "sent", "content": content})
    except WebSocketDisconnect: pass
    finally: ws_mgr.disconnect(websocket)


# ── 管理后台 API ─────────────────────────────────────────

@app.get("/api/admin/dashboard")
async def admin_dashboard(
    admin: dict = Depends(require_admin),
):
    """管理员仪表盘"""
    from agents.ticket_handler import TicketStore
    ts = TicketStore(db_path=str(_DB_PATH))
    enterprises = enterprise_store.list_all()
    ent_count = len(enterprises)
    user_count = len(user_store.list_all_users())
    ticket_counts = ts.count_by_status()
    ticket_total = sum(ticket_counts.values())
    today_count = ts.count_today()
    pending = ticket_counts.get("created", 0) + ticket_counts.get("processing", 0)
    escalated = ticket_counts.get("escalated", 0)

    # 每个企业的工单概况
    ent_stats = []
    for e in enterprises:
        eid = e["enterprise_id"]
        ec = ts.count_by_status(enterprise_id=eid)
        ent_stats.append({
            "enterprise_id": eid,
            "name": e["name"],
            "total": sum(ec.values()),
            "today": ts.count_today(enterprise_id=eid),
            "created": ec.get("created", 0),
            "processing": ec.get("processing", 0),
            "pending_review": ec.get("pending_review", 0),
            "resolved": ec.get("resolved", 0),
            "closed": ec.get("closed", 0),
            "escalated": ec.get("escalated", 0),
        })

    return {
        "enterprise_count": ent_count,
        "user_count": user_count,
        "ticket_total": ticket_total,
        "ticket_today": today_count,
        "pending_tickets": pending,
        "escalated_tickets": escalated,
        "ticket_by_status": ticket_counts,
        "enterprises": [{"id": e["enterprise_id"], "name": e["name"]} for e in enterprises],
        "enterprise_stats": ent_stats,
    }


@app.get("/api/admin/enterprises")
async def admin_list_enterprises(
    admin: dict = Depends(require_admin),
):
    return {"enterprises": enterprise_store.list_all()}


@app.post("/api/admin/enterprises")
async def admin_create_enterprise(
    data: dict,
    admin: dict = Depends(require_admin),
):
    try:
        ent = enterprise_store.register(data["enterprise_id"], data["name"])
        return {"enterprise": ent}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/admin/enterprises/{enterprise_id}")
async def admin_update_enterprise(
    enterprise_id: str,
    data: dict,
    admin: dict = Depends(require_admin),
):
    ent = enterprise_store.update_enterprise(enterprise_id, data.get("name"))
    if not ent:
        raise HTTPException(status_code=404, detail="企业不存在")
    return {"enterprise": {"enterprise_id": ent["enterprise_id"], "name": ent["name"], "created_at": ent["created_at"]}}


@app.delete("/api/admin/enterprises/{enterprise_id}")
async def admin_delete_enterprise(
    enterprise_id: str,
    admin: dict = Depends(require_admin),
):
    ok = enterprise_store.delete_enterprise(enterprise_id)
    if not ok:
        raise HTTPException(status_code=404, detail="企业不存在")
    return {"deleted": True}


@app.get("/api/admin/users")
async def admin_list_users(
    enterprise_id: str = "",
    admin: dict = Depends(require_admin),
):
    if enterprise_id:
        users = user_store.list_by_enterprise(enterprise_id)
    else:
        users = user_store.list_all_users()
    return {"users": users}


@app.post("/api/admin/users")
async def admin_create_user(
    data: dict,
    admin: dict = Depends(require_admin),
):
    try:
        user = user_store.register_user(
            enterprise_id=data["enterprise_id"],
            username=data["username"],
            password=data["password"],
            display_name=data.get("display_name", data["username"]),
            role=data.get("role", "member"),
        )
        return {"user": user}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/admin/users/{user_id}")
async def admin_update_user(
    user_id: str,
    data: dict,
    admin: dict = Depends(require_admin),
):
    user = user_store.update_user(user_id, **data)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    return {"user": {"user_id": user["user_id"], "enterprise_id": user["enterprise_id"],
                     "username": user["username"], "display_name": user["display_name"],
                     "role": user["role"]}}


@app.delete("/api/admin/users/{user_id}")
async def admin_delete_user(
    user_id: str,
    admin: dict = Depends(require_admin),
):
    ok = user_store.delete_user(user_id)
    if not ok:
        raise HTTPException(status_code=404, detail="用户不存在")
    return {"deleted": True}


@app.get("/api/admin/tickets")
async def admin_list_tickets(
    enterprise_id: str = "",
    status: str = "",
    priority: str = "",
    admin: dict = Depends(require_admin),
):
    from agents.ticket_handler import TicketStore
    ts = TicketStore(db_path=str(_DB_PATH))
    tickets = ts.list_all(
        enterprise_id=enterprise_id or None,
        status=status or None,
        priority=priority or None,
    )
    return {"tickets": tickets}


@app.get("/api/admin/tickets/{ticket_id}")
async def admin_get_ticket(
    ticket_id: str,
    admin: dict = Depends(require_admin),
):
    from agents.ticket_handler import TicketStore
    ts = TicketStore(db_path=str(_DB_PATH))
    ticket = ts.query(ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="工单不存在")
    # 带上 checkpoint 对话消息
    messages = []
    sid = ticket.get("session_id", "")
    uid = ticket.get("user_id", "")
    if sid and uid and graph:
        # 尝试多种 thread_id 格式
        for tid in (f"{uid}:{sid}", sid):
            try:
                config = {"configurable": {"thread_id": tid}}
                state = await graph.aget_state(config)
                if state.values:
                    for msg in state.values.get("messages", []):
                        messages.append({"role": "user" if msg.type == "human" else "assistant", "content": msg.content})
                    if messages: break
            except Exception: continue
    return {"ticket": ticket, "messages": messages}


@app.put("/api/admin/tickets/{ticket_id}")
async def admin_update_ticket(
    ticket_id: str,
    data: dict,
    admin: dict = Depends(require_admin),
):
    from agents.ticket_handler import TicketStore
    ts = TicketStore(db_path=str(_DB_PATH))
    ticket = ts.update_ticket(ticket_id, **data)
    if not ticket:
        raise HTTPException(status_code=404, detail="工单不存在")
    return {"ticket": ticket}


@app.patch("/api/admin/tickets/{ticket_id}/status")
async def admin_update_ticket_status(
    ticket_id: str,
    data: dict,
    admin: dict = Depends(require_admin),
):
    from agents.ticket_handler import TicketStore
    ts = TicketStore(db_path=str(_DB_PATH))
    ticket = ts.update_status(ticket_id, data.get("status", ""))
    if not ticket:
        raise HTTPException(status_code=404, detail="工单不存在")
    return {"ticket": ticket}


# ── 知识库管理 ─────────────────────────────────────────

@app.get("/api/admin/knowledge")
async def admin_knowledge_overview(
    admin: dict = Depends(require_admin),
):
    """知识库概览 — 命名知识库 + 企业分配"""
    kbs = kb_store.overview()
    # 加上文档数（从 Chroma 统计 kb_id）
    for kb in kbs:
        kb["document_count"] = long_term_memory.count(enterprise_id=None)  # 暂用全局计数，后续按 kb_id
    return {"knowledge": kbs}


@app.post("/api/admin/knowledge")
async def admin_create_kb(
    data: dict,
    admin: dict = Depends(require_admin),
):
    """创建命名知识库"""
    kb = kb_store.create(data["name"], data.get("description", ""))
    # 分配给企业
    for ent_id in data.get("enterprise_ids", []):
        kb_store.assign(kb["kb_id"], ent_id)
    kb["enterprises"] = data.get("enterprise_ids", [])
    return {"knowledge_base": kb}


@app.delete("/api/admin/knowledge/{kb_id}")
async def admin_delete_kb(
    kb_id: str,
    admin: dict = Depends(require_admin),
):
    kb_store.delete(kb_id)
    return {"deleted": True}


@app.post("/api/admin/knowledge/{kb_id}/assign")
async def admin_assign_kb(
    kb_id: str,
    data: dict,
    admin: dict = Depends(require_admin),
):
    """分配/取消分配知识库给企业"""
    ent_id = data["enterprise_id"]
    if data.get("remove"):
        kb_store.unassign(kb_id, ent_id)
    else:
        kb_store.assign(kb_id, ent_id)
    return {"kb_id": kb_id, "enterprises": kb_store.get_assignments(kb_id)}


@app.post("/api/admin/knowledge/{kb_id}/import")
async def admin_import_kb(
    kb_id: str,
    file: UploadFile = File(...),
    format: str = Form("json"),
    content_field: str = Form("content"),
    source_field: str = Form(""),
    admin: dict = Depends(require_admin),
):
    """向指定知识库导入文档"""
    if format not in ("json", "csv", "txt"):
        raise HTTPException(status_code=400, detail=f"不支持的格式: {format}")

    kb = kb_store.overview()
    kb_info = next((k for k in kb if k["kb_id"] == kb_id), None)
    if not kb_info:
        raise HTTPException(status_code=404, detail="知识库不存在")

    raw = await file.read()
    start = time.time()
    docs = []

    if format == "json":
        data = json.loads(raw)
        if isinstance(data, dict): data = [data]
        for item in data:
            content = item.get("content", "")
            if content.strip():
                docs.append({"content": content, "source": item.get("source", file.filename or "upload"), "metadata": item.get("metadata", {})})
    elif format == "csv":
        text = raw.decode("utf-8")
        reader = csv.DictReader(io.StringIO(text))
        for row in reader:
            content = row.get(content_field, "")
            if not content.strip(): continue
            source = row.get(source_field, file.filename) if source_field else file.filename
            metadata = {k: v for k, v in row.items() if k != content_field and k != source_field and v}
            docs.append({"content": content, "source": source, "metadata": metadata})
    elif format == "txt":
        text = raw.decode("utf-8")
        chunks = long_term_memory._chunk_text(text)
        for chunk in chunks:
            docs.append({"content": chunk, "source": file.filename or "upload", "metadata": {}})

    if not docs: return {"total": 0, "imported": 0, "doc_ids": []}

    # 用 kb_id 作为 enterprise_id 写入 Chroma（让每个 KB 的数据隔离）
    # 同时保留原始 enterprise_id 在 metadata 里
    for d in docs:
        d["metadata"]["kb_id"] = kb_id
        d["metadata"]["kb_name"] = kb_info.get("name", "")

    doc_ids = long_term_memory.add_documents_batch(docs, enterprise_id="kb", kb_id=kb_id)
    elapsed = int((time.time() - start) * 1000)
    return {"total": len(docs), "imported": len(doc_ids), "doc_ids": doc_ids, "duration_ms": elapsed}


@app.put("/api/admin/knowledge/{kb_id}")
async def admin_update_kb(
    kb_id: str,
    data: dict,
    admin: dict = Depends(require_admin),
):
    """更新知识库名称"""
    from auth.kb_store import KnowledgeBaseStore as KBS
    conn = sqlite3.connect(str(_DB_PATH))
    conn.execute("UPDATE knowledge_bases SET name=?, description=? WHERE kb_id=?",
                 (data.get("name", ""), data.get("description", ""), kb_id))
    conn.commit()
    conn.close()
    return {"updated": True}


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
    enterprise: dict = Depends(get_current_enterprise),
):
    """上传文件导入知识库（按企业隔离）"""
    if format not in ("xlsx", "json", "csv", "txt"):
        raise HTTPException(status_code=400, detail=f"不支持的格式: {format}")

    enterprise_id = enterprise["enterprise_id"]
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

    doc_ids = long_term_memory.add_documents_batch(docs, enterprise_id=enterprise_id)
    elapsed = int((time.time() - start) * 1000)

    return KnowledgeImportResponse(
        total=len(docs),
        imported=len(doc_ids),
        doc_ids=doc_ids,
        duration_ms=elapsed,
    )


@app.get("/api/knowledge/stats")
async def knowledge_stats(
    enterprise: dict = Depends(get_current_enterprise),
):
    """知识库统计（按企业）"""
    ent_count = long_term_memory.count(enterprise_id=enterprise["enterprise_id"])
    return {
        "enterprise_id": enterprise["enterprise_id"],
        "collection": "long_term_memory",
        "total_documents": ent_count,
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

    @app.get("/admin")
    async def serve_admin():
        return FileResponse(STATIC_DIR / "admin.html")

    @app.get("/login")
    async def serve_login():
        return FileResponse(STATIC_DIR / "login.html")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "api.main:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8001")),
        reload=True,
    )
