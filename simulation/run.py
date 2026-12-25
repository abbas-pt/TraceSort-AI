"""Run the full TraceSort D15 closed-loop vision-robotics conveyor workcell."""

from __future__ import annotations

import argparse

import pybullet as bullet

from .integration import run_d15_closed_loop
from .paths import data_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--headless", action="store_true", help="Run without the GUI")
    parser.add_argument(
        "--fast", action="store_true", help="Bypass real-time wall-clock throttling"
    )
    parser.add_argument(
        "--mock", action="store_true", help="Run with mock inference/workcell mode"
    )
    parser.add_argument(
        "--weights",
        type=str,
        default=data_path("models", "yolo11n_obb_v34", "best.pt"),
        help="Path to YOLO11-OBB weights",
    )
    parser.add_argument(
        "--device", type=str, default="cpu", help="Inference device (cpu, 0, etc.)"
    )
    parser.add_argument(
        "--items", type=int, default=5, help="Number of sequential items to spawn"
    )
    parser.add_argument(
        "--vision-source",
        type=str,
        default=None,
        help="Optional path to validation images source",
    )
    parser.add_argument(
        "--seconds", type=float, default=30.0, help="Simulation duration"
    )
    parser.add_argument(
        "--belt-speed", type=float, default=0.25, help="Belt speed in m/s"
    )
    args = parser.parse_args()
    if args.seconds <= 0:
        parser.error("--seconds must be positive")

    try:
        run_d15_closed_loop(
            headless=args.headless,
            fast=args.fast,
            mock=args.mock,
            weights=args.weights,
            device=args.device,
            num_items=args.items,
            vision_source=args.vision_source,
            seconds=args.seconds,
            belt_speed=args.belt_speed,
        )
    except bullet.error:
        # The GUI window was closed manually; exit quietly instead of dumping a
        # "Not connected to physics server" argparse error.
        print("PyBullet connection closed")
    except Exception as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
