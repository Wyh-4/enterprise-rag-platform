"""文本清洗/分句/分词/指纹（迁移自 rag/text_utils.py）+ 结构感知切块（QUALITY.md §3）。"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import jieba

if TYPE_CHECKING:  # pragma: no cover
    from .parsers import ParsedBlock

# 中文 + 英文的句末标点
SENTENCE_ENDINGS = "。！？；!?;…"
# 零宽字符等不可见噪声
_INVISIBLE = "\ufeff\u200b\u200c\u200d\u2060"
# 仅保留中文、字母、数字（用于分词结果过滤）
_TOKEN_RE = re.compile(r"^[a-z0-9\u4e00-\u9fff]+$")
_WHITESPACE_RE = re.compile(r"[ \t\u3000]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")

# 常用中文停用词：查询与建库两侧同滤，避免「的/了」等虚词压过实义词
# （QUALITY 无命中率相关；索引与查询一致过滤，不改变公式语义）
_STOPWORDS = frozenset(
    "的 了 是 在 和 与 及 或 对 把 被 让 于 中 也 就 都 而 等 这 那 之 其 并 且 "
    "有 从 到 向 为 因 由 所 着 过 呢 吗 吧 啊 呀 哦 嘛 个 些 们 我 你 他 她 它 "
    "很 太 更 最 又 再 还 才 只 但 若 如 当 使 经 将 按 以 该 此 各 每 某 另 "
    "一 二 三 四 五 六 七 八 九 十 百 千 万 亿 条 款 章 节 项".split()
)


def normalize_text(text: str) -> str:
    """统一换行、去零宽字符、压缩空格与空行，但保留段落结构。"""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u3000", " ")
    text = "".join(ch for ch in text if ch not in _INVISIBLE)
    text = _WHITESPACE_RE.sub(" ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    return _MULTI_NEWLINE_RE.sub("\n\n", text).strip()


def split_sentences(text: str) -> list[str]:
    """按标点和换行切句，保留标点，过滤空句。"""
    normalized = normalize_text(text)
    sentences: list[str] = []
    for line in normalized.split("\n"):
        if not line:
            continue
        buffer = ""
        for ch in line:
            buffer += ch
            if ch in SENTENCE_ENDINGS:
                sentence = buffer.strip()
                if sentence:
                    sentences.append(sentence)
                buffer = ""
        tail = buffer.strip()
        if tail:
            sentences.append(tail)
    return sentences


def _hard_split(text: str, limit: int) -> list[str]:
    """把超长文本按 limit 硬切（优先在标点处断开）。"""
    if len(text) <= limit:
        return [text]
    pieces: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + limit, len(text))
        if end < len(text):
            window = text[start:end]
            for offset in range(len(window) - 1, max(len(window) // 2, 0) - 1, -1):
                if window[offset] in SENTENCE_ENDINGS + "，,、：:":
                    end = start + offset + 1
                    break
        piece = text[start:end].strip()
        if piece:
            pieces.append(piece)
        start = end
    return pieces


def tokenize(text: str) -> list[str]:
    """jieba 精确模式分词，仅保留中文/字母/数字并过滤停用词，统一小写。"""
    if not text:
        return []
    tokens: list[str] = []
    for word in jieba.lcut(text):
        word = word.strip().lower()
        if word and word not in _STOPWORDS and _TOKEN_RE.match(word):
            tokens.append(word)
    return tokens


def content_hash(text: str) -> str:
    """块内容指纹（SHA-256 十六进制），用于幂等入库。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# 结构感知切块（QUALITY.md §3.2）
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class ChunkDraft:
    text: str
    heading_path: list[str] = field(default_factory=list)
    page: int = 0
    position: str = ""
    is_heading: bool = False


def _units(text: str, chunk_size: int) -> list[str]:
    """段落优先 → 超长段落按句硬切（迁移自 chunk_text 的段落保留语义）。"""
    pieces: list[str] = []
    for paragraph in normalize_text(text).split("\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) <= chunk_size:
            pieces.append(paragraph)
        else:
            pieces.extend(_hard_split(paragraph, chunk_size))
    return pieces


def chunk_document(
    blocks: Iterator[ParsedBlock | ChunkDraft],
    chunk_size: int = 500,
    overlap: int = 75,
) -> Iterator[ChunkDraft]:
    """结构感知切块：

    - 标题路径（heading_path）变化即新块起点，跨标题不合并；
    - 块内按「段落优先 → 超长按句硬切」聚合至 chunk_size，块间保留 overlap；
    - 标题块自身独立产出（is_heading=True，文本不含子标题行）。
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size 必须为正整数")
    overlap = max(0, min(int(overlap), chunk_size // 2))

    current_text = ""
    current_meta: ChunkDraft | None = None

    def flush() -> ChunkDraft | None:
        nonlocal current_text, current_meta
        if current_text.strip() and current_meta is not None:
            draft = ChunkDraft(
                text=current_text,
                heading_path=current_meta.heading_path,
                page=current_meta.page,
                position=current_meta.position,
                is_heading=current_meta.is_heading,
            )
            current_text = ""
            current_meta = None
            return draft
        current_text = ""
        current_meta = None
        return None

    for block in blocks:
        text = (block.text or "").strip()
        if not text:
            continue
        is_heading = bool(getattr(block, "is_heading", False))
        heading_path = list(getattr(block, "heading_path", []) or [])
        page = int(getattr(block, "page", 0) or 0)
        position = str(getattr(block, "position", "") or "")

        if current_meta is not None and heading_path != current_meta.heading_path:
            flushed = flush()
            if flushed is not None:
                yield flushed

        meta = ChunkDraft(
            text="",
            heading_path=heading_path,
            page=page,
            position=position,
            is_heading=is_heading,
        )
        if is_heading:
            if current_text:
                flushed = flush()
                if flushed is not None:
                    yield flushed
            yield ChunkDraft(text=text, heading_path=heading_path, page=page,
                             position=position, is_heading=True)
            continue

        for piece in _units(text, chunk_size):
            if not piece:
                continue
            if not current_text:
                current_text, current_meta = piece, meta
                continue
            if len(current_text) + 1 + len(piece) <= chunk_size:
                current_text = f"{current_text}\n{piece}"
                continue
            flushed_text = current_text
            flushed = flush()
            if flushed is not None:
                yield flushed
            tail = flushed_text[-overlap:] if overlap else ""
            current_text = f"{tail}\n{piece}" if tail else piece
            current_meta = meta
            while len(current_text) > chunk_size:
                piece_out = current_text[:chunk_size]
                yield ChunkDraft(
                    text=piece_out,
                    heading_path=heading_path,
                    page=page,
                    position=position,
                )
                current_text = current_text[chunk_size - overlap:] if overlap else current_text[chunk_size:]
    flushed = flush()
    if flushed is not None:
        yield flushed


# 向后兼容旧测试的别名（迁移自 rag/text_utils.py）
def build_chunks(sentences: list[str], chunk_size: int = 400, overlap: int = 80) -> list[str]:
    """把句子贪心拼成定长块（旧接口，保留给单测对照）。"""
    if chunk_size <= 0:
        raise ValueError("chunk_size 必须为正整数")
    overlap = max(0, min(int(overlap), chunk_size // 2))
    pieces: list[str] = []
    for sentence in sentences:
        sentence = sentence.strip()
        if sentence:
            pieces.extend(_hard_split(sentence, chunk_size))
    chunks: list[str] = []
    current = ""
    for piece in pieces:
        if not current:
            current = piece
            continue
        if len(current) + len(piece) <= chunk_size:
            current += piece
            continue
        chunks.append(current)
        current = (current[-overlap:] if overlap else "") + piece
        while len(current) > chunk_size:
            chunks.append(current[:chunk_size])
            current = current[chunk_size - overlap:] if overlap else current[chunk_size:]
    if current.strip():
        chunks.append(current)
    return chunks


def split_and_chunk(text: str, chunk_size: int = 400, overlap: int = 80) -> list[str]:
    """一步完成「清洗 → 分句 → 分块」（旧接口保留）。"""
    return build_chunks(split_sentences(text), chunk_size=chunk_size, overlap=overlap)


def split_paragraphs(text: str) -> list[str]:
    """按换行切段落，丢弃空行（旧接口保留）。"""
    if not text:
        return []
    normalized = normalize_text(text)
    return [line.strip() for line in normalized.split("\n") if line.strip()]


def chunk_text(text: str, chunk_size: int = 600, overlap: int = 90) -> list[str]:
    """段落优先的切块（旧接口保留）。"""
    if chunk_size <= 0:
        raise ValueError("chunk_size 必须为正整数")
    overlap = max(0, min(int(overlap), chunk_size // 4))
    units: list[str] = []
    for paragraph in split_paragraphs(text):
        if len(paragraph) <= chunk_size:
            units.append(paragraph)
        else:
            units.extend(build_chunks(split_sentences(paragraph), chunk_size, 0))
    chunks: list[str] = []
    current = ""
    for unit in units:
        if not current:
            current = unit
            continue
        if len(current) + 1 + len(unit) <= chunk_size:
            current = f"{current}\n{unit}"
            continue
        chunks.append(current)
        tail = current[-overlap:] if overlap else ""
        current = f"{tail}\n{unit}" if tail else unit
        while len(current) > chunk_size:
            chunks.append(current[:chunk_size])
            current = current[chunk_size - overlap:] if overlap else current[chunk_size:]
    if current.strip():
        chunks.append(current)
    return [chunk for chunk in chunks if chunk.strip()]
