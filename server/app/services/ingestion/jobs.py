"""后台任务执行器：全局唯一单 worker 线程 + 有界队列（容量 64）。

- 保证同一知识库的索引构建串行（worker 单线程）；
- 每步经 progress(percent, stage, message) 回调推送 WS job.progress（节流在 WS 层）；
- 问答线程永不饥饿（独立池：问答走 ASGI 事件循环，不经本队列）。
"""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from datetime import UTC, datetime

from ...core.audit import audit
from ...core.errors import ApiError, api_error
from ...core.metrics import get_metrics
from ...core.ws import manager as ws_manager
from ...db.models import Job
from ...db.repos import JobRepo
from ...db.session import SessionLocal

logger = logging.getLogger(__name__)

QUEUE_CAPACITY = 64
ProgressCallback = Callable[[int, str, str], None]
Handler = Callable[[int | None, str, int, ProgressCallback], None]

_utcnow = lambda: datetime.now(UTC).replace(tzinfo=None)  # noqa: E731


class JobRunner:
    """任务执行器单例。"""

    _instance: JobRunner | None = None
    _instance_lock = threading.Lock()

    def __init__(self) -> None:
        self._queue: queue.Queue[tuple[int, str, int | None, str]] = queue.Queue(QUEUE_CAPACITY)
        self._handlers: dict[str, Handler] = {}
        self._worker: threading.Thread | None = None
        self._stop = threading.Event()

    @classmethod
    def instance(cls) -> JobRunner:
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    # ------------------------------------------------------------------ #
    def register(self, kind: str, handler: Handler) -> None:
        self._handlers[kind] = handler

    def start(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._stop.clear()
        self._worker = threading.Thread(target=self._loop, name="job-runner", daemon=True)
        self._worker.start()
        logger.info("后台任务执行器已启动")

    def stop(self) -> None:
        self._stop.set()
        try:
            self._queue.put_nowait((0, "__stop__", None, ""))
        except queue.Full:  # pragma: no cover
            pass
        if self._worker is not None:
            self._worker.join(timeout=10)
        self._worker = None

    # ------------------------------------------------------------------ #
    def enqueue(self, kind: str, kb_id: int | None, target: str) -> Job:
        """受理任务：落库 pending + 入队；重建类任务同库互斥（409 42301）。"""
        if kind not in self._handlers:
            raise api_error("50001", f"未知任务类型：{kind}")
        with SessionLocal() as session:
            if kind == "rebuild_index" and kb_id is not None:
                if JobRepo.has_active(session, kb_id, kind="rebuild_index"):
                    raise api_error("42301")
            job = JobRepo.create(session, kb_id, kind, target)
            try:
                self._queue.put_nowait((job.id, kind, kb_id, target))
            except queue.Full:
                job.status = "failed"
                job.error_message = "任务队列已满，请稍后重试"
                job.finished_at = _utcnow()
                session.commit()
                raise api_error("50001", "任务队列已满，请稍后重试") from None
            session.commit()
        get_metrics().set_gauge("jobs_queue_length", float(self._queue.qsize()))
        get_metrics().set_gauge("jobs_active", 1.0)
        return job

    @staticmethod
    def status(job_id: int) -> Job | None:
        with SessionLocal() as session:
            return JobRepo.get(session, job_id)

    # ------------------------------------------------------------------ #
    def recover(self) -> None:
        """启动恢复：把上次运行中断的任务置 failed（崩溃恢复可查）。"""
        try:
            with SessionLocal() as session:
                jobs = (
                    session.query(Job)
                    .filter(Job.status.in_(["pending", "running"]))
                    .all()
                )
                for job in jobs:
                    job.status = "failed"
                    job.error_message = "服务重启中断"
                    job.finished_at = _utcnow()
                session.commit()
        except Exception:  # noqa: BLE001
            logger.exception("任务恢复失败")

    # ------------------------------------------------------------------ #
    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                item = self._queue.get(timeout=1.0)
            except queue.Empty:
                continue
            job_id, kind, kb_id, target = item
            if kind == "__stop__":
                break
            self._run_one(job_id, kind, kb_id, target)
            get_metrics().set_gauge("jobs_queue_length", float(self._queue.qsize()))

    def _run_one(self, job_id: int, kind: str, kb_id: int | None, target: str) -> None:
        handler = self._handlers.get(kind)
        if handler is None:
            return
        with SessionLocal() as session:
            job = JobRepo.get(session, job_id)
            if job is None:
                return
            job.status = "running"
            job.stage = "parse"
            job.progress = 0
            session.commit()

        def progress(percent: int, stage: str, message: str) -> None:
            with SessionLocal() as session:
                row = JobRepo.get(session, job_id)
                if row is not None:
                    row.progress = max(0, min(100, int(percent)))
                    row.stage = stage[:64]
                    session.commit()
            if kb_id is not None:
                ws_manager.send_to_kb(
                    kb_id,
                    "job.progress",
                    {
                        "job_id": job_id,
                        "kb_id": kb_id,
                        "kind": kind,
                        "target": target,
                        "status": "running",
                        "progress": max(0, min(100, int(percent))),
                        "stage": stage,
                        "message": message[:200],
                    },
                )

        try:
            handler(kb_id, target, job_id, progress)
        except Exception as exc:  # noqa: BLE001 - 任何失败都记到 job 上
            logger.exception("任务失败 job=%s kind=%s：%s", job_id, kind, exc)
            with SessionLocal() as session:
                job = JobRepo.get(session, job_id)
                if job is not None:
                    job.status = "failed"
                    job.error_message = str(exc)[:500]
                    job.finished_at = _utcnow()
                    session.commit()
            if kind == "rebuild_index":
                audit("rebuild_failed", resource_type="kb", resource_id=str(kb_id or ""),
                      detail={"job_id": job_id, "error": str(exc)[:200]}, success=False)
            get_metrics().set_gauge("jobs_active", 0.0)
            return

        with SessionLocal() as session:
            job = JobRepo.get(session, job_id)
            if job is not None:
                job.status = "done"
                job.progress = 100
                job.stage = "done"
                job.finished_at = _utcnow()
                session.commit()
        get_metrics().set_gauge("jobs_active", 0.0)


# --------------------------------------------------------------------------- #
# 内置任务处理器与默认注册
# --------------------------------------------------------------------------- #

def ingest_doc_handler(kb_id: int | None, target: str, job_id: int,
                       progress: ProgressCallback) -> None:
    """文档入库：解析 → 切块 → 批写 Chunk → 触发知识库重建。"""
    from ...core.paths import kb_file_path
    from ...db.models import Chunk
    from ...db.repos import DocRepo, KBRepo
    from .chunking import chunk_document
    from .parsers import ParseError, ParserRegistry

    doc_id = int(target)
    with SessionLocal() as session:
        doc = DocRepo.get(session, doc_id)
        kb = KBRepo.get(session, kb_id or 0)
        if doc is None or kb is None or doc.kb_id != kb.id:
            raise RuntimeError("文档不存在或不属于该知识库")
        file_kind = doc.file_kind
        chunk_size = kb.chunk_size
        chunk_overlap = kb.chunk_overlap

    progress(8, "parse", f"解析文档 {doc.original_name}")
    parser = ParserRegistry.get(file_kind)
    try:
        blocks = parser.parse(kb_file_path(kb_id or 0, doc.stored_name))
    except ParseError as exc:
        with SessionLocal() as session:
            row = DocRepo.get(session, doc_id)
            if row is not None:
                row.status = "failed"
                row.error_message = str(exc)[:500]
                session.commit()
        ws_manager.send_to_kb(
            kb_id or 0,
            "doc.status",
            {"kb_id": kb_id, "doc_id": doc_id, "status": "failed",
             "error_message": str(exc)[:500]},
        )
        raise

    progress(30, "chunk", "文本切块")
    import json as _json

    batch: list[dict] = []
    chunk_index = 0
    page_count = 0

    def flush_batch() -> None:
        nonlocal batch
        if not batch:
            return
        with SessionLocal() as session:
            session.bulk_insert_mappings(Chunk, batch)
            session.commit()
        batch = []

    for draft in chunk_document(blocks, chunk_size, chunk_overlap):
        chunk_index += 1
        page_count = max(page_count, draft.page or 0)
        batch.append(
            {
                "kb_id": kb_id,
                "doc_id": doc_id,
                "chunk_index": chunk_index,
                "content": draft.text,
                "content_hash": _hash(draft.text),
                "heading_path": _json.dumps(draft.heading_path, ensure_ascii=False),
                "page": draft.page or 0,
            }
        )
        if len(batch) >= 500:
            flush_batch()
            progress(35 + min(25, int(chunk_index / 1000 * 25)), "chunk",
                     f"已切块 {chunk_index} 个")
    flush_batch()
    # 解析器为惰性生成器：OCR 使用标记须在完整消费后读取
    ocr_used = bool(getattr(parser, "_ocr_used", False))

    if chunk_index == 0:
        with SessionLocal() as session:
            row = DocRepo.get(session, doc_id)
            if row is not None:
                row.status = "failed"
                row.error_message = "未能从文件中提取到文本"
                session.commit()
        raise RuntimeError("未能从文件中提取到文本")

    progress(60, "index", "准备重建索引")
    with SessionLocal() as session:
        row = DocRepo.get(session, doc_id)
        if row is not None:
            row.status = "ready"
            row.chunk_count = chunk_index
            row.page_count = page_count
            row.ocr_used = ocr_used
            row.error_message = ""
            session.commit()
        kb_row = KBRepo.get(session, kb_id or 0)
        if kb_row is not None:
            kb_row.index_status = "stale"
            session.commit()
    ws_manager.send_to_kb(
        kb_id or 0,
        "doc.status",
        {"kb_id": kb_id, "doc_id": doc_id, "status": "ready", "chunk_count": chunk_index},
    )

    # 触发该库重建；已有重建任务在跑则跳过（其收尾会检测新文档并标记 stale）
    try:
        JobRunner.instance().enqueue("rebuild_index", kb_id, "kb")
    except Exception as exc:  # noqa: BLE001 - 忙/队列满不影响文档 ready 状态
        from ...core.errors import ApiError

        if isinstance(exc, ApiError) and exc.code == "42301":
            logger.info("知识库 %s 已有重建任务，跳过重复触发", kb_id)
        else:
            raise


def rebuild_index_handler(kb_id: int | None, target: str, job_id: int,
                          progress: ProgressCallback) -> None:
    """知识库重建：稀疏 + 稠密 + 原子交换。"""
    from ...db.repos import KBRepo
    from ..indexing.builder import rebuild_all

    with SessionLocal() as session:
        kb = KBRepo.get(session, kb_id or 0)
        if kb is None:
            raise RuntimeError("知识库不存在")
    audit("rebuild_started", resource_type="kb", resource_id=str(kb_id or ""),
          detail={"job_id": job_id})
    rebuild_all(kb, progress)
    progress(100, "done", "索引重建完成")


def register_default_handlers() -> None:
    runner = JobRunner.instance()
    runner.register("ingest_doc", ingest_doc_handler)
    runner.register("rebuild_index", rebuild_index_handler)


def _hash(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# 上传编排：校验 → 流式落盘（含哈希与 NUL 扫描）→ 建文档 → 入队（内存 O(1)）
# --------------------------------------------------------------------------- #

_STREAM_CHUNK = 1024 * 1024


def receive_upload(kb, user, upload) -> tuple:
    """上传入口（docs router 调用）；返回 (document, job)。"""
    import hashlib as _hashlib
    import uuid as _uuid
    from pathlib import Path

    from ...core.paths import kb_files_dir, tmp_path
    from ...db.repos import DocRepo, KBRepo
    from .validate import (
        TextContentChecker,
        check_zip_bomb,
        sanitize_filename,
        validate_upload,
    )

    original = sanitize_filename(upload.filename or "文件")
    ext = Path(original).suffix.lower()
    stored_name = f"{_uuid.uuid4().hex}{ext}"
    tmp = tmp_path(f"up-{stored_name}")
    digest = _hashlib.sha256()
    size = 0
    head = b""
    # 文本类按扩展名预判：流式全量 UTF-8 校验（O(1) 内存，跨块字符边界安全）
    text_checker = TextContentChecker() if ext in (".txt", ".md", ".csv") else None
    try:
        tmp.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "wb") as handle:
            while True:
                piece = upload.file.read(_STREAM_CHUNK)
                if not piece:
                    break
                if not head:
                    head = piece[:64]
                if text_checker is not None:
                    text_checker.feed(piece)
                size += len(piece)
                digest.update(piece)
                if size > _effective_max_upload() * 1024 * 1024:
                    raise api_error("41301", f"文件超过大小上限（{_effective_max_upload()}MB）")
                handle.write(piece)
    except ApiError:
        _remove(tmp)
        raise
    except Exception as exc:  # noqa: BLE001
        _remove(tmp)
        logger.exception("上传写入失败：%s", exc)
        raise api_error("50001", "上传写入失败") from exc

    try:
        file_kind = validate_upload(original, head, size)
        if file_kind.kind in ("txt", "md", "csv"):
            if text_checker is not None:
                text_checker.finish()  # 校验末尾不完整序列
        if file_kind.kind in ("docx", "xlsx", "pptx"):
            check_zip_bomb(tmp, file_kind.kind)

        sha256 = digest.hexdigest()
        with SessionLocal() as session:
            if DocRepo.find_duplicate(session, kb.id, sha256) is not None:
                _remove(tmp)
                raise api_error("40903")
            row = KBRepo.get(session, kb.id)
            if row is not None:
                row.index_status = "stale"
            doc = DocRepo.create(
                session,
                kb.id,
                stored_name,
                original,
                file_kind.kind,
                file_kind.mime,
                size,
                sha256,
                user.id,
            )
            # 落盘正式文件（同目录重命名保证原子性）
            files_dir = kb_files_dir(kb.id)
            files_dir.mkdir(parents=True, exist_ok=True)
            tmp.replace(files_dir / stored_name)
            session.commit()
        job = JobRunner.instance().enqueue("ingest_doc", kb.id, str(doc.id))
    except ApiError:
        _remove(tmp)
        raise
    except Exception:  # noqa: BLE001
        _remove(tmp)
        raise
    audit(
        "doc_uploaded",
        user=user,
        resource_type="doc",
        resource_id=str(doc.id),
        detail={"kb_id": kb.id, "sha256": sha256[:16], "size": size, "kind": file_kind.kind},
        success=True,
    )
    return doc, job


def _effective_max_upload() -> int:
    from ..admin.service import effective_settings

    return int(effective_settings().get("max_upload_mb") or 50)


def _remove(path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:  # pragma: no cover
        pass
