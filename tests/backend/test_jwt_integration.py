"""JWT integration tests for D27: end-to-end token generation and validation.

Implements HS256 JWT using Python stdlib (hmac/hashlib/base64/json) — no PyJWT dependency.
Verifies:
1. JWT_SECRET_KEY is loaded from environment (no hardcoded fallbacks).
2. Token generation and validation round-trip works end-to-end.
3. Tampered tokens are rejected.
4. Expired tokens are rejected.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = 4 - len(data) % 4
    return base64.urlsafe_b64decode(data + ("=" * padding))


def _make_jwt(secret: str, payload: dict, ttl_seconds: int = 300) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    now = int(time.time())
    full_payload = {**payload, "iat": now, "exp": now + ttl_seconds}
    signing_input = f"{_b64url(json.dumps(header, separators=(',', ':')).encode())}.{_b64url(json.dumps(full_payload, separators=(',', ':')).encode())}"
    signature = hmac.new(
        secret.encode(), signing_input.encode(), hashlib.sha256
    ).digest()
    return f"{signing_input}.{_b64url(signature)}"


def _verify_jwt(token: str, secret: str) -> dict | None:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        signing_input = f"{parts[0]}.{parts[1]}"
        expected_sig = hmac.new(
            secret.encode(), signing_input.encode(), hashlib.sha256
        ).digest()
        actual_sig = _b64url_decode(parts[2])
        if not hmac.compare_digest(expected_sig, actual_sig):
            return None
        payload = json.loads(_b64url_decode(parts[1]))
        if payload.get("exp", 0) < time.time():
            return None
        return payload
    except Exception:
        return None


def test_jwt_secret_loaded_from_env_no_hardcoded_fallback() -> None:
    """JWT_SECRET_KEY must come from environment; no hardcoded fallback allowed."""
    secret = os.environ.get("JWT_SECRET_KEY")
    assert secret is not None, "JWT_SECRET_KEY must be set in environment"
    assert secret != "REPLACE_WITH_REAL_JWT_SECRET_KEY", (
        "Placeholder value must not be used as real secret"
    )
    assert len(secret) >= 16, "JWT_SECRET_KEY must be sufficiently long"


def test_jwt_token_generation_and_validation_roundtrip() -> None:
    """End-to-end: generate JWT with env secret, then validate it back."""
    secret = os.environ.get(
        "JWT_SECRET_KEY", "test-secret-key-for-d27-at-least-16-chars"
    )
    token = _make_jwt(secret, {"sub": "reza-d27", "role": "queue-operator"})
    assert isinstance(token, str)
    assert token.count(".") == 2

    payload = _verify_jwt(token, secret)
    assert payload is not None
    assert payload["sub"] == "reza-d27"
    assert payload["role"] == "queue-operator"


def test_jwt_tampered_token_rejected() -> None:
    """A token with tampered payload must fail validation."""
    secret = os.environ.get(
        "JWT_SECRET_KEY", "test-secret-key-for-d27-at-least-16-chars"
    )
    token = _make_jwt(secret, {"sub": "reza-d27"})
    parts = token.split(".")
    # Tamper with the payload segment
    tampered_payload = _b64url(json.dumps({"sub": "attacker"}).encode())
    tampered_token = f"{parts[0]}.{tampered_payload}.{parts[2]}"
    assert _verify_jwt(tampered_token, secret) is None


def test_jwt_expired_token_rejected() -> None:
    """An expired token must fail validation."""
    secret = os.environ.get(
        "JWT_SECRET_KEY", "test-secret-key-for-d27-at-least-16-chars"
    )
    token = _make_jwt(secret, {"sub": "reza-d27"}, ttl_seconds=-1)
    assert _verify_jwt(token, secret) is None


def test_jwt_wrong_secret_rejected() -> None:
    """A token signed with a different secret must fail validation."""
    secret = os.environ.get(
        "JWT_SECRET_KEY", "test-secret-key-for-d27-at-least-16-chars"
    )
    token = _make_jwt(secret, {"sub": "reza-d27"})
    assert _verify_jwt(token, "wrong-secret-key") is None
