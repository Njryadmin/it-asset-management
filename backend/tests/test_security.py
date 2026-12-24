"""Password policy, hashing and JWT behaviour."""
from __future__ import annotations

import time
from datetime import timedelta

import pytest

from app.core.security import (
    PasswordPolicyError,
    create_access_token,
    decode_access_token,
    hash_password,
    validate_password_strength,
    verify_dummy_password,
    verify_password,
)


def test_policy_accepts_a_strong_password():
    validate_password_strength("Str0ng-Passphrase!")


@pytest.mark.parametrize(
    "password",
    [
        "",
        "short1!A",              # too short
        "alllowercase123",       # only two classes
        "ALLUPPERCASE123",       # only two classes
        "password",              # common
        "A" * 200 + "a1!",       # too long
    ],
)
def test_policy_rejects_weak_passwords(password):
    with pytest.raises(PasswordPolicyError):
        validate_password_strength(password)


def test_policy_rejects_passwords_over_the_bcrypt_limit():
    # 72 bytes is bcrypt's hard limit; longer input must be refused, not truncated.
    with pytest.raises(PasswordPolicyError):
        validate_password_strength("Aa1!" + "x" * 80)


def test_hash_and_verify_roundtrip():
    hashed = hash_password("Str0ng-Passphrase!")
    assert hashed != "Str0ng-Passphrase!"
    assert verify_password("Str0ng-Passphrase!", hashed)
    assert not verify_password("wrong-Passphrase!", hashed)


def test_verify_never_raises_on_malformed_input():
    assert verify_password(None, None) is False
    assert verify_password("x", None) is False
    assert verify_password(None, "not-a-hash") is False
    assert verify_password("x", "not-a-hash") is False


def test_dummy_verification_is_side_effect_free():
    verify_dummy_password("anything")
    verify_dummy_password(None)


def test_token_roundtrip_carries_version_and_jti():
    token, jti, expires_at = create_access_token(
        subject=7, username="alice", token_version=3
    )
    payload = decode_access_token(token)
    assert payload is not None
    assert payload["sub"] == "7"
    assert payload["username"] == "alice"
    assert payload["ver"] == 3
    assert payload["jti"] == jti
    assert payload["exp"] == int(expires_at.timestamp())


def test_tampered_token_is_rejected():
    token, _jti, _exp = create_access_token(subject=1, username="bob", token_version=0)
    header, payload, signature = token.split(".")
    assert decode_access_token(f"{header}.{payload}.{signature[:-2]}xx") is None


def test_expired_token_is_rejected():
    token, _jti, _exp = create_access_token(
        subject=1, username="bob", token_version=0, expires_delta=timedelta(seconds=-5)
    )
    assert decode_access_token(token) is None


def test_token_signed_with_another_key_is_rejected():
    token, _jti, _exp = create_access_token(subject=1, username="bob", token_version=0)
    import jwt

    from app.core.config import settings

    forged = jwt.encode(
        {"sub": "1", "username": "admin", "ver": 0, "jti": "x", "iat": int(time.time()),
         "exp": int(time.time()) + 600},
        "a-different-key-a-different-key-a-diff",
        algorithm=settings.ALGORITHM,
    )
    assert decode_access_token(forged) is None
    assert decode_access_token(token) is not None
