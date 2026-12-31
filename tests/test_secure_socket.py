"""Smoke tests for secure_socket utility module."""

from __future__ import annotations

import pytest
from simulation.secure_socket import (
    verify_token,
    serialize_message,
    deserialize_message,
    DEFAULT_HOST,
)


def test_secure_socket_smoke() -> None:
    assert DEFAULT_HOST == "127.0.0.1"
    assert verify_token("secret123", "secret123") is True
    assert verify_token("secret123", "wrong") is False
    assert verify_token(123, "secret123") is False # type: ignore[arg-type]

    data = {"status": "ok", "value": 42}
    serialized = serialize_message(data)
    deserialized = deserialize_message(serialized)
    assert deserialized == data
