"""
企业账号存储 — SQLite 持久化
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from passlib.context import CryptContext

_pwd_ctx = CryptContext(schemes=["bcrypt"])

_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "system.db"


class EnterpriseStore:
    """企业账号 CRUD"""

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
                CREATE TABLE IF NOT EXISTS enterprises (
                    enterprise_id TEXT PRIMARY KEY,
                    name          TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at    TEXT NOT NULL
                )
            """)
            conn.commit()
        finally:
            conn.close()

    def register(
        self, enterprise_id: str, name: str, password: str = ""
    ) -> dict[str, Any]:
        """注册新企业（password 可选，用于企业级管理员账号）"""
        now = datetime.now().isoformat()
        password_hash = _pwd_ctx.hash(password) if password else _pwd_ctx.hash(enterprise_id)
        conn = self._get_conn()
        try:
            conn.execute(
                """INSERT INTO enterprises (enterprise_id, name, password_hash, created_at)
                   VALUES (?, ?, ?, ?)""",
                (enterprise_id, name, password_hash, now),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            raise ValueError(f"企业 '{enterprise_id}' 已存在")
        finally:
            conn.close()
        return {
            "enterprise_id": enterprise_id,
            "name": name,
            "created_at": now,
        }

    def update_enterprise(
        self, enterprise_id: str, name: str = None
    ) -> dict[str, Any] | None:
        """更新企业信息"""
        if not name:
            return self.get_by_id(enterprise_id)
        conn = self._get_conn()
        try:
            conn.execute(
                "UPDATE enterprises SET name = ? WHERE enterprise_id = ?",
                (name, enterprise_id),
            )
            conn.commit()
            return self.get_by_id(enterprise_id)
        finally:
            conn.close()

    def authenticate(
        self, enterprise_id: str, password: str
    ) -> tuple[bool, dict[str, Any] | None]:
        """验证企业账号"""
        row = self.get_by_id(enterprise_id)
        if row is None:
            return False, None
        if not _pwd_ctx.verify(password, row["password_hash"]):
            return False, None
        return True, row

    def get_by_id(
        self, enterprise_id: str
    ) -> dict[str, Any] | None:
        """查询企业信息"""
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM enterprises WHERE enterprise_id = ?",
                (enterprise_id,),
            ).fetchone()
            if row is None:
                return None
            return {
                "enterprise_id": row["enterprise_id"],
                "name": row["name"],
                "password_hash": row["password_hash"],
                "created_at": row["created_at"],
            }
        finally:
            conn.close()

    def list_all(self) -> list[dict[str, Any]]:
        """列出所有企业（不含密码哈希）"""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT enterprise_id, name, created_at FROM enterprises ORDER BY created_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def delete_enterprise(self, enterprise_id: str) -> bool:
        """删除企业（级联删除用户）"""
        conn = self._get_conn()
        try:
            conn.execute("DELETE FROM users WHERE enterprise_id = ?", (enterprise_id,))
            cur = conn.execute("DELETE FROM enterprises WHERE enterprise_id = ?", (enterprise_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()
