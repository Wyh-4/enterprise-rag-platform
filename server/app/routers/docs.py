"""文档路由（api.yaml docs 组）：上传/列表/详情/删除/索引重建。"""

from __future__ import annotations

import shutil

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from sqlalchemy.orm import Session

from ..core.audit import audit
from ..core.deps import get_current_user, require_kb_access
from ..core.errors import api_error
from ..core.limits import scoped_rate_limit
from ..core.schema import document_out, job_out, page_out
from ..db.models import User
from ..db.repos import ChunkRepo, DocRepo, JobRepo, KBRepo
from ..db.session import get_db
from ..services.ingestion.jobs import JobRunner, receive_upload
from ..services.retrieval.cache import get_retriever_cache

router = APIRouter(prefix="/kb/{kb_id}", tags=["docs"])


@router.post("/docs", status_code=201,
             dependencies=[Depends(scoped_rate_limit("upload", by_user=True))])
def upload_doc(
    kb_role_pair: tuple = Depends(require_kb_access("editor")),
    user: User = Depends(get_current_user),
    file: UploadFile = File(...),
) -> dict:
    kb, _role = kb_role_pair
    doc, job = receive_upload(kb, user, file)
    return {"document": document_out(doc), "job": job_out(job)}


@router.get("/docs")
def list_docs(page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
              status: str | None = Query(default=None, pattern="^(processing|ready|failed)$"),
              kb_role_pair: tuple = Depends(require_kb_access("viewer")),
              db: Session = Depends(get_db)) -> dict:
    kb, _role = kb_role_pair
    rows, total = DocRepo.list_page(db, kb.id, status, page, page_size)
    return page_out([document_out(row) for row in rows], total, page, page_size)


@router.get("/docs/{doc_id}")
def get_doc(doc_id: int, kb_role_pair: tuple = Depends(require_kb_access("viewer")),
            db: Session = Depends(get_db)) -> dict:
    kb, _role = kb_role_pair
    doc = DocRepo.get(db, doc_id)
    if doc is None or doc.kb_id != kb.id:
        raise api_error("40401", "文档不存在")
    return document_out(doc)


@router.delete("/docs/{doc_id}", status_code=204)
def delete_doc(doc_id: int, kb_role_pair: tuple = Depends(require_kb_access("editor")),
               user: User = Depends(get_current_user),
               db: Session = Depends(get_db)) -> Response:
    from ..core.paths import kb_file_path

    kb, _role = kb_role_pair
    doc = DocRepo.get(db, doc_id)
    if doc is None or doc.kb_id != kb.id:
        raise api_error("40401", "文档不存在")
    stored_name = doc.stored_name
    DocRepo.delete(db, doc)  # 级联删块
    kb_row = KBRepo.get(db, kb.id)
    if kb_row is not None:
        kb_row.index_status = "stale"
        db.commit()
    get_retriever_cache().invalidate(kb.id)
    try:
        kb_file_path(kb.id, stored_name).unlink(missing_ok=True)
    except OSError:  # pragma: no cover
        pass
    # 库内已无文本块 → 清空索引目录，状态回到 empty（检索 50301）
    if ChunkRepo.count_kb(db, kb.id) == 0:
        from ..core.paths import kb_dense_dir, kb_index_dir

        shutil.rmtree(kb_index_dir(kb.id), ignore_errors=True)
        shutil.rmtree(kb_dense_dir(kb.id), ignore_errors=True)
        kb_row = KBRepo.get(db, kb.id)
        if kb_row is not None:
            kb_row.index_status = "empty"
            db.commit()
        get_retriever_cache().invalidate(kb.id)
    audit("doc_deleted", user=user, resource_type="doc", resource_id=str(doc_id),
          detail={"kb_id": kb.id, "name": doc.original_name})
    return Response(status_code=204)


@router.post("/rebuild-index", status_code=202)
def rebuild_index(kb_role_pair: tuple = Depends(require_kb_access("editor")),
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)) -> dict:
    kb, _role = kb_role_pair
    if ChunkRepo.count_kb(db, kb.id) == 0:
        raise api_error("50301", "知识库没有任何文本块，无法重建索引")
    job = JobRunner.instance().enqueue("rebuild_index", kb.id, "kb")
    audit("rebuild_started", user=user, resource_type="kb", resource_id=str(kb.id),
          detail={"job_id": job.id})
    return job_out(job)


@router.get("/rebuild-index")
def index_status(kb_role_pair: tuple = Depends(require_kb_access("viewer")),
                 db: Session = Depends(get_db)) -> dict:
    kb, _role = kb_role_pair
    from ..routers.kb import _ready_chunk_count

    last_job = JobRepo.last_rebuild(db, kb.id)
    return {
        "index_status": kb.index_status,
        "chunk_count": _ready_chunk_count(db, kb),
        "last_job": job_out(last_job) if last_job else None,
    }
