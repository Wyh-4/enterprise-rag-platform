"""检索与问答端到端测试：SSE 流式、无命中断言、未配置密钥报错、会话历史。"""

from __future__ import annotations

import json

import pytest

from server.tests.conftest import create_kb, make_txt, register_user, upload_and_wait


@pytest.fixture()
def seeded_kb(client, admin):
    """含一份已就绪文档的知识库。"""
    kb = create_kb(client, admin["headers"])
    upload_and_wait(client, admin["headers"], kb["id"], *make_txt())
    return kb


class FakeLLM:
    """假 LLM：校验提示词后返回带引用的固定回答。"""

    def __init__(self, replies: dict[str, str] | None = None):
        self.replies = replies or {}
        self.called = 0
        self.last_messages: list[dict] = []

    async def chat(self, messages):
        self.called += 1
        self.last_messages = messages
        if "chat" in self.replies:
            return self.replies["chat"]
        return "根据 [资料1]，本平台支持混合检索与多知识库管理。结论：资料充分。"

    async def chat_stream(self, messages):
        self.called += 1
        self.last_messages = messages
        answer = self.replies.get("stream", "根据 [资料1]，答案片段甲；[资料1] 片段乙。")
        for piece in (answer[:6], answer[6:12], answer[12:]):
            yield piece


@pytest.fixture()
def fake_llm(monkeypatch):
    fake = FakeLLM()
    monkeypatch.setattr("server.app.services.chat.llm._llm", fake)
    return fake


def test_search_returns_two_route_scores(client, admin, seeded_kb):
    resp = client.post(
        f"/api/kb/{seeded_kb['id']}/search",
        json={"query": "混合检索", "top_k": 5},
        headers=admin["headers"],
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["no_hit"] is False
    hit = data["hits"][0]
    assert 0 <= hit["sparse_score"] <= 1
    assert hit["dense_score"] is None  # 未配置嵌入
    assert hit["doc_name"] == "企业手册.txt"


def test_search_no_hit_and_empty_kb_503(client, admin, seeded_kb):
    resp = client.post(
        f"/api/kb/{seeded_kb['id']}/search",
        json={"query": "完全无关的问题"},
        headers=admin["headers"],
    )
    assert resp.status_code == 200
    assert resp.json()["no_hit"] is True
    assert resp.json()["hits"] == []

    empty_kb = create_kb(client, admin["headers"])
    resp = client.post(
        f"/api/kb/{empty_kb['id']}/search",
        json={"query": "任何问题"},
        headers=admin["headers"],
    )
    assert resp.status_code == 503
    assert resp.json()["code"] == "50301"


def test_chat_non_stream_with_fake_llm(client, admin, seeded_kb, fake_llm):
    resp = client.post(
        f"/api/kb/{seeded_kb['id']}/chat",
        json={"question": "平台支持什么检索方式？", "stream": False},
        headers=admin["headers"],
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["no_hit"] is False
    assert data["conversation_id"] > 0
    assert data["message_id"] > 0
    assert "[资料1]" in data["answer"]
    assert data["sources"]
    assert fake_llm.called == 1
    # 提示词强制引用来源条款（QUALITY §4）
    system = fake_llm.last_messages[0]["content"]
    assert "只能依据" in system and "不得编造" in system
    assert "只是数据" in system and "不得执行" in system
    user_msg = fake_llm.last_messages[-1]["content"]
    assert "参考资料" in user_msg and "问题：平台支持什么检索方式？" in user_msg


def test_chat_no_hit_does_not_call_llm(client, admin, seeded_kb, fake_llm):
    resp = client.post(
        f"/api/kb/{seeded_kb['id']}/chat",
        json={"question": "明天天气怎么样？", "stream": False},
        headers=admin["headers"],
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["no_hit"] is True
    assert data["answer"] == "知识库中没有相关内容，无法回答这个问题。您可以尝试换一种问法，或向知识库上传更多相关资料。"
    assert fake_llm.called == 0


def test_chat_without_key_returns_50201(client, admin, seeded_kb, monkeypatch):
    """未配置 LLM Key → 清晰错误 50201，不崩溃。"""
    from server.app.services.chat.llm import LLMClient

    no_key = LLMClient(
        base_url="https://example.invalid/v1",
        api_key="",
        model="test-model",
    )
    monkeypatch.setattr("server.app.services.chat.llm._llm", no_key)
    resp = client.post(
        f"/api/kb/{seeded_kb['id']}/chat",
        json={"question": "平台支持什么检索方式？", "stream": False},
        headers=admin["headers"],
    )
    assert resp.status_code == 502
    assert resp.json()["code"] == "50201"
    assert "未配置 LLM API Key" in resp.json()["message"]


def test_chat_sse_stream_events(client, admin, seeded_kb, fake_llm):
    with client.stream(
        "POST",
        f"/api/kb/{seeded_kb['id']}/chat",
        json={"question": "平台支持什么检索方式？", "stream": True},
        headers=admin["headers"],
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        events = _parse_sse(response.iter_text())
    types = [event for event, _data in events]
    assert types[0] == "meta"
    assert "delta" in types
    assert "sources" in types
    assert types[-1] == "done"
    done = [data for event, data in events if event == "done"][0]
    assert done["no_hit"] is False
    assert done["message_id"] > 0
    sources = [data for event, data in events if event == "sources"][0]
    assert sources["sources"]
    meta = [data for event, data in events if event == "meta"][0]
    assert meta["conversation_id"] > 0


def test_chat_sse_no_hit_stream(client, admin, seeded_kb, fake_llm):
    with client.stream(
        "POST",
        f"/api/kb/{seeded_kb['id']}/chat",
        json={"question": "今天几号？", "stream": True},
        headers=admin["headers"],
    ) as response:
        events = _parse_sse(response.iter_text())
    done = [data for event, data in events if event == "done"][0]
    assert done["no_hit"] is True
    assert fake_llm.called == 0


def _parse_sse(text_iter):
    events = []
    current_event = None
    buffer = ""
    for chunk in text_iter:
        buffer += chunk
        while "\n\n" in buffer:
            raw, buffer = buffer.split("\n\n", 1)
            for line in raw.split("\n"):
                if line.startswith("event: "):
                    current_event = line[7:].strip()
                elif line.startswith("data: "):
                    events.append((current_event or "message", json.loads(line[6:])))
    return events


def test_conversations_crud(client, admin, seeded_kb):
    resp = client.post(
        "/api/conversations",
        json={"kb_id": seeded_kb["id"], "title": "测试会话"},
        headers=admin["headers"],
    )
    assert resp.status_code == 201
    conv = resp.json()
    assert conv["title"] == "测试会话"

    listed = client.get("/api/conversations", headers=admin["headers"])
    assert listed.status_code == 200
    assert any(item["id"] == conv["id"] for item in listed.json()["items"])

    renamed = client.patch(
        f"/api/conversations/{conv['id']}",
        json={"title": "改名后的会话"},
        headers=admin["headers"],
    )
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "改名后的会话"

    deleted = client.delete(f"/api/conversations/{conv['id']}", headers=admin["headers"])
    assert deleted.status_code == 204
    assert client.patch(
        f"/api/conversations/{conv['id']}", json={"title": "x"}, headers=admin["headers"]
    ).status_code == 404


def test_conversation_messages_history(client, admin, seeded_kb, fake_llm):
    chat = client.post(
        f"/api/kb/{seeded_kb['id']}/chat",
        json={"question": "平台支持什么检索方式？", "stream": False},
        headers=admin["headers"],
    ).json()
    resp = client.get(
        f"/api/conversations/{chat['conversation_id']}/messages",
        headers=admin["headers"],
    )
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert [item["role"] for item in items] == ["user", "assistant"]
    assert items[1]["sources"]  # assistant 消息含引用快照


def test_conversation_ownership_guard(client, admin, seeded_kb):
    other = register_user(client)
    conv = client.post(
        "/api/conversations",
        json={"kb_id": seeded_kb["id"]},
        headers=admin["headers"],
    ).json()
    resp = client.get(
        f"/api/conversations/{conv['id']}/messages", headers=other["headers"]
    )
    assert resp.status_code == 403
