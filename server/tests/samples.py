"""样例文件生成器（无副作用，可被测试与自检脚本共用）。全部通用企业内容，无历史机构残留。"""

from __future__ import annotations

ENTERPRISE_TEXT = (
    "第一条 本手册适用于企业知识管理平台的安装部署。\n"
    "第二条 平台支持上传产品手册、项目文档与管理制度。\n"
    "第三条 检索系统采用混合检索，同时支持关键词与语义匹配。\n"
    "第四条 管理员可以创建多个知识库并配置成员权限。\n"
    "第五条 系统支持桌面端与网页端访问，数据存储在企业内部服务器。\n"
)


def make_txt(text: str = ENTERPRISE_TEXT) -> tuple[str, bytes]:
    return "企业手册.txt", text.encode("utf-8")


def make_md(text: str = "") -> tuple[str, bytes]:
    content = text or (
        "# 产品手册\n\n## 安装部署\n\n第一条 部署需要 4 核 CPU 与 8GB 内存。\n\n"
        "## 使用说明\n\n第二条 登录后先创建知识库，再上传文档。\n"
    )
    return "产品手册.md", content.encode("utf-8")


def _build_pdf(objects: list[str], root: str = "1 0 R") -> bytes:
    """按对象拼接 PDF 并计算正确的 xref 偏移（str 与 latin-1 字节一一对应）。"""
    out = "%PDF-1.4\n"
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{index} 0 obj {obj}\nendobj\n"
    xref_pos = len(out)
    xref = f"xref\n0 {len(objects) + 1}\n"
    xref += "0000000000 65535 f \n"
    for offset in offsets[1:]:
        xref += f"{offset:010d} 00000 n \n"
    xref += f"trailer << /Root {root} /Size {len(objects) + 1} >>\n"
    out += xref + f"startxref\n{xref_pos}\n%%EOF\n"
    return out.encode("latin-1")


def make_pdf(text_lines: list[str] | None = None) -> tuple[str, bytes]:
    """生成含文本层的 PDF（pypdf 可提取文本，无需 OCR）。"""
    lines = text_lines or ["Enterprise Knowledge Base Guide",
                           "Hybrid retrieval combines BM25 and dense vectors.",
                           "Contact the administrator for access."]
    content_lines = []
    for index, line in enumerate(lines):
        content_lines.append(f"BT /F1 12 Tf 72 {720 - index * 24} Td ({line}) Tj ET")
    body = "\n".join(content_lines)
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(body) + 8} >>\nstream\n{body}\nendstream",
    ]
    return "部署指南.pdf", _build_pdf(objects)


def make_scanned_pdf(text: str = "Quarterly Revenue Report") -> tuple[str, bytes]:
    """生成仅含图片的 PDF（文本层为空，走 OCR 回退）。"""
    import zlib

    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1200, 400), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=48)
    draw.text((60, 160), text, fill="black", font=font)
    stream = zlib.compress(image.tobytes()).decode("latin-1")
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1200 400] "
        "/Resources << /XObject << /Im1 4 0 R >> >> /Contents 5 0 R >>",
        "<< /Type /XObject /Subtype /Image /Width 1200 /Height 400 "
        "/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode "
        f"/Length {len(stream)} >> stream\n{stream}\nendstream",
        "<< /Length 40 >>\nstream\nq 1200 0 0 400 0 0 cm /Im1 Do Q\nendstream",
    ]
    return "季度报表.pdf", _build_pdf(objects)


def make_docx(text: str = ENTERPRISE_TEXT) -> tuple[str, bytes]:
    import io

    from docx import Document

    document = Document()
    document.add_heading("企业知识库平台", level=1)
    document.add_heading("安装部署", level=2)
    document.add_paragraph("第一条 部署需要 4 核 CPU 与 8GB 内存。")
    document.add_heading("使用说明", level=2)
    for line in text.splitlines():
        if line.strip():
            document.add_paragraph(line)
    buffer = io.BytesIO()
    document.save(buffer)
    return "企业手册.docx", buffer.getvalue()


def make_xlsx() -> tuple[str, bytes]:
    import io

    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "员工培训计划"
    sheet.append(["课程", "讲师", "日期"])
    sheet.append(["信息安全培训", "张老师", "2026-01-15"])
    sheet.append(["产品知识培训", "李老师", "2026-02-20"])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return "培训计划.xlsx", buffer.getvalue()


def make_pptx() -> tuple[str, bytes]:
    import io

    from pptx import Presentation

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "季度总结"
    slide.placeholders[1].text = "本季度完成产品发布与客户培训，新增合作企业十家。"
    buffer = io.BytesIO()
    presentation.save(buffer)
    return "季度总结.pptx", buffer.getvalue()


def make_png(text: str = "Artificial Intelligence Guide 2026") -> tuple[str, bytes]:
    import io

    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1000, 300), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=40)
    draw.text((50, 120), text, fill="black", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "示意图.png", buffer.getvalue()


def make_csv() -> tuple[str, bytes]:
    content = "产品,价格,库存\n笔记本,6999,120\n显示器,1999,300\n"
    return "产品清单.csv", content.encode("utf-8")
