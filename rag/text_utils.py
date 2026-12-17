"""文本处理工具：清洗、分句、分块、中文分词、内容指纹。

与旧版 `分割词.py` 的区别：
1. 分句同时以换行和中文标点作为边界，标题（如「第二条（适用范围）」）不会
   被粘到上一句末尾；
2. 单句长度超过 chunk_size 时会被强制切开，保证每个块都不超长；
3. 提供 content_hash 用于数据库去重，重复运行不会重复入库。
"""

from __future__ import annotations

import hashlib
import re

import jieba

# 中文 + 英文的句末标点
SENTENCE_ENDINGS = "。！？；!?;…"
# 零宽字符等不可见噪声
_INVISIBLE = "\ufeff\u200b\u200c\u200d\u2060"
# 仅保留中文、字母、数字（用于分词结果过滤）
_TOKEN_RE = re.compile(r"^[a-z0-9\u4e00-\u9fff]+$")
_WHITESPACE_RE = re.compile(r"[ \t\u3000]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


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
            # 在窗口后半段找一个标点作为断点，读起来更自然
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


def build_chunks(
    sentences: list[str],
    chunk_size: int = 400,
    overlap: int = 80,
) -> list[str]:
    """把句子贪心拼成定长块，相邻块之间保留 overlap 个字符的重叠。"""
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
        # 极端情况（重叠 + 长句）仍超长时继续切分
        while len(current) > chunk_size:
            chunks.append(current[:chunk_size])
            current = current[chunk_size - overlap :] if overlap else current[chunk_size:]
    if current.strip():
        chunks.append(current)
    return chunks


def tokenize(text: str) -> list[str]:
    """jieba 精确模式分词，仅保留中文/字母/数字，统一小写。"""
    if not text:
        return []
    tokens: list[str] = []
    for word in jieba.lcut(text):
        word = word.strip().lower()
        if word and _TOKEN_RE.match(word):
            tokens.append(word)
    return tokens


def content_hash(text: str) -> str:
    """块内容指纹（SHA-256 十六进制），用于数据库唯一约束去重。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def split_and_chunk(
    text: str,
    chunk_size: int = 400,
    overlap: int = 80,
) -> list[str]:
    """一步完成「清洗 → 分句 → 分块」。"""
    return build_chunks(split_sentences(text), chunk_size=chunk_size, overlap=overlap)


def split_paragraphs(text: str) -> list[str]:
    """按换行切段落（语料里一段一行），丢弃空行。"""
    if not text:
        return []
    normalized = normalize_text(text)
    return [line.strip() for line in normalized.split("\n") if line.strip()]


def chunk_text(text: str, chunk_size: int = 600, overlap: int = 90) -> list[str]:
    """段落优先的切块：尽量保留整段，超长段落再按句子切，最后做窗口合并。

    与 `split_and_chunk` 的区别：保留段落边界（用换行分隔），更适合新闻/通知类
    语料——段落不会被压成一大坨，检索命中后读起来也更自然。
    """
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
            current = current[chunk_size - overlap :] if overlap else current[chunk_size:]
    if current.strip():
        chunks.append(current)
    return [chunk for chunk in chunks if chunk.strip()]


def load_user_dict(path) -> int:
    """加载 jieba 自定义词典（每行一个词，可选「词 词频 词性」），返回词条数。"""
    import logging
    from pathlib import Path

    dict_path = Path(path)
    if not dict_path.is_file():
        return 0
    try:
        jieba.load_userdict(str(dict_path))
        return sum(1 for line in dict_path.read_text(encoding="utf-8").splitlines() if line.strip())
    except Exception as exc:  # noqa: BLE001 - 词典格式问题不应阻断服务
        logging.getLogger(__name__).warning("加载自定义词典失败（%s）：%s", dict_path, exc)
        return 0
