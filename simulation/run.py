"""Run the first TraceSort AI PyBullet conveyor workcell."""

from __future__ import annotations

import argparse
import time

import pybullet as bullet

from .config import SimulationConfig
from .world import create_workcell


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--headless", action="store_true", help="Run without the GUI")
    parser.add_argument("--fast", action="store_true", help="Bypass real-time wall-clock throttling")
    parser.add_argument("--seconds", type=float, default=30.0, help="Simulation duration")
    parser.add_argument("--belt-speed", type=float, default=0.25, help="Belt speed in m/s")
    args = parser.parse_args()
    if args.seconds <= 0:
        parser.error("--seconds must be positive")

    try:
        config = SimulationConfig(belt_speed=args.belt_speed)
    except ValueError as error:
        parser.error(str(error))
    workcell = create_workcell(config, gui=not args.headless)
    print(
        f"TraceSort workcell running: belt={config.belt_length:.1f} x "
        f"{config.belt_width:.1f} m, speed={config.belt_speed:.2f} m/s, "
        f"sorting bins={config.bin_count}, UR5 active joints="
        f"{len(workcell.arm.joints)}, end effector=tool0"
    )
    step_count = 0
    try:
        max_steps = int(args.seconds / config.time_step)
        while bullet.isConnected(workcell.client_id) and step_count < max_steps:
            workcell.step()
            step_count += 1
            if not args.headless and not args.fast:
                time.sleep(config.time_step)
            if step_count % 240 == 0:
                position, _ = bullet.getBasePositionAndOrientation(
                    workcell.item_id, physicsClientId=workcell.client_id
                )
                print(
                    f"t={step_count * config.time_step:5.1f}s  "
                    f"item x={position[0]:+.3f}m  pick={workcell.pick_state}"
                )
    except KeyboardInterrupt:
        print("Simulation stopped by operator")
    finally:
        workcell.close()


if __name__ == "__main__":
    main()


