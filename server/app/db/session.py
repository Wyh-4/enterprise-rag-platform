"""数据库引擎与迁移：SQLite 默认（WAL/外键/静态池），DATABASE_URL 可切 MySQL 8。"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from datetime import UTC
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from ..core.config import get_settings

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"

engine: Engine | None = None
_factory: sessionmaker | None = None


class _SessionProxy:
    """会话工厂代理：始终可调用；引擎延迟初始化后自动解析真实工厂。

    避免「import 时绑定 None，init_engine 后旧引用失效」问题
    （服务模块在应用装配前 import，而引擎在 lifespan 中初始化）。
    """

    def __call__(self) -> Session:
        factory = _factory or sessionmaker(bind=get_engine())
        return factory()


SessionLocal = _SessionProxy()


def _sqlite_engine(database_url: str) -> Engine:
    path = database_url.removeprefix("sqlite:///")
    parent = Path(path).parent
    if parent and not parent.exists():
        parent.mkdir(parents=True, exist_ok=True)
    # 注意：DATA-MODEL §4.4 建议 StaticPool，但 StaticPool + check_same_thread=False
    # 会让任务 worker 与请求线程共享同一连接（sqlite3.InterfaceError）；改用
    # QueuePool 保证线程间连接隔离（WAL + busy_timeout 处理写并发）。
    return create_engine(
        database_url,
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=QueuePool,
        pool_size=5,
        max_overflow=10,
    )


def _mysql_engine(database_url: str) -> Engine:
    return create_engine(
        database_url,
        poolclass=QueuePool,
        pool_size=10,
        max_overflow=20,
        pool_pre_ping=True,
        pool_recycle=3600,
    )


def init_engine() -> Engine:
    """初始化引擎（进程内一次）。"""
    global engine, _factory
    settings = get_settings()
    url = settings.database_url_resolved
    is_sqlite = url.startswith("sqlite")
    engine = _sqlite_engine(url) if is_sqlite else _mysql_engine(url)

    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record) -> None:  # noqa: ANN001
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.close()

    _factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    return engine


def get_engine() -> Engine:
    if engine is None:
        return init_engine()
    return engine


def get_session() -> Iterator[Session]:
    """FastAPI 依赖：请求级会话。"""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


# 契约命名（ARCHITECTURE §3.2）：get_session 依赖
get_db = get_session


def run_migrations() -> None:
    """内置轻量迁移器：顺序执行 migrations/NNN_*.sql，记录 schema_version。

    每个迁移文件可用 `-- @sqlite` / `-- @mysql` 分段标记方言专属 DDL；
    无标记的语句在两库通用执行。
    """
    db = get_engine()
    is_sqlite = db.dialect.name == "sqlite"
    with db.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS schema_version ("
                "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
        )
        current = conn.execute(text("SELECT COALESCE(MAX(version), 0) FROM schema_version")).scalar()
    applied = int(current or 0)

    files = sorted(MIGRATIONS_DIR.glob("[0-9]*.sql"))
    for path in files:
        version = int(path.name.split("_", 1)[0])
        if version <= applied:
            continue
        dialect, statements = _parse_migration(path, is_sqlite)
        with db.begin() as conn:
            for statement in statements:
                conn.execute(text(statement))
            conn.execute(
                text("INSERT INTO schema_version (version, applied_at) VALUES (:v, :t)"),
                {"v": version, "t": _now_str()},
            )
        logger.info("迁移 %s 完成（%d 条语句）", path.name, len(statements))


_MARKER_RE = re.compile(r"^\s*--\s*@(sqlite|mysql)\s*$")


def _parse_migration(path: Path, is_sqlite: bool) -> tuple[str, list[str]]:
    """解析迁移文件：按 @sqlite/@mysql 分段过滤，剥离注释与空行。"""
    wanted = "sqlite" if is_sqlite else "mysql"
    generic: list[str] = []
    sections: dict[str, list[str]] = {"sqlite": [], "mysql": []}
    active = "generic"
    buffer: list[str] = []

    def flush() -> None:
        statement = "\n".join(line.strip() for line in buffer if line.strip())
        if statement:
            (generic if active == "generic" else sections[active]).append(statement)
        buffer.clear()

    for raw in path.read_text(encoding="utf-8").splitlines():
        match = _MARKER_RE.match(raw)
        if match:
            flush()
            active = match.group(1)
            continue
        line = raw.split("--", 1)[0] if not raw.lstrip().startswith("--") else ""
        if line.strip():
            buffer.append(line)
        else:
            flush()
    flush()
    statements = list(generic)
    if not is_sqlite or not sections["sqlite"]:
        statements.extend(sections.get(wanted, []))
    else:
        statements.extend(sections["sqlite"])
    if sections["sqlite"] and sections["mysql"] and not sections.get(wanted):
        raise RuntimeError(f"迁移文件 {path.name} 缺少 @{wanted} 分段")
    return wanted, statements


def _now_str() -> str:
    from datetime import datetime

    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
