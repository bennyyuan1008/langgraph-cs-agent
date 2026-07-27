"""知识库管理存储"""
from __future__ import annotations
import sqlite3, uuid
from datetime import datetime
from pathlib import Path
from typing import Any

_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "system.db"


class KnowledgeBaseStore:
    def __init__(self, db_path: str = ""):
        self._db_path = db_path or str(_DB_PATH)

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def init_table(self):
        conn = self._get_conn()
        try:
            conn.execute("""CREATE TABLE IF NOT EXISTS knowledge_bases (
                kb_id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT DEFAULT '',
                created_at TEXT NOT NULL)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS enterprise_kb (
                enterprise_id TEXT NOT NULL, kb_id TEXT NOT NULL,
                PRIMARY KEY (enterprise_id, kb_id))""")
            conn.commit()
        finally:
            conn.close()

    def create(self, name: str, description: str = "") -> dict:
        kb_id = f"kb-{uuid.uuid4().hex[:8]}"
        now = datetime.now().isoformat()
        conn = self._get_conn()
        try:
            conn.execute(
                "INSERT INTO knowledge_bases VALUES (?, ?, ?, ?)",
                (kb_id, name, description, now))
            conn.commit()
        finally:
            conn.close()
        return {"kb_id": kb_id, "name": name, "description": description, "created_at": now}

    def list_all(self) -> list[dict]:
        conn = self._get_conn()
        try:
            rows = conn.execute("SELECT * FROM knowledge_bases ORDER BY created_at DESC").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def list_for_enterprise(self, enterprise_id: str) -> list[str]:
        """返回企业分配到的所有 kb_id"""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT kb_id FROM enterprise_kb WHERE enterprise_id=?", (enterprise_id,)
            ).fetchall()
            return [r["kb_id"] for r in rows]
        finally:
            conn.close()

    def assign(self, kb_id: str, enterprise_id: str) -> bool:
        conn = self._get_conn()
        try:
            conn.execute("INSERT OR IGNORE INTO enterprise_kb VALUES (?,?)",
                         (enterprise_id, kb_id))
            conn.commit()
            return True
        finally:
            conn.close()

    def unassign(self, kb_id: str, enterprise_id: str) -> bool:
        conn = self._get_conn()
        try:
            conn.execute("DELETE FROM enterprise_kb WHERE enterprise_id=? AND kb_id=?",
                         (enterprise_id, kb_id))
            conn.commit()
            return True
        finally:
            conn.close()

    def get_assignments(self, kb_id: str) -> list[str]:
        """返回某 KB 被分配给了哪些企业"""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT enterprise_id FROM enterprise_kb WHERE kb_id=?", (kb_id,)
            ).fetchall()
            return [r["enterprise_id"] for r in rows]
        finally:
            conn.close()

    def delete(self, kb_id: str) -> bool:
        conn = self._get_conn()
        try:
            conn.execute("DELETE FROM enterprise_kb WHERE kb_id=?", (kb_id,))
            conn.execute("DELETE FROM knowledge_bases WHERE kb_id=?", (kb_id,))
            conn.commit()
            return True
        finally:
            conn.close()

    def overview(self) -> list[dict]:
        """知识库概览：每个 KB 的名称 + 分配的企业列表"""
        conn = self._get_conn()
        try:
            kbs = conn.execute("SELECT * FROM knowledge_bases ORDER BY created_at DESC").fetchall()
            result = []
            for kb in kbs:
                ents = conn.execute(
                    "SELECT enterprise_id FROM enterprise_kb WHERE kb_id=?", (kb["kb_id"],)
                ).fetchall()
                result.append({
                    "kb_id": kb["kb_id"], "name": kb["name"],
                    "description": kb["description"],
                    "enterprises": [e["enterprise_id"] for e in ents],
                    "created_at": kb["created_at"],
                })
            return result
        finally:
            conn.close()
