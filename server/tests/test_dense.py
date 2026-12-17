"""稠密索引与嵌入适配器测试：float16 落盘、mmap 加载、分批余弦检索、NullEmbedder。"""

from __future__ import annotations

import numpy as np
import pytest

from server.app.services.indexing.dense import DenseIndex, DenseIndexError
from server.app.services.indexing.embedder import EmbeddingError, NullEmbedder


def _build(n: int = 100, dim: int = 16) -> DenseIndex:
    rng = np.random.default_rng(42)
    vectors = rng.standard_normal((n, dim)).astype(np.float32)
    # 归一化便于余弦断言
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    return DenseIndex.build(list(range(1, n + 1)), vectors, model="test-model")


def test_build_save_load_roundtrip(tmp_path):
    index = _build()
    assert index.vectors.dtype == np.float16
    index.save(tmp_path / "dense")
    loaded = DenseIndex.load(tmp_path / "dense")
    assert loaded.count == index.count
    assert loaded.dim == index.dim
    assert loaded.meta["dtype"] == "float16"
    assert (tmp_path / "dense" / "vectors.f16.npy").is_file()
    assert (tmp_path / "dense" / "ids.npy").is_file()


def test_search_cosine_topk():
    index = _build()
    # 用第一个向量作为查询 → 自身余弦≈1 且排第一
    query = index.vectors[0].astype(np.float32)
    hits = index.search(query, top_k=5, min_cosine=0.0)
    assert hits[0].chunk_id == 1
    assert abs(hits[0].score - 1.0) < 1e-3
    assert len(hits) == 5


def test_search_min_cosine_filters():
    index = _build()
    rng = np.random.default_rng(7)
    orthogonal = rng.standard_normal(16).astype(np.float32)
    orthogonal /= np.linalg.norm(orthogonal)
    hits = index.search(orthogonal, top_k=10, min_cosine=0.9)
    assert hits == []


def test_search_batches_over_4096():
    index = _build(n=9000, dim=16)
    query = index.vectors[0].astype(np.float32)
    hits = index.search(query, top_k=3, min_cosine=0.0)
    assert hits[0].chunk_id == 1


def test_build_mismatch_raises():
    with pytest.raises(DenseIndexError, match="不一致"):
        DenseIndex.build([1, 2], np.zeros((3, 8), dtype=np.float32))


def test_build_empty_raises():
    with pytest.raises(DenseIndexError):
        DenseIndex.build([], np.zeros((0, 8), dtype=np.float32))


def test_load_missing_raises(tmp_path):
    with pytest.raises(DenseIndexError):
        DenseIndex.load(tmp_path / "missing")


def test_null_embedder_raises_clear_error():
    with pytest.raises(EmbeddingError, match="嵌入服务未配置"):
        NullEmbedder().embed(["文本"])
    assert NullEmbedder().enabled is False
