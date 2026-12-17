"""混合检索（迁移自 rag/retriever.py，改造点 ARCHITECTURE §10.3）：

- 加权 RRF 融合（QUALITY.md §2.3）+ 无命中断言；
- 回表走 SQLAlchemy ChunkRepo，保留「同文档只留最高块」去重；
- 时效分层/年份增词已删除（历史遗留逻辑，ARCHITECTURE §10.3）；
- 可选重排序 hook（默认 Null）。
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from ...db.models import KnowledgeBase
from ...db.repos import ChunkRepo
from ...db.session import SessionLocal
from ..ingestion.chunking import tokenize
from .rerank import NullReranker, Reranker

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Hit:
    """一条检索结果（含双路分数与结构元数据）。"""

    chunk_id: int
    doc_id: int
    doc_name: str
    content: str
    score: float
    sparse_score: float
    dense_score: float | None
    heading_path: list[str] = field(default_factory=list)
    page: int = 0


@dataclass(frozen=True)
class SearchOutcome:
    hits: list[Hit]
    no_hit: bool
    sparse_stats: dict
    dense_stats: dict


@dataclass(frozen=True)
class RetrievalParams:
    """检索参数（全局默认 + 知识库级覆盖）。"""

    top_k: int = 5
    threshold: float = 0.35
    alpha: float = 0.6
    rrf_k: int = 60
    w_sparse: float = 1.0
    w_dense: float = 1.0
    dense_min_cosine: float = 0.5
    pool_factor: int = 4
    pool_min: int = 20


class HybridRetriever:
    """索引 + 数据库的组合检索器（构造解耦全局配置）。"""

    def __init__(self, kb: KnowledgeBase, sparse, dense, params: RetrievalParams,
                 reranker: Reranker | None = None) -> None:
        self.kb = kb
        self.sparse = sparse
        self.dense = dense
        self.params = params
        self.reranker = reranker or NullReranker()

    # ------------------------------------------------------------------ #
    @staticmethod
    def rrf_score(sparse_rank: int | None, dense_rank: int | None,
                  params: RetrievalParams) -> float:
        """加权 RRF：某路缺席时该路权重视为 0（QUALITY.md §2.3）。"""
        score = 0.0
        if sparse_rank is not None and params.w_sparse > 0:
            score += params.w_sparse / (params.rrf_k + 1 + sparse_rank)
        if dense_rank is not None and params.w_dense > 0:
            score += params.w_dense / (params.rrf_k + 1 + dense_rank)
        return score

    # ------------------------------------------------------------------ #
    def search(
        self,
        query: str,
        top_k: int | None = None,
        threshold: float | None = None,
        alpha: float | None = None,
        doc_ids: Sequence[int] | None = None,
        rerank: bool = False,
    ) -> SearchOutcome:
        """混合检索主入口。"""
        params = self.params
        limit = max(1, int(top_k or params.top_k))
        tokens = tokenize(query or "")
        if not tokens:
            return SearchOutcome(hits=[], no_hit=True, sparse_stats={}, dense_stats={})

        pool = max(limit * params.pool_factor, params.pool_min)
        mask = self._doc_mask(doc_ids)

        # 稀疏路
        sparse_scored = self.sparse.search(
            tokens,
            top_k=pool,
            threshold=threshold if threshold is not None else params.threshold,
            alpha=alpha if alpha is not None else params.alpha,
            mask=mask,
        )
        sparse_rank: dict[int, int] = {}
        sparse_scores: dict[int, float] = {}
        for rank, item in enumerate(sparse_scored):
            chunk_id = int(self.sparse.row_ids[item.row])
            sparse_rank.setdefault(chunk_id, rank)
            sparse_scores.setdefault(chunk_id, float(item.score))
        sparse_stats = {
            "top_score": round(float(sparse_scored[0].score), 6) if sparse_scored else 0.0,
            "candidates": len(sparse_scored),
        }

        # 稠密路（嵌入服务启用时）
        dense_scored: list = []
        dense_stats: dict = {}
        if self.dense is not None:
            try:
                from ..indexing.embedder import get_embedder

                embedder = get_embedder()
                if embedder.enabled:
                    qvec = embedder.embed([query])[0]
                    dense_scored = self.dense.search(qvec, top_k=pool,
                                                     min_cosine=params.dense_min_cosine)
            except Exception as exc:  # noqa: BLE001 - 稠密路失败降级纯稀疏
                logger.warning("稠密检索失败，降级纯稀疏：%s", exc)
                dense_scored = []
        dense_rank: dict[int, int] = {}
        dense_scores: dict[int, float] = {}
        for rank, item in enumerate(dense_scored):
            dense_rank.setdefault(item.chunk_id, rank)
            dense_scores.setdefault(item.chunk_id, float(item.score))
        dense_stats = {
            "top_score": round(float(dense_scored[0].score), 6) if dense_scored else 0.0,
            "candidates": len(dense_scored),
        }

        # 无命中断言（QUALITY.md §2.3）
        sparse_top = sparse_stats["top_score"]
        dense_top = dense_stats["top_score"]
        no_hit = not sparse_rank and not dense_rank
        if not no_hit:
            no_hit = sparse_top < params.threshold and (
                not dense_rank or dense_top < params.dense_min_cosine
            )

        # 融合
        fused: dict[int, dict] = {}
        for chunk_id, rank in sparse_rank.items():
            fused[chunk_id] = {
                "chunk_id": chunk_id,
                "sparse_rank": rank,
                "dense_rank": dense_rank.get(chunk_id),
                "score": self.rrf_score(rank, dense_rank.get(chunk_id), params),
            }
        for chunk_id, rank in dense_rank.items():
            if chunk_id in fused:
                fused[chunk_id]["dense_rank"] = rank
                fused[chunk_id]["score"] = self.rrf_score(
                    fused[chunk_id]["sparse_rank"], rank, params
                )
            else:
                fused[chunk_id] = {
                    "chunk_id": chunk_id,
                    "sparse_rank": None,
                    "dense_rank": rank,
                    "score": self.rrf_score(None, rank, params),
                }

        ordered = sorted(fused.values(), key=lambda item: item["score"], reverse=True)
        ordered = self._dedupe_docs(ordered, limit if not rerank else max(limit * 3, 15))
        if rerank:
            ordered = self._rerank(query, ordered, limit)

        hits = self._hydrate(ordered[:limit], sparse_scores, dense_scores)
        return SearchOutcome(
            hits=hits,
            no_hit=no_hit,
            sparse_stats=sparse_stats,
            dense_stats=dense_stats,
        )

    # ------------------------------------------------------------------ #
    def _doc_mask(self, doc_ids: Sequence[int] | None):
        if not doc_ids:
            return None
        with SessionLocal() as session:
            chunk_ids = ChunkRepo.chunk_ids_by_docs(session, list(doc_ids))
        return self.sparse.mask_for(doc_ids=chunk_ids)

    def _dedupe_docs(self, ordered: list[dict], keep: int) -> list[dict]:
        """同文档只保留最高块（引用不重复，QUALITY.md §2.3）。"""
        with SessionLocal() as session:
            rows = ChunkRepo.fetch_by_ids(
                session, [item["chunk_id"] for item in ordered[: max(keep * 2, keep)]]
            )
        result: list[dict] = []
        seen_docs: set[int] = set()
        for item in ordered:
            data = rows.get(item["chunk_id"])
            if data is None:
                continue
            doc_id = data["doc_id"]
            if doc_id in seen_docs:
                continue
            seen_docs.add(doc_id)
            result.append(item)
        return result

    def _rerank(self, query: str, ordered: list[dict], limit: int) -> list[dict]:
        try:
            reranked = self.reranker.rerank(query, [item["chunk_id"] for item in ordered], limit)
        except Exception as exc:  # noqa: BLE001 - 重排失败保序返回
            logger.warning("重排序失败，返回原始顺序：%s", exc)
            return ordered
        order = {chunk_id: rank for rank, chunk_id in enumerate(reranked)}
        return sorted(ordered, key=lambda item: order.get(item["chunk_id"], math.inf))

    def _hydrate(self, ordered: list[dict], sparse_scores: dict[int, float],
                 dense_scores: dict[int, float]) -> list[Hit]:
        with SessionLocal() as session:
            rows = ChunkRepo.fetch_by_ids(session, [item["chunk_id"] for item in ordered])
        hits: list[Hit] = []
        for item in ordered:
            data = rows.get(item["chunk_id"])
            if data is None:
                continue
            try:
                import json

                heading_path = json.loads(data["heading_path"] or "[]")
                if not isinstance(heading_path, list):
                    heading_path = []
            except (ValueError, TypeError):
                heading_path = []
            chunk_id = item["chunk_id"]
            dense_score = dense_scores.get(chunk_id)
            hits.append(
                Hit(
                    chunk_id=data["chunk_id"],
                    doc_id=data["doc_id"],
                    doc_name=data["doc_name"],
                    content=data["content"],
                    score=round(float(item["score"]), 6),
                    sparse_score=round(sparse_scores.get(chunk_id, 0.0), 6),
                    dense_score=round(dense_score, 6) if dense_score is not None else None,
                    heading_path=heading_path,
                    page=data["page"] or 0,
                )
            )
        return hits
