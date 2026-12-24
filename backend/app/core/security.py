"""Password hashing, password policy and JWT helpers.

bcrypt is used directly (passlib is unmaintained and breaks with bcrypt >= 4.1).
JWTs are signed with PyJWT; python-jose is no longer maintained and has known
algorithm-confusion issues.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt

from app.core.config import settings

BCRYPT_MAX_BYTES = 72
MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 128
BCRYPT_ROUNDS = 12

# A pre-computed hash used to equalise response time when the username is unknown,
# so login does not leak which accounts exist.
_DUMMY_HASH = bcrypt.hashpw(b"dummy-password-for-timing", bcrypt.gensalt(rounds=BCRYPT_ROUNDS))

_WEAK_PASSWORDS = {
    "password", "password1", "passw0rd", "123456", "12345678", "123456789",
    "qwerty", "qwerty123", "admin123", "administrator", "letmein", "welcome1",
    "iloveyou", "abc12345", "changeme", "itasset123", "asset12345",
}


class PasswordPolicyError(ValueError):
    """Raised when a password does not satisfy the policy."""


def validate_password_strength(password: str) -> None:
    """Enforce a single password policy for every code path."""
    if not isinstance(password, str) or not password:
        raise PasswordPolicyError("密码不能为空")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordPolicyError(f"密码长度至少 {MIN_PASSWORD_LENGTH} 位")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise PasswordPolicyError(f"密码长度不能超过 {MAX_PASSWORD_LENGTH} 位")
    if len(password.encode("utf-8")) > BCRYPT_MAX_BYTES:
        raise PasswordPolicyError(f"密码过长（UTF-8 编码后不能超过 {BCRYPT_MAX_BYTES} 字节）")

    classes = sum(
        (
            any(c.islower() for c in password),
            any(c.isupper() for c in password),
            any(c.isdigit() for c in password),
            any(not c.isalnum() for c in password),
        )
    )
    if classes < 3:
        raise PasswordPolicyError("密码需包含大写字母、小写字母、数字、符号中的至少三类")
    if password.lower() in _WEAK_PASSWORDS:
        raise PasswordPolicyError("密码过于常见，请更换")


def hash_password(password: str) -> str:
    raw = password.encode("utf-8")[:BCRYPT_MAX_BYTES]
    return bcrypt.hashpw(raw, bcrypt.gensalt(rounds=BCRYPT_ROUNDS)).decode("utf-8")


def verify_password(plain_password: str | None, hashed_password: str | None) -> bool:
    """Verify a password. Never raises: malformed input simply fails."""
    if not plain_password or not hashed_password:
        return False
    try:
        raw = plain_password.encode("utf-8")[:BCRYPT_MAX_BYTES]
        return bcrypt.checkpw(raw, hashed_password.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def verify_dummy_password(plain_password: str | None) -> None:
    """Burn roughly the same CPU as a real verification (timing equalisation)."""
    verify_password(plain_password or "", _DUMMY_HASH.decode("utf-8"))


def create_access_token(
    *,
    subject: int,
    username: str,
    token_version: int,
    expires_delta: timedelta | None = None,
) -> tuple[str, str, datetime]:
    """Return (token, jti, expiry). `jti` allows server-side revocation."""
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    jti = secrets.token_urlsafe(16)
    payload: dict[str, Any] = {
        "sub": str(subject),
        "username": username,
        "ver": token_version,
        "jti": jti,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "typ": "access",
    }
    token = jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return token, jti, expire


def decode_access_token(token: str) -> dict[str, Any] | None:
    """Decode and verify a token. Returns None for any failure."""
    try:
        return jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            options={"require": ["exp", "iat", "sub", "jti"]},
        )
    except jwt.PyJWTError:
        return None
