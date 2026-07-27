"""
多租户数据迁移脚本

将现有单用户数据迁移为多租户格式：
1. 合并 enterprises.db 和 tickets.db → system.db
2. Chroma 已有文档 metadata 补 enterprise_id="legacy"
3. tickets 表加 enterprise_id / user_id 列

用法:
  python scripts/migrate_tenant.py
  python scripts/migrate_tenant.py --chroma-persist-dir ./vector_store/chroma_db
  python scripts/migrate_tenant.py --dry-run
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from memory.long_term import LongTermMemory

_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
_OLD_ENTERPRISES_DB = _DATA_DIR / "enterprises.db"
_OLD_TICKETS_DB = _DATA_DIR / "tickets.db"
_NEW_SYSTEM_DB = _DATA_DIR / "system.db"


def merge_databases(dry_run: bool = False) -> dict:
    """将旧的 enterprises.db + tickets.db 合并到 system.db"""
    stats = {"enterprises_merged": 0, "users_merged": 0, "tickets_merged": 0, "errors": []}

    old_ent_exists = _OLD_ENTERPRISES_DB.exists()
    old_tkt_exists = _OLD_TICKETS_DB.exists()

    if not old_ent_exists and not old_tkt_exists:
        print("[SKIP] 没有找到旧数据库文件 (enterprises.db / tickets.db)")
        return stats

    if dry_run:
        if old_ent_exists:
            print(f"[DRY-RUN] 将合并 enterprises.db 到 system.db")
        if old_tkt_exists:
            print(f"[DRY-RUN] 将合并 tickets.db 到 system.db")
        return stats

    # 确保 system.db 有全部表结构
    from auth.enterprise_store import EnterpriseStore
    from auth.user_store import UserStore
    from agents.ticket_handler import TicketStore
    EnterpriseStore()   # 创建 enterprises 表
    UserStore()         # 创建 users 表
    TicketStore()       # 创建 tickets 表

    # 连接新旧库
    new_conn = sqlite3.connect(str(_NEW_SYSTEM_DB))

    try:
        if old_ent_exists:
            old_conn = sqlite3.connect(str(_OLD_ENTERPRISES_DB))
            try:
                # 迁移 enterprises 表
                rows = old_conn.execute("SELECT * FROM enterprises").fetchall()
                cols = [d[0] for d in old_conn.execute("PRAGMA table_info(enterprises)").fetchall()]
                if rows:
                    placeholders = ",".join(["?"] * len(cols))
                    col_names = ",".join(cols)
                    count = 0
                    for row in rows:
                        try:
                            new_conn.execute(
                                f"INSERT OR IGNORE INTO enterprises ({col_names}) VALUES ({placeholders})",
                                row,
                            )
                            count += 1
                        except sqlite3.IntegrityError:
                            pass
                    new_conn.commit()
                    stats["enterprises_merged"] = count
                    print(f"[OK] 已合并 {count} 条企业记录")
                else:
                    print("[OK] enterprises 表无数据")

                # 迁移 users 表
                user_rows = old_conn.execute("SELECT * FROM users").fetchall()
                user_cols = [d[0] for d in old_conn.execute("PRAGMA table_info(users)").fetchall()]
                if user_rows:
                    placeholders = ",".join(["?"] * len(user_cols))
                    col_names = ",".join(user_cols)
                    count = 0
                    for row in user_rows:
                        try:
                            new_conn.execute(
                                f"INSERT OR IGNORE INTO users ({col_names}) VALUES ({placeholders})",
                                row,
                            )
                            count += 1
                        except sqlite3.IntegrityError:
                            pass
                    new_conn.commit()
                    stats["users_merged"] = count
                    print(f"[OK] 已合并 {count} 条用户记录")
                else:
                    print("[OK] users 表无数据")
            finally:
                old_conn.close()

        if old_tkt_exists:
            old_conn = sqlite3.connect(str(_OLD_TICKETS_DB))
            try:
                rows = old_conn.execute("SELECT * FROM tickets").fetchall()
                old_cols = [d[0] for d in old_conn.execute("PRAGMA table_info(tickets)").fetchall()]
                # 新表可能有 enterprise_id 列而旧表没有
                new_cols = [d[0] for d in new_conn.execute("PRAGMA table_info(tickets)").fetchall()]
                common_cols = [c for c in old_cols if c in new_cols]

                if rows and common_cols:
                    placeholders = ",".join(["?"] * len(common_cols))
                    col_names = ",".join(common_cols)
                    count = 0
                    for row in rows:
                        # 只取公共列的值
                        old_idx = [old_cols.index(c) for c in common_cols]
                        vals = [row[i] for i in old_idx]
                        try:
                            new_conn.execute(
                                f"INSERT OR IGNORE INTO tickets ({col_names}) VALUES ({placeholders})",
                                vals,
                            )
                            count += 1
                        except sqlite3.IntegrityError:
                            pass
                    new_conn.commit()
                    stats["tickets_merged"] = count
                    print(f"[OK] 已合并 {count} 条工单记录")
                else:
                    print("[OK] tickets 表无数据")
            finally:
                old_conn.close()

    finally:
        new_conn.close()

    return stats


def migrate_tickets(dry_run: bool = False) -> dict:
    """确保 system.db 中 tickets 表有 enterprise_id 列"""
    stats = {"columns_added": 0, "rows_updated": 0, "errors": []}

    if not _NEW_SYSTEM_DB.exists():
        _NEW_SYSTEM_DB.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(_NEW_SYSTEM_DB))
    try:
        cursor = conn.execute("PRAGMA table_info(tickets)")
        columns = [row[1] for row in cursor.fetchall()]

        if "enterprise_id" not in columns:
            if dry_run:
                print(f"[DRY-RUN] 将添加 enterprise_id 列到 tickets 表")
                stats["columns_added"] = 1
            else:
                conn.execute(
                    "ALTER TABLE tickets ADD COLUMN enterprise_id TEXT NOT NULL DEFAULT 'legacy'"
                )
                conn.commit()
                stats["columns_added"] = 1
                print(f"[OK] 已添加 enterprise_id 列")

        # 补全空值
        if "enterprise_id" in columns:
            empty = conn.execute(
                "SELECT COUNT(*) FROM tickets WHERE enterprise_id IS NULL OR enterprise_id = ''"
            ).fetchone()[0]
            if empty > 0:
                if dry_run:
                    print(f"[DRY-RUN] 将更新 {empty} 条 enterprise_id 为 legacy")
                else:
                    conn.execute(
                        "UPDATE tickets SET enterprise_id = 'legacy' WHERE enterprise_id IS NULL OR enterprise_id = ''"
                    )
                    conn.commit()
                    stats["rows_updated"] = empty
                    print(f"[OK] 已更新 {empty} 条记录的 enterprise_id")

        total = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        print(f"[INFO] tickets 表共 {total} 条记录")
    except Exception as e:
        stats["errors"].append(str(e))
        print(f"[ERROR] tickets 迁移失败: {e}")
    finally:
        conn.close()

    return stats


def migrate_chroma(persist_dir: str, collection_name: str = "long_term_memory", dry_run: bool = False) -> dict:
    """迁移 Chroma 已有文档，补 enterprise_id metadata"""
    stats = {"total_docs": 0, "updated": 0, "errors": []}

    dir_path = Path(persist_dir)
    if not dir_path.exists():
        print(f"[SKIP] Chroma 持久化目录不存在: {persist_dir}")
        return stats

    try:
        import chromadb
    except ImportError:
        print("[SKIP] chromadb 未安装")
        return stats

    try:
        client = chromadb.PersistentClient(path=str(persist_dir))
        try:
            collection = client.get_collection(name=collection_name)
        except Exception:
            print(f"[SKIP] Chroma 集合 '{collection_name}' 不存在")
            return stats

        existing = collection.get(include=["metadatas"])
        ids = existing.get("ids", [])
        metadatas = existing.get("metadatas", [])
        stats["total_docs"] = len(ids)

        to_update_ids = []
        to_update_metadatas = []

        for i, (doc_id, meta) in enumerate(zip(ids, metadatas)):
            if meta is None:
                meta = {}
            if "enterprise_id" not in meta:
                meta["enterprise_id"] = "legacy"
                to_update_ids.append(doc_id)
                to_update_metadatas.append(meta)

        if to_update_ids:
            if dry_run:
                print(f"[DRY-RUN] 将更新 {len(to_update_ids)} 个 Chroma 文档的 metadata")
            else:
                collection.update(ids=to_update_ids, metadatas=to_update_metadatas)
                stats["updated"] = len(to_update_ids)
                print(f"[OK] 已更新 {len(to_update_ids)} 个文档的 metadata (enterprise_id: legacy)")
        else:
            print(f"[OK] 所有 {len(ids)} 个文档已包含 enterprise_id")
    except Exception as e:
        stats["errors"].append(str(e))
        print(f"[ERROR] Chroma 迁移失败: {e}")

    return stats


def main():
    parser = argparse.ArgumentParser(description="多租户数据迁移 — 合并旧库 + 补全 enterprise_id")
    parser.add_argument("--chroma-persist-dir", default="./vector_store/chroma_db",
                        help="Chroma 持久化目录")
    parser.add_argument("--chroma-collection", default="long_term_memory",
                        help="Chroma 集合名")
    parser.add_argument("--dry-run", action="store_true",
                        help="仅预览，不执行修改")
    args = parser.parse_args()

    print("=" * 52)
    print("  多租户数据迁移工具")
    print("=" * 52)

    if args.dry_run:
        print("\n[DRY-RUN 模式] 仅预览，不执行修改\n")

    print("\n--- 1. 合并旧库到 system.db ---")
    merge_stats = merge_databases(args.dry_run)

    print("\n--- 2. tickets 表补 enterprise_id 列 ---")
    ticket_stats = migrate_tickets(args.dry_run)

    print("\n--- 3. Chroma 向量库 ---")
    chroma_stats = migrate_chroma(args.chroma_persist_dir, args.chroma_collection, args.dry_run)

    print("\n" + "=" * 52)
    if args.dry_run:
        print("DRY-RUN 完成，未做任何修改")
    else:
        print("迁移完成！")
        print(f"  旧 enterprises.db: {merge_stats.get('enterprises_merged', 0)} 企业, {merge_stats.get('users_merged', 0)} 用户")
        print(f"  旧 tickets.db:     {merge_stats.get('tickets_merged', 0)} 工单")
        print(f"  Chroma:            {chroma_stats.get('updated', 0)}/{chroma_stats.get('total_docs', 0)} 文档")
        print(f"  Tickets 列补全:    {ticket_stats.get('columns_added', 0)} 列, {ticket_stats.get('rows_updated', 0)} 行")
    print("=" * 52)


if __name__ == "__main__":
    main()
