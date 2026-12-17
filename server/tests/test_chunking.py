"""文本处理与结构感知切块测试（迁移自旧 tests/test_text_utils.py + QUALITY §3）。"""

from __future__ import annotations

import pytest

from server.app.services.ingestion.chunking import (
    ChunkDraft,
    build_chunks,
    chunk_document,
    chunk_text,
    content_hash,
    normalize_text,
    split_and_chunk,
    split_paragraphs,
    split_sentences,
    tokenize,
)

# --------------------------------------------------------------------------- #
# 迁移的纯函数用例（断言不变）
# --------------------------------------------------------------------------- #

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


def test_split_paragraphs_drops_empty_lines():
    assert split_paragraphs("甲\n\n乙\n \n丙") == ["甲", "乙", "丙"]


def test_chunk_text_keeps_paragraph_boundaries():
    chunks = chunk_text("第一段内容。\n\n第二段内容。", chunk_size=100, overlap=10)
    assert len(chunks) == 1
    assert "\n" in chunks[0]


# --------------------------------------------------------------------------- #
# 结构感知切块（QUALITY §3.2）
# --------------------------------------------------------------------------- #

def _block(text, heading=None, page=0, position="para:1", is_heading=False):
    return ChunkDraft(text=text, heading_path=heading or [], page=page,
                      position=position, is_heading=is_heading)


def test_chunk_document_heading_starts_new_chunk():
    blocks = iter([
        _block("第一条 内容甲。", ["产品手册", "安装部署"]),
        _block("第二条 内容乙。", ["产品手册", "安装部署"]),
        _block("第三条 内容丙。", ["产品手册", "使用说明"]),
    ])
    chunks = list(chunk_document(blocks, chunk_size=500, overlap=0))
    assert len(chunks) == 2
    assert chunks[0].heading_path == ["产品手册", "安装部署"]
    assert chunks[1].heading_path == ["产品手册", "使用说明"]
    assert "第三条" in chunks[1].text


def test_chunk_document_heading_block_marked():
    blocks = iter([
        _block("安装部署", [], position="heading:1", is_heading=True),
        _block("第一条 需要四核 CPU。", ["安装部署"], position="para:2"),
    ])
    chunks = list(chunk_document(blocks, chunk_size=500, overlap=0))
    assert chunks[0].is_heading is True
    assert chunks[0].text == "安装部署"
    assert chunks[1].heading_path == ["安装部署"]


def test_chunk_document_respects_size_with_overlap():
    blocks = iter(
        _block(f"第{i}条 本条规定了系统的使用规范与注意事项。", [])
        for i in range(1, 21)
    )
    chunks = list(chunk_document(blocks, chunk_size=120, overlap=20))
    assert chunks
    assert all(len(chunk.text) <= 120 for chunk in chunks)


def test_chunk_document_splits_long_paragraph_by_sentence():
    long_text = "这是第一条没有标点的超长内容。" * 30
    blocks = iter([_block(long_text, [])])
    chunks = list(chunk_document(blocks, chunk_size=100, overlap=10))
    assert len(chunks) >= 3
    assert all(len(chunk.text) <= 100 for chunk in chunks)


def test_chunk_document_carries_page_and_position():
    blocks = iter([_block("内容甲", [], page=3, position="page:3")])
    chunks = list(chunk_document(blocks, chunk_size=100, overlap=0))
    assert chunks[0].page == 3
    assert chunks[0].position == "page:3"


def test_chunk_document_empty_input():
    assert list(chunk_document(iter([]), chunk_size=100, overlap=10)) == []


def test_chunk_document_rejects_invalid_size():
    with pytest.raises(ValueError):
        list(chunk_document(iter([_block("内容")]), chunk_size=0, overlap=0))


def test_chunk_document_no_heading_merges_across_blocks():
    blocks = iter([
        _block("第一条 内容甲。", []),
        _block("第二条 内容乙。", []),
    ])
    chunks = list(chunk_document(blocks, chunk_size=500, overlap=0))
    assert len(chunks) == 1
