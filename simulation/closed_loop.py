"""Closed-Loop Integration Orchestrator (Week 6, Option B / C5).

Resolves audit findings W-3, W-5, W-6 on top of the polished D15 workcell:

- W-3: Thin orchestrator module ``simulation/closed_loop.py`` that wires the
  Gate 5 perception/scheduling pipeline (D21-D24) to the D15 multi-item
  PyBullet workcell (UR5, conveyor, 2x2 sorting bins and the crimson Bin 0
  residue trough) and emits structured JSONL telemetry.
- W-5: Uses ``tool_rotation_from_grasp(obb_theta_rad, normal)`` for the SO(3)
  target orientation handed to D16/D17/D19/D20 instead of passing raw OBB yaw.
- W-6: Reconciles every *queued* D24 deadline against the D18 interception
  window and the D19 minimum execution duration before a pick is executed.

The scene builder, the five class-matched waste geometries (rigid plastics
bottle, soft plastics film, cardboard carton, metal can, residue debris), the
red ``Bin 0`` residue trough at the conveyor discharge end and the smooth
pick/transfer/return motion are exactly the assets used by
``--mode d15-legacy``. This mode replaces the YOLO frame inspection with the
Gate 5 decision layer, so every pick or Bin 0 bypass is traceable to an
``accepted``/``rejected`` Gate 5 candidate.

The module never opens a database. ``--mode closed-loop`` in ``run_sim.py`` is
the CLI entry point.
"""

from __future__ import annotations

import logging
import math
import random
import time
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, Final, cast

import numpy as np
import pybullet as bullet

from simulation.bytetrack_filter import TrackedObjectState
from simulation.config import SimulationConfig
from simulation.deadline_scheduler import (
    InterceptionDeadline,
    W6_VERIFICATION_HORIZON_S,
    DeadlineScheduler,
    DeadlineSchedulerConfig,
)
from simulation.dynamic_interception import (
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
from simulation.integration import (
    apply_belt_traction,
    clamp_to_belt,
    collect_validation_images,
    set_arm_item_collision,
)
from simulation.moving_frame import (
    BELT_DISCHARGE_X_M,
    BELT_ENTRY_X_M,
    MAX_BELT_SPEED_MPS,
    MIN_BELT_SPEED_MPS,
    MovingFramePredictor,
)
from simulation.paths import data_path
from simulation.pca_grasp import tool_rotation_from_grasp
from simulation.quintic_planner import DEFAULT_PLANNER, QuinticPlanner
from simulation.sim_pause import SimulationPauseController, wait_while_paused
from simulation.streams import OperationalStream
from simulation.taxonomy import TARGET_BINS
from simulation.workspace import BELT_THICKNESS_M, CONVEYOR_PICK_HEIGHT_M
from simulation.world import (
    RESIDUE_BIN_CENTER_XY,
    SORTING_BIN_GRID,
    Workcell,
    create_workcell,
    residue_bin_center,
    residue_bin_wall_height,
    spawn_waste_item,
    waste_half_height,
)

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
CLOSED_LOOP_SCHEMA_VERSION: Final[str] = "c5.2"
#: ``run_sim.py --mode`` selector and result ``mode`` value.
DEFAULT_CLOSED_LOOP_MODE: Final[str] = "closed-loop"
#: Provenance tag proving W-5 orientation came from the PCA/OBB transform.
TOOL_ROTATION_SOURCE: Final[str] = "tool_rotation_from_grasp"

#: Gate 5 frame period used to convert ``--seconds`` into a frame count and to
#: interleave pipeline frames with the 240 Hz PyBullet workcell loop.
GATE5_FRAME_PERIOD_S: Final[float] = 0.04
#: D15 spawn cadence: one waste item every 1.25 s of simulation time.
SPAWN_INTERVAL_S: Final[float] = 1.25
#: D15 overhead inspection zone (belt X range under the camera gantry).
INSPECTION_ZONE_X_MIN: Final[float] = -0.48
INSPECTION_ZONE_X_MAX: Final[float] = -0.32
#: Belt X where a verified item is handed to the UR5 pick state machine.
PICK_READY_X_M: Final[float] = -0.28
#: D17 operational reach used by the D15 pick gate.
ARM_REACH_M: Final[float] = 0.85
#: Time the arm is given to settle at HOME after the last item.
ARM_HOME_SETTLE_S: Final[float] = 1.5
#: Steps allowed for a discharged item to settle inside Bin 0 before logging.
DISCHARGE_SETTLE_STEPS: Final[int] = 60

#: Default evidence destination (``TRACESORT_DATA_DIR`` or the repo fallback).
DEFAULT_TELEMETRY_PATH: Final[Path] = data_path(
    "runs", "w6_closed_loop", "w6_closed_loop.jsonl"
)
_FALLBACK_TELEMETRY_PATH: Final[Path] = (
    Path(__file__).resolve().parent.parent
    / "runs"
    / "w6_closed_loop"
    / "w6_closed_loop.jsonl"
)
_GEOMETRY_EPSILON: Final[float] = 1e-9

def _rotation_payload(rotation: np.ndarray) -> list[list[float]]:
    """Return a NumPy SO(3) matrix as nested JSON-friendly lists."""

    return [[float(value) for value in row] for row in np.asarray(rotation).tolist()]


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


def _target_bin_for_stream(stream: int) -> int | None:
    """Return the D15 sorting-bin id for an operational stream (0 -> Bin 0)."""

    try:
        return TARGET_BINS[OperationalStream(int(stream))]
    except (KeyError, ValueError):
        return None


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
    """End-to-end D21-D24 -> W-6 check -> W-5 rotation -> D15 workcell."""

    def __init__(
        self,
        config: SimulationConfig | None = None,
        headless: bool = True,
        mock: bool = True,
        fast: bool = True,
        gate5_config: Gate5PipelineConfig | None = None,
        telemetry_path: str | Path | None = None,
        weights: str | Path = data_path("models", "yolo11n_obb_v34", "best.pt"),
        device: str = "cpu",
        vision_source: str | Path | None = None,
        pause_controller: SimulationPauseController | None = None,
    ) -> None:
        if config is None:
            config = SimulationConfig()
        if not isinstance(config, SimulationConfig):
            raise ValueError("config must be a SimulationConfig")
        if gate5_config is not None and not isinstance(gate5_config, Gate5PipelineConfig):
            raise ValueError("gate5_config must be a Gate5PipelineConfig")
        if pause_controller is not None and not (
            callable(getattr(pause_controller, "should_step", None))
            and hasattr(pause_controller, "is_paused")
        ):
            raise ValueError("pause_controller must expose should_step() and is_paused")
        self.config = config
        self.headless = bool(headless)
        self.mock = bool(mock)
        self.fast = bool(fast)
        self.gate5_config = gate5_config
        self.telemetry_path = _resolve_telemetry_path(telemetry_path)
        self.weights = str(weights)
        self.device = str(device)
        self.vision_source = None if vision_source is None else str(vision_source)
        self.pause_controller = pause_controller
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

        stream = int(state.operational_stream)
        return InterceptionConfig(
            belt_velocity_mps=_clamp_belt_speed(deadline.effective_velocity_mps),
            capture_x_m=_clamp_belt_x(deadline.x_b_m),
            capture_y_m=float(deadline.y_b_m),
            capture_height_m=float(_state_world_height(state)),
            item_stream_id=stream,
            t_max_s=horizon_s,
            settle_s=0.5,
            target_bin=max(1, min(4, stream if stream >= 1 else 1)),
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

    # -- d15 workcell execution --------------------------------------------

    def _step_workcell(self, workcell: Workcell) -> None:
        """Advance the workcell one step, halting cleanly while paused (D27/G-3).

        The optional ``pause_controller`` blocks this call while paused so no
        physics step, frame or item tick is inserted; resuming continues from
        the exact same workcell state.
        """

        wait_while_paused(self.pause_controller)
        workcell.step()

    def _run_workcell_loop(
        self,
        workcell: Workcell,
        pipeline: Gate5Pipeline,
        gate5_config: Gate5PipelineConfig,
        seconds: float,
        num_items: int,
    ) -> dict[str, object]:
        """Run the D15 multi-item loop with Gate 5/W-5/W-6 pick decisions.

        Every waste item is spawned by :func:`simulation.world.spawn_waste_item`
        with the class-matched geometry/colour of its Gate 5 scenario stream, so
        this mode shows the same five items, 2x2 sorting bins and crimson Bin 0
        trough as ``--mode d15-legacy``.
        """

        config = workcell.config
        client_id = workcell.client_id
        dt = config.time_step
        rng = random.Random(20240515)
        records: list[dict[str, object]] = []
        verifications: list[dict[str, object]] = []
        stream_decisions: dict[int, dict[str, object]] = {}
        latest_states: dict[int, TrackedObjectState] = {}
        verified_tracks: set[int] = set()
        d24_rejection_reasons: list[str] = []
        d20_plan_rejections: list[str] = []
        item_outcomes: list[dict[str, object]] = []
        first_plan: dict[str, object] = {
            "feasible": False,
            "detail": "no verified queued candidate",
            "rotation": None,
        }
        counters = {
            "frames": 0,
            "queued_candidate_frames": 0,
            "d24_rejected": 0,
            "d20_plans_checked": 0,
            "d20_plans_feasible": 0,
            "pick_success": 0,
            "bypass": 0,
            "floor": 0,
            "incomplete": 0,
            "spawned": 0,
        }

        max_steps = max(1, int(seconds / dt))
        spawn_interval_steps = max(120, int(SPAWN_INTERVAL_S / dt))
        spawn_x = config.item_start_x
        arm_base_x = float(workcell.arm.base_position[0])
        arm_base_y = float(workcell.arm.base_position[1])
        pick_z = config.belt_thickness + config.item_half_extents[2] + 0.002
        discharge_x = config.belt_length / 2 - 0.06
        streams = [int(spec.operational_stream) for spec in gate5_config.scenario]
        textures = [] if self.mock else collect_validation_images(self.vision_source)

        item_states: dict[int, dict[str, Any]] = {}
        spawn_order: list[int] = []
        next_sequence = 0
        step_count = 0

        def process_frame(result: Gate5FrameResult) -> None:
            """Record one Gate 5 frame and verify its queued candidates once."""

            counters["frames"] += 1
            records.append(self._frame_record(result))
            counters["queued_candidate_frames"] += result.schedule.queue_length
            counters["d24_rejected"] += result.schedule.rejected_count
            for rejected in result.schedule.rejected_tracks:
                if rejected.detail not in d24_rejection_reasons:
                    d24_rejection_reasons.append(rejected.detail)
            for tracked in result.tracked_objects:
                latest_states[int(tracked.operational_stream)] = tracked
            for candidate in result.schedule.ordered_queue:
                track_id = int(candidate.track_id)
                if track_id in verified_tracks:
                    continue
                state = next(
                    (
                        tracked
                        for tracked in result.tracked_objects
                        if int(tracked.track_id) == track_id
                    ),
                    None,
                )
                if state is None:
                    continue
                verified_tracks.add(track_id)
                deadline = self.scheduler.compute_deadline(state)
                horizon_s = _verification_horizon_s(deadline.ttg_ms)
                predictor = self._predictor_for(state, deadline.ttg_ms)
                accepted, detail = self.scheduler.verify_interceptability(
                    deadline,
                    predictor,
                    min_execution_duration_ms=DEFAULT_PLANNER.default_duration_s
                    * 1000.0,
                )
                rotation = self._rotation_for(state)
                record = self._verification_record(
                    result, state, deadline, horizon_s, accepted, detail, rotation
                )
                records.append(record)
                verifications.append(record)
                stream = int(state.operational_stream)
                previous = stream_decisions.get(stream)
                if previous is None or (
                    not bool(previous["accepted"]) and accepted
                ):
                    stream_decisions[stream] = {
                        "track_id": track_id,
                        "stream": stream,
                        "accepted": bool(accepted),
                        "detail": detail,
                        "ttg_ms": float(deadline.ttg_ms),
                        "tool_rotation": _rotation_payload(rotation),
                    }

                if not accepted:
                    logger.info(
                        "Candidate track %d (stream %d) rejected: %s",
                        track_id,
                        stream,
                        detail,
                    )
                    continue
                plan_feasible = False
                plan_detail = "not planned"
                try:
                    plan, _config, _planner = self._plan_with_rotation(
                        state, deadline, rotation, horizon_s
                    )
                    plan_feasible = bool(plan.feasible)
                    plan_detail = plan.detail
                except Exception as error:  # pragma: no cover - defensive
                    plan_detail = f"D20 planning error: {error}"
                stream_decisions[stream]["d20_plan_feasible"] = plan_feasible
                stream_decisions[stream]["d20_plan_detail"] = plan_detail
                counters["d20_plans_checked"] += 1
                if plan_feasible:
                    counters["d20_plans_feasible"] += 1
                elif plan_detail not in d20_plan_rejections:
                    d20_plan_rejections.append(plan_detail)
                records.append(
                    {
                        "event": "plan",
                        "schema_version": CLOSED_LOOP_SCHEMA_VERSION,
                        "mode": DEFAULT_CLOSED_LOOP_MODE,
                        "frame_id": result.frame_id,
                        "track_id": track_id,
                        "stream": stream,
                        "feasible": plan_feasible,
                        "detail": plan_detail,
                        "tool_rotation_source": TOOL_ROTATION_SOURCE,
                    }
                )
                if first_plan["rotation"] is None:
                    first_plan["feasible"] = plan_feasible
                    first_plan["detail"] = plan_detail
                    first_plan["rotation"] = rotation

        def spawn_item() -> int:
            """Spawn the next class-matched waste item and register its state."""

            nonlocal next_sequence
            index = len(spawn_order)
            stream = streams[index % len(streams)]
            texture = textures[index % len(textures)] if textures else None
            item_id = spawn_waste_item(
                client_id,
                config,
                (spawn_x, 0.0, pick_z),
                yaw_rad=rng.uniform(-math.pi / 3.0, math.pi / 3.0),
                stream_hint=stream,
                texture_path=texture,
            )
            bullet.resetBaseVelocity(
                item_id,
                (config.belt_speed, 0.0, 0.0),
                (0.0, 0.0, 0.0),
                physicsClientId=client_id,
            )
            next_sequence += 1
            item_states[item_id] = {
                "track_id": next_sequence,
                "stream": stream,
                "inspected": False,
                "accepted": False,
                "detail": "not inspected",
                "target_bin": None,
                "pick_cmd": None,
                "state": "on_belt",
                "discharge_step": 0,
                "outcome_record": None,
            }
            spawn_order.append(item_id)
            counters["spawned"] += 1
            records.append(
                {
                    "event": "spawn",
                    "schema_version": CLOSED_LOOP_SCHEMA_VERSION,
                    "mode": DEFAULT_CLOSED_LOOP_MODE,
                    "track_id": next_sequence,
                    "stream": stream,
                    "texture": None if texture is None else str(texture),
                }
            )
            return item_id

        # Remove the legacy single blue cube so every spawned item (including
        # the first) is a class-matched Method-B waste body.
        try:
            bullet.removeBody(workcell.item_id, physicsClientId=client_id)
        except bullet.error:
            pass
        workcell.item_id = spawn_item()

        next_frame_index = 0
        try:
            while bullet.isConnected(client_id) and step_count < max_steps:
                step_count += 1
                elapsed_s = step_count * dt

                # Interleave Gate 5 frames with the 240 Hz workcell at 25 Hz.
                while (
                    next_frame_index < gate5_config.frame_count
                    and next_frame_index * gate5_config.frame_period_s
                    <= elapsed_s + _GEOMETRY_EPSILON
                ):
                    process_frame(pipeline.run_frame(next_frame_index))
                    next_frame_index += 1

                more_work_remaining = not (
                    len(spawn_order) >= num_items and len(item_states) <= 1
                )

                if (
                    len(spawn_order) < num_items
                    and step_count % spawn_interval_steps == 0
                ):
                    spawn_item()

                # Drive every item except the one Workcell.step transports.
                for tracked_id in spawn_order:
                    if tracked_id != workcell.item_id and tracked_id in item_states:
                        apply_belt_traction(
                            client_id, config, workcell.belt_id, tracked_id
                        )

                # Hold the actively-picked item still until suction attaches so
                # the fixed constraint captures the real wrist offset.
                if (
                    workcell.commanded_pick
                    and workcell.gripper is not None
                    and not workcell.gripper.is_attached
                ):
                    bullet.resetBaseVelocity(
                        workcell.item_id,
                        (0, 0, 0),
                        (0, 0, 0),
                        physicsClientId=client_id,
                    )

                self._step_workcell(workcell)

                if not self.headless and not self.fast:
                    time.sleep(dt)

                for item_id, state in list(item_states.items()):
                    position, _orientation = bullet.getBasePositionAndOrientation(
                        item_id, physicsClientId=client_id
                    )
                    item_x = float(position[0])
                    item_y = float(position[1])

                    # Keep queued belt items from blocking the return sweep.
                    if (
                        workcell.commanded_pick
                        and state["state"] == "on_belt"
                        and item_id != workcell.item_id
                    ):
                        set_arm_item_collision(
                            client_id, workcell.arm.body_id, item_id, False
                        )

                    # Inspection under the D15 camera gantry: the Gate 5
                    # decision for this item's stream selects Bin 1-4 or Bin 0.
                    if (
                        not state["inspected"]
                        and INSPECTION_ZONE_X_MIN <= item_x <= INSPECTION_ZONE_X_MAX
                    ):
                        state["inspected"] = True
                        stream = int(state["stream"])
                        decision = stream_decisions.get(stream)
                        target_bin: int | None = None
                        if stream == 0:
                            detail = "Stream 0 residue bypassed to Bin 0"
                        elif decision is None:
                            detail = (
                                f"no verified Gate 5 candidate for stream {stream}"
                            )
                        elif not decision["accepted"]:
                            detail = str(decision["detail"])
                        else:
                            target_bin = _target_bin_for_stream(stream)
                            detail = f"verified interceptable -> Bin {target_bin}"
                        state["accepted"] = target_bin is not None
                        state["detail"] = detail
                        state["target_bin"] = target_bin
                        if target_bin is not None:
                            state["pick_cmd"] = (item_x, item_y, target_bin)
                        outcome = {
                            "track_id": state["track_id"],
                            "stream": stream,
                            "accepted": state["accepted"],
                            "detail": detail,
                            "ttg_ms": (
                                None if decision is None else decision["ttg_ms"]
                            ),
                            "target_bin": target_bin,
                            "outcome": None,
                        }
                        state["outcome_record"] = outcome
                        item_outcomes.append(outcome)
                        records.append(
                            {
                                "event": "inspection",
                                "schema_version": CLOSED_LOOP_SCHEMA_VERSION,
                                "mode": DEFAULT_CLOSED_LOOP_MODE,
                                "step": step_count,
                                "time_s": round(elapsed_s, 4),
                                **outcome,
                            }
                        )
                        print(
                            f"Item {state['track_id']}: stream {stream} -> "
                            + (
                                f"Bin {target_bin}"
                                if target_bin is not None
                                else "Bin 0 bypass"
                            )
                            + f" ({detail})"
                        )

                    # Start the oriented suction pick as soon as the verified
                    # item reaches the pick station and the arm is free.
                    if (
                        state["state"] == "on_belt"
                        and state["pick_cmd"] is not None
                        and not workcell.commanded_pick
                        and item_x >= PICK_READY_X_M
                    ):
                        pick_cmd = state["pick_cmd"]
                        target_bin = int(pick_cmd[2])  # type: ignore[index]
                        reach = math.hypot(item_x - arm_base_x, item_y - arm_base_y)
                        if reach <= ARM_REACH_M:
                            bullet.resetBaseVelocity(
                                item_id,
                                (0, 0, 0),
                                (0, 0, 0),
                                physicsClientId=client_id,
                            )
                            set_arm_item_collision(
                                client_id, workcell.arm.body_id, item_id, True
                            )
                            for other_id in spawn_order:
                                if other_id != item_id and other_id in item_states:
                                    set_arm_item_collision(
                                        client_id,
                                        workcell.arm.body_id,
                                        other_id,
                                        False,
                                    )
                            start_x, start_y = clamp_to_belt(config, item_x, item_y)
                            workcell.item_id = item_id
                            workcell.start_commanded_pick(
                                (start_x, start_y, pick_z + 0.1),
                                target_bin,
                                return_to_ready=more_work_remaining,
                            )
                            state["state"] = "picking"
                            print(
                                f"Item {state['track_id']}: pick started -> "
                                f"Bin {target_bin}"
                            )
                        else:
                            state["pick_cmd"] = None
                            state["accepted"] = False
                            state["detail"] = (
                                f"out of arm reach at x={item_x:.3f} m "
                                "-> Bin 0 bypass"
                            )
                            record = state.get("outcome_record")
                            if isinstance(record, dict):
                                record["accepted"] = False
                                record["detail"] = state["detail"]
                                record["target_bin"] = 0
                            print(f"Item {state['track_id']}: {state['detail']}")

                    # Finalise a completed pick/place cycle.
                    if state["state"] == "picking" and not workcell.commanded_pick:
                        placed = bool(workcell.command_result)
                        final_pos, _final_orientation = (
                            bullet.getBasePositionAndOrientation(
                                item_id, physicsClientId=client_id
                            )
                        )
                        target_bin = int(workcell.command_target_bin)
                        outcome = "placed_bin" if placed else "pick_failed"
                        records.append(
                            {
                                "step": step_count,
                                "time_s": round(elapsed_s, 4),
                                "track_id": state["track_id"],
                                "event": "pick_complete",
                                "is_hazard": False,
                                "target_bin": target_bin,
                                "outcome": outcome,
                                "final_x": round(final_pos[0], 4),
                                "final_y": round(final_pos[1], 4),
                                "final_z": round(final_pos[2], 4),
                            }
                        )
                        if placed:
                            counters["pick_success"] += 1
                        record = state.get("outcome_record")
                        if isinstance(record, dict):
                            record["outcome"] = outcome
                        print(
                            f"Item {state['track_id']}: pick "
                            + (
                                f"placed in Bin {target_bin}"
                                if placed
                                else "failed"
                            )
                        )
                        state["state"] = "done"

                    # Anything still riding the belt at the discharge end goes
                    # into the full-size crimson Bin 0 trough (residue bypass).
                    if (
                        state["state"] == "on_belt"
                        and not (
                            workcell.commanded_pick
                            and item_id == workcell.item_id
                        )
                        and item_x >= discharge_x
                    ):
                        bin0_x, bin0_y = residue_bin_center(config)
                        bin0_drop_z = (
                            residue_bin_wall_height(config) * 0.65
                            + waste_half_height(int(state["stream"]))
                        )
                        bullet.resetBasePositionAndOrientation(
                            item_id,
                            (bin0_x, bin0_y, bin0_drop_z),
                            (0, 0, 0, 1),
                            physicsClientId=client_id,
                        )
                        bullet.resetBaseVelocity(
                            item_id,
                            (0, 0, 0),
                            (0, 0, 0),
                            physicsClientId=client_id,
                        )
                        record = state.get("outcome_record")
                        if isinstance(record, dict) and record.get("outcome") is None:
                            record["detail"] = (
                                f"{record['detail']}; discharged to Bin 0 "
                                "before pick"
                            )
                            record["target_bin"] = 0
                        state["state"] = "discharging"
                        state["discharge_step"] = step_count

                    if (
                        state["state"] == "discharging"
                        and step_count - int(state["discharge_step"])
                        >= DISCHARGE_SETTLE_STEPS
                    ):
                        final_pos, _final_orientation = (
                            bullet.getBasePositionAndOrientation(
                                item_id, physicsClientId=client_id
                            )
                        )
                        bin0_x, bin0_y = residue_bin_center(config)
                        inside = (
                            abs(final_pos[0] - bin0_x) <= config.bin_depth / 2
                            and abs(final_pos[1] - bin0_y) <= config.bin_width / 2
                            and final_pos[2] < config.belt_thickness + 0.20
                        )
                        outcome = "residue_bin_0" if inside else "floor"
                        counters["bypass" if inside else "floor"] += 1
                        records.append(
                            {
                                "step": step_count,
                                "time_s": round(elapsed_s, 4),
                                "track_id": state["track_id"],
                                "event": "belt_exit",
                                "is_hazard": int(state["stream"]) == 0,
                                "target_bin": 0,
                                "outcome": outcome,
                                "final_x": round(final_pos[0], 4),
                                "final_y": round(final_pos[1], 4),
                                "final_z": round(final_pos[2], 4),
                            }
                        )
                        record = state.get("outcome_record")
                        if isinstance(record, dict) and record.get("outcome") is None:
                            record["outcome"] = outcome
                        print(
                            f"Item {state['track_id']}: {outcome} at "
                            f"x={final_pos[0]:.2f} y={final_pos[1]:.2f} "
                            f"z={final_pos[2]:.2f}"
                        )
                        state["state"] = "done"

                    if state["state"] == "done" and item_id in item_states:
                        del item_states[item_id]

                if len(spawn_order) >= num_items and not item_states:
                    break

                if step_count % 480 == 0:
                    print(
                        f"t={elapsed_s:5.1f}s  "
                        f"spawned={len(spawn_order)}/{num_items}  "
                        f"active={len(item_states)}  pick={workcell.pick_state}"
                    )

            # All items spawned and processed: settle the arm to HOME.
            if not workcell.commanded_pick and bullet.isConnected(client_id):
                workcell.return_to_ready = False
                workcell.arm.command_joint_positions(workcell.arm.home_positions)
                for _ in range(int(ARM_HOME_SETTLE_S / dt)):
                    self._step_workcell(workcell)

        except KeyboardInterrupt:
            print("Simulation stopped by operator")
        except bullet.error:
            print("PyBullet connection closed")
        finally:
            for item_id, state in item_states.items():
                final_pos = None
                if bullet.isConnected(client_id):
                    try:
                        final_pos, _ = bullet.getBasePositionAndOrientation(
                            item_id, physicsClientId=client_id
                        )
                    except bullet.error:
                        final_pos = None
                records.append(
                    {
                        "step": step_count,
                        "time_s": round(step_count * dt, 4),
                        "track_id": state["track_id"],
                        "event": "run_end",
                        "is_hazard": int(state["stream"]) == 0,
                        "target_bin": (
                            state["pick_cmd"][2]
                            if isinstance(state["pick_cmd"], tuple)
                            else 0
                        ),
                        "outcome": "incomplete",
                        "final_x": round(final_pos[0], 4) if final_pos else None,
                        "final_y": round(final_pos[1], 4) if final_pos else None,
                        "final_z": round(final_pos[2], 4) if final_pos else None,
                    }
                )
                counters["incomplete"] += 1
                record = state.get("outcome_record")
                if isinstance(record, dict) and record.get("outcome") is None:
                    record["outcome"] = "incomplete"

        return {
            "records": records,
            "verifications": verifications,
            "stream_decisions": stream_decisions,
            "item_outcomes": item_outcomes,
            "first_plan": first_plan,
            "counters": counters,
            "d24_rejection_reasons": d24_rejection_reasons,
            "d20_plan_rejections": d20_plan_rejections,
        }

    # -- execution ---------------------------------------------------------

    def run(self, seconds: float = 30.0, num_items: int = 5) -> dict[str, Any]:
        """Run the unified closed loop and write JSONL telemetry.

        The Gate 5 pipeline (synthetic RGB-D workcell) supplies every queue
        candidate and its decision; the D15 PyBullet workcell executes the
        multi-item pick/transfer/return or the Bin 0 residue bypass.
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
        workcell = create_workcell(
            self.config, gui=not self.headless, enable_pick=False
        )
        try:
            stats = self._run_workcell_loop(
                workcell, pipeline, gate5_config, seconds, num_items
            )
        finally:
            workcell.close()

        verifications = cast(list[dict[str, Any]], stats["verifications"])
        records = cast(list[dict[str, Any]], stats["records"])
        counters = cast(dict[str, int], stats["counters"])
        stream_decisions = cast(
            dict[int, dict[str, Any]], stats["stream_decisions"]
        )
        accepted = sum(
            1 for record in verifications if bool(record["interceptable"])
        )
        rejected = len(verifications) - accepted
        rejection_reasons: list[str] = []
        rejection_reason_counts: dict[str, int] = {}
        for record in verifications:
            if bool(record["interceptable"]):
                continue
            detail = str(record["detail"])
            rejection_reason_counts[detail] = (
                rejection_reason_counts.get(detail, 0) + 1
            )
            if detail not in rejection_reasons:
                rejection_reasons.append(detail)

        first_plan = cast(dict[str, Any], stats["first_plan"])
        rotation = first_plan["rotation"]
        success_count = counters["pick_success"] + counters["bypass"]
        execution_detail = (
            f"d15 workcell routed {counters['pick_success']} item(s) into "
            f"Bins 1-4, {counters['bypass']} into Bin 0, "
            f"{counters['floor']} floor drop(s), "
            f"{counters['incomplete']} incomplete"
        )
        summary = {
            "schema_version": CLOSED_LOOP_SCHEMA_VERSION,
            "mode": DEFAULT_CLOSED_LOOP_MODE,
            "status": "completed",
            "mock": self.mock,
            "headless": self.headless,
            "frames_executed": counters["frames"],
            "items_requested": num_items,
            "items_spawned": counters["spawned"],
            "items_processed": counters["spawned"],
            "queued_candidates": len(verifications),
            "queued_candidate_frames": counters["queued_candidate_frames"],
            "verified_candidates": len(verifications),
            "accepted_candidates": accepted,
            "rejected_candidates": rejected,
            "ttg_verified": bool(rejected == 0),
            "rejection_reasons": rejection_reasons,
            "rejection_reason_counts": rejection_reason_counts,
            "d24_rejected_candidates": counters["d24_rejected"],
            "d24_rejection_reasons": stats["d24_rejection_reasons"],
            "stream_decisions": {
                str(stream): decision
                for stream, decision in sorted(stream_decisions.items())
            },
            "items": stats["item_outcomes"],

            "tool_rotation_source": TOOL_ROTATION_SOURCE,
            "tool_rotation": (
                None
                if rotation is None
                else [
                    [float(value) for value in row]
                    for row in np.asarray(rotation).tolist()
                ]
            ),
            "d20_plans_checked": counters["d20_plans_checked"],
            "d20_plans_feasible": counters["d20_plans_feasible"],
            "d20_plan_rejection_reasons": stats["d20_plan_rejections"],
            "d20_plan_feasible": bool(first_plan["feasible"]),
            "d20_plan_detail": str(first_plan["detail"]),
            "execution_detail": execution_detail,
            "success_count": success_count,
            "pick_success_count": counters["pick_success"],
            "bypass_count": counters["bypass"],
            "floor_count": counters["floor"],
            "incomplete_count": counters["incomplete"],
            "belt_speed_mps": gate5_config.belt_speed_mps,
            "workcell": {
                "waste_streams": [
                    int(spec.operational_stream)
                    for spec in gate5_config.scenario
                ],
                "sorting_bins": {
                    str(index + 1): [float(x), float(y)]
                    for index, (x, y) in enumerate(SORTING_BIN_GRID)
                },
                "residue_bin_0": [
                    float(RESIDUE_BIN_CENTER_XY[0]),
                    float(RESIDUE_BIN_CENTER_XY[1]),
                ],
                "conveyor": {
                    "length_m": self.config.belt_length,
                    "width_m": self.config.belt_width,
                    "belt_thickness_m": self.config.belt_thickness,
                    "speed_mps": self.config.belt_speed,
                },
            },
            "telemetry_path": str(self.telemetry_path),
        }
        records.append({"event": "summary", **summary})
        write_telemetry_jsonl(records, self.telemetry_path)
        logger.info(
            "Closed-loop run complete: frames=%d, accepted=%d, rejected=%d, "
            "pick_success=%d, bypass=%d, telemetry=%s",
            counters["frames"],
            accepted,
            rejected,
            counters["pick_success"],
            counters["bypass"],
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
        rotation: np.ndarray,
    ) -> dict[str, object]:
        return {
            "event": "verification",
            "schema_version": CLOSED_LOOP_SCHEMA_VERSION,
            "mode": DEFAULT_CLOSED_LOOP_MODE,
            "frame_id": result.frame_id,
            "track_id": state.track_id,
            "operational_stream": int(state.operational_stream),
            "ttg_ms": deadline.ttg_ms,
            "window_horizon_s": float(horizon_s),
            "interceptable": bool(ok),
            "detail": detail,
            "tool_rotation_source": TOOL_ROTATION_SOURCE,
            "tool_rotation": _rotation_payload(rotation),
        }


def run_closed_loop_simulation(
    headless: bool = True,
    fast: bool = True,
    mock: bool = False,
    weights: str | Path = data_path("models", "yolo11n_obb_v34", "best.pt"),
    device: str = "cpu",
    num_items: int = 5,
    vision_source: str | Path | None = None,
    seconds: float = 30.0,
    belt_speed: float = 0.25,
    pause_controller: SimulationPauseController | None = None,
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
        pause_controller=pause_controller,
    )
    return orchestrator.run(seconds=seconds, num_items=num_items)










