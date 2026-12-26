"""D04-D10 Mock Simulator (Reza) — JSON/WebSocket surface for headless simulation.

Deterministic mock simulator that imitates a headless PyBullet JSON/WebSocket
format. Uses a seeded :class:`random.Random` so all output is reproducible.
"""

from __future__ import annotations

import json
import random


class MockSimulator:
    """Deterministic mock simulator with JSON/WebSocket-compatible surface."""

    def __init__(self, seed: int = 42) -> None:
        self._rng = random.Random(seed)
        self._running = False
        self._t = 0.0
        self._q = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        self._dq = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]

    def start(self) -> None:
        """Start the simulation."""
        self._running = True
        self._t = 0.0

    def step(self, dt: float = 1 / 30) -> dict:
        """Advance the simulation by ``dt`` seconds and return the new state.

        Returns:
            A dict with ``t``, ``q``, ``dq`` and ``running`` keys.
        """
        if not self._running:
            return {
                "t": self._t,
                "q": list(self._q),
                "dq": list(self._dq),
                "running": False,
            }
        self._t += dt
        for i in range(len(self._q)):
            self._q[i] += self._dq[i] * dt + self._rng.uniform(-0.001, 0.001)
            self._dq[i] += self._rng.uniform(-0.01, 0.01)
        return {"t": self._t, "q": list(self._q), "dq": list(self._dq), "running": True}

    def stop(self) -> None:
        """Stop the simulation."""
        self._running = False

    def joint_state(self) -> dict:
        """Return the current joint state.

        Returns:
            Dict with ``t``, ``q`` and ``dq`` keys.
        """
        return {"t": self._t, "q": list(self._q), "dq": list(self._dq)}

    def emit(self, n: int, dt: float = 1 / 30) -> list[dict]:
        """Emit ``n`` joint-state samples, stepping ``dt`` between each.

        Returns:
            A list of joint-state dicts.
        """
        samples: list[dict] = []
        for _ in range(n):
            samples.append(self.step(dt))
        return samples

    def to_json(self) -> str:
        """Serialize the current state to JSON."""
        return json.dumps(self.joint_state())
