"""上传安全校验（SECURITY.md §7 唯一实现）：类型白名单、魔数、大小与压缩炸弹。

签名契约：`validate_upload(filename, head, size) -> FileKind`；
异常：FileTooLarge(41301) / UnsupportedType(41501) / ZipBomb(42202)。
"""

from __future__ import annotations

import codecs
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from ...core.config import get_settings
from ...core.errors import api_error

# 扩展名白名单 → 文件类别（api.yaml 上传端点描述）
EXT_WHITELIST = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".xlsx": "xlsx",
    ".pptx": "pptx",
    ".txt": "txt",
    ".md": "md",
    ".csv": "csv",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".bmp": "image",
    ".tif": "image",
    ".tiff": "image",
    ".webp": "image",
}

MIME_BY_KIND = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "txt": "text/plain",
    "md": "text/markdown",
    "csv": "text/csv",
    "image": "application/octet-stream",
}

OOXML_MAIN_PART = {"docx": "word/", "xlsx": "xl/", "pptx": "ppt/"}
# ZIP 压缩比超过该值视为压缩炸弹（SECURITY.md §7.2）
ZIP_BOMB_RATIO = 100
# 图片像素上限（≤ 1 亿像素）
MAX_IMAGE_PIXELS = 100_000_000

_NAME_CLEAN_RE = re.compile(r"[\x00-\x1f\x7f\\/]")


@dataclass(frozen=True)
class FileKind:
    kind: str  # pdf/docx/xlsx/pptx/txt/md/csv/image
    ext: str  # 白名单小写扩展名（落盘用）
    mime: str


def sanitize_filename(filename: str) -> str:
    """original_name 仅展示：去路径分隔与控制字符，截断 255。"""
    name = _NAME_CLEAN_RE.sub("_", Path(filename or "文件").name)
    return (name or "文件")[:255]


def validate_upload(filename: str, head: bytes, size: int) -> FileKind:
    """扩展名白名单 + 魔数一致性 + 大小上限。"""
    settings = get_settings()
    ext = Path(filename).suffix.lower()
    kind = EXT_WHITELIST.get(ext)
    if kind is None:
        raise api_error("41501", f"不支持的文件类型：{ext or '（无扩展名）'}")
    if size <= 0:
        raise api_error("41501", "空文件")
    if size > settings.max_upload_mb * 1024 * 1024:
        raise api_error("41301", f"文件超过大小上限（{settings.max_upload_mb}MB）")
    if not _magic_ok(kind, ext, head):
        raise api_error("41501", "文件内容与扩展名不符（魔数校验失败）")
    return FileKind(kind=kind, ext=ext, mime=MIME_BY_KIND[kind])


def check_zip_bomb(path: Path, kind: str) -> None:
    """OOXML 解压总量与压缩比校验（写入 tmp 后、入库前调用）。"""
    settings = get_settings()
    limit = settings.max_uncompressed_mb * 1024 * 1024
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            if "[Content_Types].xml" not in names:
                raise api_error("41501", "不是有效的 Office 文档（缺少 [Content_Types].xml）")
            main = OOXML_MAIN_PART[kind]
            if not any(name.startswith(main) for name in names):
                raise api_error("41501", "Office 文档主部件缺失")
            total = sum(info.file_size for info in archive.infolist())
            if total > limit:
                raise api_error("42202", f"解压总量超过上限（{settings.max_uncompressed_mb}MB）")
            compressed = path.stat().st_size
            if compressed > 0 and total / compressed > ZIP_BOMB_RATIO:
                raise api_error("42202", "压缩比异常，疑似压缩炸弹")
    except zipfile.BadZipFile:
        raise api_error("41501", "不是有效的 Office 文档（ZIP 结构损坏）") from None


def check_text_content(head: bytes) -> None:
    """文本首段预检：UTF-8/UTF-8-BOM 可解码，拒绝 NUL 二进制（SECURITY.md §7.1）。

    按字符边界处理截断尾部：多字节字符被首段截断时不误判（全量校验见
    :class:`TextContentChecker`，上传流式校验使用）。
    """
    if b"\x00" in head:
        raise api_error("41501", "文本文件包含二进制内容")
    decoder = codecs.getincrementaldecoder("utf-8-sig")("strict")
    try:
        decoder.decode(head, final=False)
    except UnicodeDecodeError:
        raise api_error("41501", "文本文件不是 UTF-8 编码") from None


class TextContentChecker:
    """文本类（txt/md/csv）全量 UTF-8 流式校验器（O(1) 内存）。

    增量解码天然处理跨块的多字节字符边界与 BOM；finish() 校验末尾不完整
    序列。上传时逐块 feed，任何非法字节立即拒绝（41501）。
    """

    def __init__(self) -> None:
        self._decoder = codecs.getincrementaldecoder("utf-8-sig")("strict")

    def feed(self, chunk: bytes) -> None:
        if b"\x00" in chunk:
            raise api_error("41501", "文本文件包含二进制内容")
        try:
            self._decoder.decode(chunk, final=False)
        except UnicodeDecodeError:
            raise api_error("41501", "文本文件不是 UTF-8 编码") from None

    def finish(self) -> None:
        try:
            self._decoder.decode(b"", final=True)
        except UnicodeDecodeError:
            raise api_error("41501", "文本文件不是 UTF-8 编码（末尾字符不完整）") from None


def check_image_pixels(width: int, height: int) -> None:
    """图片解码前校验像素上限（SECURITY.md §7.2）。"""
    if width <= 0 or height <= 0:
        raise api_error("42201", "图片尺寸非法")
    if width * height > MAX_IMAGE_PIXELS:
        raise api_error("42202", "图片像素数超过上限（1 亿像素）")


# --------------------------------------------------------------------------- #
# 魔数表（SECURITY.md §7.1）
# --------------------------------------------------------------------------- #

def _magic_ok(kind: str, ext: str, head: bytes) -> bool:
    if kind == "pdf":
        return head[:4] == b"%PDF"
    if kind in ("docx", "xlsx", "pptx"):
        # ZIP 头部 + 内部 [Content_Types].xml 与主部件（完整校验在 check_zip_bomb）
        return head[:4] == b"PK\x03\x04" or head[:4] == b"PK\x05\x06" or head[:4] == b"PK\x07\x08"
    if kind in ("txt", "md", "csv"):
        return True  # 编码与 NUL 校验在 check_text_content（需要全量流）
    if kind == "image":
        if ext == ".png":
            return head[:8] == b"\x89PNG\r\n\x1a\n"
        if ext in (".jpg", ".jpeg"):
            return head[:3] == b"\xff\xd8\xff"
        if ext == ".bmp":
            return head[:2] == b"BM"
        if ext in (".tif", ".tiff"):
            return head[:4] in (b"II*\x00", b"MM\x00*")
        if ext == ".webp":
            return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
        return False
    return False


def sniff_image_mime(head: bytes, ext: str) -> str:
    if ext == ".png":
        return "image/png"
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg"
    if ext == ".bmp":
        return "image/bmp"
    if ext in (".tif", ".tiff"):
        return "image/tiff"
    if ext == ".webp":
        return "image/webp"
    return "application/octet-stream"
