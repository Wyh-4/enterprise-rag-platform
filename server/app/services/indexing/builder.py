"""索引构建编排：流式扫描文本块 → 稀疏/稠密构建 → 原子交换（ARCHITECTURE §3.4/§4.4）。

重建期间旧索引照常服务；失败保留旧索引；写完 `<kb_dir>/.tmp-<uuid>/` 校验后
整目录切换（os.replace）。
"""

from __future__ import annotations

import logging
import shutil
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select

from ...core.audit import audit
from ...core.errors import api_error
from ...core.paths import kb_dense_dir, kb_dir, kb_index_dir
from ...core.ws import manager as ws_manager
from ...db.models import Document, KnowledgeBase
from ...db.repos import ChunkRepo, DocRepo, KBRepo
from ...db.session import SessionLocal
from ..ingestion.chunking import tokenize
from .dense import DenseIndex
from .embedder import EmbeddingError, get_embedder
from .sparse import SparseIndex

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, str, str], None]

_utcnow = lambda: datetime.now(UTC).replace(tzinfo=None)  # noqa: E731


def _swap_dir(tmp: Path, final: Path) -> None:
    """原子交换：旧目录改名备份 → tmp 就位 → 删备份；失败恢复。"""
    backup = final.parent / f".old-{uuid.uuid4().hex}"
    moved = False
    if final.exists():
        final.replace(backup)
        moved = True
    try:
        tmp.replace(final)
    except Exception:
        if moved and backup.exists() and not final.exists():
            backup.replace(final)
        raise
    if moved:
        shutil.rmtree(backup, ignore_errors=True)


def _iter_index_rows(kb_id: int, doc_labels: dict[int, str]):
    """从 Chunk 表流式读取（按 id 游标分页，不整读，ARCHITECTURE §5.3）。"""
    with SessionLocal() as session:
        for batch in ChunkRepo.stream_kb(session, kb_id, batch=1000):
            for chunk in batch:
                tokens = tokenize(chunk.content)
                label = doc_labels.get(chunk.doc_id, "")
                yield (chunk.id, tokens, label, "")


def rebuild_sparse(kb: KnowledgeBase, progress_cb: ProgressCallback | None = None) -> int:
    """稀疏重建：流式 build → save tmp → 原子交换。返回块数。"""
    from ...core.config import get_settings

    settings = get_settings()
    with SessionLocal() as session:
        doc_labels = DocRepo.labels(session, kb.id)
        chunk_total = ChunkRepo.count_kb(session, kb.id)
    if chunk_total == 0:
        raise api_error("50301", "知识库没有任何文本块")

    def on_rows(count: int) -> None:
        if progress_cb is not None:
            percent = min(55, int(count / max(chunk_total, 1) * 55))
            progress_cb(percent, "index", f"稀疏索引构建中（{count}/{chunk_total} 块）")

    index = SparseIndex.build(
        _iter_index_rows(kb.id, doc_labels),
        min_df=settings.min_df,
        max_features=settings.max_features,
        k1=settings.bm25_k1,
        b=settings.bm25_b,
        progress=on_rows,
    )
    if index.n_rows + int(index.params.get("skipped_empty", 0)) != chunk_total:
        logger.warning(
            "索引块数与库内块数不一致（索引 %d + 空块 %d / 库 %d）",
            index.n_rows,
            index.params.get("skipped_empty", 0),
            chunk_total,
        )
    if progress_cb is not None:
        progress_cb(58, "index", "稀疏索引保存")
    tmp = kb_dir(kb.id) / f".tmp-{uuid.uuid4().hex}"
    try:
        index.save(tmp, kb_id=kb.id)
        _swap_dir(tmp, kb_index_dir(kb.id))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return index.n_rows


def rebuild_dense(kb: KnowledgeBase, progress_cb: ProgressCallback | None = None) -> int:
    """稠密重建（嵌入服务未配置时抛 EmbeddingError，由调用方降级）。"""
    embedder = get_embedder()
    if not embedder.enabled:
        raise EmbeddingError("嵌入服务未配置")
    from ...core.config import get_settings

    settings = get_settings()
    with SessionLocal() as session:
        chunk_total = ChunkRepo.count_kb(session, kb.id)
    if chunk_total == 0:
        raise api_error("50301", "知识库没有任何文本块")

    ids: list[int] = []
    matrices: list = []
    buffer_ids: list[int] = []
    buffer_texts: list[str] = []
    processed = 0

    with SessionLocal() as session:
        for batch in ChunkRepo.stream_kb(session, kb.id, batch=1000):
            for chunk in batch:
                buffer_ids.append(chunk.id)
                buffer_texts.append(chunk.content[:2000])
                if len(buffer_texts) >= settings.embedding_batch:
                    matrices.append(embedder.embed(buffer_texts))
                    ids.extend(buffer_ids)
                    processed += len(buffer_ids)
                    buffer_ids, buffer_texts = [], []
                    if progress_cb is not None:
                        progress_cb(
                            60 + min(25, int(processed / max(chunk_total, 1) * 25)),
                            "embed",
                            f"向量嵌入中（{processed}/{chunk_total} 块）",
                        )
    if buffer_texts:
        matrices.append(embedder.embed(buffer_texts))
        ids.extend(buffer_ids)

    import numpy as np

    embeddings = np.vstack(matrices)
    index = DenseIndex.build(ids, embeddings, model=embedder.model)
    if progress_cb is not None:
        progress_cb(88, "index", "稠密索引保存")
    tmp = kb_dir(kb.id) / f".tmp-{uuid.uuid4().hex}"
    try:
        index.save(tmp)
        _swap_dir(tmp, kb_dense_dir(kb.id))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return index.count


def rebuild_all(kb: KnowledgeBase, progress_cb: ProgressCallback | None = None) -> dict:
    """稀疏 + 稠密 + 状态机收尾（旧索引重建期间照常服务）。"""
    started = datetime.now(UTC).replace(tzinfo=None)
    with SessionLocal() as session:
        row = KBRepo.get(session, kb.id)
        if row is not None:
            row.index_status = "rebuilding"
            session.commit()
    if kb.id is not None:
        ws_manager.send_to_kb(kb.id, "kb.index", {"kb_id": kb.id, "index_status": "rebuilding"})

    sparse_chunks = rebuild_sparse(kb, progress_cb)
    dense_chunks = 0
    dense_error = ""
    try:
        dense_chunks = rebuild_dense(kb, progress_cb)
    except EmbeddingError as exc:
        # 嵌入未配置/调用失败：降级纯稀疏模式（稠密目录保持旧版或不存在）
        dense_error = str(exc)
        logger.info("知识库 %s 稠密索引跳过：%s", kb.id, dense_error)

    if progress_cb is not None:
        progress_cb(95, "swap", "索引切换完成")
    with SessionLocal() as session:
        row = KBRepo.get(session, kb.id)
        if row is not None:
            row.index_status = "ready"
            row.last_indexed_at = started
            # 重建期间新入库/删除的文档 → 标记 stale（下次上传触发再重建）
            changed = session.scalar(
                select(func.count())
                .select_from(Document)
                .where(Document.kb_id == kb.id, Document.updated_at > started)
            )
            if changed:
                row.index_status = "stale"
            session.commit()

    audit(
        "rebuild_finished",
        resource_type="kb",
        resource_id=str(kb.id),
        detail={
            "kb_id": kb.id,
            "sparse_chunks": sparse_chunks,
            "dense_chunks": dense_chunks,
            "dense_error": dense_error,
            "seconds": round((datetime.now(UTC).replace(tzinfo=None) - started).total_seconds(), 1),
        },
    )
    ws_manager.send_to_kb(
        kb.id,
        "kb.index",
        {"kb_id": kb.id, "index_status": "ready", "chunk_count": sparse_chunks},
    )
    return {"sparse_chunks": sparse_chunks, "dense_chunks": dense_chunks, "dense_error": dense_error}
