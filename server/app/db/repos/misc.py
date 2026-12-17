"""会话/消息、审计、设置、任务仓库。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import AuditLog, Conversation, Job, Message, Setting


class ConvRepo:
    @staticmethod
    def create(session: Session, user_id: int, kb_id: int, title: str = "新会话") -> Conversation:
        conv = Conversation(user_id=user_id, kb_id=kb_id, title=title[:120] or "新会话")
        session.add(conv)
        session.commit()
        return conv

    @staticmethod
    def get(session: Session, conv_id: int) -> Conversation | None:
        return session.get(Conversation, conv_id)

    @staticmethod
    def list_page(session: Session, user_id: int, kb_id: int | None,
                  page: int, page_size: int) -> tuple[list[Conversation], int]:
        query = select(Conversation).where(Conversation.user_id == user_id)
        if kb_id is not None:
            query = query.where(Conversation.kb_id == kb_id)
        total = int(session.scalar(select(func.count()).select_from(query.subquery())) or 0)
        rows = session.scalars(
            query.order_by(Conversation.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return list(rows), total

    @staticmethod
    def message_count(session: Session, conv_id: int) -> int:
        return int(
            session.scalar(
                select(func.count()).select_from(Message).where(Message.conversation_id == conv_id)
            )
            or 0
        )

    @staticmethod
    def messages(session: Session, conv_id: int) -> list[Message]:
        return list(
            session.scalars(
                select(Message)
                .where(Message.conversation_id == conv_id)
                .order_by(Message.id)
            ).all()
        )

    @staticmethod
    def recent_messages(session: Session, conv_id: int, turns: int) -> list[Message]:
        """最近 N 轮（每轮 user+assistant 两条）。"""
        rows = list(
            session.scalars(
                select(Message)
                .where(Message.conversation_id == conv_id)
                .order_by(Message.id.desc())
                .limit(turns * 2)
            ).all()
        )
        return list(reversed(rows))

    @staticmethod
    def add_message(session: Session, conv_id: int, role: str, content: str,
                    sources: list[dict]) -> Message:
        import json

        message = Message(
            conversation_id=conv_id,
            role=role,
            content=content,
            sources_json=json.dumps(sources, ensure_ascii=False),
        )
        session.add(message)
        session.commit()
        return message

    @staticmethod
    def delete(session: Session, conv: Conversation) -> None:
        session.delete(conv)
        session.commit()


class AuditRepo:
    @staticmethod
    def query_page(session: Session, user_id: int | None, action: str | None,
                   start: datetime | None, end: datetime | None,
                   page: int, page_size: int) -> tuple[list[AuditLog], int]:
        query = select(AuditLog)
        if user_id is not None:
            query = query.where(AuditLog.user_id == user_id)
        if action:
            query = query.where(AuditLog.action == action)
        if start is not None:
            query = query.where(AuditLog.created_at >= start)
        if end is not None:
            query = query.where(AuditLog.created_at <= end)
        total = int(session.scalar(select(func.count()).select_from(query.subquery())) or 0)
        rows = session.scalars(
            query.order_by(AuditLog.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return list(rows), total

    @staticmethod
    def export_rows(session: Session, start: datetime | None, end: datetime | None) -> list[AuditLog]:
        query = select(AuditLog).order_by(AuditLog.id)
        if start is not None:
            query = query.where(AuditLog.created_at >= start)
        if end is not None:
            query = query.where(AuditLog.created_at <= end)
        return list(session.scalars(query).all())


class SettingRepo:
    @staticmethod
    def all(session: Session) -> dict[str, Setting]:
        return {row.key: row for row in session.scalars(select(Setting)).all()}

    @staticmethod
    def put(session: Session, key: str, value: str, is_secret: bool,
            updated_by: int | None) -> Setting:
        row = session.get(Setting, key)
        if row is None:
            row = Setting(key=key, value=value, is_secret=is_secret, updated_by=updated_by)
            session.add(row)
        else:
            row.value = value
            row.is_secret = is_secret
            row.updated_by = updated_by
            row.updated_at = datetime.utcnow()
        session.commit()
        return row


class JobRepo:
    @staticmethod
    def create(session: Session, kb_id: int | None, kind: str, target: str) -> Job:
        job = Job(kb_id=kb_id, kind=kind, target=target)
        session.add(job)
        session.commit()
        return job

    @staticmethod
    def get(session: Session, job_id: int) -> Job | None:
        return session.get(Job, job_id)

    @staticmethod
    def has_active(session: Session, kb_id: int, kind: str | None = None) -> bool:
        query = select(Job.id).where(
            Job.kb_id == kb_id, Job.status.in_(["pending", "running"])
        )
        if kind:
            query = query.where(Job.kind == kind)
        return session.scalar(query) is not None

    @staticmethod
    def list_page(session: Session, kb_id: int | None, status: str | None,
                  page: int, page_size: int) -> tuple[list[Job], int]:
        query = select(Job)
        if kb_id is not None:
            query = query.where(Job.kb_id == kb_id)
        if status:
            query = query.where(Job.status == status)
        total = int(session.scalar(select(func.count()).select_from(query.subquery())) or 0)
        rows = session.scalars(
            query.order_by(Job.id.desc()).offset((page - 1) * page_size).limit(page_size)
        ).all()
        return list(rows), total

    @staticmethod
    def active_count(session: Session) -> int:
        return int(
            session.scalar(
                select(func.count()).select_from(Job).where(Job.status.in_(["pending", "running"]))
            )
            or 0
        )

    @staticmethod
    def last_rebuild(session: Session, kb_id: int) -> Job | None:
        return session.scalar(
            select(Job)
            .where(Job.kb_id == kb_id, Job.kind == "rebuild_index")
            .order_by(Job.id.desc())
            .limit(1)
        )
