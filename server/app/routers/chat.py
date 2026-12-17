"""检索与问答路由（api.yaml chat 组）：/search、SSE 流式问答、会话历史。"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..core.deps import get_current_user, require_kb_access
from ..core.errors import api_error
from ..core.limits import scoped_rate_limit
from ..core.schema import (
    ChatRequest,
    ConversationCreate,
    ConversationRename,
    SearchRequest,
    conversation_out,
    hit_out,
    message_out,
    page_out,
)
from ..db.models import KnowledgeBase, User
from ..db.repos import ConvRepo
from ..db.session import get_db
from ..services.chat.service import ChatService

router = APIRouter(tags=["chat"])


@router.post("/kb/{kb_id}/search",
             dependencies=[Depends(scoped_rate_limit("chat", by_user=True))])
def search(body: SearchRequest,
           kb_role_pair: tuple = Depends(require_kb_access("viewer"))) -> dict:
    from ..services.retrieval.cache import get_retriever_cache

    kb, _role = kb_role_pair
    try:
        retriever = get_retriever_cache().get(kb)
    except Exception as exc:  # noqa: BLE001
        raise api_error("50301", "知识库索引不可用，请先上传文档或重建索引") from exc
    outcome = retriever.search(
        body.query,
        top_k=body.top_k,
        doc_ids=body.doc_ids,
        rerank=body.rerank,
    )
    return {
        "hits": [hit_out(hit) for hit in outcome.hits],
        "no_hit": outcome.no_hit,
        "sparse_stats": outcome.sparse_stats,
        "dense_stats": outcome.dense_stats,
    }


@router.post("/kb/{kb_id}/chat",
             dependencies=[Depends(scoped_rate_limit("chat", by_user=True))])
async def chat(body: ChatRequest,
               kb_role_pair: tuple = Depends(require_kb_access("viewer")),
               user: User = Depends(get_current_user)) -> Response:
    kb, _role = kb_role_pair
    prepared = ChatService.prepare(
        kb, user, body.question,
        conversation_id=body.conversation_id,
        top_k=body.top_k,
        rerank=body.rerank,
    )
    if not body.stream:
        return await ChatService.run_json(prepared)

    async def event_stream():
        async for event, data in ChatService.run_stream(prepared):
            yield f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/conversations", status_code=201)
def create_conversation(body: ConversationCreate,
                        user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)) -> dict:
    kb = db.get(KnowledgeBase, body.kb_id)
    if kb is None:
        raise api_error("40401", "知识库不存在")
    conv = ConvRepo.create(db, user.id, body.kb_id, body.title)
    return conversation_out(conv)


@router.get("/conversations")
def list_conversations(page: int = Query(default=1, ge=1),
                       page_size: int = Query(default=20, ge=1, le=100),
                       kb_id: int | None = Query(default=None),
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)) -> dict:
    rows, total = ConvRepo.list_page(db, user.id, kb_id, page, page_size)
    items = [
        conversation_out(conv, ConvRepo.message_count(db, conv.id)) for conv in rows
    ]
    return page_out(items, total, page, page_size)


@router.patch("/conversations/{conversation_id}")
def rename_conversation(conversation_id: int, body: ConversationRename,
                        user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)) -> dict:
    conv = _own_conversation(db, conversation_id, user)
    conv.title = body.title
    db.commit()
    return conversation_out(conv, ConvRepo.message_count(db, conv.id))


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: int,
                        user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)) -> Response:
    conv = _own_conversation(db, conversation_id, user)
    ConvRepo.delete(db, conv)
    return Response(status_code=204)


@router.get("/conversations/{conversation_id}/messages")
def conversation_messages(conversation_id: int,
                          user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)) -> dict:
    _own_conversation(db, conversation_id, user)
    messages = ConvRepo.messages(db, conversation_id)
    return {"items": [message_out(message) for message in messages]}


def _own_conversation(db: Session, conversation_id: int, user: User):
    conv = ConvRepo.get(db, conversation_id)
    if conv is None:
        raise api_error("40401", "会话不存在")
    if conv.user_id != user.id:
        raise api_error("40301", "无权访问该会话")
    return conv
