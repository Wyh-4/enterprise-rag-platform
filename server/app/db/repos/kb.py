"""知识库、文档、文本块仓库（显式作用域过滤 + 游标流式扫描）。"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Chunk, Document, KBMember, KnowledgeBase, User


class KBRepo:
    @staticmethod
    def create(session: Session, name: str, description: str, owner_id: int,
               chunk_size: int, chunk_overlap: int) -> KnowledgeBase:
        kb = KnowledgeBase(
            name=name,
            description=description,
            owner_id=owner_id,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )
        session.add(kb)
        session.commit()
        return kb

    @staticmethod
    def get(session: Session, kb_id: int) -> KnowledgeBase | None:
        return session.get(KnowledgeBase, kb_id)

    @staticmethod
    def name_exists(session: Session, name: str, exclude_id: int | None = None) -> bool:
        query = select(KnowledgeBase.id).where(KnowledgeBase.name == name)
        if exclude_id is not None:
            query = query.where(KnowledgeBase.id != exclude_id)
        return session.scalar(query) is not None

    @staticmethod
    def list_for_user(session: Session, user: User, page: int, page_size: int) -> tuple[list[KnowledgeBase], int]:
        if user.role == "admin":
            total = int(session.scalar(select(func.count()).select_from(KnowledgeBase)) or 0)
            rows = session.scalars(
                select(KnowledgeBase)
                .order_by(KnowledgeBase.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            ).all()
            return list(rows), total
        member_kb_ids = select(KBMember.kb_id).where(KBMember.user_id == user.id)
        query = select(KnowledgeBase).where(
            (KnowledgeBase.owner_id == user.id) | (KnowledgeBase.id.in_(member_kb_ids))
        )
        total = int(session.scalar(select(func.count()).select_from(query.subquery())) or 0)
        rows = session.scalars(
            query.order_by(KnowledgeBase.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return list(rows), total

    @staticmethod
    def chunk_count(session: Session, kb_id: int) -> int:
        return int(
            session.scalar(
                select(func.count()).select_from(Chunk).where(Chunk.kb_id == kb_id)
            )
            or 0
        )

    @staticmethod
    def members(session: Session, kb: KnowledgeBase) -> list[dict]:
        owner = session.get(User, kb.owner_id)
        items: list[dict] = []
        if owner is not None:
            items.append(
                {
                    "user_id": owner.id,
                    "username": owner.username,
                    "role": "owner",
                    "created_at": kb.created_at,
                }
            )
        rows = session.execute(
            select(KBMember.user_id, KBMember.role, KBMember.created_at, User.username)
            .join(User, User.id == KBMember.user_id)
            .where(KBMember.kb_id == kb.id)
            .order_by(KBMember.created_at)
        ).all()
        for user_id, role, created, username in rows:
            items.append(
                {"user_id": user_id, "username": username, "role": role, "created_at": created}
            )
        return items

    @staticmethod
    def set_members(session: Session, kb: KnowledgeBase, members: list[tuple[int, str]]) -> None:
        """整体替换成员（owner 不在列表内，幂等）。"""
        session.query(KBMember).filter(KBMember.kb_id == kb.id).delete(synchronize_session=False)
        for user_id, role in members:
            if user_id == kb.owner_id:
                continue
            session.add(KBMember(kb_id=kb.id, user_id=user_id, role=role))
        session.commit()

    @staticmethod
    def delete(session: Session, kb: KnowledgeBase) -> None:
        session.delete(kb)
        session.commit()


class DocRepo:
    @staticmethod
    def create(session: Session, kb_id: int, stored_name: str, original_name: str,
               file_kind: str, mime_type: str, file_size: int, sha256: str,
               created_by: int | None) -> Document:
        doc = Document(
            kb_id=kb_id,
            stored_name=stored_name,
            original_name=original_name,
            file_kind=file_kind,
            mime_type=mime_type,
            file_size=file_size,
            sha256=sha256,
            created_by=created_by,
        )
        session.add(doc)
        session.commit()
        return doc

    @staticmethod
    def get(session: Session, doc_id: int) -> Document | None:
        return session.get(Document, doc_id)

    @staticmethod
    def find_duplicate(session: Session, kb_id: int, sha256: str) -> Document | None:
        return session.scalar(
            select(Document).where(Document.kb_id == kb_id, Document.sha256 == sha256)
        )

    @staticmethod
    def list_page(session: Session, kb_id: int, status: str | None,
                  page: int, page_size: int) -> tuple[list[Document], int]:
        query = select(Document).where(Document.kb_id == kb_id)
        if status:
            query = query.where(Document.status == status)
        total = int(session.scalar(select(func.count()).select_from(query.subquery())) or 0)
        rows = session.scalars(
            query.order_by(Document.id.desc()).offset((page - 1) * page_size).limit(page_size)
        ).all()
        return list(rows), total

    @staticmethod
    def labels(session: Session, kb_id: int) -> dict[int, str]:
        """doc_id → 文档标签（稀疏索引列语义）。"""
        rows = session.execute(
            select(Document.id, Document.original_name).where(Document.kb_id == kb_id)
        ).all()
        return {doc_id: name for doc_id, name in rows}

    @staticmethod
    def ready_count(session: Session, kb_id: int) -> int:
        return int(
            session.scalar(
                select(func.count())
                .select_from(Document)
                .where(Document.kb_id == kb_id, Document.status == "ready")
            )
            or 0
        )

    @staticmethod
    def delete(session: Session, doc: Document) -> None:
        session.delete(doc)
        session.commit()


class ChunkRepo:
    @staticmethod
    def fetch_by_ids(session: Session, chunk_ids: list[int]) -> dict[int, dict]:
        rows = session.execute(
            select(
                Chunk.id,
                Chunk.content,
                Chunk.heading_path,
                Chunk.page,
                Chunk.doc_id,
                Chunk.kb_id,
                Document.original_name,
            )
            .join(Document, Document.id == Chunk.doc_id)
            .where(Chunk.id.in_(chunk_ids))
        ).all()
        return {
            chunk_id: {
                "chunk_id": chunk_id,
                "content": content,
                "heading_path": heading_path,
                "page": page,
                "doc_id": doc_id,
                "kb_id": kb_id,
                "doc_name": doc_name,
            }
            for chunk_id, content, heading_path, page, doc_id, kb_id, doc_name in rows
        }

    @staticmethod
    def chunk_ids_by_docs(session: Session, doc_ids: list[int]) -> list[int]:
        return list(
            session.scalars(select(Chunk.id).where(Chunk.doc_id.in_(doc_ids))).all()
        )

    @staticmethod
    def count_kb(session: Session, kb_id: int) -> int:
        return int(
            session.scalar(select(func.count()).select_from(Chunk).where(Chunk.kb_id == kb_id))
            or 0
        )

    @staticmethod
    def stream_kb(session: Session, kb_id: int, batch: int = 1000) -> Iterator[list[Chunk]]:
        """按 id 游标分页流式读取（内存预算：不整读）。"""
        last_id = 0
        while True:
            rows = list(
                session.scalars(
                    select(Chunk)
                    .where(Chunk.kb_id == kb_id, Chunk.id > last_id)
                    .order_by(Chunk.id)
                    .limit(batch)
                ).all()
            )
            if not rows:
                return
            yield rows
            last_id = rows[-1].id
