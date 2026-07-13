"""
长期记忆 — 基于 Chroma 向量数据库的持久化记忆
存储用户画像、历史工单、知识库文档等需要持久化的信息。
支持语义相似度检索，用于RAG知识检索Agent。

多租户支持：
- 所有文档 metadata 中存 enterprise_id
- 检索时通过 where 过滤 enterprise_id
- 同一企业内用户共享知识库
"""

from __future__ import annotations

import hashlib
import json
import warnings
from pathlib import Path
from typing import Any

import numpy as np

# 关闭 ChromaDB 遥测，避免 PostHog 版本不兼容的 warning
import os as _os
_os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")

from memory.bge_embedding import BGEOnnxEmbedding

try:
    import chromadb
except ImportError:
    chromadb = None


class LongTermMemory:
    """
    长期记忆：基于 Chroma 的向量检索。

    特点：
    - 向量化存储，支持语义相似度检索
    - Chroma 自动持久化到磁盘，跨会话保持
    - 支持增量更新和批量导入
    - 使用 BGE 中文 ONNX 模型做 embedding
    - metadata 中 enterprise_id 实现租户隔离

    文档分块策略：
    - 固定长度分块 (512 tokens) + 重叠窗口 (128 tokens)
    - 按段落自然分割优先
    """

    def __init__(
        self,
        persist_dir: str = "./vector_store/chroma_db",
        collection_name: str = "long_term_memory",
        embed_fn: Any | None = None,
    ):
        self.persist_dir = Path(persist_dir)
        self.collection_name = collection_name
        self._embed_fn = embed_fn
        self._documents: list[dict[str, Any]] = []
        self._client = None
        self._collection = None
        self._init_chroma_client()

    # ── Chroma 初始化 ──

    def _init_chroma_client(self):
        """初始化 Chroma 持久化客户端"""
        if chromadb is None:
            self._client = None
            self._collection = None
            return

        # 初始化 embedding 函数（默认 BGE 中文 ONNX）
        if self._embed_fn is None:
            try:
                self._embed_fn = BGEOnnxEmbedding()
            except Exception as e:
                print(f"[LongTermMemory] BGE ONNX 加载失败: {e}")
                self._embed_fn = None

        try:
            self.persist_dir.parent.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(self.persist_dir))
            # 不传 embedding_function，我们自己算向量
            self._collection = self._client.get_or_create_collection(
                name=self.collection_name,
                metadata={"hnsw:space": "cosine"},
            )
        except Exception as e:
            print(f"[LongTermMemory] Chroma 初始化失败: {e}")
            self._client = None
            self._collection = None

    # ── 文档管理 ──

    def add_document(
        self,
        content: str,
        source: str = "",
        metadata: dict | None = None,
        enterprise_id: str = "legacy",
        kb_id: str = "",
    ) -> str:
        """添加文档到向量库"""
        doc_id = hashlib.md5(content.encode()).hexdigest()[:12]

        doc = {
            "id": doc_id,
            "content": content,
            "source": source,
            "metadata": metadata or {},
            "enterprise_id": enterprise_id,
        }

        chroma_metadata = {
            "source": source,
            "enterprise_id": enterprise_id,
            "kb_id": kb_id,
            "metadata_json": json.dumps(metadata or {}, ensure_ascii=False),
        }

        if self._collection is not None and self._embed_fn is not None:
            # 手动计算向量后传入
            embedding = np.array(self._embed_fn([content]), dtype=np.float32)
            self._collection.add(
                embeddings=embedding,
                documents=[content],
                metadatas=[chroma_metadata],
                ids=[doc_id],
            )
        elif self._collection is not None:
            # 没有自定义 embedding 时让 Chroma 用默认的
            self._collection.add(
                documents=[content],
                metadatas=[chroma_metadata],
                ids=[doc_id],
            )
        else:
            # Chroma 不可用时回退到内存列表
            self._documents.append(doc)

        return doc_id

    def add_documents_batch(
        self, documents: list[dict], enterprise_id: str = "legacy", kb_id: str = ""
    ) -> list[str]:
        """批量添加文档"""
        doc_ids = []
        for doc in documents:
            doc_id = self.add_document(
                content=doc.get("content", ""),
                source=doc.get("source", ""),
                metadata=doc.get("metadata", {}),
                enterprise_id=enterprise_id,
                kb_id=kb_id,
            )
            doc_ids.append(doc_id)
        return doc_ids

    # ── 检索 ──

    def _embed_text(self, text: str) -> list[float]:
        """将单条文本转为向量"""
        if self._embed_fn is not None:
            return self._embed_fn([text])[0]
        return []

    def search(
        self, query: str, top_k: int = 5, enterprise_id: str | None = None,
        kb_id: str | None = None,
    ) -> list[dict]:
        """语义相似度检索，支持按 enterprise_id 和 kb_id 过滤"""
        if self._collection is not None:
            try:
                # 构建 where 过滤条件（kb_id 优先，其次 enterprise_id）
                where_filter = None
                if kb_id is not None:
                    where_filter = {"kb_id": kb_id}
                elif enterprise_id is not None:
                    where_filter = {"enterprise_id": enterprise_id}

                if self._embed_fn is not None:
                    # 手动计算查询向量
                    query_emb = np.array(self._embed_fn([query]), dtype=np.float32)
                    results = self._collection.query(
                        query_embeddings=query_emb,
                        n_results=max(1, min(top_k, 20)),
                        where=where_filter,
                        include=["documents", "metadatas", "distances"],
                    )
                else:
                    results = self._collection.query(
                        query_texts=[query],
                        n_results=max(1, min(top_k, 20)),
                        where=where_filter,
                        include=["documents", "metadatas", "distances"],
                    )

                output = []
                for id_, doc, meta, dist in zip(
                    results["ids"][0],
                    results["documents"][0],
                    results["metadatas"][0],
                    results["distances"][0],
                ):
                    try:
                        metadata_dict = json.loads(meta.get("metadata_json", "{}"))
                    except (json.JSONDecodeError, TypeError):
                        metadata_dict = {}

                    # Chroma 默认 L2 距离，归一化向量下转为余弦相似度
                    score = float(1 - dist / 2) if dist is not None else 0.0

                    print(f"[CHROMA DIST] dist={dist:.4f}, score={score:.4f}, source={meta.get('source', '')}", flush=True)

                    output.append({
                        "id": id_,
                        "content": doc,
                        "source": meta.get("source", ""),
                        "enterprise_id": meta.get("enterprise_id", "legacy"),
                        "metadata": metadata_dict,
                        "score": score,
                    })

                return output
            except Exception:
                return self._fallback_search(query, top_k)
        else:
            return self._fallback_search(query, top_k)

    def _fallback_search(self, query: str, top_k: int) -> list[dict]:
        """当 Chroma 不可用时的关键词回退搜索"""
        scored = []
        query_terms = set(query.lower().split())

        for doc in self._documents:
            content_lower = doc["content"].lower()
            score = sum(1 for term in query_terms if term in content_lower)
            if score > 0:
                scored.append((score, doc))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [doc for _, doc in scored[:top_k]]

    # ── 文档管理 ──

    def count(self, enterprise_id: str | None = None) -> int:
        """获取文档总数，可指定企业过滤"""
        if self._collection is not None:
            try:
                if enterprise_id is not None:
                    return len(self._collection.get(
                        where={"enterprise_id": enterprise_id}
                    ).get("ids", []))
                return self._collection.count()
            except Exception:
                if enterprise_id:
                    return sum(1 for d in self._documents if d.get("enterprise_id") == enterprise_id)
                return len(self._documents)
        if enterprise_id:
            return sum(1 for d in self._documents if d.get("enterprise_id") == enterprise_id)
        return len(self._documents)

    def delete_document(self, doc_id: str) -> bool:
        """删除指定 ID 的文档"""
        if self._collection is not None:
            try:
                self._collection.delete(ids=[doc_id])
                return True
            except Exception:
                return False
        return False

    def clear(self) -> bool:
        """清空集合中所有文档"""
        if self._client is not None:
            try:
                self._client.delete_collection(self.collection_name)
                self._collection = self._client.create_collection(
                    name=self.collection_name,
                    metadata={"hnsw:space": "cosine"},
                )
                self._documents.clear()
                return True
            except Exception as e:
                print(f"[LongTermMemory] clear 失败: {e}")
                return False
        return False

    # ── 持久化 ──

    def save(self):
        """
        持久化索引到磁盘。
        注意：Chroma 后端已自动持久化，无需手动调用。
        本方法仅保留用于向后兼容。
        """
        warnings.warn(
            "save() is deprecated with Chroma backend. Persistence is automatic.",
            DeprecationWarning,
            stacklevel=2,
        )
        if self._collection is not None:
            pass

    # ── 知识库加载 ──

    def load_knowledge_base(self, kb_dir: str, enterprise_id: str = "legacy") -> int:
        """从目录批量加载知识库文档"""
        kb_path = Path(kb_dir)
        if not kb_path.exists():
            return 0

        count = 0
        for file_path in kb_path.glob("**/*.txt"):
            content = file_path.read_text(encoding="utf-8")
            chunks = self._chunk_text(content)
            for chunk in chunks:
                self.add_document(
                    content=chunk,
                    source=str(file_path.name),
                    metadata={"file": str(file_path)},
                    enterprise_id=enterprise_id,
                )
                count += 1

        return count

    @staticmethod
    def _chunk_text(text: str, chunk_size: int = 512, overlap: int = 128) -> list[str]:
        """
        文本分块：固定长度 + 重叠窗口。
        优先按段落分割，段落过长则按句子分割。
        """
        paragraphs = text.split("\n\n")
        chunks = []
        current_chunk = ""

        for para in paragraphs:
            para = para.strip()
            if not para:
                continue

            if len(current_chunk) + len(para) <= chunk_size:
                current_chunk += para + "\n\n"
            else:
                if current_chunk:
                    chunks.append(current_chunk.strip())
                    overlap_text = current_chunk[-overlap:] if len(current_chunk) > overlap else current_chunk
                    current_chunk = overlap_text + para + "\n\n"
                else:
                    sentences = para.replace("。", "。\n").replace(".", ".\n").split("\n")
                    for sentence in sentences:
                        sentence = sentence.strip()
                        if not sentence:
                            continue
                        if len(current_chunk) + len(sentence) <= chunk_size:
                            current_chunk += sentence
                        else:
                            if current_chunk:
                                chunks.append(current_chunk.strip())
                            current_chunk = sentence

        if current_chunk.strip():
            chunks.append(current_chunk.strip())

        return chunks if chunks else [text[:chunk_size]]
