"""检索器缓存：mmap 索引按知识库惰性加载 + LRU 淘汰（内存预算，ARCHITECTURE §4）。"""

from __future__ import annotations

import threading
from collections import OrderedDict

from ...core.paths import kb_dense_dir, kb_index_dir
from ...db.models import KnowledgeBase
from ..indexing.dense import DenseIndex
from ..indexing.sparse import SparseIndex
from .hybrid import HybridRetriever, RetrievalParams
from .rerank import build_reranker

CACHE_MAX_KBS = 4  # 最多同时驻留的知识库索引套数


class RetrieverCache:
    """kb_id → HybridRetriever 的 LRU 缓存；淘汰时关闭索引释放 mmap。"""

    def __init__(self, max_kbs: int = CACHE_MAX_KBS) -> None:
        self._cache: OrderedDict[int, HybridRetriever] = OrderedDict()
        self._lock = threading.Lock()
        self.max_kbs = max_kbs

    def get(self, kb: KnowledgeBase) -> HybridRetriever:
        with self._lock:
            retriever = self._cache.get(kb.id)
            if retriever is not None:
                self._cache.move_to_end(kb.id)
                return retriever
            retriever = self._load(kb)
            self._cache[kb.id] = retriever
            self._cache.move_to_end(kb.id)
            while len(self._cache) > self.max_kbs:
                _kb_id, evicted = self._cache.popitem(last=False)
                self._close(evicted)
            return retriever

    def invalidate(self, kb_id: int) -> None:
        """索引重建后失效缓存（热更新，无需重启）。"""
        with self._lock:
            retriever = self._cache.pop(kb_id, None)
            if retriever is not None:
                self._close(retriever)

    def clear(self) -> None:
        """清空全部缓存并释放 mmap（停机/自检清理用）。"""
        with self._lock:
            while self._cache:
                _kb_id, retriever = self._cache.popitem(last=False)
                self._close(retriever)

    @staticmethod
    def _close(retriever: HybridRetriever) -> None:
        try:
            retriever.sparse.close()
            if retriever.dense is not None:
                retriever.dense.close()
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _load(kb: KnowledgeBase) -> HybridRetriever:
        from ...core.config import get_settings

        settings = get_settings()
        sparse = SparseIndex.load(kb_index_dir(kb.id), mmap=True)
        dense = None
        if DenseIndex.exists(kb_dense_dir(kb.id)):
            try:
                dense = DenseIndex.load(kb_dense_dir(kb.id), mmap=True)
            except Exception:  # noqa: BLE001 - 稠密损坏不影响稀疏检索
                dense = None
        params = RetrievalParams(
            top_k=kb.top_k or settings.retrieval_top_k,
            threshold=settings.retrieval_score_threshold,
            alpha=settings.retrieval_alpha,
            rrf_k=settings.rrf_k,
            w_sparse=kb.rrf_w_sparse if kb.rrf_w_sparse is not None else settings.rrf_w_sparse,
            w_dense=kb.rrf_w_dense if kb.rrf_w_dense is not None else settings.rrf_w_dense,
            dense_min_cosine=settings.dense_min_cosine,
        )
        reranker = build_reranker(settings.rerank_enabled, settings.rerank_model)
        return HybridRetriever(kb, sparse, dense, params, reranker)


_cache: RetrieverCache | None = None
_cache_lock = threading.Lock()


def get_retriever_cache() -> RetrieverCache:
    global _cache
    with _cache_lock:
        if _cache is None:
            _cache = RetrieverCache()
        return _cache
