"""知识库路由（api.yaml kb 组）：创建/列表/详情/修改/删除/成员。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from ..core.audit import audit
from ..core.deps import get_current_user, kb_role, require_kb_access
from ..core.errors import api_error
from ..core.schema import KBCreate, KBUpdate, MembersUpdate, kb_out, page_out
from ..db.models import KnowledgeBase, User
from ..db.repos import ChunkRepo, KBRepo
from ..db.session import get_db

router = APIRouter(prefix="/kb", tags=["kb"])


@router.post("", status_code=201)
def create_kb(body: KBCreate, user: User = Depends(get_current_user),
              db: Session = Depends(get_db)) -> dict:
    if KBRepo.name_exists(db, body.name):
        raise api_error("40902")
    if body.chunk_overlap > body.chunk_size // 2:
        raise api_error("40001", "chunk_overlap 不能超过 chunk_size 的一半")
    kb = KBRepo.create(db, body.name.strip(), body.description, user.id,
                       body.chunk_size, body.chunk_overlap)
    audit("kb_created", user=user, resource_type="kb", resource_id=str(kb.id),
          detail={"name": kb.name})
    return kb_out(kb, my_role="owner")


@router.get("")
def list_kbs(page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
             user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    rows, total = KBRepo.list_for_user(db, user, page, page_size)
    items = [
        kb_out(kb, my_role=kb_role(db, kb, user) or "",
               chunk_count=_ready_chunk_count(db, kb))
        for kb in rows
    ]
    return page_out(items, total, page, page_size)


@router.get("/{kb_id}")
def get_kb(kb_role_pair: tuple = Depends(require_kb_access("viewer")),
           db: Session = Depends(get_db)) -> dict:
    kb, role = kb_role_pair
    return kb_out(kb, my_role=role, chunk_count=_ready_chunk_count(db, kb))


@router.patch("/{kb_id}")
def update_kb(body: KBUpdate, kb_role_pair: tuple = Depends(require_kb_access("editor")),
              user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    kb, role = kb_role_pair
    if body.name is not None and body.name.strip() != kb.name:
        if KBRepo.name_exists(db, body.name.strip(), exclude_id=kb.id):
            raise api_error("40902")
        kb.name = body.name.strip()
    if body.description is not None:
        kb.description = body.description
    db.commit()
    audit("kb_updated", user=user, resource_type="kb", resource_id=str(kb.id),
          detail={"name": kb.name})
    return kb_out(kb, my_role=role, chunk_count=_ready_chunk_count(db, kb))


@router.delete("/{kb_id}", status_code=204)
def delete_kb(kb_role_pair: tuple = Depends(require_kb_access("owner")),
              user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Response:
    kb, _role = kb_role_pair
    import shutil

    from ..core.paths import kb_dir
    from ..services.retrieval.cache import get_retriever_cache

    kb_id = kb.id
    KBRepo.delete(db, kb)
    get_retriever_cache().invalidate(kb_id)
    shutil.rmtree(kb_dir(kb_id), ignore_errors=True)
    audit("kb_deleted", user=user, resource_type="kb", resource_id=str(kb_id),
          detail={"name": kb.name})
    return Response(status_code=204)


@router.get("/{kb_id}/members")
def list_members(kb_role_pair: tuple = Depends(require_kb_access("viewer")),
                 db: Session = Depends(get_db)) -> dict:
    kb, _role = kb_role_pair
    return {"items": KBRepo.members(db, kb)}


@router.get("/{kb_id}/member-candidates")
def member_candidates(q: str = Query(default="", max_length=64),
                      limit: int = Query(default=10, ge=1, le=50),
                      kb_role_pair: tuple = Depends(require_kb_access("owner")),
                      db: Session = Depends(get_db)) -> dict:
    """成员候选搜索：按用户名（姓名/ID）模糊搜索用户，供添加成员用。

    仅 owner/admin（admin 经 require_kb_access 视作 owner）；返回脱敏摘要
    id/display_name/role，不含口令、邮箱等敏感信息。
    """
    from sqlalchemy import or_, select

    kb, _role = kb_role_pair
    query = select(User.id, User.username, User.role).where(User.is_active.is_(True))
    if q.strip():
        pattern = f"%{q.strip()}%"
        query = query.where(or_(User.username.like(pattern), User.id == _safe_int(q)))
    rows = db.execute(query.order_by(User.id).limit(limit)).all()
    items = [
        {"id": user_id, "display_name": username, "role": role}
        for user_id, username, role in rows
    ]
    return {"items": items}


def _safe_int(value: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


@router.put("/{kb_id}/members")
def set_members(body: MembersUpdate, kb_role_pair: tuple = Depends(require_kb_access("owner")),
                user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    kb, _role = kb_role_pair
    seen: set[int] = set()
    members: list[tuple[int, str]] = []
    for item in body.members:
        user_id = int(item.get("user_id", 0))
        role = str(item.get("role", "viewer"))
        if role not in ("editor", "viewer"):
            raise api_error("40001", "成员角色只能为 editor/viewer")
        if user_id in seen or user_id == kb.owner_id:
            continue
        if db.get(User, user_id) is None:
            raise api_error("40401", f"用户 {user_id} 不存在")
        seen.add(user_id)
        members.append((user_id, role))
    KBRepo.set_members(db, kb, members)
    audit("member_updated", user=user, resource_type="kb", resource_id=str(kb.id),
          detail={"members": members})
    return {"items": KBRepo.members(db, kb)}


def _ready_chunk_count(db: Session, kb: KnowledgeBase) -> int:
    """就绪索引块数（meta.json 优先，DB 兜底）。"""
    from ..core.paths import kb_index_dir
    from ..services.indexing.sparse import SparseIndex

    if SparseIndex.exists(kb_index_dir(kb.id)):
        import json

        try:
            meta = json.loads((kb_index_dir(kb.id) / "meta.json").read_text(encoding="utf-8"))
            return int(meta.get("chunk_count") or meta.get("n_rows") or 0)
        except (OSError, ValueError):  # pragma: no cover
            pass
    return ChunkRepo.count_kb(db, kb.id)
