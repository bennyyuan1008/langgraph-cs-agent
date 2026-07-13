"""test_admin.py — 管理后台单元测试"""
import sys
sys.path.insert(0, '/mnt/workspace/project/smart-cs-multi-agent-main/python-impl')

import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock

from auth.user_store import UserStore
from auth.enterprise_store import EnterpriseStore
from auth.dependencies import require_admin
from agents.ticket_handler import TicketStore


# ── require_admin 权限 ──

@pytest.mark.asyncio
async def test_require_admin_allows_admin():
    """admin 角色 → 通过"""
    from fastapi import HTTPException
    payload = {"role": "admin", "user_id": "u1", "enterprise_id": "demo"}
    result = await require_admin(payload)
    assert result == payload


@pytest.mark.asyncio
async def test_require_admin_rejects_member():
    """member 角色 → 403"""
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        await require_admin({"role": "member", "user_id": "u2", "enterprise_id": "demo"})
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_require_admin_rejects_no_role():
    """无 role 字段 → 403"""
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        await require_admin({"user_id": "u3"})
    assert exc.value.status_code == 403


# ── UserStore 扩展 ──

@pytest.fixture
def user_store():
    return UserStore()


def test_update_user_display_name(user_store):
    users = user_store.list_all_users()
    if not users:
        pytest.skip("No users in DB")
    uid = users[0]["user_id"]
    result = user_store.update_user(uid, display_name="测试改名")
    assert result is not None
    assert result["display_name"] == "测试改名"


def test_update_user_role(user_store):
    users = user_store.list_all_users()
    if not users:
        pytest.skip("No users in DB")
    uid = users[0]["user_id"]
    old_role = users[0]["role"]
    result = user_store.update_user(uid, role="admin")
    assert result["role"] == "admin"
    user_store.update_user(uid, role=old_role)  # 还原


def test_list_all_users(user_store):
    users = user_store.list_all_users()
    assert isinstance(users, list)


def test_delete_nonexistent_user(user_store):
    assert user_store.delete_user("nonexistent-user-id") == False


# ── EnterpriseStore 扩展 ──

@pytest.fixture
def enterprise_store():
    return EnterpriseStore()


def test_list_all_enterprises(enterprise_store):
    ents = enterprise_store.list_all()
    assert isinstance(ents, list)
    for e in ents:
        assert "password_hash" not in e


def test_delete_nonexistent_enterprise(enterprise_store):
    assert enterprise_store.delete_enterprise("nonexistent-ent") == False


# ── TicketStore 扩展 ──

@pytest.fixture
def ticket_store():
    return TicketStore()


def test_ticket_list_all(ticket_store):
    tickets = ticket_store.list_all(limit=10)
    assert isinstance(tickets, list)


def test_ticket_count_by_status(ticket_store):
    counts = ticket_store.count_by_status()
    assert isinstance(counts, dict)
    assert sum(counts.values()) >= 0


def test_ticket_count_today(ticket_store):
    cnt = ticket_store.count_today()
    assert cnt >= 0


def test_ticket_list_all_with_enterprise_filter(ticket_store):
    tickets = ticket_store.list_all(enterprise_id="demo", limit=5)
    for t in tickets:
        assert t.get("enterprise_id") == "demo" or t.get("enterprise_id") == "legacy"


def test_ticket_update(ticket_store):
    tickets = ticket_store.list_all(limit=1)
    if not tickets:
        pytest.skip("No tickets")
    tid = tickets[0]["ticket_id"]
    result = ticket_store.update_ticket(tid, summary="admin updated summary")
    assert result is not None
    assert "admin updated summary" in result.get("summary", "")


def test_ticket_update_status(ticket_store):
    tickets = ticket_store.list_all(limit=1)
    if not tickets:
        pytest.skip("No tickets")
    tid = tickets[0]["ticket_id"]
    result = ticket_store.update_status(tid, "processing")
    assert result is not None


# ── escalate 创建工单 ──

def test_escalate_ticket_creation(ticket_store):
    """转人工创建 escalated 工单"""
    ticket = ticket_store.create(
        ticket_type="complaint", priority="urgent",
        summary="用户请求转人工", details="测试转人工",
        user_id="test-user", enterprise_id="demo",
    )
    assert ticket["status"] == "created"
    updated = ticket_store.update_status(ticket["ticket_id"], "escalated")
    assert updated["status"] == "escalated"
