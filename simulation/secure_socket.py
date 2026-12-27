"""D26 Secure Socket Binding & TLS IPC Controller.

Provides secure JSON-only communication over TLS (v1.2+) with 127.0.0.1 default bind
and hmac.compare_digest authentication, avoiding all pickle usage.
"""

from __future__ import annotations

import hmac
import json
import ssl
import socket
from typing import Any, Final, Optional

__all__ = [
    "DEFAULT_HOST",
    "create_secure_server_context",
    "create_secure_client_context",
    "verify_token",
    "serialize_message",
    "deserialize_message",
]

DEFAULT_HOST: Final[str] = "127.0.0.1"


def create_secure_server_context(certfile: Optional[str] = None, keyfile: Optional[str] = None) -> ssl.SSLContext:
    """Create a secure TLS v1.2+ server context."""
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    if certfile and keyfile:
        context.load_cert_chain(certfile=certfile, keyfile=keyfile)
    return context


def create_secure_client_context(cafile: Optional[str] = None, verify: bool = True) -> ssl.SSLContext:
    """Create a secure TLS v1.2+ client context."""
    context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=cafile)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    if not verify:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


def verify_token(provided_token: str, expected_token: str) -> bool:
    """Verify authentication token securely using hmac.compare_digest."""
    if not isinstance(provided_token, str) or not isinstance(expected_token, str):
        return False
    return hmac.compare_digest(provided_token.encode("utf-8"), expected_token.encode("utf-8"))


def serialize_message(data: dict[str, Any]) -> bytes:
    """Serialize dictionary message to JSON bytes (strict JSON-only, no pickle)."""
    return json.dumps(data, sort_keys=True).encode("utf-8")


def deserialize_message(payload: bytes) -> dict[str, Any]:
    """Deserialize JSON bytes into dictionary message (strict JSON-only, no pickle)."""
    return json.loads(payload.decode("utf-8"))
