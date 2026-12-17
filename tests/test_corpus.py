"""语料解析测试：用小型样例文件验证头部字段解析、容错与切块。"""

from __future__ import annotations

from pathlib import Path

import pytest

from rag import corpus
from rag.corpus import Document, iter_documents, parse_publish_date

SEP = "=" * 80
DASH = "-" * 80

SAMPLE = f"""{SEP}
标题：通信与人工智能学院成功举办人工智能前沿专题讲座
站点：学校主站（www.xjy.edu.cn）
栏目：交院新闻 / 院部动态
日期：2026-10-30
来源：通信与人工智能学院
链接：https://www.xjy.edu.cn/jyxw/ybdt/1.html
{DASH}
为进一步落实产教融合人才培养要求，学院举办专题讲座。本次活动特邀企业专家主讲。
讲座围绕自主式智能体展开，涵盖感知、记忆、任务规划与工具调用等模块。

{SEP}
标题：关于招聘教师的公告
站点：学校主站（www.xjy.edu.cn）
栏目：通知公告
链接：https://www.xjy.edu.cn/tzgg/2.html
{DASH}
现面向社会公开招聘专任教师若干名，具体要求见附件。报名截止时间为本月底。

{SEP}
标题：无正文文档
栏目：通知公告
{DASH}
短

{SEP}
标题：日期写法异常
日期：2026年3月1日
{DASH}
这是正文内容，长度足够通过最小长度检查，用于验证中文日期解析逻辑是否正常工作。
"""


@pytest.fixture()
def sample_file(tmp_path) -> Path:
    path = tmp_path / "corpus.txt"
    path.write_text(SAMPLE, encoding="utf-8")
    return path


def test_parse_publish_date_formats():
    assert parse_publish_date("2026-10-30") == "2026-10-30"
    assert parse_publish_date("2026年3月1日") == "2026-03-01"
    assert parse_publish_date("2026/03/01") == "2026-03-01"
    assert parse_publish_date("2026.3.1") == "2026-03-01"
    assert parse_publish_date("") == ""
    assert parse_publish_date("没有日期") == ""
    assert parse_publish_date("2026-13-40") == ""


def test_iter_documents_parses_metadata(sample_file):
    documents = list(iter_documents(sample_file))
    # 正文过短的那篇被丢弃
    assert len(documents) == 3

    first = documents[0]
    assert isinstance(first, Document)
    assert first.title == "通信与人工智能学院成功举办人工智能前沿专题讲座"
    assert first.column == "交院新闻 / 院部动态"
    assert first.publish_date == "2026-10-30"
    assert first.origin == "通信与人工智能学院"
    assert first.url.endswith("1.html")
    assert "自主式智能体" in first.body
    assert first.source_label == "交院新闻 / 院部动态"


def test_missing_date_and_source_are_tolerated(sample_file):
    documents = list(iter_documents(sample_file))
    second = documents[1]
    assert second.title == "关于招聘教师的公告"
    assert second.publish_date == ""
    assert second.origin == ""
    assert second.url.endswith("2.html")


def test_chinese_date_is_normalised(sample_file):
    documents = list(iter_documents(sample_file))
    assert documents[2].publish_date == "2026-03-01"


def test_limit_stops_early(sample_file):
    assert len(list(iter_documents(sample_file, limit=2))) == 2


def test_iter_chunks_carries_document_metadata(sample_file):
    chunks = list(corpus.iter_chunks(sample_file, chunk_size=60, overlap=10))
    assert chunks
    assert all(chunk.document.title for chunk in chunks)
    assert all(len(chunk.content) <= 60 for chunk in chunks)
    # chunk_index 在每篇文档内从 0 递增
    first_doc = chunks[0].document.doc_id
    indexes = [c.chunk_index for c in chunks if c.document.doc_id == first_doc]
    assert indexes == list(range(len(indexes)))


def test_scan_reports_statistics(sample_file):
    stats = corpus.scan(sample_file)
    assert stats["documents"] == 3
    assert stats["with_date"] == 2
    assert stats["body_chars"] > 0
    assert any(name == "通知公告" for name, _ in stats["top_columns"])


def test_source_label_falls_back_to_domain():
    document = Document(
        doc_id=0,
        title="标题",
        site="学校主站（www.xjy.edu.cn）",
        column="",
        publish_date="",
        origin="",
        url="",
        body="正文" * 30,
    )
    assert document.source_label == "www.xjy.edu.cn"
