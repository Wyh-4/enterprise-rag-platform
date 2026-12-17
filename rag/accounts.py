"""账号体系与个人数据访问层。

职责：
1. 用户注册 / 登录 / 改密 / 启用禁用 / 删除（PBKDF2 加盐哈希，不新增依赖）；
2. 个人知识库片段的增删改查；
3. 对话历史（会话 + 消息）的增删改查。

所有按用户隔离的 SQL 都显式带上 ``user_id`` 条件，避免越权读写他人数据；
所有值均使用参数化查询，表名为固定常量（不经用户输入）。
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
from typing import Any, Sequence


from mysql.connector import Error as MySQLError

from .config import PROJECT_ROOT, Settings
from .db import DatabaseError, connect

logger = logging.getLogger(__name__)

USERS_TABLE = "rag_users"
SNIPPETS_TABLE = "rag_user_snippets"
CONVERSATIONS_TABLE = "rag_conversations"
MESSAGES_TABLE = "rag_messages"
ACCOUNTS_SQL_FILE = PROJECT_ROOT / "sql" / "accounts.sql"

USERNAME_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fff]{2,32}$")
ROLES = {"user", "admin"}
MIN_PASSWORD_LENGTH = 6
PBKDF2_ITERATIONS = 200_000
PBKDF2_ALGORITHM = "pbkdf2_sha256"


class AccountError(RuntimeError):
    """账号/个人数据相关错误（统一转成可读中文提示）。"""


# ---------------------------------------------------------------------- #
# 密码与输入校验
# ---------------------------------------------------------------------- #
def validate_username(username: str) -> str:
    """校验并返回规范化的用户名。"""
    username = (username or "").strip()
    if not USERNAME_RE.match(username):
        raise AccountError("用户名需为 2~32 位字母、数字、下划线或中文。")
    return username


def validate_password(password: str) -> str:
    """校验密码强度（只做最小长度限制，口令由 PBKDF2 加盐保存）。"""
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
        raise AccountError(f"密码至少需要 {MIN_PASSWORD_LENGTH} 位。")
    if len(password) > 128:
        raise AccountError("密码不能超过 128 位。")
    return password


def hash_password(password: str) -> str:
    """PBKDF2-HMAC-SHA256 加盐哈希，格式：算法$迭代次数$盐$摘要。"""
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS
    )
    return f"{PBKDF2_ALGORITHM}${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """校验密码与库中摘要是否一致；格式非法时返回 False。"""
    try:
        algorithm, iterations, salt_hex, digest_hex = str(stored).split("$", 3)
        if algorithm != PBKDF2_ALGORITHM:
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            int(iterations),
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


# ---------------------------------------------------------------------- #
# 通用查询
# ---------------------------------------------------------------------- #
def _read_statements() -> list[str]:
    """读取并拆分账号建表脚本中的 SQL 语句。"""
    if not ACCOUNTS_SQL_FILE.is_file():
        raise AccountError(f"找不到建表脚本：{ACCOUNTS_SQL_FILE}")
    raw = ACCOUNTS_SQL_FILE.read_text(encoding="utf-8")
    lines = [line for line in raw.splitlines() if not line.strip().startswith("--")]
    body = "\n".join(lines)
    return [stmt.strip() for stmt in body.split(";") if stmt.strip()]


def ensure_account_schema(settings: Settings) -> None:
    """幂等创建账号相关表（不影响知识库表，也不会删除任何用户数据）。"""
    statements = _read_statements()
    with connect(settings) as conn:
        cursor = conn.cursor()
        try:
            for statement in statements:
                cursor.execute(statement)
            conn.commit()
            logger.info("账号相关数据表就绪。")
        except MySQLError as exc:
            conn.rollback()
            raise DatabaseError(f"创建账号数据表失败：{exc}") from exc
        finally:
            cursor.close()


def _fetch_all(settings: Settings, sql: str, params: Sequence[Any] = ()) -> list[tuple]:
    with connect(settings) as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(sql, tuple(params))
            return list(cursor.fetchall())
        except MySQLError as exc:
            raise DatabaseError(f"查询失败：{exc}") from exc
        finally:
            cursor.close()


def _fetch_one(settings: Settings, sql: str, params: Sequence[Any] = ()) -> tuple | None:
    rows = _fetch_all(settings, sql, params)
    return rows[0] if rows else None


def _execute(settings: Settings, sql: str, params: Sequence[Any] = ()) -> tuple[int, int]:
    """执行写操作，返回 (受影响行数, 自增主键)。"""
    with connect(settings) as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(sql, tuple(params))
            conn.commit()
            return int(cursor.rowcount or 0), int(cursor.lastrowid or 0)
        except MySQLError as exc:
            conn.rollback()
            raise DatabaseError(f"写入失败：{exc}") from exc
        finally:
            cursor.close()


def _user_view(row: Sequence[Any]) -> dict[str, Any]:
    """把用户行转成字典（不含密码摘要）。"""
    return {
        "id": int(row[0]),
        "username": str(row[1]),
        "role": str(row[2]),
        "is_active": bool(row[3]),
        "create_time": str(row[4]) if row[4] is not None else "",
        "last_login": str(row[5]) if row[5] is not None else "",
    }


_USER_COLUMNS = "id, username, role, is_active, create_time, last_login"


# ---------------------------------------------------------------------- #
# 用户 CRUD
# ---------------------------------------------------------------------- #
def create_user(
    settings: Settings, username: str, password: str, role: str = "user"
) -> dict[str, Any]:
    """注册用户。库中第一个用户自动成为管理员。"""
    username = validate_username(username)
    validate_password(password)
    if role not in ROLES:
        raise AccountError(f"非法角色：{role}")

    sql_check = f"SELECT COUNT(*) FROM `{USERS_TABLE}`"
    count_row = _fetch_one(settings, sql_check)
    total = int(count_row[0]) if count_row else 0
    effective_role = "admin" if total == 0 else role

    sql = (
        f"INSERT INTO `{USERS_TABLE}` (username, password_hash, role) "
        "VALUES (%s, %s, %s)"
    )
    try:
        _, user_id = _execute(
            settings, sql, (username, hash_password(password), effective_role)
        )
    except DatabaseError as exc:
        if "Duplicate entry" in str(exc):
            raise AccountError("该用户名已被注册，请换一个。") from exc
        raise

    logger.info("新用户注册：%s（%s）", username, effective_role)
    return {
        "id": user_id,
        "username": username,
        "role": effective_role,
        "is_active": True,
        "create_time": "",
        "last_login": "",
    }


def authenticate(settings: Settings, username: str, password: str) -> dict[str, Any] | None:
    """校验用户名与密码。密码错误返回 None；账号被禁用抛 AccountError。"""
    username = (username or "").strip()
    if not username or not password:
        return None

    row = _fetch_one(
        settings,
        f"SELECT id, username, password_hash, role, is_active FROM `{USERS_TABLE}` "
        "WHERE username = %s",
        (username,),
    )
    if row is None or not verify_password(password, str(row[2])):
        return None
    if not bool(row[4]):
        raise AccountError("该账号已被管理员禁用，请联系管理员。")

    _execute(
        settings,
        f"UPDATE `{USERS_TABLE}` SET last_login = CURRENT_TIMESTAMP WHERE id = %s",
        (int(row[0]),),
    )
    return {"id": int(row[0]), "username": str(row[1]), "role": str(row[3]), "is_active": True}


def get_user(settings: Settings, user_id: int) -> dict[str, Any] | None:
    row = _fetch_one(
        settings,
        f"SELECT {_USER_COLUMNS} FROM `{USERS_TABLE}` WHERE id = %s",
        (user_id,),
    )
    return _user_view(row) if row else None


def get_user_by_username(settings: Settings, username: str) -> dict[str, Any] | None:
    row = _fetch_one(
        settings,
        f"SELECT {_USER_COLUMNS} FROM `{USERS_TABLE}` WHERE username = %s",
        ((username or "").strip(),),
    )
    return _user_view(row) if row else None


def list_users(settings: Settings) -> list[dict[str, Any]]:
    rows = _fetch_all(
        settings,
        f"SELECT {_USER_COLUMNS} FROM `{USERS_TABLE}` ORDER BY id ASC",
    )
    return [_user_view(row) for row in rows]


def set_user_active(settings: Settings, user_id: int, active: bool) -> None:
    affected, _ = _execute(
        settings,
        f"UPDATE `{USERS_TABLE}` SET is_active = %s WHERE id = %s",
        (1 if active else 0, user_id),
    )
    if affected == 0:
        raise AccountError("用户不存在。")


def set_user_role(settings: Settings, user_id: int, role: str) -> None:
    if role not in ROLES:
        raise AccountError(f"非法角色：{role}")
    affected, _ = _execute(
        settings,
        f"UPDATE `{USERS_TABLE}` SET role = %s WHERE id = %s",
        (role, user_id),
    )
    if affected == 0:
        raise AccountError("用户不存在。")


def change_password(
    settings: Settings, user_id: int, old_password: str, new_password: str
) -> None:
    """用户自助修改密码：先校验旧密码。"""
    validate_password(new_password)
    row = _fetch_one(
        settings,
        f"SELECT password_hash FROM `{USERS_TABLE}` WHERE id = %s",
        (user_id,),
    )
    if row is None:
        raise AccountError("用户不存在。")
    if not verify_password(old_password, str(row[0])):
        raise AccountError("原密码不正确。")

    affected, _ = _execute(
        settings,
        f"UPDATE `{USERS_TABLE}` SET password_hash = %s WHERE id = %s",
        (hash_password(new_password), user_id),
    )
    if affected == 0:
        raise AccountError("密码修改失败，请重试。")


def delete_user(settings: Settings, user_id: int) -> None:
    """删除用户；其片段、会话、消息由外键级联删除。"""
    affected, _ = _execute(
        settings, f"DELETE FROM `{USERS_TABLE}` WHERE id = %s", (user_id,)
    )
    if affected == 0:
        raise AccountError("用户不存在。")


# ---------------------------------------------------------------------- #
# 个人知识库片段 CRUD
# ---------------------------------------------------------------------- #
def create_snippet(
    settings: Settings, user_id: int, title: str, content: str, source: str = ""
) -> int:
    title = (title or "").strip()
    content = (content or "").strip()
    source = (source or "").strip()
    if not content:
        raise AccountError("片段内容不能为空。")
    if not title:
        title = content[:30]
    if len(title) > 120:
        title = title[:120]
    if len(source) > 255:
        source = source[:255]

    _, snippet_id = _execute(
        settings,
        f"INSERT INTO `{SNIPPETS_TABLE}` (user_id, title, source, content) "
        "VALUES (%s, %s, %s, %s)",
        (user_id, title, source, content),
    )
    return snippet_id


def list_snippets(settings: Settings, user_id: int) -> list[dict[str, Any]]:
    rows = _fetch_all(
        settings,
        f"SELECT id, title, source, content, create_time, update_time "
        f"FROM `{SNIPPETS_TABLE}` WHERE user_id = %s ORDER BY update_time DESC, id DESC",
        (user_id,),
    )
    return [
        {
            "id": int(row[0]),
            "title": str(row[1]),
            "source": str(row[2]),
            "content": str(row[3]),
            "create_time": str(row[4]),
            "update_time": str(row[5]),
        }
        for row in rows
    ]


def get_snippet(settings: Settings, user_id: int, snippet_id: int) -> dict[str, Any] | None:
    row = _fetch_one(
        settings,
        f"SELECT id, title, source, content, create_time, update_time "
        f"FROM `{SNIPPETS_TABLE}` WHERE id = %s AND user_id = %s",
        (snippet_id, user_id),
    )
    if row is None:
        return None
    return {
        "id": int(row[0]),
        "title": str(row[1]),
        "source": str(row[2]),
        "content": str(row[3]),
        "create_time": str(row[4]),
        "update_time": str(row[5]),
    }


def update_snippet(
    settings: Settings, user_id: int, snippet_id: int, title: str, content: str, source: str = ""
) -> None:
    title = (title or "").strip()
    content = (content or "").strip()
    source = (source or "").strip()
    if not content:
        raise AccountError("片段内容不能为空。")
    if not title:
        title = content[:30]
    if len(title) > 120:
        title = title[:120]
    if len(source) > 255:
        source = source[:255]

    affected, _ = _execute(
        settings,
        f"UPDATE `{SNIPPETS_TABLE}` SET title = %s, source = %s, content = %s "
        "WHERE id = %s AND user_id = %s",
        (title, source, content, snippet_id, user_id),
    )
    if affected == 0:
        raise AccountError("片段不存在或无权修改。")


def delete_snippet(settings: Settings, user_id: int, snippet_id: int) -> None:
    affected, _ = _execute(
        settings,
        f"DELETE FROM `{SNIPPETS_TABLE}` WHERE id = %s AND user_id = %s",
        (snippet_id, user_id),
    )
    if affected == 0:
        raise AccountError("片段不存在或无权删除。")


# ---------------------------------------------------------------------- #
# 对话历史 CRUD
# ---------------------------------------------------------------------- #
def create_conversation(settings: Settings, user_id: int, title: str = "新会话") -> int:
    title = (title or "").strip() or "新会话"
    if len(title) > 120:
        title = title[:120]
    _, conversation_id = _execute(
        settings,
        f"INSERT INTO `{CONVERSATIONS_TABLE}` (user_id, title) VALUES (%s, %s)",
        (user_id, title),
    )
    return conversation_id


def list_conversations(settings: Settings, user_id: int) -> list[dict[str, Any]]:
    rows = _fetch_all(
        settings,
        "SELECT c.id, c.title, c.create_time, c.update_time, "
        f"(SELECT COUNT(*) FROM `{MESSAGES_TABLE}` m WHERE m.conversation_id = c.id) "
        f"FROM `{CONVERSATIONS_TABLE}` c WHERE c.user_id = %s "
        "ORDER BY c.update_time DESC, c.id DESC",
        (user_id,),
    )
    return [
        {
            "id": int(row[0]),
            "title": str(row[1]),
            "create_time": str(row[2]),
            "update_time": str(row[3]),
            "message_count": int(row[4]),
        }
        for row in rows
    ]


def get_conversation(
    settings: Settings, user_id: int, conversation_id: int
) -> dict[str, Any] | None:
    row = _fetch_one(
        settings,
        f"SELECT id, title, create_time, update_time FROM `{CONVERSATIONS_TABLE}` "
        "WHERE id = %s AND user_id = %s",
        (conversation_id, user_id),
    )
    if row is None:
        return None
    return {
        "id": int(row[0]),
        "title": str(row[1]),
        "create_time": str(row[2]),
        "update_time": str(row[3]),
    }


def rename_conversation(
    settings: Settings, user_id: int, conversation_id: int, title: str
) -> None:
    title = (title or "").strip() or "新会话"
    if len(title) > 120:
        title = title[:120]
    affected, _ = _execute(
        settings,
        f"UPDATE `{CONVERSATIONS_TABLE}` SET title = %s WHERE id = %s AND user_id = %s",
        (title, conversation_id, user_id),
    )
    if affected == 0:
        raise AccountError("会话不存在或无权修改。")


def delete_conversation(settings: Settings, user_id: int, conversation_id: int) -> None:
    affected, _ = _execute(
        settings,
        f"DELETE FROM `{CONVERSATIONS_TABLE}` WHERE id = %s AND user_id = %s",
        (conversation_id, user_id),
    )
    if affected == 0:
        raise AccountError("会话不存在或无权删除。")


def append_message(
    settings: Settings, user_id: int, conversation_id: int, role: str, content: str
) -> None:
    """追加一条消息；通过 user_id 条件校验会话归属，避免写入他人会话。"""
    if role not in {"user", "assistant"}:
        raise AccountError(f"非法消息角色：{role}")
    content = (content or "").strip()
    if not content:
        raise AccountError("消息内容不能为空。")

    affected, _ = _execute(
        settings,
        f"INSERT INTO `{MESSAGES_TABLE}` (conversation_id, role, content) "
        f"SELECT id, %s, %s FROM `{CONVERSATIONS_TABLE}` WHERE id = %s AND user_id = %s",
        (role, content, conversation_id, user_id),
    )
    if affected == 0:
        raise AccountError("会话不存在或无权写入。")

    _execute(
        settings,
        f"UPDATE `{CONVERSATIONS_TABLE}` SET update_time = CURRENT_TIMESTAMP "
        "WHERE id = %s AND user_id = %s",
        (conversation_id, user_id),
    )


def list_messages(
    settings: Settings, user_id: int, conversation_id: int
) -> list[dict[str, str]]:
    """按时间顺序读取会话消息；非本人会话返回空列表。"""
    rows = _fetch_all(
        settings,
        f"SELECT m.role, m.content FROM `{MESSAGES_TABLE}` m "
        f"JOIN `{CONVERSATIONS_TABLE}` c ON c.id = m.conversation_id "
        "WHERE m.conversation_id = %s AND c.user_id = %s ORDER BY m.id ASC",
        (conversation_id, user_id),
    )
    return [{"role": str(row[0]), "content": str(row[1])} for row in rows]


def ping(settings: Settings) -> bool:
    """自检用：确认账号表可访问。"""
    try:
        _fetch_one(settings, f"SELECT COUNT(*) FROM `{USERS_TABLE}`")
        return True
    except DatabaseError:
        return False