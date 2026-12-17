"""纯函数单元测试：文本清洗、分句、分块、分词、指纹。

运行：pytest -q
这些测试不依赖数据库、不调用网络，可在任何环境执行。
"""

from __future__ import annotations

import pytest

from rag.text_utils import (
    build_chunks,
    content_hash,
    normalize_text,
    split_and_chunk,
    split_sentences,
    tokenize,
)


def test_normalize_text_unifies_newlines_and_removes_zero_width():
    raw = "第一段\r\n第二段\u200b　内容"
    assert normalize_text(raw) == "第一段\n第二段 内容"


def test_normalize_text_returns_empty_for_blank_input():
    assert normalize_text("") == ""
    assert normalize_text("   \n\t\n  ") == ""


def test_split_sentences_keeps_headings_separate():
    text = "第二条（适用范围）\n本市行政区域内适用本办法。外省不适用。"
    assert split_sentences(text) == [
        "第二条（适用范围）",
        "本市行政区域内适用本办法。",
        "外省不适用。",
    ]


def test_split_sentences_handles_empty_text():
    assert split_sentences("") == []


def test_build_chunks_respects_chunk_size():
    sentences = [f"第{i}条规定无人机不得进入禁飞区。" for i in range(20)]
    chunks = build_chunks(sentences, chunk_size=80, overlap=16)
    assert chunks, "应至少生成一个块"
    assert all(len(chunk) <= 80 for chunk in chunks)


def test_build_chunks_has_overlap():
    sentences = ["甲乙丙丁戊己庚辛壬癸"] * 40
    chunks = build_chunks(sentences, chunk_size=60, overlap=20)
    assert len(chunks) > 1
    # 相邻块之间存在重叠内容
    assert chunks[0][-20:] in chunks[1]


def test_build_chunks_hard_splits_long_sentence():
    long_sentence = "无" * 500 + "。"
    chunks = build_chunks([long_sentence], chunk_size=100, overlap=10)
    assert len(chunks) >= 5
    assert all(len(chunk) <= 100 for chunk in chunks)


def test_build_chunks_rejects_invalid_size():
    with pytest.raises(ValueError):
        build_chunks(["内容"], chunk_size=0)


def test_build_chunks_returns_empty_for_no_sentences():
    assert build_chunks([], chunk_size=100, overlap=20) == []
    assert build_chunks(["", "   "], chunk_size=100, overlap=20) == []


def test_split_and_chunk_pipeline_is_stable():
    text = "第一条 总则。无人机应当实名登记；违者处罚。" * 10
    first = split_and_chunk(text, chunk_size=60, overlap=10)
    second = split_and_chunk(text, chunk_size=60, overlap=10)
    assert first == second
    assert all(len(chunk) <= 60 for chunk in first)


def test_tokenize_filters_punctuation_and_lowercases():
    tokens = tokenize("无人机 DJI Matrice 300，禁飞区！")
    assert "无人机" in tokens
    assert "dji" in tokens
    assert "300" in tokens
    assert all(token.strip() for token in tokens)
    assert not any(token in {"，", "！", " "} for token in tokens)


def test_tokenize_returns_empty_for_blank():
    assert tokenize("") == []
    assert tokenize("，。！") == []


def test_content_hash_is_stable_and_sensitive():
    assert content_hash("无人机") == content_hash("无人机")
    assert content_hash("无人机") != content_hash("无人机 ")
    assert len(content_hash("无人机")) == 64
