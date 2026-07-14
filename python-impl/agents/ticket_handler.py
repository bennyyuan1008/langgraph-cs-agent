"""
工单处理Agent — 工单CRUD与流转
负责创建、查询、更新工单，对接工单系统，处理退款/理赔/开户等业务办理类需求。
通过MCP工具协议调用外部工单系统。

多租户支持：
- tickets 表加 enterprise_id / user_id 列
- 创建工单记录所属企业和用户
- 查询按企业隔离，企业管理员可查全部
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from tracing.otel_config import trace_agent_call


class TicketStatus(str, Enum):
    CREATED = "created"
    PROCESSING = "processing"
    PENDING_REVIEW = "pending_review"
    RESOLVED = "resolved"
    CLOSED = "closed"
    ESCALATED = "escalated"


class TicketPriority(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


TICKET_SYSTEM_PROMPT = """你是一个专业的工单处理Agent，负责处理客户的业务办理请求。

你的职责：
1. 分析用户需求，判断是否需要创建工单
2. 提取工单关键信息（类型、优先级、描述）
3. 创建工单并返回工单号
4. 查询现有工单状态

工单类型：
- refund: 退款申请
- claim: 理赔申请
- account_open: 开户申请
- account_change: 账户变更
- complaint: 投诉工单
- general: 通用工单

优先级判断规则：
- urgent: 资金安全、账户被盗
- high: 退款超时、理赔争议
- medium: 常规业务办理
- low: 信息咨询类

请以JSON格式返回工单信息：
{
    "action": "create|query|update",
    "ticket_type": "refund|claim|account_open|...",
    "priority": "low|medium|high|urgent",
    "summary": "工单摘要",
    "details": "详细描述"
}
"""


_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "system.db"


class TicketStore:
    """工单存储 — SQLite 持久化"""

    def __init__(self, db_path: str | Path | None = None):
        self._db_path = Path(db_path) if db_path else _DB_PATH
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self):
        conn = self._get_conn()
        try:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS tickets (
                    ticket_id   TEXT PRIMARY KEY,
                    type        TEXT NOT NULL,
                    priority    TEXT NOT NULL,
                    status      TEXT NOT NULL DEFAULT 'created',
                    summary     TEXT NOT NULL,
                    details     TEXT NOT NULL DEFAULT '',
                    user_id     TEXT NOT NULL DEFAULT '',
                    created_at  TEXT NOT NULL,
                    updated_at  TEXT NOT NULL
                )
            """)
            # 多租户迁移：添加 enterprise_id 和 user_id 列（兼容旧表）
            cursor = conn.execute("PRAGMA table_info(tickets)")
            columns = [row[1] for row in cursor.fetchall()]
            if "enterprise_id" not in columns:
                conn.execute(
                    "ALTER TABLE tickets ADD COLUMN enterprise_id TEXT NOT NULL DEFAULT 'legacy'"
                )
            if "session_id" not in columns:
                conn.execute(
                    "ALTER TABLE tickets ADD COLUMN session_id TEXT NOT NULL DEFAULT ''"
                )
            conn.commit()
        finally:
            conn.close()

    def _row_to_dict(self, row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        result = {
            "ticket_id": row["ticket_id"],
            "type": row["type"],
            "priority": row["priority"],
            "status": row["status"],
            "summary": row["summary"],
            "details": row["details"],
            "user_id": row["user_id"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
        # enterprise_id 可能不存在于旧表
        try:
            result["enterprise_id"] = row["enterprise_id"]
        except (IndexError, KeyError):
            result["enterprise_id"] = "legacy"
        try:
            result["session_id"] = row["session_id"]
        except (IndexError, KeyError):
            result["session_id"] = ""
        return result

    def create(
        self,
        ticket_type: str,
        priority: str,
        summary: str,
        details: str,
        user_id: str,
        enterprise_id: str = "legacy",
        session_id: str = "",
    ) -> dict:
        ticket_id = f"TK-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        now = datetime.now().isoformat()
        conn = self._get_conn()
        try:
            conn.execute(
                """INSERT INTO tickets
                       (ticket_id, type, priority, status, summary, details,
                        user_id, enterprise_id, session_id, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (ticket_id, ticket_type, priority, TicketStatus.CREATED.value,
                 summary, details, user_id, enterprise_id, session_id, now, now),
            )
            conn.commit()
        finally:
            conn.close()
        return self._row_to_dict({
            "ticket_id": ticket_id,
            "type": ticket_type,
            "priority": priority,
            "status": TicketStatus.CREATED.value,
            "summary": summary,
            "details": details,
            "user_id": user_id,
            "enterprise_id": enterprise_id,
            "session_id": session_id,
            "created_at": now,
            "updated_at": now,
        })

    def query(self, ticket_id: str) -> dict | None:
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)
            ).fetchone()
            return self._row_to_dict(row)
        finally:
            conn.close()

    def query_by_user(self, enterprise_id: str, user_id: str) -> list[dict]:
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT * FROM tickets WHERE enterprise_id = ? AND user_id = ? ORDER BY created_at DESC",
                (enterprise_id, user_id),
            ).fetchall()
            return [self._row_to_dict(r) for r in rows]
        finally:
            conn.close()

    def query_by_enterprise(self, enterprise_id: str) -> list[dict]:
        """查询企业下所有工单（管理员用）"""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT * FROM tickets WHERE enterprise_id = ? ORDER BY created_at DESC",
                (enterprise_id,),
            ).fetchall()
            return [self._row_to_dict(r) for r in rows]
        finally:
            conn.close()

    def update_status(self, ticket_id: str, status: str) -> dict | None:
        now = datetime.now().isoformat()
        conn = self._get_conn()
        try:
            conn.execute(
                "UPDATE tickets SET status = ?, updated_at = ? WHERE ticket_id = ?",
                (status, now, ticket_id),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)
            ).fetchone()
            return self._row_to_dict(row)
        finally:
            conn.close()


    def list_all(self, enterprise_id: str | None = None,
                 status: str | None = None, priority: str | None = None,
                 limit: int = 100, offset: int = 0) -> list[dict]:
        """管理员工单列表，支持按企业/状态/优先级筛选"""
        where = []
        params = []
        if enterprise_id:
            where.append("enterprise_id = ?")
            params.append(enterprise_id)
        if status:
            where.append("status = ?")
            params.append(status)
        if priority:
            where.append("priority = ?")
            params.append(priority)
        where_clause = ("WHERE " + " AND ".join(where)) if where else ""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                f"SELECT * FROM tickets {where_clause} ORDER BY created_at DESC LIMIT ? OFFSET ?",
                params + [limit, offset],
            ).fetchall()
            return [self._row_to_dict(r) for r in rows]
        finally:
            conn.close()

    def update_ticket(self, ticket_id: str, **fields) -> dict | None:
        """管理员修改工单字段（type, priority, status, summary, details, assignee）"""
        allowed = {"type", "priority", "status", "summary", "details"}
        updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not updates:
            return self.query(ticket_id)
        updates["updated_at"] = datetime.now().isoformat()
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [ticket_id]
        conn = self._get_conn()
        try:
            conn.execute(f"UPDATE tickets SET {set_clause} WHERE ticket_id = ?", values)
            conn.commit()
            return self.query(ticket_id)
        finally:
            conn.close()

    def count_by_status(self, enterprise_id: str | None = None) -> dict[str, int]:
        """按状态统计工单数"""
        if enterprise_id:
            rows = self._get_conn().execute(
                "SELECT status, COUNT(*) as cnt FROM tickets WHERE enterprise_id = ? GROUP BY status",
                (enterprise_id,),
            ).fetchall()
        else:
            rows = self._get_conn().execute(
                "SELECT status, COUNT(*) as cnt FROM tickets GROUP BY status"
            ).fetchall()
        return {r["status"]: r["cnt"] for r in rows}

    def count_today(self, enterprise_id: str | None = None) -> int:
        """今日新增工单数"""
        today = datetime.now().strftime("%Y-%m-%d")
        if enterprise_id:
            row = self._get_conn().execute(
                "SELECT COUNT(*) FROM tickets WHERE enterprise_id = ? AND created_at >= ?",
                (enterprise_id, today),
            ).fetchone()
        else:
            row = self._get_conn().execute(
                "SELECT COUNT(*) FROM tickets WHERE created_at >= ?", (today,)
            ).fetchone()
        return row[0] if row else 0


class TicketHandlerAgent:
    """工单处理Agent"""

    def __init__(self, llm: ChatOpenAI, ticket_store: TicketStore | None = None):
        self.llm = llm
        self.ticket_store = ticket_store or TicketStore()

    @trace_agent_call("ticket_analyze")
    async def analyze_request(self, user_message: str) -> dict:
        """分析用户需求，提取工单信息"""
        messages = [
            SystemMessage(content=TICKET_SYSTEM_PROMPT),
            HumanMessage(content=f"用户消息: {user_message}"),
        ]

        response = await self.llm.ainvoke(messages)

        import json
        try:
            return json.loads(response.content)
        except json.JSONDecodeError:
            return {
                "action": "create",
                "ticket_type": "general",
                "priority": "medium",
                "summary": user_message[:100],
                "details": user_message,
            }

    @trace_agent_call("ticket_create")
    async def create_ticket(self, ticket_info: dict, user_id: str, enterprise_id: str) -> str:
        """创建工单"""
        ticket = self.ticket_store.create(
            ticket_type=ticket_info.get("ticket_type", "general"),
            priority=ticket_info.get("priority", "medium"),
            summary=ticket_info.get("summary", ""),
            details=ticket_info.get("details", ""),
            user_id=user_id,
            enterprise_id=enterprise_id,
        )

        priority_label = {
            "low": "普通", "medium": "中等", "high": "高", "urgent": "紧急"
        }.get(ticket["priority"], "中等")

        return (
            f"工单已创建成功！\n\n"
            f"📋 工单号: {ticket['ticket_id']}\n"
            f"📝 类型: {ticket['type']}\n"
            f"⚡ 优先级: {priority_label}\n"
            f"📄 摘要: {ticket['summary']}\n"
            f"🕐 创建时间: {ticket['created_at']}\n\n"
            f"我们将尽快处理您的请求，请保存好工单号以便后续查询。"
        )

    @trace_agent_call("ticket_query")
    async def query_ticket(self, ticket_id: str) -> str:
        """查询工单状态"""
        ticket = self.ticket_store.query(ticket_id)
        if not ticket:
            return f"未找到工单号 {ticket_id}，请确认工单号是否正确。"

        status_label = {
            "created": "已创建",
            "processing": "处理中",
            "pending_review": "待审核",
            "resolved": "已解决",
            "closed": "已关闭",
            "escalated": "已升级",
        }.get(ticket["status"], ticket["status"])

        return (
            f"工单查询结果：\n\n"
            f"📋 工单号: {ticket['ticket_id']}\n"
            f"📊 状态: {status_label}\n"
            f"📝 类型: {ticket['type']}\n"
            f"📄 摘要: {ticket['summary']}\n"
            f"🕐 创建时间: {ticket['created_at']}\n"
            f"🔄 更新时间: {ticket['updated_at']}"
        )

    @trace_agent_call("ticket_handler_process")
    async def process(self, state: dict[str, Any]) -> dict[str, Any]:
        """作为Graph节点处理状态"""
        messages = state.get("messages", [])
        user_id = state.get("user_id", "anonymous")
        enterprise_id = state.get("enterprise_id", "legacy")

        if not messages:
            return state

        last_message = messages[-1].content
        ticket_info = await self.analyze_request(last_message)

        action = ticket_info.get("action", "create")

        if action == "query" and "ticket_id" in ticket_info:
            result = await self.query_ticket(ticket_info["ticket_id"])
        else:
            result = await self.create_ticket(ticket_info, user_id, enterprise_id)

        return {
            **state,
            "sub_results": {
                **state.get("sub_results", {}),
                "ticket_handler": result,
            },
        }
