"""
D36 Demo Launcher Script
Spins up headless PyBullet with the real UR5 workcell and streams live 30 Hz joint telemetry
over WebSocket on ws://127.0.0.1:8765 for RFTwin visual verification.
"""

from __future__ import annotations

import math
import time

from simulation.config import SimulationConfig
from simulation.world import create_workcell
from simulation.joint_stream import JointStreamServer


def main() -> None:
    print("Initializing D36 telemetry demo (Headless PyBullet + UR5 Workcell + WebSocket 30 Hz)...")
    config = SimulationConfig()
    workcell = create_workcell(config, gui=False, enable_pick=False)

    server = JointStreamServer(host="127.0.0.1", port=8765, robot_id=workcell.arm.body_id, target_hz=30.0)
    server.start()
    _, port = server.address
    print(f"D36 JointStreamServer active at ws://127.0.0.1:{port} (target 30.0 Hz)")
    print("Press Ctrl+C to stop.")

    try:
        t = 0.0
        dt = config.time_step
        while True:
            t += dt
            workcell.arm.command_joint_positions(
                (
                    0.3 * math.sin(t * 1.0),
                    -1.35 + 0.2 * math.cos(t * 1.2),
                    1.55 + 0.2 * math.sin(t * 1.1),
                    -1.57,
                    -1.57,
                    0.0,
                )
            )

            workcell.step()
            time.sleep(dt)
    except KeyboardInterrupt:
        print("\nStopping D36 demo...")
    finally:
        server.stop()
        workcell.close()
        print("D36 demo stopped cleanly.")


if __name__ == "__main__":
    main()

