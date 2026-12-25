"""IPC bridge server: JSON-over-TCP socket for commands/receipts (D09, K.2).

This server sits between FastAPI (client) and the mock simulator (daemon).
It forwards commands to the simulator and returns receipts.
Transport separation per Appendix K.2: commands and receipts only.
WebSocket is reserved for 30 Hz telemetry (D36, Week 8), NOT for commands.
"""

import asyncio
import json
from typing import Any


class IPCBridgeServer:
    """TCP socket server for JSON command/receipt exchange."""

    def __init__(self, host: str = "127.0.0.1", port: int = 8765):
        self._host = host
        self._port = port
        self._server: asyncio.Server | None = None
        self._simulator_queue: asyncio.Queue[tuple[dict[str, Any], asyncio.Future]] = (
            asyncio.Queue()
        )
        self._simulator_connected = False
        self._simulator_reader: asyncio.StreamReader | None = None
        self._simulator_writer: asyncio.StreamWriter | None = None

    async def start(self) -> None:
        """Start the TCP server for FastAPI clients."""
        self._server = await asyncio.start_server(
            self._handle_client, self._host, self._port
        )
        print(f"IPC Bridge Server listening on {self._host}:{self._port}")

    async def stop(self) -> None:
        """Stop the server."""
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    async def register_simulator(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """Register the mock simulator connection."""
        self._simulator_reader = reader
        self._simulator_writer = writer
        self._simulator_connected = True
        print("Mock simulator connected to IPC bridge")
        # Process simulator messages
        asyncio.create_task(self._process_simulator_messages())

    async def _process_simulator_messages(self) -> None:
        """Process receipts from the mock simulator."""
        if self._simulator_reader is None:
            raise RuntimeError("simulator reader is not registered")
        while self._simulator_connected:
            try:
                line = await self._simulator_reader.readline()
                if not line:
                    break
                receipt = json.loads(line.decode())
                # Match receipt to pending future by command_id
                # In a real implementation, we'd use a dict mapping command_id -> future
                # For simplicity, we process FIFO
                if not self._simulator_queue.empty():
                    _, future = await self._simulator_queue.get()
                    if not future.done():
                        future.set_result(receipt)
            except Exception:
                break
        self._simulator_connected = False
        print("Mock simulator disconnected from IPC bridge")

    async def send_command(self, command: dict[str, Any]) -> dict[str, Any]:
        """Send command to simulator and wait for receipt.

        Returns the execution receipt from the simulator.
        """
        if not self._simulator_connected or not self._simulator_writer:
            raise ConnectionError("Mock simulator not connected")

        future: asyncio.Future = asyncio.Future()
        await self._simulator_queue.put((command, future))

        # Send command to simulator
        request = json.dumps(command) + "\n"
        self._simulator_writer.write(request.encode())
        await self._simulator_writer.drain()

        # Wait for receipt with timeout
        try:
            receipt = await asyncio.wait_for(future, timeout=5.0)
            return receipt
        except asyncio.TimeoutError:
            future.cancel()
            raise ConnectionError("Simulator did not respond in time") from None

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """Handle incoming FastAPI client connections."""
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break

                command = json.loads(line.decode())

                # Forward to simulator and get receipt
                try:
                    receipt = await self.send_command(command)
                    response = json.dumps(receipt) + "\n"
                    writer.write(response.encode())
                    await writer.drain()
                except Exception as exc:
                    error_receipt = {
                        "command_id": command.get("command_id", "unknown"),
                        "status": "ERROR",
                        "error": str(exc),
                    }
                    writer.write((json.dumps(error_receipt) + "\n").encode())
                    await writer.drain()
        except Exception:
            return
        finally:
            writer.close()
            await writer.wait_closed()


async def run_bridge_server(host: str = "127.0.0.1", port: int = 8765) -> None:
    """Run the IPC bridge server (for testing)."""
    server = IPCBridgeServer(host, port)
    await server.start()

    # In a real deployment, we'd also accept simulator connections
    # For testing, we'll just keep the server running
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(run_bridge_server())
