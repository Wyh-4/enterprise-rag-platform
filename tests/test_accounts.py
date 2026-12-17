"""账号与个人数据层测试：密码哈希、输入校验、按用户隔离的 SQL 条件。

不需要 MySQL：写操作用伪连接替代 ``rag.accounts.connect``。
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import pytest

from rag import accounts
from rag.accounts import (
    AccountError,
    hash_password,
    validate_password,
    validate_username,
    verify_password,
)
from rag.config import Settings


def make_settings(**overrides) -> Settings:
    base = {
        "api_key": "test-key",
        "api_url": "http://example.invalid/v1/chat/completions",
        "model_name": "test-model",
        "temperature": 0.0,
        "max_tokens": 256,
        "request_timeout": 10,
        "db_host": "localhost",
        "db_port": 3306,
        "db_user": "root",
        "db_password": "test",
        "db_name": "test_db",
        "table_name": "doc_chunks",
        "top_k": 2,
        "score_threshold": 0.0,
        "alpha": 0.6,
        "bm25_k1": 1.5,
        "bm25_b": 0.75,
        "index_dir": Path("index"),
        "min_df": 1,
        "max_features": 1000,
        "chunk_size": 600,
        "chunk_overlap": 90,
        "data_file": Path("xjy_corpus.txt"),
        "source_name": "xjy_corpus.txt",
        "user_dict": Path("data/userdict.txt"),
        "history_turns": 2,
        "show_sources": True,
        "session_ttl_seconds": 3600,
        "server_name": "127.0.0.1",
        "server_port": 7860,
        "share": False,
        "log_level": "INFO",
    }
    base.update(overrides)
    return Settings(**base)


class FakeCursor:
    def __init__(self, conn: "FakeConnection") -> None:
        self.conn = conn
        self.rowcount = 0
        self.lastrowid = 0

    def execute(self, sql, params=()):
        self.conn.executed.append((str(sql), tuple(params)))
        self.rowcount = self.conn.rowcount
        self.lastrowid = self.conn.lastrowid

    def fetchall(self):
        return list(self.conn.rows)

    def fetchone(self):
        return self.conn.rows[0] if self.conn.rows else None

    def close(self):
        pass


class FakeConnection:
    def __init__(self, rows=(), rowcount=1, lastrowid=7) -> None:
        self.rows = list(rows)
        self.rowcount = rowcount
        self.lastrowid = lastrowid
        self.executed: list[tuple[str, tuple]] = []

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


@pytest.fixture()
def fake_db(monkeypatch):
    conn = FakeConnection()

    @contextmanager
    def _connect(settings, with_database=True):
        yield conn

    monkeypatch.setattr(accounts, "connect", _connect)
    return conn


# ---------------------------------------------------------------------- #
# 密码与输入校验
# ---------------------------------------------------------------------- #
def test_hash_password_is_salted_and_verifiable():
    first = hash_password("secret123")
    second = hash_password("secret123")

    assert first != second
    assert first.startswith("pbkdf2_sha256$")
    assert verify_password("secret123", first)
    assert verify_password("secret123", second)
    assert not verify_password("wrong", first)


def test_verify_password_rejects_broken_format():
    assert not verify_password("secret123", "")
    assert not verify_password("secret123", "md5$1$aa$bb")
    assert not verify_password("secret123", "pbkdf2_sha256$not-a-number$aa$bb")


def test_validate_username_rules():
    assert validate_username("  alice_01  ") == "alice_01"
    assert validate_username("张三") == "张三"
    for bad in ("", "a", "a" * 33, "bad name", "bad-name", "bad!"):
        with pytest.raises(AccountError):
            validate_username(bad)


def test_validate_password_rules():
    assert validate_password("123456") == "123456"
    with pytest.raises(AccountError):
        validate_password("12345")
    with pytest.raises(AccountError):
        validate_password("x" * 129)


# ---------------------------------------------------------------------- #
# 用户
# ---------------------------------------------------------------------- #
def test_first_user_becomes_admin(fake_db):
    fake_db.rows = [(0,)]

    user = accounts.create_user(make_settings(), "alice", "secret123")

    assert user["role"] == "admin"
    assert fake_db.executed[-1][1][2] == "admin"
    assert "pbkdf2_sha256$" in fake_db.executed[-1][1][1]


def test_later_user_keeps_regular_role(fake_db):
    fake_db.rows = [(3,)]

    user = accounts.create_user(make_settings(), "bob", "secret123")

    assert user["role"] == "user"


def test_authenticate_returns_none_for_wrong_password(fake_db):
    fake_db.rows = [(1, "alice", hash_password("secret123"), "user", 1)]

    assert accounts.authenticate(make_settings(), "alice", "wrong") is None
    assert not any("UPDATE" in sql for sql, _ in fake_db.executed)


def test_authenticate_updates_last_login(fake_db):
    fake_db.rows = [(1, "alice", hash_password("secret123"), "admin", 1)]

    user = accounts.authenticate(make_settings(), "alice", "secret123")

    assert user == {"id": 1, "username": "alice", "role": "admin", "is_active": True}
    assert any("last_login" in sql for sql, _ in fake_db.executed)


def test_authenticate_rejects_disabled_account(fake_db):
    fake_db.rows = [(1, "alice", hash_password("secret123"), "user", 0)]

    with pytest.raises(AccountError, match="禁用"):
        accounts.authenticate(make_settings(), "alice", "secret123")


def test_set_user_active_reports_missing_user(fake_db):
    fake_db.rowcount = 0
    with pytest.raises(AccountError, match="用户不存在"):
        accounts.set_user_active(make_settings(), 99, False)


# ---------------------------------------------------------------------- #
# 个人片段：读写都必须带 user_id
# ---------------------------------------------------------------------- #
def test_update_snippet_is_scoped_to_owner(fake_db):
    accounts.update_snippet(
        make_settings(), user_id=42, snippet_id=5, title="标题", content="正文", source="来源"
    )

    sql, params = fake_db.executed[-1]
    assert "WHERE id = %s AND user_id = %s" in sql
    assert params[-1] == 42
    assert params[-2] == 5


def test_delete_snippet_is_scoped_to_owner(fake_db):
    accounts.delete_snippet(make_settings(), user_id=42, snippet_id=5)

    sql, params = fake_db.executed[-1]
    assert "AND user_id = %s" in sql
    assert params == (5, 42)


def test_create_snippet_rejects_empty_content():
    with pytest.raises(AccountError, match="不能为空"):
        accounts.create_snippet(make_settings(), user_id=1, title="t", content="   ")


# ---------------------------------------------------------------------- #
# 对话历史：写入与读取都必须校验会话归属
# ---------------------------------------------------------------------- #
def test_append_message_is_scoped_to_owner(fake_db):
    accounts.append_message(make_settings(), user_id=42, conversation_id=5, role="user", content="你好")

    sql, params = fake_db.executed[0]
    assert "WHERE id = %s AND user_id = %s" in sql
    assert params[-1] == 42
    assert params[-2] == 5


def test_append_message_rejects_foreign_conversation(fake_db):
    fake_db.rowcount = 0
    with pytest.raises(AccountError, match="无权写入"):
        accounts.append_message(make_settings(), user_id=42, conversation_id=5, role="user", content="你好")


def test_list_messages_joins_owner(fake_db):
    fake_db.rows = [("user", "问题"), ("assistant", "回答")]

    messages = accounts.list_messages(make_settings(), user_id=42, conversation_id=5)

    sql, params = fake_db.executed[-1]
    assert "c.user_id = %s" in sql
    assert params == (5, 42)
    assert messages == [
        {"role": "user", "content": "问题"},
        {"role": "assistant", "content": "回答"},
    ]


def test_rename_and_delete_conversation_are_scoped(fake_db):
    accounts.rename_conversation(make_settings(), user_id=42, conversation_id=5, title="新标题")
    rename_sql, rename_params = fake_db.executed[-1]
    assert "AND user_id = %s" in rename_sql
    assert rename_params == ("新标题", 5, 42)

    accounts.delete_conversation(make_settings(), user_id=42, conversation_id=5)
    delete_sql, delete_params = fake_db.executed[-1]
    assert "AND user_id = %s" in delete_sql
    assert delete_params == (5, 42)


def test_append_message_rejects_invalid_role(fake_db):
    with pytest.raises(AccountError, match="非法消息角色"):
        accounts.append_message(make_settings(), user_id=1, conversation_id=1, role="system", content="x")