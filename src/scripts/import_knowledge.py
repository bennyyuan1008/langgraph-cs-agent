"""
知识库导入脚本 — 将多种格式的数据导入 Chroma 向量库

支持格式:
  xlsx  - Excel 文件 (需要 openpyxl)
  json  - JSON 数组文件
  csv   - CSV 文件
  txt   - 纯文本目录 (自动分块)

用法:
  python scripts/import_knowledge.py --format xlsx --file FAQ.xlsx --content-field 答案-文字部分 --prepend-fields 问题,相似问法
  python scripts/import_knowledge.py --format json --file faqs.json
  python scripts/import_knowledge.py --format csv --file products.csv --content-field description
  python scripts/import_knowledge.py --format txt --dir ./knowledge_base/
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

# 确保能找到项目模块
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from memory.long_term import LongTermMemory


def read_xlsx(
    file_path: str,
    content_field: str,
    source_field: str | None,
    prepend_fields: list[str] | None = None,
) -> list[dict]:
    """读取 Excel (.xlsx) 文件"""
    try:
        import openpyxl
    except ImportError:
        print("错误: 需要 openpyxl 库，请运行: pip install openpyxl")
        sys.exit(1)

    wb = openpyxl.load_workbook(file_path, read_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    wb.close()

    if not rows:
        return []

    headers = [str(h).strip() if h else f"col_{i}" for i, h in enumerate(rows[0])]
    source_name = source_field or Path(file_path).name

    docs = []
    for row in rows[1:]:
        record = dict(zip(headers, [str(v) if v is not None else "" for v in row]))
        content = record.pop(content_field, "")
        if not content.strip():
            continue

        # 前置字段（如问题、相似问法）拼到 content 前面，提高检索匹配率
        if prepend_fields:
            prefix_parts = []
            for field in prepend_fields:
                val = record.pop(field, "")
                if val.strip():
                    prefix_parts.append(f"{field}：{val}")
            if prefix_parts:
                content = "\n".join(prefix_parts) + "\n答案：" + content

        source = record.pop(source_field, source_name) if source_field else source_name
        # 其余列作为 metadata
        metadata = {k: v for k, v in record.items() if v}

        docs.append({
            "content": content,
            "source": source,
            "metadata": metadata,
        })

    return docs


def read_json(file_path: str) -> list[dict]:
    """读取 JSON 文件"""
    with open(file_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    if isinstance(data, dict):
        data = [data]

    docs = []
    for item in data:
        content = item.get("content", "")
        if not content.strip():
            continue
        docs.append({
            "content": content,
            "source": item.get("source", Path(file_path).name),
            "metadata": item.get("metadata", {}),
        })

    return docs


def read_csv(
    file_path: str,
    content_field: str,
    source_field: str | None,
    metadata_fields: list[str] | None,
    prepend_fields: list[str] | None = None,
) -> list[dict]:
    """读取 CSV 文件"""
    source_name = source_field or Path(file_path).name
    docs = []

    with open(file_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            content = row.get(content_field, "")
            if not content.strip():
                continue

            # 前置字段拼到 content 前面
            if prepend_fields:
                prefix_parts = []
                for field in prepend_fields:
                    val = row.pop(field, "") if field in row else ""
                    if val.strip():
                        prefix_parts.append(f"{field}：{val}")
                if prefix_parts:
                    content = "\n".join(prefix_parts) + "\n答案：" + content

            source = row.get(source_field, source_name) if source_field else source_name

            if metadata_fields:
                metadata = {k: row.get(k, "") for k in metadata_fields if k in row and row.get(k)}
            else:
                metadata = {
                    k: v for k, v in row.items()
                    if k != content_field and k != source_field and v
                }

            docs.append({
                "content": content,
                "source": source,
                "metadata": metadata,
            })

    return docs


def read_text_dir(dir_path: str) -> list[dict]:
    """读取目录下的所有 .txt 和 .md 文件"""
    kb_path = Path(dir_path)
    if not kb_path.exists():
        print(f"错误: 目录不存在: {dir_path}")
        sys.exit(1)

    memory = LongTermMemory()  # 仅用来调用 _chunk_text
    docs = []

    for ext in ("**/*.txt", "**/*.md"):
        for file_path in sorted(kb_path.glob(ext)):
            content = file_path.read_text(encoding="utf-8")
            chunks = memory._chunk_text(content)
            for chunk in chunks:
                docs.append({
                    "content": chunk,
                    "source": file_path.name,
                    "metadata": {"file": str(file_path)},
                })

    return docs


def main():
    parser = argparse.ArgumentParser(description="导入知识库到 Chroma 向量库")
    parser.add_argument("--format", required=True, choices=["xlsx", "json", "csv", "txt"],
                        help="输入文件格式")
    parser.add_argument("--file", help="输入文件路径 (xlsx/json/csv)")
    parser.add_argument("--dir", help="输入目录路径 (txt)")
    parser.add_argument("--content-field", default="content",
                        help="内容字段名 (xlsx/csv 默认: content)")
    parser.add_argument("--source-field",
                        help="来源字段名 (可选，默认用文件名)")
    parser.add_argument("--prepend-fields",
                        help="前置到 content 的字段名列表，逗号分隔 (用于 FAQ 场景：问题+答案作为 content)")
    parser.add_argument("--metadata-fields", nargs="*",
                        help="元数据字段名列表 (csv 可选，不指定则用剩余列)")
    parser.add_argument("--persist-dir", default="./vector_store/chroma_db",
                        help="Chroma 持久化目录")
    parser.add_argument("--collection", default="long_term_memory",
                        help="Chroma 集合名")
    parser.add_argument("--enterprise-id", default="legacy",
                        help="企业ID（默认 legacy，表示旧数据兼容）")

    args = parser.parse_args()

    # 解析前置字段
    prepend_fields = [f.strip() for f in args.prepend_fields.split(",")] if args.prepend_fields else None

    # 读取数据
    print(f"读取数据 ({args.format})...")
    if args.format == "xlsx":
        if not args.file:
            parser.error("xlsx 格式需要 --file 参数")
        docs = read_xlsx(args.file, args.content_field, args.source_field, prepend_fields)
    elif args.format == "json":
        if not args.file:
            parser.error("json 格式需要 --file 参数")
        docs = read_json(args.file)
    elif args.format == "csv":
        if not args.file:
            parser.error("csv 格式需要 --file 参数")
        docs = read_csv(args.file, args.content_field, args.source_field, args.metadata_fields, prepend_fields)
    elif args.format == "txt":
        if not args.dir:
            parser.error("txt 格式需要 --dir 参数")
        docs = read_text_dir(args.dir)
    else:
        docs = []

    if not docs:
        print("没有找到有效的文档数据。")
        sys.exit(0)

    print(f"共 {len(docs)} 条文档，开始导入 Chroma...")

    # 导入到 Chroma
    memory = LongTermMemory(persist_dir=args.persist_dir, collection_name=args.collection)
    start = time.time()
    doc_ids = memory.add_documents_batch(docs, enterprise_id=args.enterprise_id)
    elapsed = time.time() - start

    # 统计结果
    total = memory.count()
    print(f"\n✅ 导入完成!")
    print(f"   文档数: {len(doc_ids)}")
    print(f"   向量库总计: {total}")
    print(f"   耗时: {elapsed:.2f}秒")
    print(f"   集合: {args.collection}")
    print(f"   存储路径: {args.persist_dir}")

    # 显示前几条 ID
    if doc_ids:
        preview = doc_ids[:5]
        print(f"   文档 ID: {preview}{'...' if len(doc_ids) > 5 else ''}")


if __name__ == "__main__":
    main()
