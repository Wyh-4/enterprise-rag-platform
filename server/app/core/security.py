"""认证与机密：JWT RS256 首启密钥对、scrypt 口令哈希、刷新令牌家族、Fernet 静态加密。

任何其它模块不得直接读写 data/secrets/；令牌只存 SHA-256 摘要。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import jwt
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from ..core.errors import api_error
from .config import get_settings

if TYPE_CHECKING:  # pragma: no cover - 仅类型提示
    from sqlalchemy.orm import Session

    from ..db.models import RefreshToken, User

logger = logging.getLogger(__name__)

_PASSWORD_FORMAT = "scrypt$16384$8$1${salt}${digest}"
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 16384, 8, 1
_SCRYPT_MAXMEM = 64 * 1024 * 1024

# --------------------------------------------------------------------------- #
# 密钥文件
# --------------------------------------------------------------------------- #

_JWT_PRIVATE = "jwt_private.pem"
_JWT_PUBLIC = "jwt_public.pem"
_MASTER_KEY = "master.key"


def _write_private(path: Path, data: bytes) -> None:
    path.write_bytes(data)
    try:
        path.chmod(0o600)
    except OSError:  # pragma: no cover - Windows 下 chmod 语义有限
        pass


def ensure_secrets() -> None:
    """首启生成 JWT 密钥对（RSA 2048）与 master.key；存在即复用。"""
    directory = get_settings().secrets_dir
    directory.mkdir(parents=True, exist_ok=True)
    try:
        directory.chmod(0o700)
    except OSError:  # pragma: no cover
        pass

    private_path = directory / _JWT_PRIVATE
    public_path = directory / _JWT_PUBLIC
    if not private_path.is_file() or not public_path.is_file():
        logger.info("首次启动：生成 RS256 JWT 密钥对（RSA 2048）")
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        _write_private(
            private_path,
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ),
        )
        public_path.write_bytes(
            key.public_key().public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )
        try:
            public_path.chmod(0o644)
        except OSError:  # pragma: no cover
            pass
        fingerprint = hashlib.sha256(public_path.read_bytes()).hexdigest()[:16]
        logger.info("JWT 公钥指纹：%s（日志只记录指纹）", fingerprint)

    master_path = directory / _MASTER_KEY
    if not master_path.is_file():
        logger.info("首次启动：生成主密钥 master.key（32 字节随机）")
        _write_private(master_path, secrets.token_bytes(32))


def _private_key() -> bytes:
    return (get_settings().secrets_dir / _JWT_PRIVATE).read_bytes()


def _public_key() -> bytes:
    return (get_settings().secrets_dir / _JWT_PUBLIC).read_bytes()


def _fernet() -> Fernet:
    master = (get_settings().secrets_dir / _MASTER_KEY).read_bytes()
    # Fernet 密钥 = base64(sha256(master.key)) 派生（避免重存，SECURITY.md §9）
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(master).digest()))


# --------------------------------------------------------------------------- #
# 口令哈希（scrypt，SECURITY.md §4）
# --------------------------------------------------------------------------- #

def hash_password(password: str) -> str:
    """scrypt 口令哈希，自描述格式 scrypt$N$r$p$salt$digest。"""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P,
        dklen=32, maxmem=_SCRYPT_MAXMEM,
    )
    return _PASSWORD_FORMAT.format(
        salt=base64.b64encode(salt).decode(), digest=base64.b64encode(digest).decode()
    )


def verify_password(password: str, stored: str) -> bool:
    """常数时间校验；未知格式一律返回 False（不抛异常、不泄露）。"""
    try:
        algo, n, r, p, salt_b64, digest_b64 = stored.split("$")
        if algo != "scrypt" or int(n) != _SCRYPT_N or int(r) != _SCRYPT_R or int(p) != _SCRYPT_P:
            return False
        salt = base64.b64decode(salt_b64.encode())
        expected = base64.b64decode(digest_b64.encode())
        actual = hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=int(n), r=int(r), p=int(p),
            dklen=len(expected), maxmem=_SCRYPT_MAXMEM,
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):  # 格式异常
        return False


_DUMMY_HASH: str | None = None


def dummy_verify() -> None:
    """用户名不存在时执行一次假哈希（耗时均衡，SECURITY.md §4）。"""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password("dummy-password-for-timing")
    verify_password("wrong-password", _DUMMY_HASH)


# --------------------------------------------------------------------------- #
# 访问令牌（RS256 JWT）与刷新令牌
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class TokenPayload:
    user_id: int
    username: str
    role: str
    jti: str


def issue_access_token(user: User) -> tuple[str, int]:
    settings = get_settings()
    now = datetime.now(UTC)
    ttl = timedelta(minutes=settings.access_token_minutes)
    payload = {
        "sub": str(user.id),
        "username": user.username,
        "role": user.role,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + ttl).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, _private_key(), algorithm="RS256")
    return token, settings.access_token_minutes * 60


def verify_access(token: str) -> TokenPayload:
    """校验访问令牌；过期 40102、非法 40101、类型不符 40101。"""
    try:
        claims = jwt.decode(token, _public_key(), algorithms=["RS256"])
    except jwt.ExpiredSignatureError:
        raise api_error("40102") from None
    except jwt.InvalidTokenError:
        raise api_error("40101") from None
    if claims.get("type") != "access" or not claims.get("sub"):
        raise api_error("40101")
    try:
        user_id = int(claims["sub"])
    except (ValueError, TypeError):
        raise api_error("40101") from None
    return TokenPayload(
        user_id=user_id,
        username=str(claims.get("username", "")),
        role=str(claims.get("role", "member")),
        jti=str(claims.get("jti", "")),
    )


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue_tokens(session: Session, user: User, kind: str = "web",
                 device_id: str | None = None, device_name: str = "") -> dict:
    """签发令牌对（access + refresh），落库只存摘要；返回 dict。"""
    from ..db.models import RefreshToken  # 延迟导入避免循环

    settings = get_settings()
    access, expires_in = issue_access_token(user)
    refresh = secrets.token_urlsafe(32)
    days = settings.device_token_days if kind == "device" else settings.refresh_token_days
    row = RefreshToken(
        user_id=user.id,
        token_hash=_token_hash(refresh),
        kind=kind,
        device_id=device_id,
        device_name=device_name[:128],
        family_id=uuid.uuid4().hex,
        expires_at=datetime.now(UTC).replace(tzinfo=None) + timedelta(days=days),
        created_at=datetime.now(UTC).replace(tzinfo=None),
    )
    session.add(row)
    session.commit()
    return {"access_token": access, "refresh_token": refresh, "expires_in": expires_in}


def _load_refresh(session: Session, token: str) -> RefreshToken | None:
    from ..db.models import RefreshToken

    return (
        session.query(RefreshToken)
        .filter(RefreshToken.token_hash == _token_hash(token))
        .first()
    )


def rotate_refresh(session: Session, token: str) -> dict:
    """刷新轮换：旧令牌作废；已吊销令牌重现 = 泄露信号 → 家族全吊销（SECURITY.md §3）。"""
    from ..db.models import RefreshToken, User

    row = _load_refresh(session, token)
    now = datetime.now(UTC).replace(tzinfo=None)
    if row is None:
        raise api_error("40101")
    if row.revoked_at is not None:
        family = row.family_id
        session.query(RefreshToken).filter(RefreshToken.family_id == family).update(
            {RefreshToken.revoked_at: now}, synchronize_session=False
        )
        session.commit()
        from .audit import audit

        audit(
            "token_reuse_detected",
            user=None,
            username="",
            resource_type="refresh_token",
            resource_id=family[:8],
            detail={"note": "已吊销令牌被再次使用，整族吊销"},
            success=False,
        )
        raise api_error("40103")
    if row.expires_at is not None and row.expires_at <= now:
        row.revoked_at = now
        session.commit()
        raise api_error("40101", "刷新令牌已过期，请重新登录")

    user = session.get(User, row.user_id)
    if user is None or not user.is_active:
        raise api_error("40103")

    row.revoked_at = now
    row.last_used_at = now
    access, expires_in = issue_access_token(user)
    refresh = secrets.token_urlsafe(32)
    days = get_settings().device_token_days if row.kind == "device" else get_settings().refresh_token_days
    session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=_token_hash(refresh),
            kind=row.kind,
            device_id=row.device_id,
            device_name=row.device_name,
            family_id=row.family_id,
            expires_at=now + timedelta(days=days),
            last_used_at=now,
            created_at=now,
        )
    )
    session.commit()
    return {
        "access_token": access,
        "refresh_token": refresh,
        "expires_in": expires_in,
        "user": {"id": user.id, "username": user.username, "role": user.role,
                 "is_active": user.is_active, "created_at": user.created_at,
                 "last_login_at": user.last_login_at},
    }


def revoke_token(session: Session, token: str) -> None:
    """登出：撤销该刷新令牌（幂等）。"""
    row = _load_refresh(session, token)
    if row is not None and row.revoked_at is None:
        row.revoked_at = datetime.now(UTC).replace(tzinfo=None)
        session.commit()


def revoke_user_tokens(session: Session, user_id: int, keep_family_id: str | None = None) -> int:
    """吊销用户全部刷新令牌（改密/禁用/删除时调用）。"""
    from ..db.models import RefreshToken

    query = session.query(RefreshToken).filter(
        RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
    )
    if keep_family_id:
        query = query.filter(RefreshToken.family_id != keep_family_id)
    count = query.update(
        {RefreshToken.revoked_at: datetime.now(UTC).replace(tzinfo=None)},
        synchronize_session=False,
    )
    session.commit()
    return count


def revoke_device(session: Session, user_id: int, device_id: str) -> bool:
    """撤销指定设备令牌；返回是否存在。"""
    from ..db.models import RefreshToken

    now = datetime.now(UTC).replace(tzinfo=None)
    rows = (
        session.query(RefreshToken)
        .filter(
            RefreshToken.user_id == user_id,
            RefreshToken.device_id == device_id,
            RefreshToken.kind == "device",
            RefreshToken.revoked_at.is_(None),
        )
        .all()
    )
    if not rows:
        return False
    for row in rows:
        row.revoked_at = now
    session.commit()
    return True


# --------------------------------------------------------------------------- #
# 静态加密（Fernet）
# --------------------------------------------------------------------------- #

def encrypt_secret(plain: str) -> str:
    return f"enc${_fernet().encrypt(plain.encode('utf-8')).decode()}"


def decrypt_secret(cipher: str) -> str:
    if not cipher or not cipher.startswith("enc$"):
        return ""
    try:
        return _fernet().decrypt(cipher[4:].encode()).decode("utf-8")
    except Exception:  # noqa: BLE001 - 密钥轮换导致无法解密时返回空
        logger.warning("密文解密失败（master.key 可能已更换），请重新配置密钥类设置")
        return ""


def mask_secret(value: str) -> str:
    """回显打码 sk-***last4；未配置返回空串。"""
    if not value:
        return ""
    if len(value) <= 8:
        return "***"
    return f"{value[:3]}***{value[-4:]}"
