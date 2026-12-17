"""迁移器测试：方言分段解析、表名与 ORM 模型一致性、幂等执行。"""

from __future__ import annotations

import re

from server.app.db.models import Base
from server.app.db.session import MIGRATIONS_DIR, _parse_migration


def _table_names(sql: str) -> set[str]:
    return {
        match.group(1)
        for match in re.finditer(r"CREATE TABLE\s+([`\"\w]+)", sql, re.IGNORECASE)
    }


def test_migration_file_exists_and_versioned():
    files = sorted(MIGRATIONS_DIR.glob("[0-9]*.sql"))
    assert files, "migrations 目录缺少迁移文件"
    assert files[0].name == "001_init.sql"


def test_sqlite_section_parses_all_tables():
    path = MIGRATIONS_DIR / "001_init.sql"
    dialect, statements = _parse_migration(path, is_sqlite=True)
    assert dialect == "sqlite"
    merged = " ".join(statements)
    tables = _table_names(merged)
    assert tables == set(Base.metadata.tables.keys()) - {"schema_version"}


def test_mysql_section_parses_all_tables():
    path = MIGRATIONS_DIR / "001_init.sql"
    _dialect, statements = _parse_migration(path, is_sqlite=False)
    merged = " ".join(statements)
    tables = _table_names(merged)
    assert tables == set(Base.metadata.tables.keys()) - {"schema_version"}


def test_migrations_idempotent():
    from server.app.db.session import get_engine, run_migrations

    engine = get_engine()
    run_migrations()  # 已应用则跳过（schema_version 记录）
    from sqlalchemy import inspect

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert set(Base.metadata.tables.keys()) <= tables
    assert "schema_version" in tables


def test_model_field_parity_with_contract():
    """模型表清单与 DATA-MODEL §1 一致（11 表）。"""
    expected = {
        "users", "refresh_tokens", "knowledge_bases", "kb_members", "documents",
        "chunks", "conversations", "messages", "audit_logs", "settings", "jobs",
    }
    assert set(Base.metadata.tables.keys()) == expected
