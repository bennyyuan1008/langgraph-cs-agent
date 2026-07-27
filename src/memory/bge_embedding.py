"""
BGE ONNX Embedding Function — 用于 Chroma 的中文向量嵌入

使用智源 BAAI/bge-small-zh 的 ONNX 版本，通过 onnxruntime 运行。
无需 PyTorch / transformers / sentence-transformers 等重型依赖。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

try:
    import onnxruntime as ort
except ImportError:
    ort = None

try:
    from tokenizers import Tokenizer as HFTokenizer
except ImportError:
    HFTokenizer = None


class BGEOnnxEmbedding:
    """
    基于 ONNX Runtime 的 BGE 中文 Embedding 函数。

    用法:
        ef = BGEOnnxEmbedding(model_dir="/path/to/bge-small-zh-onnx")
        embeddings = ef(["你好", "世界"])
    """

    def __init__(
        self,
        model_dir: str = "/mnt/workspace/bge-small-zh-onnx",
        max_length: int = 512,
    ):
        if ort is None:
            raise ImportError("需要 onnxruntime: pip install onnxruntime")
        if HFTokenizer is None:
            raise ImportError("需要 tokenizers: pip install tokenizers")

        self.model_dir = Path(model_dir)
        self.max_length = max_length

        model_path = str(self.model_dir / "model.onnx")
        tokenizer_path = str(self.model_dir / "tokenizer.json")

        self._session = ort.InferenceSession(
            model_path,
            providers=["CPUExecutionProvider"],
        )

        self._tokenizer = HFTokenizer.from_file(tokenizer_path)
        self._tokenizer.enable_padding(pad_id=0, pad_token="[PAD]", length=max_length)
        self._tokenizer.enable_truncation(max_length=max_length)

        # 使用 sentence_embedding 输出（第二个输出），跳过 last_hidden_state
        self._output_name = self._session.get_outputs()[1].name

    @property
    def name(self) -> str:
        """Chroma 需要的名称属性"""
        return "BAAI/bge-small-zh-v1.5-ONNX"

    def __call__(self, input: list[str]) -> list[list[float]]:
        """将文本列表转为向量列表（Chroma 需要此接口）"""
        batch = self._tokenizer.encode_batch(input)

        input_ids = np.array([e.ids for e in batch], dtype=np.int64)
        attention_mask = np.array([e.attention_mask for e in batch], dtype=np.int64)
        token_type_ids = np.array([e.type_ids for e in batch], dtype=np.int64)

        (embeddings,) = self._session.run([self._output_name], {
            "input_ids": input_ids,
            "attention_mask": attention_mask,
            "token_type_ids": token_type_ids,
        })

        # L2 归一化（BGE 模型要求余弦相似度时需归一化）
        norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
        norms = np.where(norms == 0, 1.0, norms)
        embeddings = embeddings / norms

        return embeddings.tolist()

    @property
    def dim(self) -> int:
        """返回向量维度"""
        return self._session.get_outputs()[0].shape[-1]
