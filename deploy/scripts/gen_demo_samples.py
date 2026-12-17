#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""demo 样例生成器（幂等）：生成 deploy/samples/ 下的 5 种格式样例文档（通用企业内容，零学校内容）。
依赖：python-docx / openpyxl / python-pptx / Pillow（pdf 为内置极简图像型生成器，零依赖）。
用法：python deploy/scripts/gen_demo_samples.py
"""
from __future__ import annotations

import sys
from pathlib import Path

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
SAMPLES.mkdir(parents=True, exist_ok=True)

# CJK 字体候选（Windows 与常见 Linux 发行版；找不到则退回 PIL 默认字体并自动改用英文文案）
FONT_CANDIDATES = [
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simsun.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
]

_cjk_font_path: str | None = None


def _find_cjk_font() -> str | None:
    global _cjk_font_path
    if _cjk_font_path is None:
        for p in FONT_CANDIDATES:
            if Path(p).is_file():
                _cjk_font_path = p
                break
    return _cjk_font_path


def _render_text_image(lines: list[str], font_size: int, width: int, height: int) -> Image.Image:
    """把文字渲染成位图（大字号，保证 OCR 可读）。"""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    font_path = _find_cjk_font()
    if font_path:
        font = ImageFont.truetype(font_path, font_size)
    else:
        font = ImageFont.load_default(font_size)
    y = 60
    for line in lines:
        draw.text((60, y), line, font=font, fill=(16, 24, 32))
        y += font_size + 20
        if y > height - 60:
            break
    return img


def write_pdf(path: Path, lines: list[str]) -> None:
    """极简图像型 PDF：页面渲染为位图内嵌（零依赖），入库走 OCR 回退路径。"""
    import zlib

    width, height = 1240, 1754
    img = _render_text_image(lines, font_size=44, width=width, height=height)
    # 注意：必须用原始 RGB 字节（PNG 文件字节会被 PDF 图像解码器当 RGB 流误读）
    raw_rgb = img.tobytes()
    compressed = zlib.compress(raw_rgb)

    objects: list[bytes] = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objects.append(
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /XObject << /Im1 5 0 R >> >> >>"
    )
    stream = b"q\n595 0 0 842 0 0 cm\n/Im1 Do\nQ\n"
    objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    objects.append(
        b"<< /Type /XObject /Subtype /Image /Width 1240 /Height 1754 /ColorSpace /DeviceRGB "
        b"/BitsPerComponent 8 /Filter /FlateDecode /Length " + str(len(compressed)).encode() + b" >>\nstream\n"
        + compressed + b"\nendstream"
    )

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode()
        out += obj
        out += b"\nendobj\n"
    xref_pos = len(out)
    n = len(objects) + 1
    out += f"xref\n0 {n}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets[1:]:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {n} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))
    print(f"生成 {path.relative_to(SAMPLES)}")


def write_docx(path: Path, title: str, sections: list[tuple[str, str]]) -> None:
    from docx import Document

    doc = Document()
    doc.add_heading(title, level=0)
    for head, body in sections:
        doc.add_heading(head, level=1)
        doc.add_paragraph(body)
    doc.save(path)
    print(f"生成 {path.relative_to(SAMPLES)}")


def write_xlsx(path: Path, rows: list[list]) -> None:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "季度销售数据"
    for row in rows:
        ws.append(row)
    wb.save(path)
    print(f"生成 {path.relative_to(SAMPLES)}")


def write_pptx(path: Path, slides: list[tuple[str, str]]) -> None:
    from pptx import Presentation

    prs = Presentation()
    for title, body in slides:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        slide.placeholders[1].text = body
    prs.save(path)
    print(f"生成 {path.relative_to(SAMPLES)}")


def write_png(path: Path, title: str, lines: list[str]) -> None:
    img = _render_text_image([title] + lines, font_size=40, width=1400, height=620)
    img.save(path)
    print(f"生成 {path.relative_to(SAMPLES)}")


def main() -> int:
    print("=== 生成 demo 样例（deploy/samples/）===")

    write_pdf(
        SAMPLES / "产品手册-云帆文档中台.pdf",
        [
            "云帆文档中台 产品手册",
            "第 1 章 产品概述",
            "云帆文档中台是一套面向企业内部的私有化知识管理平台，支持将各部门的文档、表格、",
            "演示文稿与图片统一收纳为可检索的知识库，员工通过自然语言提问即可获得带出处的答案。",
            "第 2 章 核心能力",
            "支持 PDF、Word、Excel、PowerPoint、文本与图片等十余种格式；检索采用关键词与语义",
            "混合排序，答案附带来源页码与摘录，保证可追溯。",
            "第 3 章 部署方式",
            "平台采用容器化交付，一条命令即可在自有服务器上完成安装，数据全部保存在本机，",
            "支持内网离线使用，无需将任何文档上传到第三方。",
            "第 4 章 权限与审计",
            "内置多角色权限体系与完整操作审计日志，管理员可查看每一次登录、上传与问答记录，",
            "满足企业内控与合规要求。",
            "第 5 章 快速上手",
            "管理员注册账号后创建知识库并上传文档，系统自动完成解析与索引，团队成员即可开始",
            "提问。常见问题请查阅部署手册的故障排查章节。",
        ],
    )

    write_docx(
        SAMPLES / "员工手册-办公制度.docx",
        "员工手册（办公制度）",
        [
            ("一、考勤与休假",
             "公司实行弹性工作制，核心工作时间为上午十点至下午四点。员工请假须提前一个工作日在"
             "办公系统提交申请，连续请假超过三天的需经部门负责人审批。"),
            ("二、报销流程",
             "差旅与业务支出报销须在费用发生后三十日内提交，发票抬头为公司全称，报销单须注明"
             "事由与项目编号，经部门负责人与财务两级审批后于次月发薪日统一支付。"),
            ("三、信息安全",
             "员工不得将公司文档上传至未经批准的第三方平台，离岗时须锁定电脑，口令不得与他人"
             "共享；发现可疑行为须立即报告信息安全管理员。"),
            ("四、办公设备",
             "办公电脑与配件由行政部统一发放并登记，离职时须完整归还；设备故障可通过服务台"
             "报修，一般故障两个工作日内处理完毕。"),
        ],
    )

    write_xlsx(
        SAMPLES / "经营数据-季度销售.xlsx",
        [
            ["地区", "季度", "产品线", "销售额（万元）", "同比增长"],
            ["华东", "一季度", "标准版", 1280, "12%"],
            ["华东", "一季度", "专业版", 860, "8%"],
            ["华南", "一季度", "标准版", 940, "15%"],
            ["华南", "一季度", "专业版", 720, "21%"],
            ["华北", "一季度", "标准版", 810, "6%"],
            ["华北", "一季度", "专业版", 655, "9%"],
            ["西南", "一季度", "标准版", 430, "18%"],
            ["西南", "一季度", "专业版", 305, "27%"],
        ],
    )

    write_pptx(
        SAMPLES / "方案汇报-数字化办公.pptx",
        [
            ("数字化办公建设方案", "建设目标：三年内实现文档全量电子化、审批全流程线上化、知识沉淀全员化。"),
            ("现状与差距", "纸质审批占比高，跨部门协作依赖邮件，历史文档检索困难，新员工上手周期长。"),
            ("总体架构", "以统一身份与权限体系为底座，建设文档中台、流程引擎与知识检索三大平台。"),
            ("实施计划", "第一阶段完成基础设施与账号体系；第二阶段上线文档与流程平台；第三阶段推广知识库。"),
            ("预期收益", "审批周期缩短一半以上，文档查找时间下降八成，制度与经验可沉淀、可复用。"),
        ],
    )

    write_png(
        SAMPLES / "扫描件-会议纪要.png",
        "会议纪要（示例扫描件）",
        [
            "会议主题：三季度产品规划评审会",
            "时间：2026 年 10 月 12 日 14:00",
            "决议一：知识库检索功能按里程碑一交付；",
            "决议二：客户数据脱敏规则由安全组牵头制定；",
            "决议三：下月启动重点客户回访计划。",
        ],
    )
    print("完成。样例均可在 web 端上传，或经 demo.sh 一键导入。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
