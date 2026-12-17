"""安全机制测试（SECURITY.md §3/§4/§9）：scrypt 口令、JWT、刷新轮换、静态加密。"""

from __future__ import annotations

import time

import pytest

from server.app.core import security
from server.app.core.errors import ApiError

# --------------------------------------------------------------------------- #
# scrypt 口令哈希
# --------------------------------------------------------------------------- #

def test_hash_password_format_self_describing():
    stored = security.hash_password("SuperSecret123")
    assert stored.startswith("scrypt$16384$8$1$")
    parts = stored.split("$")
    assert len(parts) == 6


def test_verify_password_roundtrip():
    stored = security.hash_password("SuperSecret123")
    assert security.verify_password("SuperSecret123", stored)
    assert not security.verify_password("wrong", stored)


def test_verify_unknown_format_returns_false():
    assert not security.verify_password("pw", "pbkdf2$sha256$salt$digest")
    assert not security.verify_password("pw", "garbage")
    assert not security.verify_password("pw", "")


def test_hash_is_salted():
    assert security.hash_password("same") != security.hash_password("same")


def test_dummy_verify_runs_without_error():
    security.dummy_verify()  # 耗时均衡路径


# --------------------------------------------------------------------------- #
# JWT RS256（依赖 ensure_secrets 生成的密钥对）
# --------------------------------------------------------------------------- #

def _user():
    class FakeUser:
        id = 42
        username = "alice"
        role = "member"

    return FakeUser()


def _issue_and_verify():
    from server.app.db.models import User
    from server.app.db.session import SessionLocal

    with SessionLocal() as session:
        user = (
            session.query(User).filter(User.username == "alice").first()
        )
        if user is None:
            user = User(username="alice", password_hash=security.hash_password("pw12345678"))
            session.add(user)
            session.commit()
        tokens = security.issue_tokens(session, user)
    payload = security.verify_access(tokens["access_token"])
    return tokens, payload, user.id


def test_access_token_roundtrip():
    tokens, payload, user_id = _issue_and_verify()
    assert payload.user_id == user_id
    assert payload.username == "alice"
    assert payload.role == "member"
    assert tokens["access_token"].count(".") == 2


def test_access_token_rejects_garbage():
    with pytest.raises(ApiError) as exc_info:
        security.verify_access("not-a-token")
    assert exc_info.value.code == "40101"


def test_access_token_expired():

    import jwt as pyjwt

    private = security._private_key()
    expired = pyjwt.encode(
        {
            "sub": "1",
            "username": "x",
            "role": "member",
            "type": "access",
            "iat": int(time.time()) - 7200,
            "exp": int(time.time()) - 3600,
        },
        private,
        algorithm="RS256",
    )
    with pytest.raises(ApiError) as exc_info:
        security.verify_access(expired)
    assert exc_info.value.code == "40102"


def test_refresh_rotation_and_reuse_detection():
    from server.app.db.models import User
    from server.app.db.session import SessionLocal

    with SessionLocal() as session:
        user = User(username="bob", password_hash=security.hash_password("pw12345678"))
        session.add(user)
        session.commit()
        first = security.issue_tokens(session, user)
        second = security.rotate_refresh(session, first["refresh_token"])
        assert second["refresh_token"] != first["refresh_token"]
        assert second["user"]["id"] == user.id

        # 旧令牌再次使用 = 泄露信号 → 家族全吊销（40103）
        with pytest.raises(ApiError) as exc_info:
            security.rotate_refresh(session, first["refresh_token"])
        assert exc_info.value.code == "40103"
        # 新令牌同族 → 也被吊销
        with pytest.raises(ApiError) as exc_info2:
            security.rotate_refresh(session, second["refresh_token"])
        assert exc_info2.value.code == "40103"


def test_refresh_unknown_token_40101():
    from server.app.db.session import SessionLocal

    with SessionLocal() as session:
        with pytest.raises(ApiError) as exc_info:
            security.rotate_refresh(session, "no-such-token")
        assert exc_info.value.code == "40101"


def test_revoke_user_tokens():
    from server.app.db.models import User
    from server.app.db.session import SessionLocal

    with SessionLocal() as session:
        user = User(username="carol", password_hash=security.hash_password("pw12345678"))
        session.add(user)
        session.commit()
        tokens = security.issue_tokens(session, user)
        count = security.revoke_user_tokens(session, user.id)
        assert count >= 1
        with pytest.raises(ApiError):
            security.rotate_refresh(session, tokens["refresh_token"])


# --------------------------------------------------------------------------- #
# 静态加密与打码（SECURITY.md §9）
# --------------------------------------------------------------------------- #

def test_encrypt_decrypt_secret_roundtrip():
    cipher = security.encrypt_secret("sk-secret-123")
    assert cipher.startswith("enc$")
    assert security.decrypt_secret(cipher) == "sk-secret-123"
    assert "sk-secret-123" not in cipher


def test_decrypt_secret_empty_and_garbage():
    assert security.decrypt_secret("") == ""
    assert security.decrypt_secret("plain") == ""
    assert security.decrypt_secret("enc$invalid") == ""


def test_mask_secret():
    assert security.mask_secret("sk-abcdef1234") == "sk-***1234"
    assert security.mask_secret("") == ""
    assert security.mask_secret("short") == "***"


def test_ensure_secrets_idempotent():
    security.ensure_secrets()
    first = security._private_key()
    security.ensure_secrets()
    assert security._private_key() == first
