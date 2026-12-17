"""问答编排（深模块）：检索 → 无命中短路 → 消息组装 → LLM（SSE/JSON）→ 落库。

router 只做协议转换；检索失败/LLM 失败的错误码与降级在此统一。
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from ...core.audit import audit
from ...core.config import get_settings
from ...core.errors import ApiError, api_error
from ...db.models import KnowledgeBase, User
from ...db.repos import ConvRepo
from ...db.session import SessionLocal
from ..indexing.sparse import SparseIndexError
from ..retrieval.cache import get_retriever_cache
from ..retrieval.hybrid import Hit
from .llm import LLMError, get_llm_client, record_llm_metrics
from .prompts import (
    NO_HIT_ANSWER,
    build_history_messages,
    build_system_prompt,
    build_user_prompt,
)

logger = logging.getLogger(__name__)


def _source_item(hit: Hit) -> dict:
    text = " ".join(hit.content.split())
    snippet = text if len(text) <= 120 else text[:120] + "…"
    return {
        "doc_id": hit.doc_id,
        "doc_name": hit.doc_name,
        "heading_path": list(hit.heading_path),
        "page": hit.page,
        "snippet": snippet,
    }


@dataclass
class Prepared:
    conv_id: int
    user_message_id: int
    question: str
    sources: list[dict] = field(default_factory=list)
    no_hit: bool = False
    messages: list[dict] = field(default_factory=list)
    kb_id: int = 0
    top_k: int = 0
    sparse_hits: int = 0
    dense_hits: int = 0
    fused_hits: int = 0
    llm_called: bool = False


class ChatService:
    """问答服务（无状态方法，配置经 get_settings 读取）。"""

    # ------------------------------------------------------------------ #
    @staticmethod
    def _ensure_index_ready(kb: KnowledgeBase):
        if kb.index_status == "empty":
            raise api_error("50301", "知识库尚未建立索引（没有可用文档），请先上传文档")
        from ...core.paths import kb_index_dir

        if not kb_index_dir(kb.id).exists() and not _index_files_exist(kb.id):
            raise api_error("50301", "知识库索引不可用，请先上传文档或重建索引")

    @staticmethod
    def prepare(kb: KnowledgeBase, user: User, question: str,
                conversation_id: int | None = None, top_k: int | None = None,
                rerank: bool = False) -> Prepared:
        """检索 + 会话/消息持久化（user 消息）；no_hit 短路不调 LLM。"""
        settings = get_settings()
        ChatService._ensure_index_ready(kb)

        with SessionLocal() as session:
            conv = None
            if conversation_id is not None:
                conv = ConvRepo.get(session, conversation_id)
                if conv is None:
                    raise api_error("40401", "会话不存在")
                if conv.user_id != user.id:
                    raise api_error("40301", "无权访问该会话")
                if conv.kb_id != kb.id:
                    raise api_error("40301", "会话不属于该知识库")
            if conv is None:
                conv = ConvRepo.create(session, user.id, kb.id, question[:30] or "新会话")
            user_message = ConvRepo.add_message(session, conv.id, "user", question, [])
            conv_id = conv.id
            user_message_id = user_message.id

        # 检索（无命中断言 → 不调 LLM，QUALITY.md §2.3）
        try:
            retriever = get_retriever_cache().get(kb)
        except SparseIndexError:
            raise api_error("50301", "知识库索引不可用，请先上传文档或重建索引") from None
        outcome = retriever.search(
            question,
            top_k=top_k or kb.top_k or settings.retrieval_top_k,
            rerank=rerank,
        )
        sources = [_source_item(hit) for hit in outcome.hits]
        prepared = Prepared(
            conv_id=conv_id,
            user_message_id=user_message_id,
            question=question,
            sources=sources,
            no_hit=outcome.no_hit,
            kb_id=kb.id,
            top_k=len(sources),
            sparse_hits=outcome.sparse_stats.get("candidates", 0),
            dense_hits=outcome.dense_stats.get("candidates", 0),
            fused_hits=len(outcome.hits),
        )
        if outcome.no_hit:
            prepared.llm_called = False
            return prepared

        system = build_system_prompt(kb, settings.brand_name)
        history: list = []
        if settings.history_turns > 0:
            with SessionLocal() as session:
                history = ConvRepo.recent_messages(session, conv_id, settings.history_turns)
        messages = [{"role": "system", "content": system}]
        messages.extend(build_history_messages(history))
        messages.append(
            {"role": "user", "content": build_user_prompt(question, outcome.hits)}
        )
        prepared.messages = messages
        prepared.llm_called = True
        return prepared

    # ------------------------------------------------------------------ #
    @staticmethod
    def _persist_assistant(prepared: Prepared, answer: str) -> int:
        with SessionLocal() as session:
            message = ConvRepo.add_message(
                session, prepared.conv_id, "assistant", answer, prepared.sources
            )
            return message.id

    @staticmethod
    def _audit(prepared: Prepared, answer: str = "", ok: bool = True) -> None:
        audit(
            "chat_no_hit" if prepared.no_hit else "chat",
            resource_type="kb",
            resource_id=str(prepared.kb_id),
            detail={
                "kb_id": prepared.kb_id,
                "conv_id": prepared.conv_id,
                "top_k": prepared.top_k,
                "sparse_hits": prepared.sparse_hits,
                "dense_hits": prepared.dense_hits,
                "fused_hits": prepared.fused_hits,
                "no_hit": prepared.no_hit,
                "llm_called": prepared.llm_called,
                "answer_chars": len(answer),
            },
            success=ok,
        )

    # ------------------------------------------------------------------ #
    @staticmethod
    async def run_json(prepared: Prepared) -> dict:
        """非流式：返回 ChatResponse 字段。"""
        if prepared.no_hit:
            answer = NO_HIT_ANSWER
            message_id = ChatService._persist_assistant(prepared, answer)
            ChatService._audit(prepared, answer)
            return {
                "conversation_id": prepared.conv_id,
                "message_id": message_id,
                "answer": answer,
                "sources": prepared.sources,
                "no_hit": True,
            }
        started = time.monotonic()
        try:
            answer = await get_llm_client().chat(prepared.messages)
        except LLMError as exc:
            record_llm_metrics(started, False)
            ChatService._audit(prepared, "", ok=False)
            # message 携带清晰原因（未配置密钥等），不崩溃
            raise ApiError(502, "50201", str(exc)) from exc
        record_llm_metrics(started, True)
        message_id = ChatService._persist_assistant(prepared, answer)
        ChatService._audit(prepared, answer)
        return {
            "conversation_id": prepared.conv_id,
            "message_id": message_id,
            "answer": answer,
            "sources": prepared.sources,
            "no_hit": False,
        }

    @staticmethod
    async def run_stream(prepared: Prepared) -> AsyncIterator[tuple[str, dict]]:
        """流式：产出 (event, data) 序列 meta/delta/sources/done/error。"""
        yield "meta", {"conversation_id": prepared.conv_id, "kb_id": prepared.kb_id}
        if prepared.no_hit:
            answer = NO_HIT_ANSWER
            message_id = ChatService._persist_assistant(prepared, answer)
            ChatService._audit(prepared, answer)
            yield "delta", {"text": answer}
            yield "sources", {"sources": prepared.sources}
            yield "done", {"message_id": message_id, "no_hit": True}
            return
        started = time.monotonic()
        pieces: list[str] = []
        message_id = 0
        try:
            async for piece in get_llm_client().chat_stream(prepared.messages):
                pieces.append(piece)
                yield "delta", {"text": piece}
        except LLMError as exc:
            record_llm_metrics(started, False)
            ChatService._audit(prepared, "".join(pieces), ok=False)
            yield "error", {"code": "50201", "message": str(exc)}
            return
        record_llm_metrics(started, True)
        answer = "".join(pieces).strip()
        message_id = ChatService._persist_assistant(prepared, answer)
        ChatService._audit(prepared, answer)
        yield "sources", {"sources": prepared.sources}
        yield "done", {"message_id": message_id, "no_hit": False}


def _index_files_exist(kb_id: int) -> bool:
    from ...core.paths import kb_index_dir
    from ..indexing.sparse import SparseIndex

    return SparseIndex.exists(kb_index_dir(kb_id))


def sources_from_json(raw: str) -> list[dict]:
    try:
        value = json.loads(raw or "[]")
        return value if isinstance(value, list) else []
    except (ValueError, TypeError):
        return []
