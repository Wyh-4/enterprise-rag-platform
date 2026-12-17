"""稠密索引：float16 量化落盘 + mmap 加载 + 分批余弦检索（ARCHITECTURE §4.2）。"""

from __future__ import annotations

import heapq
import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)

_META_FILE = "meta.json"
_VECTORS_FILE = "vectors.f16.npy"
_IDS_FILE = "ids.npy"
_SEARCH_BATCH = 4096  # 检索时分批 cast float32（常数内存）


class DenseIndexError(RuntimeError):
    """稠密索引构建/加载失败。"""


@dataclass(frozen=True)
class DenseHit:
    chunk_id: int
    score: float  # 余弦相似度


class DenseIndex:
    """向量仅嵌入服务启用时构建；检索分批内积 + 小顶堆 top-k。"""

    def __init__(self, ids: np.ndarray, vectors: np.ndarray, meta: dict) -> None:
        self.ids = np.asarray(ids, dtype=np.int64)
        self.vectors = np.asarray(vectors)  # float16 memmap 或内存数组
        self.meta = dict(meta)
        self._arrays: object | None = None

    @property
    def dim(self) -> int:
        return int(self.vectors.shape[1]) if self.vectors.ndim == 2 else 0

    @property
    def count(self) -> int:
        return int(self.vectors.shape[0])

    # ------------------------------------------------------------------ #
    @classmethod
    def build(cls, chunk_ids: list[int], embeddings: np.ndarray, model: str = "") -> DenseIndex:
        if len(chunk_ids) != embeddings.shape[0]:
            raise DenseIndexError("chunk_ids 与向量行数不一致")
        if embeddings.shape[0] == 0:
            raise DenseIndexError("没有可构建的向量")
        index = cls(
            ids=np.asarray(chunk_ids, dtype=np.int64),
            vectors=embeddings.astype(np.float16),
            meta={
                "version": 1,
                "dim": int(embeddings.shape[1]),
                "count": int(embeddings.shape[0]),
                "model": model,
                "dtype": "float16",
                "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            },
        )
        return index

    def save(self, directory: str | Path) -> Path:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        np.save(directory / _VECTORS_FILE, self.vectors.astype(np.float16))
        np.save(directory / _IDS_FILE, self.ids)
        (directory / _META_FILE).write_text(
            json.dumps(self.meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        logger.info("稠密索引已保存到 %s（%d 行 × %d 维 float16）", directory, self.count, self.dim)
        return directory

    @classmethod
    def load(cls, directory: str | Path, mmap: bool = True) -> DenseIndex:
        directory = Path(directory)
        meta_path = directory / _META_FILE
        if not meta_path.is_file():
            raise DenseIndexError(f"稠密索引不存在：{directory}")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        vectors = np.load(directory / _VECTORS_FILE, mmap_mode="r" if mmap else None)
        ids = np.load(directory / _IDS_FILE, mmap_mode="r" if mmap else None)
        index = cls(ids=ids, vectors=vectors, meta=meta)
        return index

    @staticmethod
    def exists(directory: str | Path) -> bool:
        directory = Path(directory)
        return (
            (directory / _META_FILE).is_file()
            and (directory / _VECTORS_FILE).is_file()
            and (directory / _IDS_FILE).is_file()
        )

    def close(self) -> None:
        self._arrays = None

    # ------------------------------------------------------------------ #
    def search(self, qvec: np.ndarray, top_k: int = 20, min_cosine: float = 0.5) -> list[DenseHit]:
        """查询向量 L2 归一化后分批内积（=余弦），维护 size=top_k 小顶堆。"""
        query = np.asarray(qvec, dtype=np.float32).ravel()
        norm = float(np.linalg.norm(query))
        if norm <= 0 or self.count == 0:
            return []
        query = query / norm
        heap: list[tuple[float, int]] = []
        limit = max(1, int(top_k))
        for start in range(0, self.count, _SEARCH_BATCH):
            block = self.vectors[start : start + _SEARCH_BATCH].astype(np.float32)
            sims = block @ query
            if min_cosine > 0:
                sims = np.where(sims >= min_cosine, sims, -1.0)
            for offset in np.flatnonzero(sims >= 0):
                score = float(sims[offset])
                chunk_id = int(self.ids[start + offset])
                if len(heap) < limit:
                    heapq.heappush(heap, (score, chunk_id))
                elif score > heap[0][0]:
                    heapq.heapreplace(heap, (score, chunk_id))
        return [
            DenseHit(chunk_id=chunk_id, score=score)
            for score, chunk_id in sorted(heap, reverse=True)
        ]
