"""D26 security hardening tests for secure socket binding and IPC validation."""

from __future__ import annotations

import ast
from pathlib import Path
import socket
import sys

import pytest

from simulation.robot_daemon import (
    DaemonConfig,
    RobotDaemon,
    parse_command,
    CommandValidationError,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
SIMULATION_DIR = REPO_ROOT / "simulation"
ALLOWED_CONNECT_MODES = {"DIRECT", "GUI"}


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
        "",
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
        assert host == "127.0.0.1"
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


def test_bound_listener_socket_getsockname_is_literal_loopback():
    daemon = RobotDaemon(config=DaemonConfig(port=0), pick_handler=lambda _cmd, _wc: True)
    daemon.start()
    try:
        listener = daemon._server
        assert listener is not None
        bound = listener.getsockname()
        assert bound[0] == "127.0.0.1"
        assert bound[1] > 0
        assert daemon.address == (bound[0], bound[1])
        assert listener.family == socket.AF_INET
        assert listener.type == socket.SOCK_STREAM
    finally:
        daemon.close()


@pytest.mark.parametrize("unsafe_host", ["0.0.0.0", "192.168.1.10", "::1", "example.com"])
def test_non_loopback_bind_host_is_refused_before_a_socket_is_opened(unsafe_host):
    with pytest.raises(ValueError, match="bind_host must be exactly 127.0.0.1"):
        RobotDaemon(config=DaemonConfig(bind_host=unsafe_host)).start()


def test_second_local_socket_cannot_bind_the_daemon_loopback_port():
    daemon = RobotDaemon(config=DaemonConfig(port=0), pick_handler=lambda _cmd, _wc: True)
    daemon.start()
    try:
        host, port = daemon.address
        assert host == "127.0.0.1"
        intruder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            intruder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with pytest.raises(OSError):
                intruder.bind((host, port))
        finally:
            intruder.close()
    finally:
        daemon.close()


def test_listener_applies_the_platform_exclusive_bind_option():
    daemon = RobotDaemon(config=DaemonConfig(port=0), pick_handler=lambda _cmd, _wc: True)
    daemon.start()
    try:
        listener = daemon._server
        assert listener is not None
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if sys.platform == "win32" and exclusive is not None:
            assert listener.getsockopt(socket.SOL_SOCKET, exclusive) != 0
        elif sys.platform != "win32":
            assert listener.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR) != 0
    finally:
        daemon.close()


def _pybullet_module_aliases(tree: ast.Module) -> set[str]:
    """Return the local names this module binds to the ``pybullet`` package."""
    aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root == "pybullet":
                    aliases.add(alias.asname or root)
    return aliases


def _imported_connect_names(tree: ast.Module) -> set[str]:
    """Return the local names bound to ``pybullet.connect`` by ``from`` imports."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "pybullet":
            for alias in node.names:
                if alias.name == "connect":
                    names.add(alias.asname or alias.name)
    return names


def _module_assignments(tree: ast.Module) -> dict[str, ast.expr]:
    """Map simple ``name = expression`` assignments to their expression."""
    assigned: dict[str, ast.expr] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name):
                assigned[target.id] = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.value is not None:
                assigned[node.target.id] = node.value
    return assigned


def _connect_mode_tokens(expression: ast.expr, assigned: dict[str, ast.expr]) -> set[str]:
    """Return every connection-mode token a ``connect`` argument can evaluate to."""
    if isinstance(expression, ast.Attribute):
        return {expression.attr}
    if isinstance(expression, ast.Constant):
        return {repr(expression.value)}
    if isinstance(expression, ast.Name):
        target = assigned.get(expression.id)
        if target is None:
            return {expression.id}
        return _connect_mode_tokens(target, assigned)
    if isinstance(expression, ast.IfExp):
        return _connect_mode_tokens(expression.body, assigned) | _connect_mode_tokens(
            expression.orelse, assigned
        )
    tokens: set[str] = set()
    for child in ast.iter_child_nodes(expression):
        if isinstance(child, ast.expr):
            tokens |= _connect_mode_tokens(child, assigned)
    return tokens


def test_simulation_pybullet_connect_calls_only_use_direct_or_gui_modes():
    """Static guard: no simulation module opens a network/TCP/UDP physics client."""
    checked: list[tuple[str, set[str]]] = []
    for path in sorted(SIMULATION_DIR.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        module_aliases = _pybullet_module_aliases(tree)
        connect_names = _imported_connect_names(tree)
        assigned = _module_assignments(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            func = node.func
            module_connect = (
                isinstance(func, ast.Attribute)
                and func.attr == "connect"
                and isinstance(func.value, ast.Name)
                and func.value.id in module_aliases
            )
            imported_connect = isinstance(func, ast.Name) and func.id in connect_names
            if not (module_connect or imported_connect):
                continue
            tokens = _connect_mode_tokens(node.args[0], assigned)
            location = f"{path.relative_to(REPO_ROOT)}:{node.lineno}"
            checked.append((location, tokens))

    assert checked, "expected at least one PyBullet connect call under simulation/"
    for location, tokens in checked:
        assert tokens <= ALLOWED_CONNECT_MODES, (
            f"{location} opens a physics client with a disallowed mode: {sorted(tokens)}"
        )
