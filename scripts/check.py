"""环境自检脚本：不启动界面，逐项确认配置、语料、数据库、索引、检索、模型。

用法：
    python scripts/check.py                     # 配置 / 语料 / 数据库 / 索引 / 检索
    python scripts/check.py --api               # 额外真实调用一次大模型（消耗少量额度）
    python scripts/check.py --query "招聘 教师"
    python scripts/check.py --column "通知公告"  # 带上栏目过滤验证筛选链路
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from rag import corpus, db  # noqa: E402
from rag.config import ENV_FILE, get_settings, setup_logging  # noqa: E402
from rag.db import DatabaseError  # noqa: E402
from rag.index import SparseIndex  # noqa: E402
from rag.llm import CloudLLMClient, LLMError  # noqa: E402
from rag.pipeline import RagPipeline  # noqa: E402

DEFAULT_QUERY = "人工智能 专题讲座"


def _section(title: str) -> None:
    print(f"\n===== {title} =====")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RAG 项目环境自检")
    parser.add_argument("--api", action="store_true", help="额外测试大模型连通性（消耗额度）")
    parser.add_argument("--query", type=str, default=DEFAULT_QUERY, help="用于测试检索的问题")
    parser.add_argument("--column", type=str, default="", help="按栏目过滤（可选）")
    args = parser.parse_args(argv)

    setup_logging()
    problems: list[str] = []

    _section("1. 配置文件")
    if ENV_FILE.is_file():
        print(f"✓ 已找到 {ENV_FILE}")
    else:
        print(f"✗ 缺少 {ENV_FILE}")
        problems.append("缺少 .env，请执行 copy .env.example .env 或运行 install 脚本")

    settings = get_settings()
    print(json.dumps(settings.masked(), ensure_ascii=False, indent=2))
    try:
        settings.require_api_key()
        print("✓ API Key 已配置")
    except RuntimeError as exc:
        print(f"✗ {exc}")
        problems.append("DEEPSEEK_API_KEY 未配置")

    _section("2. 语料文件")
    if settings.data_file.is_file():
        size_mb = settings.data_file.stat().st_size / 1024 / 1024
        print(f"✓ {settings.data_file}（{size_mb:.1f} MB）")
        try:
            stats = corpus.scan(settings.data_file)
            print(
                f"  {stats['documents']} 篇文档 / 约 {int(stats['body_chars']) // 10000} 万正文字 / "
                f"{stats['columns']} 个栏目 / 有日期 {stats['with_date']} 篇"
            )
            for name, count in stats["top_columns"][:5]:
                print(f"    栏目 {name}：{count} 篇")
        except Exception as exc:  # noqa: BLE001
            print(f"✗ 语料解析失败：{exc}")
            problems.append("语料格式异常")
    else:
        print(f"✗ 找不到语料：{settings.data_file}")
        problems.append("语料文件不存在，请检查 .env 的 DATA_FILE")

    _section("3. 数据库")
    total = 0
    try:
        total = db.count_chunks(settings)
        print(f"✓ 连接成功，表 `{settings.table_name}` 共 {total} 条文档块")
        if total == 0:
            problems.append("知识库为空，请运行 python scripts/build_index.py")
        columns = db.table_columns(settings)
        if columns and "doc_id" not in columns:
            problems.append("旧版表结构，请运行 python scripts/build_index.py --reset")
        try:
            names = db.distinct_columns(settings)
            if names:
                print(f"  栏目 {len(names)} 个，例如：{'、'.join(names[:6])}")
        except DatabaseError:
            pass
    except DatabaseError as exc:
        print(f"✗ {exc}")
        problems.append("数据库不可用")

    _section("4. 检索索引")
    index_ready = False
    try:
        if not SparseIndex.exists(settings.index_dir):
            print(f"✗ 索引目录为空：{settings.index_dir}")
            problems.append("索引不存在，请运行 python scripts/build_index.py")
        else:
            index = SparseIndex.load(settings.index_dir)
            index_ready = True
            print(
                f"✓ {index.n_rows} 块 / {index.n_terms} 词 / nnz={index.tf.nnz:,}"
                f"（构建于 {index.params.get('built_at', '未知')}）"
            )
            if total and index.n_rows + int(index.params.get("skipped_empty", 0)) != total:
                print(
                    f"⚠ 索引与数据库块数不一致（索引 {index.n_rows} + 空块 "
                    f"{index.params.get('skipped_empty', 0)} vs 数据库 {total}），建议重建索引"
                )
                problems.append("索引与数据库不一致")
            if index.column_names:
                print(f"  索引内栏目 {len(index.column_names)} 个，例如：{'、'.join(index.column_names[:6])}")
    except Exception as exc:  # noqa: BLE001
        print(f"✗ 加载索引失败：{exc}")
        problems.append("索引不可用")

    _section("5. 检索链路")
    if index_ready:
        try:
            pipeline = RagPipeline(settings)
            hits = pipeline.retrieve(args.query, column=args.column)
            print(f"问题：{args.query}" + (f"（栏目={args.column}）" if args.column else ""))
            if not hits:
                print("✗ 没有命中任何片段（可换更贴近站点用词的问题，或调低阈值）")
            for order, hit in enumerate(hits, start=1):
                print(
                    f"  {order}. 分数={hit.score:.3f} "
                    f"(BM25={hit.bm25_score:.3f}, TF-IDF={hit.tfidf_score:.3f}) "
                    f"{hit.citation()}"
                )
                print(f"     {hit.snippet(70)}")
        except Exception as exc:  # noqa: BLE001
            print(f"✗ 检索失败：{exc}")
            problems.append("检索链路异常")
    else:
        print("- 跳过（索引不可用）")

    _section("6. 大模型")
    if args.api:
        try:
            reply = CloudLLMClient(settings).ping()
            print(f"✓ 接口可用，模型回复：{reply[:50]}")
        except (LLMError, RuntimeError) as exc:
            print(f"✗ {exc}")
            problems.append("大模型不可用")
    else:
        print("- 跳过（加 --api 参数可真实测试）")

    _section("结论")
    if problems:
        print("发现以下问题：")
        for order, problem in enumerate(problems, start=1):
            print(f"  {order}. {problem}")
        return 1
    print("✓ 全部检查通过，可执行 python app.py 启动界面。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
