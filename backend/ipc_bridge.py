"""IPC bridge client for FastAPI to communicate with mock simulator (D09)."""

import asyncio
import json
from typing import Any

# Latency budgets from Appendix I.5 and Table 3, Gate 2. These are Reza's Week 2
# boundaries only. Do NOT conflate them with IK solve time (D16, Abbas, <= 1 ms)
# or end-to-end pipeline latency (D25, <= 50 ms).
COMMAND_ROUNDTRIP_BUDGET_MS: int = 100   # Table 3, Gate 2 acceptance
IPC_OVERHEAD_BUDGET_MS: float = 2.0      # Appendix K.2, commands and receipts only
SOCKET_TIMEOUT_S: float = 5.0            # local IPC, generous upper bound


class IPCBridge:
    """JSON-over-TCP socket client for command/receipt exchange with mock simulator."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8765,
        roundtrip_budget_ms: int = COMMAND_ROUNDTRIP_BUDGET_MS,
        overhead_budget_ms: float = IPC_OVERHEAD_BUDGET_MS,
    ) -> None:
        self._host = host
        self._port = port
        self._roundtrip_budget_ms = roundtrip_budget_ms
        self._overhead_budget_ms = overhead_budget_ms
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._connected = False

    async def connect(self) -> None:
        """Establish connection to the mock simulator bridge server."""
        if self._connected:
            return
        self._reader, self._writer = await asyncio.open_connection(
            self._host, self._port
        )
        self._connected = True

    async def disconnect(self) -> None:
        """Close the connection."""
        if self._writer:
            self._writer.close()
            await self._writer.wait_closed()
        self._connected = False
        self._reader = None
        self._writer = None

    async def send_command(self, command: dict[str, Any]) -> dict[str, Any]:
        """Send a v3.1 command and await the receipt.

        Measurement boundary (Appendix I.5): roundtrip = send -> receipt received.
        """
        if not self._connected:
            await self.connect()

        # Send command as newline-delimited JSON
        request = json.dumps(command) + "\n"
        self._writer.write(request.encode())
        await self._writer.drain()

        # Read receipt (newline-delimited JSON)
        line = await self._reader.readline()
        if not line:
            raise ConnectionError("Mock simulator closed connection")

        return json.loads(line.decode())

    async def __aenter__(self) -> "IPCBridge":
        await self.connect()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.disconnect()


async def create_ipc_bridge(
    host: str = "127.0.0.1",
    port: int = 8765,
    roundtrip_budget_ms: int = COMMAND_ROUNDTRIP_BUDGET_MS,
    overhead_budget_ms: float = IPC_OVERHEAD_BUDGET_MS,
) -> IPCBridge:
    """Factory to create and connect an IPC bridge."""
    bridge = IPCBridge(
        host=host,
        port=port,
        roundtrip_budget_ms=roundtrip_budget_ms,
        overhead_budget_ms=overhead_budget_ms,
    )
    await bridge.connect()
    return bridge