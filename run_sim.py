"""Unified entry point for the TraceSort PyBullet simulation supporting modes (W-3).

Modes:
- ``d15-legacy`` (default): Legacy D15 closed-loop pipeline.
- ``gate5-sim``: Gate 5 benchmark pipeline.
- ``closed-loop``: Week 6 integrated closed-loop pipeline.
"""

from __future__ import annotations

import argparse
import json
import sys

import pybullet as bullet

from simulation.closed_loop import run_closed_loop_simulation
from simulation.gate5_pipeline import main as run_gate5_main
from simulation.integration import run_d15_closed_loop
from simulation.paths import data_path


def build_argument_parser() -> argparse.ArgumentParser:
    """Return the shared CLI parser for every simulation mode."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        type=str,
        default="d15-legacy",
        choices=["d15-legacy", "gate5-sim", "closed-loop"],
        help="Execution mode",
    )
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
        help="Path to YOLO11-OBB weights (default: $TRACESORT_DATA_DIR/models/...)",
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
    return parser


def main(argv: list[str] | None = None) -> None:
    """Dispatch to the selected simulation mode."""

    parser = build_argument_parser()
    args, _unknown = parser.parse_known_args(argv)
    if args.seconds <= 0:
        parser.error("--seconds must be positive")

    try:
        if args.mode == "d15-legacy":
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
        elif args.mode == "gate5-sim":
            run_gate5_main([])
        elif args.mode == "closed-loop":
            result = run_closed_loop_simulation(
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
            print(json.dumps(result, indent=2, sort_keys=True))
    except bullet.error:
        # The GUI window was closed manually; exit quietly instead of dumping a
        # "Not connected to physics server" argparse error.
        print("PyBullet connection closed")
    except Exception as error:
        parser.error(str(error))


if __name__ == "__main__":
    main(sys.argv[1:])

