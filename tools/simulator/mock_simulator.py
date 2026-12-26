#!/usr/bin/env python3
"""Mock Simulator (Appendix K.4, D04-D10).

In-process JSON simulator accepting v3.1 PICK_AND_PLACE and EMPTY_BIN commands
and returning execution receipts. Also provides 30 Hz joint-state telemetry stub
for D36 integration. No physics, no PyBullet. latency_ms is a stub constant,
not a measurement. Transport separation per K.2: commands and receipts only.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import jsonschema
from jsonschema import Draft202012Validator

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = PROJECT_ROOT / "contracts" / "pick_and_place_v3_1.schema.json"

# Load the contract schema once at module level. Explicit boundary handling (Mentor
# Layer: ROBUSTNESS). No broad except Exception at the schema boundary.
_SCHEMA: dict[str, Any] = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
_VALIDATOR = Draft202012Validator(_SCHEMA)


class MockSimulator:
    """Minimal stand-in for the headless PyBullet server (D04-D10, K.4)."""

    def __init__(self):
        self._joint_state_counter = 0

    def process_command(self, command: dict[str, Any]) -> dict[str, Any]:
        """Validate a v3.1 command and return an execution receipt.

        Supports both PICK_AND_PLACE and EMPTY_BIN actions.
        """
        action = command.get("action", "PICK_AND_PLACE")

        try:
            _VALIDATOR.validate(command)
        except jsonschema.ValidationError as exc:
            return self._receipt(command, status="REJECTED", reason=exc.message)
        except (jsonschema.SchemaError, json.JSONDecodeError, OSError) as exc:
            return self._receipt(command, status="ERROR", reason=str(exc))

        if action == "EMPTY_BIN":
            return self._handle_empty_bin(command)
        else:
            # Default: PICK_AND_PLACE
            return self._receipt(command, status="EXECUTED", reason=None)

    def _handle_empty_bin(self, command: dict[str, Any]) -> dict[str, Any]:
        """Handle EMPTY_BIN command - return stub receipt."""
        bin_id = command.get("bin_id")
        if bin_id is None or not isinstance(bin_id, int) or not (1 <= bin_id <= 4):
            return self._receipt(
                command,
                status="REJECTED",
                reason="EMPTY_BIN requires bin_id in [1, 4]",
            )
        return self._receipt(
            command,
            status="EXECUTED",
            reason=None,
            extra={"bin_id": bin_id, "items_evacuated": 0},
        )

    @staticmethod
    def _receipt(
        command: dict[str, Any],
        status: str,
        reason: str | None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        receipt: dict[str, Any] = {
            "command_id": command.get("command_id", "unknown"),
            "status": status,
            "timestamp_ms": int(datetime.now(timezone.utc).timestamp() * 1000),
            "latency_ms": 0,
            "simulation_mode": True,
        }
        if reason is not None:
            receipt["failure_reason"] = reason
        if extra is not None:
            receipt.update(extra)
        return receipt

    def get_joint_telemetry_stub(self) -> dict[str, Any]:
        """Return a 30 Hz joint-state telemetry stub (for D36 integration).

        This is a deterministic stub, not real physics data.
        """
        self._joint_state_counter += 1
        return {
            "joint_positions": [0.0, -1.57, 1.57, -1.57, -1.57, 0.0],
            "joint_velocities": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            "joint_torques": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            "timestamp_ms": int(datetime.now(timezone.utc).timestamp() * 1000),
            "sequence": self._joint_state_counter,
            "simulation_mode": True,
        }

    async def telemetry_stream(self, hz: int = 30):
        """Async generator yielding 30 Hz joint-state telemetry stubs.

        For D36 integration (Week 8). No actual timing enforcement.
        """
        _ = 1.0 / hz  # 30 Hz stub cadence; timing is not enforced in Week 2
        while True:
            yield self.get_joint_telemetry_stub()
            # In real implementation: await asyncio.sleep(interval)
            # For testing: yield immediately without sleep
            await asyncio.sleep(0)


class MockSimulatorServer:
    """Minimal asyncio TCP daemon for the Week 2 mock boundary (Appendix K.2).

    Accepts newline-delimited JSON v3.1 commands and returns newline-delimited
    JSON receipts from :class:`MockSimulator`. No physics, no PyBullet, no URDF.
    """

    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        self._host = host
        self._requested_port = port
        self._simulator = MockSimulator()
        self._server: asyncio.AbstractServer | None = None

    @property
    def port(self) -> int:
        """Return the bound port after :meth:`start`."""
        if self._server is None:
            return self._requested_port
        return self._server.sockets[0].getsockname()[1]

    async def start(self) -> "MockSimulatorServer":
        """Start the loopback server on an ephemeral port when port=0."""
        self._server = await asyncio.start_server(
            self._handle_client, self._host, self._requested_port
        )
        return self

    async def stop(self) -> None:
        """Stop the server if it is running."""
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                receipt = self._simulator.process_command(json.loads(line.decode()))
                writer.write(json.dumps(receipt).encode() + b"\n")
                await writer.drain()
        except (json.JSONDecodeError, OSError, ConnectionError):
            return
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                return
