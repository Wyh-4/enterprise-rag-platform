"""SparkIndex（BM25 + TF-IDF 稀疏索引）的单元测试。

不依赖数据库与网络：直接用小语料喂 token 流，验证打分、阈值、元数据过滤与落盘。
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from rag.index import SparseIndex
from rag.text_utils import tokenize


def rows(*docs, column="", date=""):
    """构造索引输入：每行 (row_id, tokens, column, date)。"""
    return [(index + 1, tokenize(text), column, date) for index, text in enumerate(docs)]


DOCS = (
    "学院举办人工智能前沿专题讲座",
    "通信与人工智能学院开展产教融合校企合作",
    "关于教师招聘的公告",
)


def build(**kwargs) -> SparseIndex:
    return SparseIndex.build(rows(*DOCS), min_df=1, max_features=1000, **kwargs)


def naive_bm25(corpus_tokens, query_tokens, k1=1.5, b=0.75):
    """独立实现的 BM25，用来校验稀疏矩阵版本的公式是否正确。"""
    n = len(corpus_tokens)
    avgdl = sum(len(doc) for doc in corpus_tokens) / n
    df = {}
    for doc in corpus_tokens:
        for term in set(doc):
            df[term] = df.get(term, 0) + 1
    scores = [0.0] * n
    for index, doc in enumerate(corpus_tokens):
        tf = {}
        for term in doc:
            tf[term] = tf.get(term, 0) + 1
        for term in query_tokens:
            if term not in tf or df.get(term, 0) == 0:
                continue
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            freq = tf[term]
            denom = freq + k1 * (1 - b + b * len(doc) / avgdl)
            scores[index] += idf * freq * (k1 + 1) / denom
    return scores


def test_build_reports_shape():
    index = build()
    assert index.n_rows == len(DOCS)
    assert index.n_terms > 0
    assert index.tf.nnz > 0


def test_bm25_matches_naive_implementation():
    corpus = [tokenize(doc) for doc in DOCS]
    index = build()
    query = tokenize("人工智能讲座")
    naive = naive_bm25(corpus, query)

    scores = []
    for row, tokens in enumerate(corpus):
        scores.append(0.0)
    bm25 = index.bm25_matrix()
    from scipy import sparse

    ids = [index._vocab[t] for t in query if t in index._vocab]
    query_vector = sparse.csr_matrix(
        (np.ones(len(ids), dtype=np.float32), (ids, np.zeros(len(ids), dtype=np.int32))),
        shape=(index.n_terms, 1),
    )
    scores = np.asarray((bm25 @ query_vector).todense()).ravel()
    assert np.allclose(scores, naive, atol=1e-4)


def test_search_returns_relevant_document_first():
    index = build()
    hits = index.search(tokenize("人工智能讲座"), top_k=3)
    assert hits
    assert hits[0].row == 0
    assert 0 < hits[0].score <= 1.0


def test_search_without_overlap_returns_empty():
    index = build()
    assert index.search(tokenize("今天天气如何")) == []


def test_search_respects_top_k():
    index = build()
    hits = index.search(tokenize("人工智能学院"), top_k=1)
    assert len(hits) == 1


def test_threshold_filters_weak_hits():
    index = build()
    loose = index.search(tokenize("人工智能 学院 招聘"), top_k=3, threshold=0.0)
    strict = index.search(tokenize("人工智能 学院 招聘"), top_k=3, threshold=0.99)
    assert len(strict) <= len(loose)
    assert len(strict) >= 1


def test_empty_tokens_and_unknown_terms():
    index = build()
    assert index.search([]) == []
    assert index.search(["完全不存在的词"]) == []


def test_metadata_mask_by_column_and_date():
    stream = [
        (1, tokenize("学院举办人工智能讲座"), "交院新闻", "2026-10-30"),
        (2, tokenize("学院发布人工智能招聘公告"), "通知公告", "2025-03-01"),
    ]
    index = SparseIndex.build(stream, min_df=1, max_features=100)
    assert index.column_names == ["交院新闻", "通知公告"]
    assert index.column_of(0) == "交院新闻"
    assert index.date_of(1) == "2025-03-01"

    hits = index.search(tokenize("人工智能"), top_k=2)
    assert {hit.row for hit in hits} == {0, 1}

    mask = index.mask_for(column="通知公告")
    hits = index.search(tokenize("人工智能"), top_k=2, mask=mask)
    assert [hit.row for hit in hits] == [1]

    mask = index.mask_for(date_from="2026-01-01")
    hits = index.search(tokenize("人工智能"), top_k=2, mask=mask)
    assert [hit.row for hit in hits] == [0]

    mask = index.mask_for(column="不存在的栏目")
    assert mask is not None and not mask.any()


def test_save_and_load_roundtrip(tmp_path):
    index = build()
    index.save(tmp_path / "idx")
    loaded = SparseIndex.load(tmp_path / "idx")

    assert loaded.n_rows == index.n_rows
    assert loaded.n_terms == index.n_terms
    assert loaded.terms == index.terms
    assert loaded.column_names == index.column_names
    assert np.allclose(loaded.row_ids, index.row_ids)

    original = index.search(tokenize("产教融合"), top_k=2)
    restored = loaded.search(tokenize("产教融合"), top_k=2)
    assert [hit.row for hit in original] == [hit.row for hit in restored]
    assert [round(hit.score, 6) for hit in original] == [round(hit.score, 6) for hit in restored]


def test_load_missing_index_raises(tmp_path):
    with pytest.raises(Exception, match="索引不存在"):
        SparseIndex.load(tmp_path / "missing")


def test_build_rejects_empty_stream():
    with pytest.raises(Exception, match="没有任何有效文本块"):
        SparseIndex.build([], min_df=1)


def test_min_df_prunes_rare_terms():
    stream = [
        (1, ["人工智能", "学院", "独家词甲"], "", ""),
        (2, ["人工智能", "学院", "独家词乙"], "", ""),
        (3, ["人工智能", "招聘"], "", ""),
    ]
    index = SparseIndex.build(stream, min_df=2, max_features=100)
    assert "独家词甲" not in index.terms
    assert "人工智能" in index.terms
