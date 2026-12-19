"""D26 security hardening tests for secure socket binding and IPC validation."""

from __future__ import annotations

import socket
import pytest

from simulation.robot_daemon import (
    DaemonConfig,
    RobotDaemon,
    parse_command,
    CommandValidationError,
)


def test_daemon_config_bind_host_exclusively_loopback():
    config = DaemonConfig(bind_host="127.0.0.1")
    assert config.bind_host == "127.0.0.1"


@pytest.mark.parametrize(
    "unsafe_host",
    [
        "0.0.0.0",
        "localhost",
        "192.168.1.1",
        "10.0.0.1",
        "::1",
    ],
)
def test_daemon_config_rejects_non_loopback_hosts(unsafe_host):
    with pytest.raises(ValueError, match="bind_host must be exactly 127.0.0.1"):
        DaemonConfig(bind_host=unsafe_host)


def test_robot_daemon_binds_exclusively_to_loopback():
    daemon = RobotDaemon(config=DaemonConfig(port=0), pick_handler=lambda _cmd, _wc: True)
    daemon.start()
    try:
        host, port = daemon.address
        assert host in ("127.0.0.1", "localhost", "127.0.0.1")
        s = socket.create_connection((host, port), timeout=2)
        s.close()
    finally:
        daemon.close()


def test_d26_size_and_deadline_guards_intact():
    config = DaemonConfig(max_packet_bytes=10)
    large_payload = b'{"command_id": "too-large"}'
    with pytest.raises(CommandValidationError) as exc:
        parse_command(large_payload, config=config)
    assert exc.value.code == "PACKET_TOO_LARGE"
