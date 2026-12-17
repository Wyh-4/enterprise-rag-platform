"""xjy 站点语料解析。

语料文件（xjy_corpus.txt，约 76 MB）是多篇网页的拼接，单篇格式：

    ================================================================================
    标题：通信与人工智能学院成功举办人工智能前沿专题讲座
    站点：学校主站（www.xjy.edu.cn）
    栏目：交院新闻 / 院部动态
    日期：2026-10-30
    来源：通信与人工智能学院
    链接：https://www.xjy.edu.cn/jyxw/ybdt/2116094198424862721.html
    --------------------------------------------------------------------------------
    正文第一段……
    正文第二段……

实测 23,304 篇：标题/站点/链接齐全，日期缺失 1,229 篇，来源缺失 19 篇，
因此解析器对每个字段都做容错，缺字段只留空，不丢文档。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .text_utils import chunk_text

logger = logging.getLogger(__name__)

# 文档分隔线：一整行至少 20 个 '='
_BLOCK_SEP = re.compile(r"^={20,}\s*$")
# 头部与正文的分隔线：一整行至少 20 个 '-'
_BODY_SEP = re.compile(r"^-{20,}\s*$")
# 头部 "键：值"（中英文冒号都接受，键最长 12 字符）
_HEADER_RE = re.compile(r"^([^：:]{1,12})[：:]\s*(.*)$")
_DATE_RE = re.compile(r"(\d{4})\D{1,2}(\d{1,2})\D{1,2}(\d{1,2})")

_SITE_DOMAIN_RE = re.compile(r"([a-z0-9-]+(?:\.[a-z0-9-]+)+)", re.IGNORECASE)

MIN_BODY_CHARS = 30


@dataclass(frozen=True)
class Document:
    """一篇网页文档。"""

    doc_id: int
    title: str
    site: str
    column: str
    publish_date: str  # YYYY-MM-DD，缺失为空串
    origin: str
    url: str
    body: str

    @property
    def source_label(self) -> str:
        """来源展示名，优先栏目，其次站点域名。"""
        if self.column:
            return self.column
        domain = _SITE_DOMAIN_RE.search(self.site or "")
        return domain.group(1) if domain else "xjy"

    def header_line(self) -> str:
        parts = [f"《{self.title}》"]
        if self.column:
            parts.append(f"栏目：{self.column}")
        if self.publish_date:
            parts.append(f"日期：{self.publish_date}")
        return "，".join(parts)


@dataclass(frozen=True)
class DocumentChunk:
    """文档切分后的一个文本块。"""

    document: Document
    chunk_index: int
    content: str


def parse_publish_date(raw: str) -> str:
    """把各种写法归一成 YYYY-MM-DD；解析不了返回空串。"""
    if not raw:
        return ""
    match = _DATE_RE.search(raw)
    if not match:
        return ""
    year, month, day = (int(part) for part in match.groups())
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return ""
    return f"{year:04d}-{month:02d}-{day:02d}"


def _parse_header(lines: list[str]) -> dict[str, str]:
    header: dict[str, str] = {}
    for line in lines:
        match = _HEADER_RE.match(line.strip())
        if not match:
            continue
        key, value = match.group(1).strip(), match.group(2).strip()
        if key and key not in header:
            header[key] = value
    return header


def _build_document(doc_id: int, header_lines: list[str], body_lines: list[str]) -> Document | None:
    header = _parse_header(header_lines)
    body = "\n".join(line.rstrip() for line in body_lines).strip()
    title = header.get("标题", "").strip()
    if not title and not body:
        return None
    if len(body) < MIN_BODY_CHARS:
        return None
    return Document(
        doc_id=doc_id,
        title=title,
        site=header.get("站点", ""),
        column=header.get("栏目", ""),
        publish_date=parse_publish_date(header.get("日期", "")),
        origin=header.get("来源", ""),
        url=header.get("链接", ""),
        body=body,
    )


def iter_documents(path: str | Path, limit: int | None = None) -> Iterator[Document]:
    """流式解析语料文件，逐篇 yield（不把整个文件同时展开成列表）。"""
    path = Path(path)
    doc_id = 0
    yielded = 0
    header_lines: list[str] = []
    body_lines: list[str] = []
    in_body = False
    started = False

    with path.open("r", encoding="utf-8", errors="ignore") as handle:
        for raw in handle:
            line = raw.rstrip("\n")
            if _BLOCK_SEP.match(line):
                if started:
                    document = _build_document(doc_id, header_lines, body_lines)
                    if document is not None:
                        yield document
                        yielded += 1
                        if limit is not None and yielded >= limit:
                            return
                        doc_id += 1
                started = True
                header_lines, body_lines, in_body = [], [], False
                continue
            if not started:
                continue
            if not in_body:
                if _BODY_SEP.match(line):
                    in_body = True
                    continue
                if line.strip():
                    header_lines.append(line)
            else:
                body_lines.append(line)

    if started:
        document = _build_document(doc_id, header_lines, body_lines)
        if document is not None:
            yield document


def iter_chunks(
    path: str | Path,
    chunk_size: int = 600,
    overlap: int = 90,
    limit: int | None = None,
) -> Iterator[DocumentChunk]:
    """解析并切块，逐块 yield。"""
    for document in iter_documents(path, limit=limit):
        for index, content in enumerate(chunk_text(document.body, chunk_size, overlap)):
            if content.strip():
                yield DocumentChunk(document=document, chunk_index=index, content=content)


def scan(path: str | Path) -> dict[str, object]:
    """快速统计语料规模（供 --dry-run / 自检使用）。"""
    path = Path(path)
    documents = 0
    chars = 0
    dated = 0
    columns: dict[str, int] = {}
    for document in iter_documents(path):
        documents += 1
        chars += len(document.body)
        if document.publish_date:
            dated += 1
        columns[document.column or "(未标注)"] = columns.get(document.column or "(未标注)", 0) + 1
    top_columns = sorted(columns.items(), key=lambda item: item[1], reverse=True)[:10]
    return {
        "documents": documents,
        "body_chars": chars,
        "with_date": dated,
        "columns": len(columns),
        "top_columns": top_columns,
    }
