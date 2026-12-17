"""问答主流程测试：用假检索器与假 LLM 验证提示词组装、阈值、溯源与筛选参数传递。"""

from __future__ import annotations

from pathlib import Path

import pytest

from rag.config import Settings
from rag.pipeline import NO_HIT_REPLY, SYSTEM_PROMPT, RagPipeline, format_sources
from rag.retriever import Hit


def make_settings(**overrides) -> Settings:
    base = {
        "api_key": "test-key",
        "api_url": "http://example.invalid/v1/chat/completions",
        "model_name": "test-model",
        "temperature": 0.0,
        "max_tokens": 256,
        "request_timeout": 10,
        "db_host": "localhost",
        "db_port": 3306,
        "db_user": "root",
        "db_password": "test",
        "db_name": "test_db",
        "table_name": "doc_chunks",
        "top_k": 2,
        "score_threshold": 0.0,
        "alpha": 0.6,
        "bm25_k1": 1.5,
        "bm25_b": 0.75,
        "index_dir": Path("index"),
        "min_df": 1,
        "max_features": 1000,
        "chunk_size": 600,
        "chunk_overlap": 90,
        "data_file": Path("xjy_corpus.txt"),
        "source_name": "xjy_corpus.txt",
        "user_dict": Path("data/userdict.txt"),
        "history_turns": 2,
        "show_sources": True,
        "session_ttl_seconds": 3600,
        "server_name": "127.0.0.1",
        "server_port": 7860,
        "share": False,
        "log_level": "INFO",
    }
    base.update(overrides)
    return Settings(**base)


def make_hit(**overrides) -> Hit:
    data = {
        "content": "通信与人工智能学院成功举办人工智能前沿专题讲座，主讲自主式智能体。",
        "source": "交院新闻",
        "score": 0.87,
        "bm25_score": 6.5,
        "tfidf_score": 0.21,
        "title": "通信与人工智能学院成功举办人工智能前沿专题讲座",
        "column": "交院新闻 / 院部动态",
        "date": "2026-10-30",
        "url": "https://www.xjy.edu.cn/jyxw/ybdt/1.html",
        "doc_id": 7,
        "chunk_index": 0,
        "row_id": 42,
    }
    data.update(overrides)
    return Hit(**data)


class FakeRetriever:
    """记录调用参数的假检索器。"""

    def __init__(self, hits):
        self.hits = list(hits)
        self.calls: list[dict] = []

    @property
    def size(self) -> int:
        return len(self.hits) or 3

    @property
    def column_names(self):
        return ["交院新闻", "通知公告"]

    def search(self, question, **kwargs):
        self.calls.append({"question": question, **kwargs})
        return list(self.hits)

    def reload(self):
        return None


class FakeLLM:
    def __init__(self, reply: str = "学院于 2026-10-30 举办了该讲座。") -> None:
        self.reply = reply
        self.calls: list[list[dict[str, str]]] = []

    def chat(self, messages):
        self.calls.append(list(messages))
        return self.reply


def make_pipeline(hits, **settings_overrides):
    llm = FakeLLM()
    pipeline = RagPipeline(make_settings(**settings_overrides), llm=llm)
    retriever = FakeRetriever(hits)
    pipeline._retriever = retriever
    return pipeline, retriever, llm


def test_answer_includes_sources_and_calls_llm_once():
    pipeline, _, llm = make_pipeline([make_hit()])
    answer = pipeline.answer("讲座")

    assert len(llm.calls) == 1
    assert "**参考来源**" in answer
    assert "通信与人工智能学院成功举办" in answer
    assert "2026-10-30" in answer
    assert "https://www.xjy.edu.cn/jyxw/ybdt/1.html" in answer


def test_prompt_carries_system_role_and_metadata():
    pipeline, _, llm = make_pipeline([make_hit()])
    pipeline.answer("讲座")

    messages = llm.calls[0]
    assert messages[0]["role"] == "system"
    assert messages[0]["content"] == SYSTEM_PROMPT
    assert "西安交通工程学院" in SYSTEM_PROMPT
    body = messages[-1]["content"]
    assert "[资料1]" in body
    assert "《通信与人工智能学院成功举办人工智能前沿专题讲座》" in body
    assert "问题：讲座" in body


def test_unrelated_question_returns_hint_without_llm_call():
    pipeline, _, llm = make_pipeline([])
    answer = pipeline.answer("今天北京天气如何")
    assert answer == NO_HIT_REPLY
    assert llm.calls == []


def test_blank_question_is_rejected():
    pipeline, _, llm = make_pipeline([make_hit()])
    assert pipeline.answer("   ") == "请输入问题。"
    assert llm.calls == []


def test_filters_are_forwarded_to_retriever():
    pipeline, retriever, _ = make_pipeline([make_hit()])
    pipeline.answer("讲座", column="通知公告", date_from="2026-01-01", date_to="2026-12-31")
    call = retriever.calls[0]
    assert call["column"] == "通知公告"
    assert call["date_from"] == "2026-01-01"
    assert call["date_to"] == "2026-12-31"


def test_history_is_attached_and_trimmed():
    pipeline, _, llm = make_pipeline([make_hit()], history_turns=1)
    history = [["旧问题一", "旧回答一"], ["旧问题二", "旧回答二"]]
    pipeline.answer("讲座", history)

    contents = [message["content"] for message in llm.calls[0]]
    assert "旧问题二" in contents
    assert "旧回答二" in contents
    assert "旧问题一" not in contents


def test_history_supports_dict_format():
    pipeline, _, llm = make_pipeline([make_hit()], history_turns=2)
    history = [{"role": "user", "content": "旧问题"}, {"role": "assistant", "content": "旧回答"}]
    pipeline.answer("讲座", history)
    contents = [message["content"] for message in llm.calls[0]]
    assert "旧问题" in contents and "旧回答" in contents


def test_sources_can_be_disabled():
    pipeline, _, _ = make_pipeline([make_hit()], show_sources=False)
    assert "**参考来源**" not in pipeline.answer("讲座")


def test_format_sources_falls_back_when_metadata_missing():
    text = format_sources([make_hit(title="", column="", date="", url="", source="xjy")])
    assert "xjy" in text
    assert "匹配度 0.87" in text


def test_warm_up_returns_size():
    pipeline, _, _ = make_pipeline([make_hit()])
    assert pipeline.warm_up() >= 1
