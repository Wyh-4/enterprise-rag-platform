"""文档解析器组（适配器 seam）：全部流式 yield，不整读文件。

ParsedBlock(text, page, heading_path, position)；
position 约定：`page:N` / `para:N` / `heading:N` / `sheet:<名>` / `slide:N`。
"""

from __future__ import annotations

import csv
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from ...core.errors import api_error

logger = logging.getLogger(__name__)

# 文本页最低字符数：低于该值视为扫描页，回退 OCR（ARCHITECTURE §3.3）
MIN_PAGE_CHARS = 15


@dataclass(frozen=True)
class ParsedBlock:
    text: str
    page: int = 0
    heading_path: list[str] = field(default_factory=list)
    position: str = ""


class ParseError(RuntimeError):
    """解析失败（映射 42201）。"""


class Parser(Protocol):
    kind: str

    def parse(self, path: Path) -> Iterator[ParsedBlock]:
        """逐块产出文本（含 heading_path/page 结构元数据）。"""
        ...


def _clean(text: str) -> str:
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    text = "".join(ch for ch in text if ch not in "\ufeff\u200b\u200c\u200d\u2060")
    return text.strip()


# --------------------------------------------------------------------------- #
# PDF：逐页文本提取，空页回退 OCR
# --------------------------------------------------------------------------- #

class PdfParser:
    kind = "pdf"

    def parse(self, path: Path) -> Iterator[ParsedBlock]:
        try:
            import pypdf
        except ImportError:  # pragma: no cover
            raise ParseError("缺少 PDF 解析依赖 pypdf，请安装后重试") from None
        try:
            reader = pypdf.PdfReader(str(path))
        except Exception as exc:  # noqa: BLE001
            raise ParseError(f"PDF 解析失败：{exc}") from exc

        ocr_used = False
        renderer: PdfPageRenderer | None = None
        for index, page in enumerate(reader.pages, start=1):
            try:
                text = _clean(page.extract_text() or "")
            except Exception as exc:  # noqa: BLE001 - 单页失败不阻断全文档
                logger.warning("PDF 第 %d 页文本提取失败：%s", index, exc)
                text = ""
            if len(text) < MIN_PAGE_CHARS:
                if renderer is None:
                    renderer = PdfPageRenderer(str(path))
                image_bytes = renderer.render(index)
                if image_bytes is not None:
                    ocr_text = _ocr_recognize(image_bytes)
                    if ocr_text:
                        text = ocr_text
                        ocr_used = True
            if text:
                yield ParsedBlock(text=text, page=index, heading_path=[], position=f"page:{index}")
        self._ocr_used = ocr_used


class PdfPageRenderer:
    """PDF 页面渲染为 PNG（pypdfium2 惰性加载，按需释放）。"""

    def __init__(self, path: str) -> None:
        import pypdfium2 as pdfium  # 延迟导入

        self._pdfium = pdfium
        self._doc = pdfium.PdfDocument(path)
        self._closed = False

    def render(self, page_number: int, target_width: int = 2000) -> bytes | None:
        if self._closed:
            return None
        try:
            page = self._doc[page_number - 1]
            scale = max(1.0, target_width / max(page.get_size()[0], 1))
            bitmap = page.render(scale=scale)
            try:
                pil_image = bitmap.to_pil()
            finally:
                bitmap.close()
                page.close()
            try:
                return _pil_to_png_bytes(pil_image)
            finally:
                pil_image.close()
        except Exception as exc:  # noqa: BLE001 - 渲染失败走空页
            logger.warning("PDF 第 %d 页渲染失败：%s", page_number, exc)
            return None

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                self._doc.close()
            except Exception:  # noqa: BLE001
                pass


def _pil_to_png_bytes(image) -> bytes:
    import io

    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="PNG")
    return buffer.getvalue()


def _ocr_recognize(image_bytes: bytes) -> str:
    from .ocr import get_ocr_engine

    try:
        return get_ocr_engine().recognize(image_bytes)
    except Exception as exc:  # noqa: BLE001 - OCR 失败降级为空页
        logger.warning("OCR 识别失败：%s", exc)
        return ""


# --------------------------------------------------------------------------- #
# DOCX：段落迭代 + Heading 样式 → heading_path
# --------------------------------------------------------------------------- #

_HEADING_STYLE_RE = re.compile(r"^heading\s*(\d)?", re.IGNORECASE)


class DocxParser:
    kind = "docx"

    def parse(self, path: Path) -> Iterator[ParsedBlock]:
        try:
            import docx
        except ImportError:  # pragma: no cover
            raise ParseError("缺少 Word 解析依赖 python-docx，请安装后重试") from None
        try:
            document = docx.Document(str(path))
        except Exception as exc:  # noqa: BLE001
            raise ParseError(f"DOCX 解析失败：{exc}") from exc

        from docx.oxml.ns import qn
        from docx.text.paragraph import Paragraph

        heading: list[str] = []
        # 遍历 body 下全部段落（含文本框 w:txbxContent、表格单元格里的嵌套段落）。
        # 只读 document.paragraphs 会漏掉「简历/海报」类文档：正文常放在文本框中。
        for index, element in enumerate(document.element.body.iter(qn("w:p")), start=1):
            para = Paragraph(element, document)
            text = _clean(para.text)
            style = _clean(getattr(para.style, "name", "") or "") if para.style else ""
            match = _HEADING_STYLE_RE.match(style)
            if match and style and text:
                level = int(match.group(1) or 1)
                level = max(1, min(level, 6))
                heading = heading[: level - 1] + [text]
                yield ParsedBlock(
                    text=text,
                    heading_path=list(heading),  # 含自身：从根到当前标题的完整层级
                    position=f"heading:{index}",
                )
            elif text:
                yield ParsedBlock(
                    text=text,
                    heading_path=list(heading),
                    position=f"para:{index}",
                )


# --------------------------------------------------------------------------- #
# XLSX：read_only 模式逐表
# --------------------------------------------------------------------------- #

class XlsxParser:
    kind = "xlsx"

    def parse(self, path: Path) -> Iterator[ParsedBlock]:
        try:
            import openpyxl
        except ImportError:  # pragma: no cover
            raise ParseError("缺少 Excel 解析依赖 openpyxl，请安装后重试") from None
        try:
            workbook = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
        except Exception as exc:  # noqa: BLE001
            raise ParseError(f"XLSX 解析失败：{exc}") from exc
        try:
            for sheet in workbook.worksheets:
                lines: list[str] = []
                for row in sheet.iter_rows(values_only=True):
                    cells = [
                        str(cell).strip()
                        for cell in row
                        if cell is not None and str(cell).strip()
                    ]
                    if cells:
                        lines.append(" | ".join(cells))
                text = "\n".join(lines).strip()
                if text:
                    yield ParsedBlock(
                        text=text,
                        heading_path=[str(sheet.title)],
                        position=f"sheet:{sheet.title}",
                    )
        finally:
            workbook.close()


# --------------------------------------------------------------------------- #
# PPTX：逐页（标题文本框 → heading_path）
# --------------------------------------------------------------------------- #

class PptxParser:
    kind = "pptx"

    def parse(self, path: Path) -> Iterator[ParsedBlock]:
        try:
            from pptx import Presentation
        except ImportError:  # pragma: no cover
            raise ParseError("缺少 PPT 解析依赖 python-pptx，请安装后重试") from None
        try:
            presentation = Presentation(str(path))
        except Exception as exc:  # noqa: BLE001
            raise ParseError(f"PPTX 解析失败：{exc}") from exc

        for index, slide in enumerate(presentation.slides, start=1):
            texts: list[str] = []
            title = ""
            for shape in slide.shapes:
                if not getattr(shape, "has_text_frame", False):
                    continue
                text = _clean("\n".join(p.text for p in shape.text_frame.paragraphs))
                if not text:
                    continue
                if shape == getattr(slide.shapes, "title", None):
                    title = text
                else:
                    texts.append(text)
            body = "\n".join(texts).strip()
            if body:
                yield ParsedBlock(
                    text=body,
                    page=index,
                    heading_path=[title] if title else [],
                    position=f"slide:{index}",
                )


# --------------------------------------------------------------------------- #
# TXT / MD：逐行；MD 的 # 标题 → heading_path
# --------------------------------------------------------------------------- #

_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


class TextParser:
    kind = "txt"

    def parse(self, path: Path) -> Iterator[ParsedBlock]:
        text = _read_text(path)
        heading: list[str] = []
        counter = 0
        for raw in text.split("\n"):
            line = raw.rstrip()
            if not line.strip():
                continue
            counter += 1
            if self.kind == "md":
                match = _MD_HEADING_RE.match(line)
                if match:
                    level = len(match.group(1))
                    heading = heading[: level - 1] + [match.group(2).strip()]
                    yield ParsedBlock(
                        text=match.group(2).strip(),
                        heading_path=list(heading),  # 含自身：完整层级
                        position=f"heading:{counter}",
                    )
                    continue
            yield ParsedBlock(
                text=line.strip(), heading_path=list(heading), position=f"line:{counter}"
            )


class MdParser(TextParser):
    kind = "md"


# --------------------------------------------------------------------------- #
# CSV：逐行
# --------------------------------------------------------------------------- #

class CsvParser:
    kind = "csv"

    def parse(self, path: Path) -> Iterator[ParsedBlock]:
        rows: list[str] = []
        try:
            with open(path, encoding="utf-8-sig", newline="") as handle:
                reader = csv.reader(handle)
                for _counter, row in enumerate(reader, start=1):
                    cells = [cell.strip() for cell in row if cell.strip()]
                    if cells:
                        rows.append(" | ".join(cells))
        except (UnicodeDecodeError, csv.Error) as exc:
            raise ParseError(f"CSV 解析失败：{exc}") from exc
        text = "\n".join(rows).strip()
        if text:
            yield ParsedBlock(text=text, heading_path=[], position="csv")


# --------------------------------------------------------------------------- #
# 图片：整页 OCR
# --------------------------------------------------------------------------- #

class ImageParser:
    kind = "image"

    def parse(self, path: Path) -> Iterator[ParsedBlock]:
        try:
            from PIL import Image
        except ImportError:  # pragma: no cover
            raise ParseError("缺少图片解码依赖 Pillow，请安装后重试") from None
        from .validate import check_image_pixels

        try:
            with Image.open(path) as image:
                check_image_pixels(image.width, image.height)
                with image.convert("RGB") as converted:
                    png_bytes = _pil_to_png_bytes(converted)
        except api_error:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ParseError(f"图片解析失败：{exc}") from exc
        text = _ocr_recognize(png_bytes)
        if not text:
            raise ParseError("图片 OCR 未识别出文字")
        self._ocr_used = True
        yield ParsedBlock(text=text, page=1, heading_path=[], position="image:1")


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    if b"\x00" in raw:
        raise ParseError("文本文件包含二进制内容")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ParseError("文本文件不是 UTF-8 编码") from exc


# --------------------------------------------------------------------------- #
# 注册表（每次调用返回新实例：解析器可能携带单次解析统计，如 ocr_used）
# --------------------------------------------------------------------------- #

_REGISTRY: dict[str, type] = {
    "pdf": PdfParser,
    "docx": DocxParser,
    "xlsx": XlsxParser,
    "pptx": PptxParser,
    "txt": TextParser,
    "md": MdParser,
    "csv": CsvParser,
    "image": ImageParser,
}


class ParserRegistry:
    @staticmethod
    def get(kind: str) -> Parser:
        cls = _REGISTRY.get(kind)
        if cls is None:
            raise ParseError(f"未知文件类别：{kind}")
        return cls()
