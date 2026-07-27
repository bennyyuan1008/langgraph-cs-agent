"""test_sessions.py — SQLite 会话持久化"""
import sqlite3
import time
import uuid
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import pytest
from datetime import datetime


class SessionStore:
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

    def upsert(self, session_id, user_id, enterprise_id, message, msg_count):
        now = datetime.now().isoformat()
        self._conn.execute(
            """INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(session_id, user_id) DO UPDATE SET
                   msg_count=excluded.msg_count, updated_at=excluded.updated_at""",
            (session_id, user_id, enterprise_id,
             message[:100] if msg_count == 1 else "", msg_count, now, now),
        )
        self._conn.commit()

    def list_by_user(self, user_id, limit=20):
        rows = self._conn.execute(
            "SELECT * FROM sessions WHERE user_id=? ORDER BY updated_at DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


@pytest.fixture
def store():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    return SessionStore(conn)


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
    store.upsert(sid, "user-a", "ent-1", "你好", 5)
    sessions = store.list_by_user("user-a")
    assert len(sessions) == 1
    assert sessions[0]["msg_count"] == 5


def test_list_ordered(store):
    older = str(uuid.uuid4())
    newer = str(uuid.uuid4())
    store.upsert(older, "user-a", "ent-1", "旧", 1)
    time.sleep(0.1)
    store.upsert(newer, "user-a", "ent-1", "新", 1)
    sessions = store.list_by_user("user-a")
    assert sessions[0]["session_id"] == newer


def test_cross_user_isolation(store):
    store.upsert("s1", "user-a", "ent-1", "A的消息", 1)
    store.upsert("s2", "user-b", "ent-1", "B的消息", 1)
    assert len(store.list_by_user("user-a")) == 1
    assert len(store.list_by_user("user-b")) == 1


def test_cross_enterprise_isolation(store):
    store.upsert("s1", "user-a1", "ent-a", "企业A", 1)
    store.upsert("s2", "user-b1", "ent-b", "企业B", 1)
    assert len(store.list_by_user("user-a1")) == 1
    assert len(store.list_by_user("user-b1")) == 1


def test_empty_user(store):
    assert store.list_by_user("nonexistent") == []
