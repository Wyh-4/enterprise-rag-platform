"""稀疏检索索引：BM25 与 TF-IDF 共用一个词频矩阵，支持落盘与快速加载。

为什么不用 `rank_bm25` / `sklearn.TfidfVectorizer`：
    当前语料 2.3 万篇文档、约 3,180 万字，切块后 9 万量级、词次 2,000 万量级。
    - `rank_bm25` 会把每个块的 Counter 全部常驻内存（GB 级），启动即抖；
    - `TfidfVectorizer` 还要再分词一遍（分钟级），且与 BM25 各建一套结构。
    这里只保留「词表 + CSR 词频矩阵」，落盘后启动直接读；BM25 与 TF-IDF 都由同一
    个矩阵按公式变换得到，一次矩阵乘即可打分。

BM25（Lucene/Okapi 常用形式）::

    idf(t)   = ln(1 + (N - df(t) + 0.5) / (df(t) + 0.5))
    score(q) = Σ_t idf(t) · tf(t,d)·(k1+1) / (tf(t,d) + k1·(1-b+b·|d|/avgdl))

TF-IDF（平滑 idf + sublinear tf + L2 归一化）::

    idf(t)   = ln((1+N)/(1+df(t))) + 1
    w(t,d)   = (1 + ln tf(t,d)) · idf(t)，再按行做 L2 归一化
"""

from __future__ import annotations

import json
import logging
import time
from collections import Counter
from dataclasses import dataclass
from array import array
from pathlib import Path
from typing import Callable, Iterable, Sequence

import numpy as np
from scipy import sparse

logger = logging.getLogger(__name__)

INDEX_VERSION = 1
_VOCAB_FILE = "vocab.txt"
_MATRIX_FILE = "matrix.npz"
_META_FILE = "meta.json"

# 索引输入：每行 (数据库行 id, 分词结果, 栏目, 发布日期)
IndexRow = tuple[int, Sequence[str], str, str]


@dataclass(frozen=True)
class ScoredRow:
    """一条打分结果（row 是索引内部行号）。"""

    row: int
    score: float
    bm25: float
    tfidf: float


class IndexError_(RuntimeError):
    """索引构建/加载失败。"""


def _date_to_int(value: str) -> int:
    """'YYYY-MM-DD' → 20261030；空或非法为 0。"""
    digits = (value or "").replace("-", "")
    return int(digits) if len(digits) == 8 and digits.isdigit() else 0


class SparseIndex:
    """BM25 + TF-IDF 混合检索索引。"""

    def __init__(
        self,
        terms: list[str],
        tf: sparse.csr_matrix,
        doc_len: np.ndarray,
        df: np.ndarray,
        row_ids: np.ndarray,
        columns: np.ndarray,
        dates: np.ndarray,
        column_names: list[str],
        params: dict,
    ) -> None:
        self.terms = terms
        self.tf = tf
        self.doc_len = doc_len.astype(np.float32, copy=False)
        self.df = df.astype(np.float32, copy=False)
        self.row_ids = row_ids.astype(np.int64, copy=False)
        self.columns = columns.astype(np.int32, copy=False)
        self.dates = dates.astype(np.int32, copy=False)
        self.column_names = column_names
        self.params = dict(params)
        self._vocab = {term: index for index, term in enumerate(terms)}
        self._bm25_matrix: sparse.csr_matrix | None = None
        self._tfidf_matrix: sparse.csr_matrix | None = None
        self._bm25_idf: np.ndarray | None = None
        self._tfidf_idf: np.ndarray | None = None

    # ------------------------------------------------------------------ #
    @property
    def n_rows(self) -> int:
        return int(self.tf.shape[0])

    @property
    def n_terms(self) -> int:
        return int(self.tf.shape[1])

    @property
    def avgdl(self) -> float:
        if self.n_rows == 0:
            return 0.0
        value = float(self.doc_len.mean())
        return value if value > 0 else 1.0

    def column_of(self, row: int) -> str:
        index = int(self.columns[row])
        return self.column_names[index] if 0 <= index < len(self.column_names) else ""

    def date_of(self, row: int) -> str:
        value = int(self.dates[row])
        if value <= 0:
            return ""
        text = str(value)
        return f"{text[:4]}-{text[4:6]}-{text[6:8]}"

    # ------------------------------------------------------------------ #
    # 构建
    # ------------------------------------------------------------------ #
    @classmethod
    def build(
        cls,
        rows: Iterable[IndexRow],
        min_df: int = 2,
        max_features: int = 400_000,
        k1: float = 1.5,
        b: float = 0.75,
        progress: Callable[[int], None] | None = None,
        progress_every: int = 5000,
    ) -> "SparseIndex":
        """单遍扫描构建索引：内存里只保留词表与三个整型数组。"""
        started = time.time()
        vocab: dict[str, int] = {}
        df_counts = array("i")
        indptr = array("q", [0])
        indices = array("i")
        data = array("i")
        doc_len = array("i")
        row_ids = array("q")
        columns = array("i")
        dates = array("i")
        column_vocab: dict[str, int] = {}
        n_rows = 0
        skipped_empty = 0

        for row_id, tokens, column, date in rows:
            if not tokens:
                skipped_empty += 1
                continue
            counts = Counter(tokens)
            pairs: list[tuple[int, int]] = []
            for term, count in counts.items():
                term_id = vocab.get(term)
                if term_id is None:
                    term_id = len(vocab)
                    vocab[term] = term_id
                    df_counts.append(0)
                pairs.append((term_id, count))
            pairs.sort()  # 行内按词 id 升序，CSR 要求
            for term_id, count in pairs:
                df_counts[term_id] += 1
                indices.append(term_id)
                data.append(count)
            indptr.append(len(indices))
            doc_len.append(sum(counts.values()))
            row_ids.append(row_id)
            columns.append(_column_id(column_vocab, column))
            dates.append(_date_to_int(date))
            n_rows += 1
            if progress is not None and n_rows % progress_every == 0:
                progress(n_rows)

        if n_rows == 0:
            raise IndexError_("没有任何有效文本块，无法建立索引")

        df_np = np.frombuffer(df_counts, dtype=np.int32).copy()
        indices_np = np.frombuffer(indices, dtype=np.int32).copy()
        data_np = np.frombuffer(data, dtype=np.int32).copy()
        indptr_np = np.frombuffer(indptr, dtype=np.int64).copy()
        doc_len_np = np.frombuffer(doc_len, dtype=np.int32).copy()
        row_ids_np = np.frombuffer(row_ids, dtype=np.int64).copy()
        columns_np = np.frombuffer(columns, dtype=np.int32).copy()
        dates_np = np.frombuffer(dates, dtype=np.int32).copy()

        # 稀疏词过滤：低频词去掉；仍超出上限时按文档频率取前 N
        keep_terms = np.flatnonzero(df_np >= max(1, min_df))
        if keep_terms.size == 0:
            keep_terms = np.flatnonzero(df_np > 0)
        if keep_terms.size > max_features:
            order = np.argsort(df_np[keep_terms])[::-1][:max_features]
            keep_terms = np.sort(keep_terms[order])

        remap = np.full(df_np.size, -1, dtype=np.int32)
        remap[keep_terms] = np.arange(keep_terms.size, dtype=np.int32)
        remapped = remap[indices_np]
        keep_mask = remapped >= 0
        new_indices = remapped[keep_mask]
        new_data = data_np[keep_mask]

        if keep_mask.all():
            new_indptr = indptr_np
        else:
            row_of_entry = np.repeat(np.arange(n_rows, dtype=np.int32), np.diff(indptr_np))
            kept_counts = np.bincount(row_of_entry[keep_mask], minlength=n_rows)
            new_indptr = np.zeros(n_rows + 1, dtype=np.int64)
            np.cumsum(kept_counts, out=new_indptr[1:])

        tf = sparse.csr_matrix(
            (new_data.astype(np.float32), new_indices.astype(np.int32), new_indptr),
            shape=(n_rows, int(keep_terms.size)),
        )

        terms: list[str] = [""] * len(vocab)
        for term, term_id in vocab.items():
            terms[term_id] = term
        kept_terms = [terms[int(i)] for i in keep_terms]
        del terms, vocab

        index = cls(
            terms=kept_terms,
            tf=tf,
            doc_len=doc_len_np.astype(np.float32),
            df=df_np[keep_terms].astype(np.float32),
            row_ids=row_ids_np,
            columns=columns_np,
            dates=dates_np,
            column_names=[name for name, _ in sorted(column_vocab.items(), key=lambda kv: kv[1])],
            params={
                "version": INDEX_VERSION,
                "min_df": int(min_df),
                "max_features": int(max_features),
                "k1": float(k1),
                "b": float(b),
                "n_rows": n_rows,
                "n_terms": int(keep_terms.size),
                "skipped_empty": skipped_empty,
                "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "build_seconds": round(time.time() - started, 1),
            },
        )
        logger.info(
            "索引构建完成：%d 块 / %d 词（nnz=%d，用时 %.1fs）",
            index.n_rows,
            index.n_terms,
            tf.nnz,
            time.time() - started,
        )
        return index

    # ------------------------------------------------------------------ #
    # 持久化
    # ------------------------------------------------------------------ #
    def save(self, directory: str | Path) -> Path:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / _VOCAB_FILE).write_text("\n".join(self.terms), encoding="utf-8")
        np.savez(
            directory / _MATRIX_FILE,
            indptr=self.tf.indptr.astype(np.int64),
            indices=self.tf.indices.astype(np.int32),
            data=self.tf.data.astype(np.float32),
            doc_len=self.doc_len,
            df=self.df,
            row_ids=self.row_ids,
            columns=self.columns,
            dates=self.dates,
        )
        meta = dict(self.params)
        meta.update(
            {
                "version": INDEX_VERSION,
                "n_rows": self.n_rows,
                "n_terms": self.n_terms,
                "column_names": self.column_names,
            }
        )
        (directory / _META_FILE).write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        logger.info("索引已保存到 %s（%.1f MB）", directory, _dir_size_mb(directory))
        return directory

    @classmethod
    def load(cls, directory: str | Path) -> "SparseIndex":
        directory = Path(directory)
        meta_path = directory / _META_FILE
        if not meta_path.is_file():
            raise IndexError_(f"索引不存在：{directory}，请先执行 python scripts/build_index.py")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if int(meta.get("version", 0)) != INDEX_VERSION:
            raise IndexError_(
                f"索引版本不匹配（文件 {meta.get('version')}，程序 {INDEX_VERSION}），请重建索引"
            )
        terms = (directory / _VOCAB_FILE).read_text(encoding="utf-8").splitlines()
        with np.load(directory / _MATRIX_FILE) as arrays:
            tf = sparse.csr_matrix(
                (arrays["data"], arrays["indices"], arrays["indptr"]),
                shape=(len(arrays["row_ids"]), len(terms)),
            )
            index = cls(
                terms=terms,
                tf=tf,
                doc_len=arrays["doc_len"],
                df=arrays["df"],
                row_ids=arrays["row_ids"],
                columns=arrays["columns"],
                dates=arrays["dates"],
                column_names=list(meta.get("column_names", [])),
                params=meta,
            )
        logger.info(
            "索引加载完成：%d 块 / %d 词（构建于 %s）",
            index.n_rows,
            index.n_terms,
            meta.get("built_at", "未知"),
        )
        return index

    @staticmethod
    def exists(directory: str | Path) -> bool:
        directory = Path(directory)
        return (directory / _META_FILE).is_file() and (directory / _MATRIX_FILE).is_file()

    # ------------------------------------------------------------------ #
    # 打分
    # ------------------------------------------------------------------ #
    def _bm25_idf_array(self) -> np.ndarray:
        if self._bm25_idf is None:
            n = max(self.n_rows, 1)
            self._bm25_idf = np.log(1.0 + (n - self.df + 0.5) / (self.df + 0.5)).astype(np.float32)
        return self._bm25_idf

    def _tfidf_idf_array(self) -> np.ndarray:
        if self._tfidf_idf is None:
            n = max(self.n_rows, 1)
            self._tfidf_idf = (np.log((1.0 + n) / (1.0 + self.df)) + 1.0).astype(np.float32)
        return self._tfidf_idf

    def bm25_matrix(self) -> sparse.csr_matrix:
        """按 BM25 公式变换过的词频矩阵（首次调用时计算并缓存）。"""
        if self._bm25_matrix is None:
            k1 = float(self.params.get("k1", 1.5))
            b = float(self.params.get("b", 0.75))
            avgdl = self.avgdl
            data = self.tf.data.astype(np.float32, copy=True)
            row_of = np.repeat(np.arange(self.n_rows, dtype=np.int32), np.diff(self.tf.indptr))
            denominator = data + k1 * (1.0 - b + b * self.doc_len[row_of] / avgdl)
            np.divide(data * (k1 + 1.0), denominator, out=data)
            data *= self._bm25_idf_array()[self.tf.indices]
            self._bm25_matrix = sparse.csr_matrix(
                (data, self.tf.indices, self.tf.indptr), shape=self.tf.shape
            )
            del row_of
        return self._bm25_matrix

    def tfidf_matrix(self) -> sparse.csr_matrix:
        """按 TF-IDF（sublinear tf + L2 归一化）变换过的矩阵。"""
        if self._tfidf_matrix is None:
            data = self.tf.data.astype(np.float32, copy=True)
            np.log(data, out=data)
            data += 1.0
            data *= self._tfidf_idf_array()[self.tf.indices]
            row_of = np.repeat(np.arange(self.n_rows, dtype=np.int32), np.diff(self.tf.indptr))
            squares = data * data
            norms = np.sqrt(np.bincount(row_of, weights=squares, minlength=self.n_rows))
            norms[norms == 0] = 1.0
            data /= norms[row_of].astype(np.float32)
            self._tfidf_matrix = sparse.csr_matrix(
                (data, self.tf.indices, self.tf.indptr), shape=self.tf.shape
            )
            del row_of, squares
        return self._tfidf_matrix

    # ------------------------------------------------------------------ #
    def query_vector(self, tokens: Sequence[str]) -> tuple[np.ndarray, np.ndarray] | None:
        """把查询词转成 (词 id, 词频)，全部未登录时返回 None。"""
        counts = Counter(token for token in tokens if token in self._vocab)
        if not counts:
            return None
        ids = np.fromiter((self._vocab[t] for t in counts), dtype=np.int32, count=len(counts))
        freqs = np.fromiter(counts.values(), dtype=np.float32, count=len(counts))
        return ids, freqs

    def search(
        self,
        tokens: Sequence[str],
        top_k: int = 4,
        threshold: float = 0.35,
        alpha: float = 0.6,
        mask: np.ndarray | None = None,
    ) -> list[ScoredRow]:
        """混合检索。threshold 是「相对最高分」的比例阈值，0 表示不过滤。"""
        if not tokens or self.n_rows == 0:
            return []
        query = self.query_vector(tokens)
        if query is None:
            return []
        ids, freqs = query

        column = np.zeros(ids.size, dtype=np.int32)
        ones = np.ones(ids.size, dtype=np.float32)
        bm25_query = sparse.csr_matrix((ones, (ids, column)), shape=(self.n_terms, 1))
        bm25_scores = np.asarray((self.bm25_matrix() @ bm25_query).todense()).ravel()

        weights = (1.0 + np.log(freqs)) * self._tfidf_idf_array()[ids]
        norm = float(np.linalg.norm(weights))
        if norm > 0:
            weights = weights / norm
        tfidf_query = sparse.csr_matrix(
            (weights.astype(np.float32), (ids, column)), shape=(self.n_terms, 1)
        )
        tfidf_scores = np.asarray((self.tfidf_matrix() @ tfidf_query).todense()).ravel()

        bm25_peak = float(bm25_scores.max()) if bm25_scores.size else 0.0
        if bm25_peak > 0:
            bm25_scores = bm25_scores / bm25_peak

        combined = max(0.0, min(alpha, 1.0)) * bm25_scores + (1.0 - max(0.0, min(alpha, 1.0))) * tfidf_scores
        if mask is not None:
            combined = np.where(mask, combined, -1.0)

        best = float(combined.max()) if combined.size else 0.0
        if best <= 0:
            return []
        cut_off = best * max(0.0, min(threshold, 1.0))
        candidate = np.flatnonzero(combined >= cut_off)
        if candidate.size == 0:
            return []
        candidate = candidate[np.argsort(combined[candidate])[::-1][: max(1, top_k)]]
        return [
            ScoredRow(
                row=int(row),
                score=float(combined[row]),
                bm25=float(bm25_scores[row]),
                tfidf=float(tfidf_scores[row]),
            )
            for row in candidate
        ]

    def mask_for(
        self,
        column: str = "",
        date_from: str = "",
        date_to: str = "",
    ) -> np.ndarray | None:
        """按栏目/日期构造布尔掩码；无筛选条件时返回 None。"""
        if not column and not date_from and not date_to:
            return None
        mask = np.ones(self.n_rows, dtype=bool)
        if column:
            try:
                column_id = self.column_names.index(column)
            except ValueError:
                return np.zeros(self.n_rows, dtype=bool)
            mask &= self.columns == column_id
        start = _date_to_int(date_from)
        end = _date_to_int(date_to)
        if start:
            mask &= self.dates >= start
        if end:
            mask &= self.dates <= end
        return mask


def _column_id(column_vocab: dict[str, int], column: str) -> int:
    name = column or "(未标注)"
    existing = column_vocab.get(name)
    if existing is None:
        existing = len(column_vocab)
        column_vocab[name] = existing
    return existing


def _dir_size_mb(directory: Path) -> float:
    total = 0
    for path in directory.glob("*"):
        if path.is_file():
            total += path.stat().st_size
    return total / 1024 / 1024
