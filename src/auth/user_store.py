"""
企业内用户存储 — SQLite 持久化
每个用户属于一个企业，同一企业内用户名唯一。
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from passlib.context import CryptContext

_pwd_ctx = CryptContext(schemes=["bcrypt"])

_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "system.db"


class UserStore:
    """企业内用户 CRUD"""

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
                CREATE TABLE IF NOT EXISTS users (
                    user_id       TEXT PRIMARY KEY,
                    enterprise_id TEXT NOT NULL,
                    username      TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    display_name  TEXT NOT NULL,
                    role          TEXT NOT NULL DEFAULT 'member',
                    created_at    TEXT NOT NULL,
                    UNIQUE(enterprise_id, username)
                )
            """)
            conn.commit()
        finally:
            conn.close()

    def register_user(
        self,
        enterprise_id: str,
        username: str,
        password: str,
        display_name: str,
        role: str = "member",
    ) -> dict[str, Any]:
        """在企业下创建新用户"""
        user_id = f"{enterprise_id}-{uuid.uuid4().hex[:8]}"
        now = datetime.now().isoformat()
        password_hash = _pwd_ctx.hash(password)
        conn = self._get_conn()
        try:
            conn.execute(
                """INSERT INTO users
                       (user_id, enterprise_id, username, password_hash, display_name, role, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (user_id, enterprise_id, username, password_hash, display_name, role, now),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            raise ValueError(f"企业 '{enterprise_id}' 下已存在用户 '{username}'")
        finally:
            conn.close()
        return {
            "user_id": user_id,
            "enterprise_id": enterprise_id,
            "username": username,
            "display_name": display_name,
            "role": role,
            "created_at": now,
        }

    def authenticate(
        self, enterprise_id: str, username: str, password: str
    ) -> tuple[bool, dict[str, Any] | None]:
        """验证用户身份"""
        user = self.get_by_username(enterprise_id, username)
        if user is None:
            return False, None
        if not _pwd_ctx.verify(password, user["password_hash"]):
            return False, None
        return True, user

    def get_by_username(
        self, enterprise_id: str, username: str
    ) -> dict[str, Any] | None:
        """按企业+用户名查询用户"""
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM users WHERE enterprise_id = ? AND username = ?",
                (enterprise_id, username),
            ).fetchone()
            if row is None:
                return None
            return {
                "user_id": row["user_id"],
                "enterprise_id": row["enterprise_id"],
                "username": row["username"],
                "password_hash": row["password_hash"],
                "display_name": row["display_name"],
                "role": row["role"],
                "created_at": row["created_at"],
            }
        finally:
            conn.close()

    def get_by_id(self, user_id: str) -> dict[str, Any] | None:
        """按用户 ID 查询"""
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
            if row is None:
                return None
            return {
                "user_id": row["user_id"],
                "enterprise_id": row["enterprise_id"],
                "username": row["username"],
                "password_hash": row["password_hash"],
                "display_name": row["display_name"],
                "role": row["role"],
                "created_at": row["created_at"],
            }
        finally:
            conn.close()

    def list_by_enterprise(
        self, enterprise_id: str
    ) -> list[dict[str, Any]]:
        """列出企业下所有用户（不含密码哈希）"""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                """SELECT user_id, enterprise_id, username, display_name, role, created_at
                   FROM users WHERE enterprise_id = ? ORDER BY created_at DESC""",
                (enterprise_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def list_all_users(self) -> list[dict[str, Any]]:
        """列出所有用户（跨企业，管理员用，不含密码哈希）"""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                """SELECT user_id, enterprise_id, username, display_name, role, created_at
                   FROM users ORDER BY created_at DESC"""
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def update_user(
        self, user_id: str, **fields: Any
    ) -> dict[str, Any] | None:
        """更新用户字段（display_name, role, password, username）"""
        allowed = {"display_name", "role", "username"}
        updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if "password" in fields and fields["password"]:
            updates["password_hash"] = _pwd_ctx.hash(fields["password"])
        if not updates:
            return self.get_by_id(user_id)
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [user_id]
        conn = self._get_conn()
        try:
            conn.execute(
                f"UPDATE users SET {set_clause} WHERE user_id = ?", values
            )
            conn.commit()
            return self.get_by_id(user_id)
        finally:
            conn.close()

    def delete_user(self, user_id: str) -> bool:
        """删除用户"""
        conn = self._get_conn()
        try:
            cur = conn.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()
