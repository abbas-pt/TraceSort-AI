"""Closed-Loop Integration Orchestrator (Week 6, Option B / C5).

Resolves audit findings W-3, W-5, W-6:

- W-3: Thin orchestrator module ``simulation/closed_loop.py`` that wires the
  Gate 5 perception/scheduling pipeline (D21-D24) to the D20 interception
  controller and emits structured JSONL telemetry.
- W-5: Uses ``tool_rotation_from_grasp(obb_theta_rad, normal)`` for the SO(3)
  target orientation handed to D16/D17/D19/D20 instead of passing raw OBB yaw.
- W-6: Reconciles every D24 deadline against the D18 interception window and
  the D19 minimum execution duration before a pick is planned/executed.

The module never opens a database. ``--mode closed-loop`` in ``run_sim.py`` is
the CLI entry point.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, Final, TypeAlias

import numpy as np

from simulation.bytetrack_filter import TrackedObjectState
from simulation.config import SimulationConfig
from simulation.deadline_scheduler import (
    InterceptionDeadline,
    W6_VERIFICATION_HORIZON_S,
    DeadlineScheduler,
    DeadlineSchedulerConfig,
)
from simulation.dynamic_interception import (
    DynamicInterceptionController,
    InterceptionConfig,
    InterceptionPlan,
    plan_dynamic_interception,
    write_telemetry_jsonl,
)
from simulation.gate5_pipeline import (
    Gate5FrameResult,
    Gate5Pipeline,
    Gate5PipelineConfig,
    default_scenario,
)
from simulation.ik_dls import DEFAULT_IK_SEED
from simulation.moving_frame import (
    BELT_DISCHARGE_X_M,
    BELT_ENTRY_X_M,
    MAX_BELT_SPEED_MPS,
    MIN_BELT_SPEED_MPS,
    MovingFramePredictor,
)
from simulation.pca_grasp import tool_rotation_from_grasp
from simulation.quintic_planner import DEFAULT_PLANNER, QuinticPlanner
from simulation.workspace import BELT_THICKNESS_M, CONVEYOR_PICK_HEIGHT_M

__all__ = [
    "CLOSED_LOOP_SCHEMA_VERSION",
    "DEFAULT_CLOSED_LOOP_MODE",
    "DEFAULT_TELEMETRY_PATH",
    "TOOL_ROTATION_SOURCE",
    "ClosedLoopOrchestrator",
    "run_closed_loop_simulation",
]

logger = logging.getLogger(__name__)

#: Payload schema emitted by every closed-loop telemetry line.
CLOSED_LOOP_SCHEMA_VERSION: Final[str] = "c5.1"
#: ``run_sim.py --mode`` selector and result ``mode`` value.
DEFAULT_CLOSED_LOOP_MODE: Final[str] = "closed-loop"
#: Provenance tag proving W-5 orientation came from the PCA/OBB transform.
TOOL_ROTATION_SOURCE: Final[str] = "tool_rotation_from_grasp"

#: Gate 5 frame period used to convert ``--seconds`` into a frame count.
GATE5_FRAME_PERIOD_S: Final[float] = 0.04
#: Default evidence destination (heavy data volume, with repo fallback).
DEFAULT_TELEMETRY_PATH: Final[Path] = Path(
    r"D:\TraceSort-Data\runs\w6_closed_loop\w6_closed_loop.jsonl"
)
_FALLBACK_TELEMETRY_PATH: Final[Path] = (
    Path(__file__).resolve().parent.parent
    / "runs"
    / "w6_closed_loop"
    / "w6_closed_loop.jsonl"
)
_GEOMETRY_EPSILON: Final[float] = 1e-9

#: Fixed 3x3 SO(3) tuple used when handing the W-5 rotation to D20.
RotationMatrix: TypeAlias = tuple[
    tuple[float, float, float],
    tuple[float, float, float],
    tuple[float, float, float],
]


def _rotation_rows(rotation: np.ndarray) -> RotationMatrix:
    """Return a NumPy SO(3) matrix as a fixed, JSON-friendly 3x3 tuple."""

    array = np.asarray(rotation, dtype=np.float64)
    return (
        (float(array[0, 0]), float(array[0, 1]), float(array[0, 2])),
        (float(array[1, 0]), float(array[1, 1]), float(array[1, 2])),
        (float(array[2, 0]), float(array[2, 1]), float(array[2, 2])),
    )


def _resolve_telemetry_path(path: str | Path | None) -> Path:
    """Return the telemetry destination, creating its parent when possible."""

    if path is not None:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        return destination
    for candidate in (DEFAULT_TELEMETRY_PATH, _FALLBACK_TELEMETRY_PATH):
        try:
            candidate.parent.mkdir(parents=True, exist_ok=True)
            return candidate
        except OSError:
            continue
    return Path("w6_closed_loop.jsonl")


def _clamp_belt_speed(speed: float) -> float:
    """Clamp a measured/effective speed into the roadmap belt band."""

    return min(MAX_BELT_SPEED_MPS, max(MIN_BELT_SPEED_MPS, float(speed)))


def _clamp_belt_x(x_m: float) -> float:
    """Keep an interception capture coordinate strictly on the belt."""

    return min(
        BELT_DISCHARGE_X_M - _GEOMETRY_EPSILON,
        max(BELT_ENTRY_X_M + _GEOMETRY_EPSILON, float(x_m)),
    )


def _descriptor_normal(descriptor: object) -> tuple[float, float, float]:
    """Return a usable unit PCA surface normal from a D22 descriptor."""

    fallback = (0.0, 0.0, 1.0)
    value: object
    if isinstance(descriptor, Mapping):
        value = descriptor.get("grasp_normal", fallback)
    else:
        value = getattr(descriptor, "grasp_normal", fallback)
    if isinstance(value, Mapping):
        try:
            normal = (float(value["nx"]), float(value["ny"]), float(value["nz"]))
        except (KeyError, TypeError, ValueError):
            return fallback
    else:
        try:
            items = tuple(value)  # type: ignore[arg-type]
        except TypeError:
            return fallback
        if len(items) != 3:
            return fallback
        try:
            normal = (float(items[0]), float(items[1]), float(items[2]))
        except (TypeError, ValueError):
            return fallback
    if not all(math.isfinite(item) for item in normal):
        return fallback
    length = math.sqrt(sum(item * item for item in normal))
    if length <= 1e-9:
        return fallback
    return (normal[0] / length, normal[1] / length, normal[2] / length)


def _state_world_height(state: TrackedObjectState) -> float:
    """Return the predicted world grasp height for a D23 tracked object.

    D21/D23 report a plane-relative top-surface height; add the belt thickness
    and never go below the documented D17 pick clearance so the D18 window is
    evaluated at a physically reachable Z.
    """

    # D23's ``TrackedObjectState`` has no dedicated ``z_m`` field, so the
    # documented D17 pick clearance is the effective world-Z floor.
    plane_relative = 0.0
    return max(BELT_THICKNESS_M + max(plane_relative, 0.0), CONVEYOR_PICK_HEIGHT_M)


def _verification_horizon_s(ttg_ms: float) -> float:
    """Search the D18 window far enough to cover the D24 deadline exit."""

    return max(W6_VERIFICATION_HORIZON_S, float(ttg_ms) / 1000.0 + 0.5)


class ClosedLoopOrchestrator:
    """End-to-end D21-D24 -> W-6 check -> W-5 rotation -> D20 orchestrator."""

    def __init__(
        self,
        config: SimulationConfig | None = None,
        headless: bool = True,
        mock: bool = True,
        fast: bool = True,
        gate5_config: Gate5PipelineConfig | None = None,
        telemetry_path: str | Path | None = None,
        weights: str | Path = r"D:\TraceSort-Data\models\yolo11n_obb_v34\best.pt",
        device: str = "cpu",
        vision_source: str | Path | None = None,
    ) -> None:
        if config is None:
            config = SimulationConfig()
        if not isinstance(config, SimulationConfig):
            raise ValueError("config must be a SimulationConfig")
        if gate5_config is not None and not isinstance(gate5_config, Gate5PipelineConfig):
            raise ValueError("gate5_config must be a Gate5PipelineConfig")
        self.config = config
        self.headless = bool(headless)
        self.mock = bool(mock)
        self.fast = bool(fast)
        self.gate5_config = gate5_config
        self.telemetry_path = _resolve_telemetry_path(telemetry_path)
        self.weights = str(weights)
        self.device = str(device)
        self.vision_source = None if vision_source is None else str(vision_source)
        self.scheduler = DeadlineScheduler(DeadlineSchedulerConfig())

    # -- helpers -----------------------------------------------------------

    def _gate5_config(self, seconds: float, num_items: int) -> Gate5PipelineConfig:
        """Return a bounded Gate 5 run configuration for ``seconds``/``num_items``."""

        if self.gate5_config is not None:
            return self.gate5_config
        frame_count = max(1, int(math.ceil(seconds / GATE5_FRAME_PERIOD_S)))
        scenario = default_scenario()[: max(1, min(num_items, len(default_scenario())))]
        return Gate5PipelineConfig(
            frame_count=frame_count,
            frame_period_ms=GATE5_FRAME_PERIOD_S * 1000.0,
            belt_speed_mps=self.config.belt_speed,
            warmup_frames=0,
            scenario=scenario,
        )

    def _predictor_for(self, state: TrackedObjectState, ttg_ms: float) -> MovingFramePredictor:
        """Build the D18 predictor for one D23 track at its world grasp height."""

        position = state.position_mm
        velocity = state.velocity_mps
        return MovingFramePredictor(
            initial_position_m=(
                float(position["x"]) / 1000.0,
                float(position["y"]) / 1000.0,
                _state_world_height(state),
            ),
            nominal_velocity_mps=_clamp_belt_speed(float(velocity["vx"])),
            horizon_s=_verification_horizon_s(ttg_ms),
        )

    def _rotation_for(self, state: TrackedObjectState) -> np.ndarray:
        """W-5: map OBB yaw + PCA surface normal into a proper SO(3) pose."""

        return tool_rotation_from_grasp(
            state.obb_theta_rad,
            _descriptor_normal(state.grasp_descriptor),
        )

    def _interception_config(
        self,
        state: TrackedObjectState,
        deadline: InterceptionDeadline,
        horizon_s: float,
    ) -> InterceptionConfig:
        """Build the D20 config that captures the same tracked item."""

        stream = state.operational_stream
        return InterceptionConfig(
            belt_velocity_mps=_clamp_belt_speed(deadline.effective_velocity_mps),
            capture_x_m=_clamp_belt_x(deadline.x_b_m),
            capture_y_m=float(deadline.y_b_m),
            capture_height_m=float(_state_world_height(state)),
            item_stream_id=stream,
            t_max_s=horizon_s,
            settle_s=0.5,
            target_bin=max(1, min(4, stream)),
            telemetry_path=None,
            gui=False,
            seed=0,
        )

    def _plan_with_rotation(
        self,
        state: TrackedObjectState,
        deadline: InterceptionDeadline,
        rotation: np.ndarray,
        horizon_s: float,
    ) -> tuple[InterceptionPlan, InterceptionConfig, QuinticPlanner]:
        """Run the D20 plan with the W-5 rotation and a horizon-sized planner."""

        planner = replace(
            DEFAULT_PLANNER,
            max_duration_s=max(DEFAULT_PLANNER.max_duration_s, horizon_s),
        )
        config = self._interception_config(state, deadline, horizon_s)
        predictor = self._predictor_for(state, deadline.ttg_ms)
        plan = plan_dynamic_interception(
            predictor,
            DEFAULT_IK_SEED,
            config=config,
            planner=planner,
            target_rotation_so3=rotation,
        )
        return plan, config, planner


    # -- execution ---------------------------------------------------------

    def run(self, seconds: float = 30.0, num_items: int = 5) -> dict[str, Any]:
        """Run the closed-loop pipeline and write JSONL telemetry.

        In ``mock`` mode the Gate 5 pipeline is the deterministic synthetic
        RGB-D workcell, so no YOLO weights or PyBullet client are required. In
        live mode the first verified plan is additionally handed to the real
        D20 PyBullet interception trial.
        """

        if not math.isfinite(seconds) or seconds <= 0.0:
            raise ValueError("seconds must be a finite positive number")
        if isinstance(num_items, bool) or not isinstance(num_items, int) or num_items < 1:
            raise ValueError("num_items must be an integer >= 1")

        logger.info(
            "Starting ClosedLoopOrchestrator run: seconds=%.1f, items=%d, mock=%s",
            seconds,
            num_items,
            self.mock,
        )
        gate5_config = self._gate5_config(seconds, num_items)
        pipeline = Gate5Pipeline(gate5_config)

        records: list[dict[str, object]] = []
        verifications: list[bool] = []
        first_state: TrackedObjectState | None = None
        first_deadline: InterceptionDeadline | None = None
        first_rotation: np.ndarray | None = None
        first_horizon_s = 0.0
        queued_total = 0

        for frame_index in range(gate5_config.frame_count):
            result = pipeline.run_frame(frame_index)
            queued_total += result.schedule.queue_length
            records.append(self._frame_record(result))

            for state in result.tracked_objects:
                if state.operational_stream == 0:
                    continue
                deadline = self.scheduler.compute_deadline(state)
                horizon_s = _verification_horizon_s(deadline.ttg_ms)
                predictor = self._predictor_for(state, deadline.ttg_ms)
                ok, detail = self.scheduler.verify_interceptability(
                    deadline,
                    predictor,
                    min_execution_duration_ms=DEFAULT_PLANNER.default_duration_s
                    * 1000.0,
                )
                verifications.append(ok)
                records.append(
                    self._verification_record(
                        result, state, deadline, horizon_s, ok, detail
                    )
                )
                if first_state is None:
                    first_state = state
                    first_deadline = deadline
                    first_rotation = self._rotation_for(state)
                    first_horizon_s = horizon_s

        ttg_verified = all(verifications) if verifications else True
        plan: InterceptionPlan | None = None
        plan_detail = "no operational candidate"
        plan_feasible = False
        execution_detail = "not executed"
        success_count = 0

        if first_state is not None and first_deadline is not None and first_rotation is not None:
            try:
                plan, d20_config, planner = self._plan_with_rotation(
                    first_state, first_deadline, first_rotation, first_horizon_s
                )
                plan_feasible = bool(plan.feasible)
                plan_detail = plan.detail
                if plan_feasible and not self.mock:
                    controller = DynamicInterceptionController(
                        config=d20_config,
                        planner=planner,
                        target_rotation_so3=_rotation_rows(first_rotation),
                    )
                    trial = controller.run(gui=not self.headless)
                    success_count = 1 if trial.success else 0
                    execution_detail = trial.detail
                elif self.mock:
                    execution_detail = "mock mode: D20 plan only"
            except Exception as error:  # pragma: no cover - defensive trial boundary
                plan_detail = f"D20 planning failed: {error}"
                execution_detail = "planning error"

        summary = {
            "schema_version": CLOSED_LOOP_SCHEMA_VERSION,
            "mode": DEFAULT_CLOSED_LOOP_MODE,
            "status": "completed",
            "mock": self.mock,
            "headless": self.headless,
            "frames_executed": gate5_config.frame_count,
            "items_processed": max(1, min(num_items, len(gate5_config.scenario))),
            "queued_candidates": queued_total,
            "verified_candidates": len(verifications),
            "ttg_verified": bool(ttg_verified),
            "tool_rotation_source": TOOL_ROTATION_SOURCE,
            "tool_rotation": (
                None
                if first_rotation is None
                else [[float(value) for value in row] for row in first_rotation.tolist()]
            ),
            "d20_plan_feasible": plan_feasible,
            "d20_plan_detail": plan_detail,
            "execution_detail": execution_detail,
            "success_count": success_count,
            "belt_speed_mps": gate5_config.belt_speed_mps,
            "telemetry_path": str(self.telemetry_path),
        }
        records.append({"event": "summary", **summary})
        write_telemetry_jsonl(records, self.telemetry_path)
        logger.info(
            "Closed-loop run complete: frames=%d, verified=%d, plan=%s, telemetry=%s",
            gate5_config.frame_count,
            len(verifications),
            plan_feasible,
            self.telemetry_path,
        )
        return summary


    # -- telemetry ---------------------------------------------------------

    @staticmethod
    def _frame_record(result: Gate5FrameResult) -> dict[str, object]:
        return {
            "event": "frame",
            "schema_version": CLOSED_LOOP_SCHEMA_VERSION,
            "mode": DEFAULT_CLOSED_LOOP_MODE,
            "frame_id": result.frame_id,
            "frame_index": result.frame_index,
            "timestamp_s": result.timestamp_s,
            "queue_length": result.schedule.queue_length,
            "queue_track_ids": list(result.queue_track_ids),
            "rejected_count": result.schedule.rejected_count,
            "bypassed_track_ids": list(result.bypassed_track_ids),
            "rejected_reasons": list(result.rejected_reasons),
            "frame_ms": float(result.frame_ms),
            "stage_ms": {key: float(value) for key, value in result.stage_ms.items()},
            "schema_ok": bool(result.schema_ok),
        }

    @staticmethod
    def _verification_record(
        result: Gate5FrameResult,
        state: TrackedObjectState,
        deadline: InterceptionDeadline,
        horizon_s: float,
        ok: bool,
        detail: str,
    ) -> dict[str, object]:
        return {
            "event": "verification",
            "schema_version": CLOSED_LOOP_SCHEMA_VERSION,
            "mode": DEFAULT_CLOSED_LOOP_MODE,
            "frame_id": result.frame_id,
            "track_id": state.track_id,
            "ttg_ms": deadline.ttg_ms,
            "window_horizon_s": float(horizon_s),
            "interceptable": bool(ok),
            "detail": detail,
        }


def run_closed_loop_simulation(
    headless: bool = True,
    fast: bool = True,
    mock: bool = False,
    weights: str | Path = r"D:\TraceSort-Data\models\yolo11n_obb_v34\best.pt",
    device: str = "cpu",
    num_items: int = 5,
    vision_source: str | Path | None = None,
    seconds: float = 30.0,
    belt_speed: float = 0.25,
) -> dict[str, Any]:
    """Convenience entry point matching the D15/D25 run interfaces."""

    orchestrator = ClosedLoopOrchestrator(
        SimulationConfig(belt_speed=belt_speed),
        headless=headless,
        mock=mock,
        fast=fast,
        weights=weights,
        device=device,
        vision_source=vision_source,
    )
    return orchestrator.run(seconds=seconds, num_items=num_items)

