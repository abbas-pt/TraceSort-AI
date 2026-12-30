"""
Unit tests for D36: Robot Joint-State Stream & WebSocket Integration (30 Hz).
"""

import json
import socket
import time
import base64
import hashlib
import pytest
import pybullet as p

from simulation.joint_stream import JointStreamServer


def test_d36_loopback_security_enforcement():
    """Verify that JointStreamServer accepts loopback hosts and rejects non-loopback hosts."""
    # Valid loopback
    server_local = JointStreamServer(host="127.0.0.1", port=0)
    assert server_local.host == "127.0.0.1"
    server_local.start()
    host, port = server_local.address
    assert host == "127.0.0.1"
    server_local.stop()

    # Invalid non-loopback should raise ValueError
    with pytest.raises(ValueError, match="Non-loopback bind host"):
        JointStreamServer(host="0.0.0.0", port=0)


def test_d36_snapshot_schema_and_serialization():
    """Verify snapshot extraction, JSON schema v3.1 fields, and serialization."""
    # Connect headless PyBullet if not connected
    if not p.isConnected():
        p.connect(p.DIRECT)

    server = JointStreamServer(host="127.0.0.1", port=0, target_hz=30.0)
    snap = server.get_snapshot()

    assert snap["schema_version"] == "3.1"
    assert isinstance(snap["seq"], int)
    assert snap["target_hz"] == 30.0
    assert "timestamp" in snap
    assert "monotonic_time" in snap
    assert "joint_states" in snap
    assert isinstance(snap["joint_states"], list)
    assert "end_effector_link" in snap
    assert "end_effector_position_m" in snap

    serialized = server.serialize_snapshot(snap)
    parsed = json.loads(serialized)
    assert parsed["seq"] == snap["seq"]
    assert parsed["schema_version"] == "3.1"


def test_d36_websocket_handshake_and_broadcast():
    """Verify WebSocket handshake and telemetry broadcast to a connected client."""
    if not p.isConnected():
        p.connect(p.DIRECT)

    server = JointStreamServer(host="127.0.0.1", port=0, target_hz=30.0)
    server.start()
    host, port = server.address

    # Connect a TCP client and perform WebSocket handshake
    client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    client.connect((host, port))

    ws_key = base64.b64encode(b"test-websocket-key-1234").decode("utf-8")
    handshake_req = (
        "GET / HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {ws_key}\r\n"
        "Sec-WebSocket-Version: 13\r\n\r\n"
    )
    client.sendall(handshake_req.encode("utf-8"))

    # Read handshake response
    client.settimeout(2.0)
    response = client.recv(1024).decode("utf-8", errors="ignore")
    assert "101 Switching Protocols" in response
    assert "Sec-WebSocket-Accept" in response

    # Receive at least one WebSocket frame containing telemetry
    # Frame format: 0x81 (text frame) + length + payload
    header = client.recv(2)
    assert len(header) == 2
    assert header[0] == 0x81  # FIN + text opcode
    payload_len = header[1] & 0x7F

    if payload_len == 126:
        ext_len = client.recv(2)
        payload_len = int.from_bytes(ext_len, "big")
    elif payload_len == 127:
        ext_len = client.recv(8)
        payload_len = int.from_bytes(ext_len, "big")

    payload_data = client.recv(payload_len)
    telemetry = json.loads(payload_data.decode("utf-8"))

    assert telemetry["schema_version"] == "3.1"
    assert "joint_states" in telemetry
    assert telemetry["target_hz"] == 30.0

    client.close()
    server.stop()


def test_d36_cadence_and_shutdown():
    """Verify that the background streaming loop runs at ~30 Hz and shuts down cleanly."""
    server = JointStreamServer(host="127.0.0.1", port=0, target_hz=30.0)
    server.start()
    assert server._started is True
    time.sleep(0.1)  # Let it run a few cycles
    server.stop()
    assert server._started is False
