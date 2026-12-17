"""知识库构建脚本：解析语料 → 写入 MySQL → 建立稀疏检索索引。

两阶段设计：
    阶段 1（入库）：xjy_corpus.txt → 按文档解析 → 切块 → INSERT IGNORE（幂等）
    阶段 2（建索引）：从数据库流式读取 → jieba 分词 → BM25/TF-IDF 稀疏索引 → 落盘 index/

用法：
    python scripts/build_index.py                # 入库 + 建索引（增量，重复跑安全）
    python scripts/build_index.py --reset        # 清表重建 + 重建索引
    python scripts/build_index.py --dry-run      # 只统计语料，不写库
    python scripts/build_index.py --limit 500    # 只处理前 500 篇（快速验证）
    python scripts/build_index.py --skip-ingest  # 只重建索引（改了分词/词表时）
    python scripts/build_index.py --skip-index   # 只入库
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:  # 便于直接 `python scripts/build_index.py`
    sys.path.insert(0, str(PROJECT_ROOT))

from rag import accounts, corpus, db  # noqa: E402
from rag.config import Settings, get_settings, setup_logging  # noqa: E402
from rag.db import DatabaseError  # noqa: E402
from rag.index import SparseIndex  # noqa: E402
from rag.text_utils import content_hash, load_user_dict, tokenize  # noqa: E402

logger = logging.getLogger("build_index")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="构建 xjy 站点语料的知识库与检索索引",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--data", type=str, default=None, help="语料文件（默认取 .env 的 DATA_FILE）")
    parser.add_argument("--reset", action="store_true", help="清空文档块表并重建")
    parser.add_argument("--dry-run", action="store_true", help="只统计语料，不写数据库")
    parser.add_argument("--limit", type=int, default=None, help="只处理前 N 篇文档（调试用）")
    parser.add_argument("--chunk-size", type=int, default=None, help="块长度（字符）")
    parser.add_argument("--overlap", type=int, default=None, help="块间重叠字符数")
    parser.add_argument("--batch-size", type=int, default=500, help="批量写入条数")
    parser.add_argument("--preview", type=int, default=2, help="dry-run 预览文档数")
    parser.add_argument("--skip-ingest", action="store_true", help="跳过入库，只重建索引")
    parser.add_argument("--skip-index", action="store_true", help="跳过建索引，只入库")
    return parser.parse_args(argv)


def _resolve_data_file(raw: str | None, settings: Settings) -> Path:
    path = Path(raw).expanduser() if raw else settings.data_file
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


def _ingest(
    settings: Settings,
    data_file: Path,
    chunk_size: int,
    overlap: int,
    batch_size: int,
    limit: int | None,
    reset: bool,
) -> tuple[int, int]:
    """阶段 1：解析语料并写入数据库，返回 (写入行数, 跳过行数)。"""
    db.ensure_schema(settings, reset=reset)
    # 顺带初始化账号/会话表（幂等，--reset 不会清空账号数据）
    try:
        accounts.ensure_account_schema(settings)
    except DatabaseError as exc:
        logger.warning("初始化账号表失败（不影响知识库）：%s", exc)

    columns = db.table_columns(settings)
    if columns and "doc_id" not in columns:
        logger.error(
            "检测到旧版表结构（缺少 doc_id 列），无法写入新语料。\n"
            "请执行：python scripts/build_index.py --reset  （会清空旧的文档块）"
        )
        raise DatabaseError("表结构过旧，需要 --reset")

    buffer: list[tuple] = []
    inserted = 0
    skipped = 0
    docs = 0
    chunks = 0
    started = time.time()

    def flush() -> None:
        nonlocal inserted, skipped, buffer
        if not buffer:
            return
        added = db.insert_chunks(settings, buffer, batch_size=batch_size)
        inserted += added
        skipped += len(buffer) - added
        buffer = []

    for item in corpus.iter_chunks(data_file, chunk_size=chunk_size, overlap=overlap, limit=limit):
        document = item.document
        buffer.append(
            (
                document.doc_id,
                item.chunk_index,
                document.title[:512],
                document.column[:255],
                document.publish_date or None,
                document.url[:768],
                document.source_label[:255],
                item.content,
                content_hash(item.content),
            )
        )
        chunks += 1
        if item.chunk_index == 0:
            docs += 1
            if docs % 2000 == 0:
                logger.info(
                    "已解析 %d 篇 / %d 块，写入 %d 条（%.0fs）",
                    docs,
                    chunks,
                    inserted,
                    time.time() - started,
                )
        if len(buffer) >= batch_size:
            flush()

    flush()
    logger.info(
        "入库完成：%d 篇 → %d 块，新增 %d 条，跳过重复 %d 条（%.1fs）",
        docs,
        chunks,
        inserted,
        skipped,
        time.time() - started,
    )
    return inserted, skipped


def _build_index(settings: Settings, limit: int | None) -> SparseIndex:
    """阶段 2：从数据库流式读取并构建稀疏索引。"""
    user_terms = load_user_dict(settings.user_dict)
    if user_terms:
        logger.info("已加载自定义词典 %s（%d 条）", settings.user_dict, user_terms)

    total = db.count_chunks(settings)
    if total == 0:
        raise DatabaseError("数据库中没有文档块，请先入库")

    def rows():
        produced = 0
        for row_id, content, column, date in db.iter_chunks_for_index(settings):
            if limit is not None and produced >= limit:
                return
            produced += 1
            yield row_id, tokenize(content), column, date

    started = time.time()
    index = SparseIndex.build(
        rows(),
        min_df=settings.min_df,
        max_features=settings.max_features,
        k1=settings.bm25_k1,
        b=settings.bm25_b,
        progress=lambda done: logger.info("已分词 %d 块（%.0fs）", done, time.time() - started),
    )
    index.save(settings.index_dir)
    return index


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    setup_logging()
    settings = get_settings()

    data_file = _resolve_data_file(args.data, settings)
    if not data_file.is_file():
        logger.error("找不到语料文件：%s", data_file)
        return 1

    chunk_size = args.chunk_size or settings.chunk_size
    overlap = settings.chunk_overlap if args.overlap is None else args.overlap

    logger.info("语料：%s（%.1f MB）", data_file, data_file.stat().st_size / 1024 / 1024)
    logger.info("分块：块长 %d / 重叠 %d", chunk_size, overlap)

    if args.dry_run:
        stats = corpus.scan(data_file)
        logger.info(
            "统计：%d 篇文档 / %d 万正文字 / 有日期 %d 篇 / %d 个栏目",
            stats["documents"],
            int(stats["body_chars"]) // 10000,
            stats["with_date"],
            stats["columns"],
        )
        for name, count in stats["top_columns"]:
            logger.info("  栏目 %s：%d 篇", name, count)
        for document in list(corpus.iter_documents(data_file, limit=max(args.preview, 0)))[: args.preview]:
            logger.info("预览：%s｜正文 %d 字", document.header_line(), len(document.body))
        logger.info("--dry-run 模式，未写入数据库。")
        return 0

    if not args.skip_ingest:
        try:
            _ingest(
                settings,
                data_file,
                chunk_size=chunk_size,
                overlap=overlap,
                batch_size=max(1, args.batch_size),
                limit=args.limit,
                reset=args.reset,
            )
        except DatabaseError as exc:
            logger.error("%s", exc)
            return 1

    if not args.skip_index:
        try:
            index = _build_index(settings, limit=args.limit)
        except (DatabaseError, RuntimeError) as exc:
            logger.error("建立索引失败：%s", exc)
            return 1
        total = db.count_chunks(settings)
        skipped_empty = int(index.params.get("skipped_empty", 0))
        logger.info(
            "索引就绪：%d 块 / %d 词（数据库 %d 块，空块跳过 %d）→ %s",
            index.n_rows,
            index.n_terms,
            total,
            skipped_empty,
            settings.index_dir,
        )
        if total != index.n_rows + skipped_empty:
            logger.warning(
                "索引行数与数据库行数不一致（%d + %d ≠ %d），"
                "可能用了 --limit 或入库后有新增数据，请重跑一次",
                index.n_rows,
                skipped_empty,
                total,
            )
        logger.info("提示：界面进程需要重启（或热加载）后才能使用新索引。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
