"""MySQL 访问层：连接、建库建表、文档块读写。

所有 SQL 均使用参数化查询；表名来自 .env 且经过白名单校验，
仅用于拼接标识符（MySQL 不支持对表名做参数绑定）。

表结构见 sql/schema.sql：每个文本块携带文档级元数据
（title / column_name / publish_date / source_url），
检索时可以按栏目与日期过滤，回答里可以给出原文链接。
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Iterator, Sequence

import mysql.connector
from mysql.connector import Error as MySQLError

from .config import SCHEMA_FILE, Settings

logger = logging.getLogger(__name__)

# 一次插入的字段顺序（供 INSERT 使用）
INSERT_FIELDS = (
    "doc_id",
    "chunk_index",
    "title",
    "column_name",
    "publish_date",
    "source_url",
    "source",
    "content",
    "content_hash",
)


class DatabaseError(RuntimeError):
    """数据库相关错误（统一包装成可读中文提示）。"""


def _connect_kwargs(settings: Settings, with_database: bool = True) -> dict:
    kwargs = {
        "host": settings.db_host,
        "port": settings.db_port,
        "user": settings.db_user,
        "password": settings.db_password,
        "charset": "utf8mb4",
        "use_unicode": True,
        "connection_timeout": 10,
    }
    if with_database:
        kwargs["database"] = settings.db_name
    return kwargs


@contextmanager
def connect(settings: Settings, with_database: bool = True) -> Iterator[mysql.connector.MySQLConnection]:
    """上下文管理器的数据库连接，异常统一转成 DatabaseError。"""
    try:
        conn = mysql.connector.connect(**_connect_kwargs(settings, with_database))
    except MySQLError as exc:
        target = f"{settings.db_host}:{settings.db_port}"
        raise DatabaseError(
            f"无法连接 MySQL（{target}）：{exc}\n"
            "排查建议：\n"
            "  1) 确认 MySQL 服务已启动（Windows 服务里看 MySQL80）；\n"
            "  2) 检查 .env 中 DB_HOST / DB_PORT / DB_USER / DB_PASSWORD 是否正确；\n"
            "  3) 确认该账号有权限访问库 "
            f"{settings.db_name}（或具备 CREATE DATABASE 权限）。"
        ) from exc
    try:
        yield conn
    finally:
        try:
            conn.close()
        except MySQLError:  # pragma: no cover - 关闭失败无需中断主流程
            pass


def ensure_database(settings: Settings) -> None:
    """确保数据库存在；没有建库权限时给出提示并继续。"""
    try:
        with connect(settings, with_database=False) as conn:
            cursor = conn.cursor()
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{settings.db_name}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
            conn.commit()
            cursor.close()
    except DatabaseError:
        raise
    except MySQLError as exc:
        logger.warning(
            "自动创建数据库失败（%s）。若库已存在可忽略；否则请手动执行："
            "CREATE DATABASE %s CHARACTER SET utf8mb4;",
            exc,
            settings.db_name,
        )


def _load_schema_statements(settings: Settings) -> list[str]:
    """读取 schema.sql，替换表名占位符并拆成单条语句。"""
    if not SCHEMA_FILE.is_file():
        raise DatabaseError(f"找不到建表脚本：{SCHEMA_FILE}")
    raw = SCHEMA_FILE.read_text(encoding="utf-8")
    lines = [line for line in raw.splitlines() if not line.strip().startswith("--")]
    body = "\n".join(lines)
    statements = [stmt.strip() for stmt in body.split(";") if stmt.strip()]
    return [stmt.format(table=settings.table_name) for stmt in statements]


def ensure_schema(settings: Settings, reset: bool = False) -> None:
    """建库建表。reset=True 时先 DROP 旧表（会清空既有文档块）。"""
    ensure_database(settings)
    with connect(settings) as conn:
        cursor = conn.cursor()
        try:
            if reset:
                logger.warning("正在删除旧表 `%s` 并重建…", settings.table_name)
                cursor.execute(f"DROP TABLE IF EXISTS `{settings.table_name}`")
            for statement in _load_schema_statements(settings):
                cursor.execute(statement)
            conn.commit()
            logger.info("数据表 `%s` 就绪。", settings.table_name)
        except MySQLError as exc:
            raise DatabaseError(f"建表失败：{exc}") from exc
        finally:
            cursor.close()


def count_chunks(settings: Settings) -> int:
    """统计知识库中的文本块数量。"""
    with connect(settings) as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(f"SELECT COUNT(*) FROM `{settings.table_name}`")
            row = cursor.fetchone()
            return int(row[0]) if row else 0
        except MySQLError as exc:
            raise DatabaseError(
                f"查询 `{settings.table_name}` 失败：{exc}\n"
                "若提示表不存在，请先执行：python scripts/build_index.py"
            ) from exc
        finally:
            cursor.close()


def table_columns(settings: Settings) -> set[str]:
    """返回现有表的列名集合（用于识别旧版表结构）。"""
    with connect(settings) as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(f"SHOW COLUMNS FROM `{settings.table_name}`")
            return {str(row[0]).lower() for row in cursor.fetchall()}
        except MySQLError:
            return set()
        finally:
            cursor.close()


def insert_chunks(settings: Settings, rows: Sequence[tuple], batch_size: int = 500) -> int:
    """批量写入文档块。

    每行顺序为 INSERT_FIELDS：doc_id, chunk_index, title, column_name,
    publish_date, source_url, source, content, content_hash。
    唯一键 (doc_id, chunk_index) 保证重复导入幂等。
    """
    if not rows:
        return 0
    placeholders = ", ".join(["%s"] * len(INSERT_FIELDS))
    sql = (
        f"INSERT IGNORE INTO `{settings.table_name}` "
        f"({', '.join(f'`{field}`' for field in INSERT_FIELDS)}) VALUES ({placeholders})"
    )
    inserted = 0
    with connect(settings) as conn:
        cursor = conn.cursor()
        try:
            for start in range(0, len(rows), batch_size):
                batch = rows[start : start + batch_size]
                cursor.executemany(sql, batch)
                conn.commit()
                affected = cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0
                inserted += affected
            return inserted
        except MySQLError as exc:
            conn.rollback()
            raise DatabaseError(f"写入文档块失败：{exc}") from exc
        finally:
            cursor.close()


def iter_chunks_for_index(
    settings: Settings,
    batch_size: int = 2000,
) -> Iterator[tuple[int, str, str, str]]:
    """流式产出 (id, content, column_name, publish_date)，供建索引时分词。

    使用非缓冲游标（服务端逐批取回），避免一次把 6 万块正文读进内存。
    注意：mysql-connector 的 C 扩展只接受 ``buffered`` 参数，
    纯 Python 实现才支持 ``name=``，这里统一用 buffered=False。
    """
    with connect(settings) as conn:
        try:
            cursor = conn.cursor(buffered=False)
        except TypeError:  # pragma: no cover - 老版本纯 Python 实现
            cursor = conn.cursor()
        try:
            cursor.execute(
                f"SELECT id, content, column_name, publish_date FROM `{settings.table_name}` "
                "ORDER BY id ASC"
            )
            while True:
                batch = cursor.fetchmany(batch_size)
                if not batch:
                    break
                for row_id, content, column_name, publish_date in batch:
                    yield (
                        int(row_id),
                        str(content),
                        str(column_name or ""),
                        str(publish_date or ""),
                    )
        except MySQLError as exc:
            raise DatabaseError(f"读取文档块失败：{exc}") from exc
        finally:
            cursor.close()


def fetch_by_ids(settings: Settings, ids: Sequence[int]) -> dict[int, dict]:
    """按主键批量取回文本块（检索命中后回填正文与元数据）。"""
    if not ids:
        return {}
    placeholders = ", ".join(["%s"] * len(ids))
    sql = (
        f"SELECT id, doc_id, chunk_index, title, column_name, publish_date, "
        f"source_url, source, content FROM `{settings.table_name}` WHERE id IN ({placeholders})"
    )
    with connect(settings) as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(sql, list(ids))
            return {
                int(row[0]): {
                    "id": int(row[0]),
                    "doc_id": int(row[1]),
                    "chunk_index": int(row[2]),
                    "title": str(row[3] or ""),
                    "column": str(row[4] or ""),
                    "date": str(row[5] or ""),
                    "url": str(row[6] or ""),
                    "source": str(row[7] or ""),
                    "content": str(row[8] or ""),
                }
                for row in cursor.fetchall()
            }
        except MySQLError as exc:
            raise DatabaseError(f"读取命中块失败：{exc}") from exc
        finally:
            cursor.close()


def distinct_columns(settings: Settings) -> list[str]:
    """列出知识库中的栏目（供界面筛选与自检）。"""
    with connect(settings) as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(
                f"SELECT column_name, COUNT(*) AS c FROM `{settings.table_name}` "
                "WHERE column_name <> '' GROUP BY column_name ORDER BY c DESC"
            )
            return [str(row[0]) for row in cursor.fetchall()]
        except MySQLError as exc:
            raise DatabaseError(f"读取栏目列表失败：{exc}") from exc
        finally:
            cursor.close()
