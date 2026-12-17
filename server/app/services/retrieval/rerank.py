"""重排序适配器（seam，默认关闭）：NullReranker 恒等 / CrossEncoderReranker 惰性加载。"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class Reranker:
    """接口：query + 候选 chunk 内容 → 重排后的 chunk_id 列表。"""

    def rerank(self, query: str, chunk_ids: list[int], top_k: int) -> list[int]:
        return chunk_ids[:top_k]


class NullReranker(Reranker):
    """默认：恒等返回。"""


class CrossEncoderReranker(Reranker):
    """Cross-Encoder 精排（sentence-transformers 惰性加载，纳入内存预算）。"""

    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self._model = None

    def _load(self):
        if self._model is None:
            from sentence_transformers import CrossEncoder  # 延迟导入

            logger.info("加载重排序模型：%s", self.model_name)
            self._model = CrossEncoder(self.model_name)
        return self._model

    def rerank(self, query: str, chunk_ids: list[int], top_k: int) -> list[int]:
        if not chunk_ids:
            return []
        from ...db.repos import ChunkRepo
        from ...db.session import SessionLocal

        with SessionLocal() as session:
            rows = ChunkRepo.fetch_by_ids(session, chunk_ids)
        pairs = [(query, rows[chunk_id]["content"][:1000]) for chunk_id in chunk_ids if chunk_id in rows]
        pairs_ids = [chunk_id for chunk_id in chunk_ids if chunk_id in rows]
        if not pairs:
            return []
        model = self._load()
        scores = model.predict(pairs)
        ranked = sorted(zip(pairs_ids, scores, strict=False), key=lambda pair: -float(pair[1]))
        return [chunk_id for chunk_id, _score in ranked[:top_k]]


def build_reranker(enabled: bool, model: str) -> Reranker:
    if enabled and model:
        return CrossEncoderReranker(model)
    return NullReranker()
