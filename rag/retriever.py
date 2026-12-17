"""混合检索：加载持久化索引（BM25 + TF-IDF）→ 按元数据过滤 → 回填正文。

与上一版的区别：
1. 索引不再每次启动都从数据库重算，而是读取 `index/` 下已落盘的稀疏索引；
2. 支持按栏目、日期区间过滤（语料带 title/column/date/url 元数据）；
3. 命中后按主键回表取正文，内存里只保留「词表 + 稀疏矩阵」。
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from typing import Sequence

from .config import Settings
from .db import DatabaseError, count_chunks, fetch_by_ids
from .index import SparseIndex
from .text_utils import tokenize

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Hit:
    """一条检索结果（含文档级元数据，便于溯源）。"""

    content: str
    source: str
    score: float
    bm25_score: float = 0.0
    tfidf_score: float = 0.0
    title: str = ""
    column: str = ""
    date: str = ""
    url: str = ""
    doc_id: int = 0
    chunk_index: int = 0
    row_id: int = 0

    def snippet(self, limit: int = 80) -> str:
        text = " ".join(self.content.split())
        return text if len(text) <= limit else text[:limit] + "…"

    def citation(self) -> str:
        """形如：《标题》（栏目，日期） https://…"""
        head = f"《{self.title}》" if self.title else ""
        meta = "，".join(part for part in (self.column, self.date) if part)
        tail = f"（{meta}）" if meta else ""
        url = f" {self.url}" if self.url else ""
        text = f"{head}{tail}{url}".strip()
        return text or self.source or "未知来源"


class HybridRetriever:
    """索引 + 数据库的组合检索器。"""

    def __init__(self, settings: Settings, index: SparseIndex) -> None:
        self.settings = settings
        self.index = index

    # ------------------------------------------------------------------ #
    @classmethod
    def load(cls, settings: Settings, verify: bool = True) -> "HybridRetriever":
        """从 settings.index_dir 加载索引；verify 时校验与数据库块数是否一致。"""
        index = SparseIndex.load(settings.index_dir)
        if verify:
            try:
                total = count_chunks(settings)
            except DatabaseError as exc:  # 数据库暂时不可用不影响检索，仅告警
                logger.warning("无法校验索引与数据库的一致性：%s", exc)
                total = -1
            if total >= 0 and index.n_rows + int(index.params.get("skipped_empty", 0)) != total:
                logger.warning(
                    "索引与数据库不一致（索引 %d 块 + 空块 %d / 数据库 %d 块），"
                    "请重新执行 python scripts/build_index.py",
                    index.n_rows,
                    index.params.get("skipped_empty", 0),
                    total,
                )
        return cls(settings, index)

    def reload(self) -> None:
        """索引重建后热更新（无需重启进程）。"""
        self.index = SparseIndex.load(self.settings.index_dir)

    # ------------------------------------------------------------------ #
    @property
    def size(self) -> int:
        return self.index.n_rows

    @property
    def column_names(self) -> list[str]:
        return list(self.index.column_names)

    def date_range(self) -> tuple[str, str]:
        """索引中出现过的最早/最晚日期（供界面提示）。"""
        values = [value for value in self.index.dates.tolist() if value > 0]
        if not values:
            return "", ""
        return (
            f"{min(values) // 10000:04d}-{min(values) % 10000 // 100:02d}-{min(values) % 100:02d}",
            f"{max(values) // 10000:04d}-{max(values) % 10000 // 100:02d}-{max(values) % 100:02d}",
        )

    @staticmethod
    def _recent_cutoff(years: int) -> int:
        """最近 N 年的起始日期，返回 YYYYMMDD 整数（索引里的日期编码方式）。"""
        if years <= 0:
            return 0
        today = dt.date.today()
        try:
            cut = today.replace(year=today.year - years)
        except ValueError:            # 2 月 29 日这种情况
            cut = today.replace(year=today.year - years, day=28)
        return cut.year * 10000 + cut.month * 100 + cut.day

    # ------------------------------------------------------------------ #
    def search(
        self,
        question: str,
        top_k: int | None = None,
        threshold: float | None = None,
        alpha: float | None = None,
        column: str = "",
        date_from: str = "",
        date_to: str = "",
        prefer_recent_years: int = 0,
    ) -> list[Hit]:
        """检索与问题最相关的文本块。

        ``prefer_recent_years`` > 0 时启用时效偏好：
        先按词法相关度取更多候选，再按发布日期分成「近 N 年 / 无日期 / 更早」三层，
        取用时优先近期的，名额不够才用旧资料。这样既保留相关度，又不会被
        篇幅长的历史文档（旧文往往更长、词频更高）长期压过。
        """
        tokens = tokenize(question or "")
        if not tokens:
            return []

        settings = self.settings
        limit = top_k or settings.top_k
        mask = self.index.mask_for(column=column, date_from=date_from, date_to=date_to)

        # 开启时效偏好时多取候选（分层后还要凑满 limit）
        pool_size = max(limit * 8, 40) if prefer_recent_years > 0 else max(limit * 4, limit)
        scored = self.index.search(
            tokens,
            top_k=pool_size,
            threshold=settings.score_threshold if threshold is None else threshold,
            alpha=settings.alpha if alpha is None else alpha,
            mask=mask,
        )
        if not scored:
            logger.info("检索无命中：%s", question)
            return []

        cutoff = self._recent_cutoff(prefer_recent_years)
        if cutoff:
            dates = self.index.dates
            recent: list = []
            unknown: list = []
            older: list = []
            for item in scored:
                value = int(dates[item.row])
                if value <= 0:
                    unknown.append(item)
                elif value >= cutoff:
                    recent.append(item)
                else:
                    older.append(item)
            ordered = recent + unknown + older
            logger.info(
                "时效分层（近 %d 年，截止 %d）：近期 %d 条 / 无日期 %d 条 / 更早 %d 条",
                prefer_recent_years,
                cutoff,
                len(recent),
                len(unknown),
                len(older),
            )
        else:
            ordered = scored

        ids = [int(self.index.row_ids[item.row]) for item in ordered]
        try:
            rows = fetch_by_ids(settings, ids)
        except DatabaseError as exc:
            logger.error("命中后回表失败：%s", exc)
            return []

        hits: list[Hit] = []
        seen_docs: set[int] = set()
        for item in ordered:
            row_id = int(self.index.row_ids[item.row])
            data = rows.get(row_id)
            if data is None:
                continue
            # 同一篇文档只保留得分最高的块，避免引用里出现同一条重复
            if data["doc_id"] in seen_docs:
                continue
            seen_docs.add(data["doc_id"])
            hits.append(
                Hit(
                    content=data["content"],
                    source=data["source"] or self.index.column_of(item.row),
                    score=item.score,
                    bm25_score=item.bm25,
                    tfidf_score=item.tfidf,
                    title=data["title"],
                    column=data["column"],
                    date=data["date"],
                    url=data["url"],
                    doc_id=data["doc_id"],
                    chunk_index=data["chunk_index"],
                    row_id=row_id,
                )
            )
            if len(hits) >= limit:
                break
        logger.info(
            "命中 %d 条（最高分 %.3f，BM25 %.3f / TF-IDF %.3f）：%s",
            len(hits),
            hits[0].score if hits else 0.0,
            hits[0].bm25_score if hits else 0.0,
            hits[0].tfidf_score if hits else 0.0,
            question,
        )
        return hits
