"""D26 Secure Socket Binding & TLS IPC Controller.

[DEPRECATED/STATUS NOTE]: This is an optional standalone TLS/HMAC utility module.
It is NOT the active D26 hardening path. The active D26 robot daemon hardening
and socket IPC implementation live in `simulation/robot_daemon.py`.
"""

from __future__ import annotations

import hmac
import json
import ssl
import socket
from struct import pack, unpack
from typing import Any, Final, Optional

__all__ = [
    "DEFAULT_HOST",
    "MAX_PACKET_SIZE",
    "create_secure_server_context",
    "create_secure_client_context",
    "verify_token",
    "serialize_message",
    "deserialize_message",
    "send_message",
    "recv_message",
]

DEFAULT_HOST: Final[str] = "127.0.0.1"
MAX_PACKET_SIZE: Final[int] = 65536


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


def send_message(sock: socket.socket, data: dict[str, Any]) -> None:
    """Send a framed JSON message over the socket.

    Serializes the dict with serialize_message, refuses payloads larger
    than MAX_PACKET_SIZE, sends a 4-byte big-endian length header,
    then transmits the payload.
    """
    payload = serialize_message(data)
    if len(payload) > MAX_PACKET_SIZE:
        raise ValueError(f"Payload size {len(payload)} exceeds MAX_PACKET_SIZE {MAX_PACKET_SIZE}")
    sock.sendall(pack(">I", len(payload)) + payload)


def recv_message(sock: socket.socket) -> dict[str, Any]:
    """Receive a framed JSON message from the socket.

    Reads exactly 4 header bytes, unpacks the length, raises ValueError
    if the length is 0 or above MAX_PACKET_SIZE, then loops on recv
    until the full payload arrives. Every recv call passes an explicit
    numeric bound; bare recv() is never used.
    """
    # Read exactly 4 header bytes (big-endian unsigned int for payload length)
    header = sock.recv(4)
    if len(header) < 4:
        raise ValueError("Incomplete header: expected 4 bytes")
    length = unpack(">I", header)[0]
    if length == 0 or length > MAX_PACKET_SIZE:
        raise ValueError(f"Invalid payload length {length}: must be > 0 and <= {MAX_PACKET_SIZE}")
    # Receive the payload in chunks, each with an explicit bound
    remaining = length
    chunks: list[bytes] = []
    while remaining > 0:
        bound = min(remaining, MAX_PACKET_SIZE)
        chunk = sock.recv(bound)
        if not chunk:
            raise ValueError("Connection closed before payload fully received")
        chunks.append(chunk)
        remaining -= len(chunk)
    payload = b"".join(chunks)
    return deserialize_message(payload)
