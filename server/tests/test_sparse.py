"""稀疏索引单元测试（迁移自旧 tests/test_index.py，公式一致性用例保留）。

全部使用通用企业场景文本（无历史机构残留）；另覆盖 v2 改造点：
mmap 加载、按查询取列打分与朴素 BM25 一致性、TF-IDF 行范数语义、版本校验。
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy import sparse

from server.app.services.indexing.sparse import INDEX_VERSION, SparseIndex
from server.app.services.ingestion.chunking import tokenize


def rows(*docs, column="", date=""):
    """构造索引输入：每行 (chunk_id, tokens, doc_label, date)。"""
    return [(index + 1, tokenize(text), column, date) for index, text in enumerate(docs)]


DOCS = (
    "公司举办人工智能前沿技术分享会",
    "研发中心开展产教融合创新合作项目",
    "关于产品经理招聘的公告",
)


def build(**kwargs) -> SparseIndex:
    return SparseIndex.build(rows(*DOCS), min_df=1, max_features=1000, **kwargs)


def naive_bm25(docs_tokens, query_tokens, k1=1.5, b=0.75):
    """独立实现的 BM25，用来校验稀疏矩阵版本的公式是否正确。"""
    n = len(docs_tokens)
    avgdl = sum(len(doc) for doc in docs_tokens) / n
    df = {}
    for doc in docs_tokens:
        for term in set(doc):
            df[term] = df.get(term, 0) + 1
    scores = [0.0] * n
    for index, doc in enumerate(docs_tokens):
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


def bm25_scores_of(index: SparseIndex, query_tokens: list[str]) -> np.ndarray:
    """按查询取列的内部打分路径（原始 BM25 分，未做峰值归一化）。"""
    query = index.query_vector(query_tokens)
    assert query is not None
    ids, freqs = query
    k1 = float(index.params.get("k1", 1.5))
    b = float(index.params.get("b", 0.75))
    avgdl = index.avgdl
    sub = index.tf[:, ids].tocsr()
    row_of = np.repeat(np.arange(sub.shape[0], dtype=np.int32), np.diff(sub.indptr))
    data = sub.data.astype(np.float32, copy=True)
    denom = data + k1 * (1.0 - b + b * index.doc_len[row_of] / avgdl)
    np.divide(data * (k1 + 1.0), denom, out=data)
    data *= index._bm25_idf_array()[sub.indices]
    partial = sparse.csr_matrix((data, sub.indices, sub.indptr), shape=sub.shape)
    return np.asarray(partial.sum(axis=1)).ravel()


def test_build_reports_shape():
    index = build()
    assert index.n_rows == len(DOCS)
    assert index.n_terms > 0
    assert index.tf.nnz > 0


def test_bm25_matches_naive_implementation():
    docs_tokens = [tokenize(doc) for doc in DOCS]
    index = build()
    query = tokenize("人工智能技术分享")
    naive = naive_bm25(docs_tokens, query)
    scores = bm25_scores_of(index, query)
    assert np.allclose(scores, naive, atol=1e-4)


def test_bm25_column_scoring_equals_full_matrix():
    """v2 按查询取列打分必须与旧全矩阵路径同语义（公式一致性）。"""
    index = build()
    query = tokenize("人工智能合作招聘")

    # 旧路径：物化全矩阵
    k1 = 1.5
    b = 0.75
    n = index.n_rows
    avgdl = index.avgdl
    data = index.tf.data.astype(np.float32, copy=True)
    row_of = np.repeat(np.arange(n, dtype=np.int32), np.diff(index.tf.indptr))
    denom = data + k1 * (1.0 - b + b * index.doc_len[row_of] / avgdl)
    np.divide(data * (k1 + 1.0), denom, out=data)
    data *= index._bm25_idf_array()[index.tf.indices]
    full = sparse.csr_matrix((data, index.tf.indices, index.tf.indptr), shape=index.tf.shape)
    ids = np.asarray([index._vocab[t] for t in query if t in index._vocab], dtype=np.int32)
    qvec = sparse.csr_matrix(
        (np.ones(len(ids), dtype=np.float32), (ids, np.zeros(len(ids), dtype=np.int32))),
        shape=(index.n_terms, 1),
    )
    full_scores = np.asarray((full @ qvec).todense()).ravel()

    column_scores = bm25_scores_of(index, query)
    assert np.allclose(column_scores, full_scores, atol=1e-5)


def test_tfidf_row_norm_semantics_preserved():
    """TF-IDF 行 L2 范数在构建期预计算，查询分数与全行归一化语义一致。"""
    index = build()
    query = tokenize("产品经理招聘公告")
    query_vec = index.query_vector(query)
    assert query_vec is not None
    ids, freqs = query_vec
    q_weights = (1.0 + np.log(freqs)) * index._tfidf_idf_array()[ids]
    q_weights = q_weights / np.linalg.norm(q_weights)

    # 全行精确计算（对照）
    data = index.tf.data.astype(np.float32, copy=True)
    np.log(data, out=data)
    data += 1.0
    data *= index._tfidf_idf_array()[index.tf.indices]
    row_of = np.repeat(np.arange(index.n_rows, dtype=np.int32), np.diff(index.tf.indptr))
    squares = data * data
    norms = np.sqrt(np.bincount(row_of, weights=squares, minlength=index.n_rows))
    norms[norms == 0] = 1.0
    data /= norms[row_of]
    full = sparse.csr_matrix((data, index.tf.indices, index.tf.indptr), shape=index.tf.shape)
    qvec = sparse.csr_matrix(
        (q_weights.astype(np.float32), (ids, np.zeros(len(ids), dtype=np.int32))),
        shape=(index.n_terms, 1),
    )
    expected = np.asarray((full @ qvec).todense()).ravel()

    # 查询路径：子矩阵点积 / 预计算范数
    sub = index.tf[:, ids].tocsr()
    d2 = sub.data.astype(np.float32, copy=True)
    np.log(d2, out=d2)
    d2 += 1.0
    d2 *= index._tfidf_idf_array()[sub.indices]
    partial = sparse.csr_matrix((d2, sub.indices, sub.indptr), shape=sub.shape)
    actual = np.asarray(partial @ q_weights.astype(np.float32)).ravel()
    actual = actual / np.where(index.tfidf_norm > 0, index.tfidf_norm, 1.0)
    assert np.allclose(actual, expected, atol=1e-5)


def test_search_returns_relevant_document_first():
    index = build()
    hits = index.search(tokenize("人工智能技术分享"), top_k=3)
    assert hits
    assert hits[0].row == 0
    assert 0 < hits[0].score <= 1.0


def test_search_without_overlap_returns_empty():
    index = build()
    assert index.search(tokenize("今天天气如何")) == []


def test_search_respects_top_k():
    index = build()
    hits = index.search(tokenize("人工智能公司"), top_k=1)
    assert len(hits) == 1


def test_threshold_filters_weak_hits():
    index = build()
    loose = index.search(tokenize("人工智能 公司 招聘"), top_k=3, threshold=0.0)
    strict = index.search(tokenize("人工智能 公司 招聘"), top_k=3, threshold=0.99)
    assert len(strict) <= len(loose)
    assert len(strict) >= 1


def test_empty_tokens_and_unknown_terms():
    index = build()
    assert index.search([]) == []
    assert index.search(["完全不存在的词"]) == []


def test_metadata_mask_by_label_and_date():
    stream = [
        (1, tokenize("公司举办人工智能分享会"), "新闻中心", "2026-10-30"),
        (2, tokenize("公司发布人工智能招聘公告"), "通知公告", "2025-03-01"),
    ]
    index = SparseIndex.build(stream, min_df=1, max_features=100)
    assert index.column_names == ["新闻中心", "通知公告"]
    assert index.column_of(0) == "新闻中心"
    assert index.date_of(1) == "2025-03-01"

    hits = index.search(tokenize("人工智能"), top_k=2)
    assert {hit.row for hit in hits} == {0, 1}

    mask = index.mask_for(doc_label="通知公告")
    hits = index.search(tokenize("人工智能"), top_k=2, mask=mask)
    assert [hit.row for hit in hits] == [1]

    mask = index.mask_for(date_from="2026-01-01")
    hits = index.search(tokenize("人工智能"), top_k=2, mask=mask)
    assert [hit.row for hit in hits] == [0]

    mask = index.mask_for(doc_label="不存在的栏目")
    assert mask is not None and not mask.any()


def test_mask_for_doc_ids():
    stream = [
        (101, tokenize("公司举办人工智能分享会"), "", ""),
        (102, tokenize("公司发布人工智能招聘公告"), "", ""),
    ]
    index = SparseIndex.build(stream, min_df=1, max_features=100)
    mask = index.mask_for(doc_ids=[101])
    hits = index.search(tokenize("人工智能"), top_k=2, mask=mask)
    assert [int(index.row_ids[hit.row]) for hit in hits] == [101]


def test_save_and_load_roundtrip(tmp_path):
    index = build()
    index.save(tmp_path / "idx", kb_id=7)
    loaded = SparseIndex.load(tmp_path / "idx")

    assert loaded.n_rows == index.n_rows
    assert loaded.n_terms == index.n_terms
    assert loaded.terms == index.terms
    assert loaded.column_names == index.column_names
    assert np.allclose(loaded.row_ids, index.row_ids)
    assert loaded.params.get("kb_id") == 7

    original = index.search(tokenize("创新合作"), top_k=2)
    restored = loaded.search(tokenize("创新合作"), top_k=2)
    assert [hit.row for hit in original] == [hit.row for hit in restored]
    assert [round(hit.score, 6) for hit in original] == [round(hit.score, 6) for hit in restored]


def test_save_and_load_mmap_mode(tmp_path):
    index = build()
    index.save(tmp_path / "idx")
    loaded = SparseIndex.load(tmp_path / "idx", mmap=True)
    assert isinstance(loaded.tf.data.base, np.memmap) or loaded.tf.data.base is not None
    hits = loaded.search(tokenize("人工智能"), top_k=2)
    assert hits
    loaded.close()


def test_load_version_mismatch_raises(tmp_path):
    import json

    index = build()
    index.save(tmp_path / "idx")
    meta_path = tmp_path / "idx" / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["version"] = INDEX_VERSION - 1
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(Exception, match="版本不匹配"):
        SparseIndex.load(tmp_path / "idx")


def test_load_missing_index_raises(tmp_path):
    with pytest.raises(Exception, match="索引不存在"):
        SparseIndex.load(tmp_path / "missing")


def test_build_rejects_empty_stream():
    with pytest.raises(Exception, match="没有任何有效文本块"):
        SparseIndex.build([], min_df=1)


def test_min_df_prunes_rare_terms_on_larger_dataset():
    """n_rows≥6 时 min_df 生效：df=1 的独有词被剪。"""
    stream = [
        (1, ["人工智能", "公司", "独家词甲"], "", ""),
        (2, ["人工智能", "公司", "独家词乙"], "", ""),
        (3, ["人工智能", "招聘"], "", ""),
        (4, ["人工智能", "管理"], "", ""),
        (5, ["人工智能", "培训"], "", ""),
        (6, ["人工智能", "销售"], "", ""),
        (7, ["人工智能", "客服"], "", ""),
    ]
    index = SparseIndex.build(stream, min_df=2, max_features=100)
    assert "独家词甲" not in index.terms
    assert "人工智能" in index.terms


def test_min_df_adaptive_for_tiny_dataset():
    """微型知识库自适应：min_df 不超过 n_rows//3，单次关键词不被全剪。"""
    stream = [
        (1, ["人工智能", "公司", "独家词甲"], "", ""),
        (2, ["人工智能", "公司"], "", ""),
    ]
    index = SparseIndex.build(stream, min_df=2, max_features=100)
    assert "独家词甲" in index.terms
    hits = index.search(["独家词甲"], top_k=2)
    assert hits and int(index.row_ids[hits[0].row]) == 1
