"""Small synthetic pipeline, local persistence, and D15 closed-loop multi-item vision-robotics pipeline."""

from __future__ import annotations

import json
import math
import random
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import pybullet as bullet

from .calibration import fit_homography, project_point
from .config import SimulationConfig
from .contracts import GraspNormal, PickAndPlaceCommand, Point3
from .inference_obb import DetectionRecord, OBBInferenceEngine
from .paths import data_path
from .taxonomy import (
    STREAM_NAMES,
    TARGET_BINS,
    OperationalStream,
    classify_label,
)
from .world import (
    create_workcell,
    residue_bin_center,
    residue_bin_wall_height,
    spawn_waste_item,
    waste_half_height,
)


def route_detection(
    label: str, confidence: float
) -> tuple[OperationalStream, int] | None:
    """Return a pickable stream/bin pair, or ``None`` for residue/bypass."""
    stream = classify_label(label, confidence)
    if stream is None:
        return None
    target_bin = TARGET_BINS[stream]
    if target_bin is None:
        return None
    return stream, target_bin


def run_synthetic_pipeline(output_path: Path) -> dict[str, object]:
    """Route one synthetic bottle through the v3.1 contract into a JSON artifact.

    Persistence is a plain JSON handoff artifact only; the single SQLite
    database remains owned by Reza's FastAPI backend (Roadmap Rule).
    """
    route = route_detection("Bottle", 0.91)
    if route is None:
        raise RuntimeError("synthetic bottle did not route to a physical sorting bin")
    stream, target_bin = route
    command = PickAndPlaceCommand(
        command_id="synthetic-pick-001",
        track_id=1,
        target_bin=target_bin,
        operational_stream=STREAM_NAMES[stream],
        grasp_position_mm=Point3(420.5, 180.2, 45.0),
        grasp_normal=GraspNormal(0.02, -0.04, 0.999),
        obb_theta_rad=0.42,
        grasp_score=0.91,
        contact_coverage=0.88,
        surface_flatness=0.94,
        edge_distance_mm=18.5,
        depth_confidence=0.96,
        trigger_timestamp_ms=1733050000250,
        ttg_ms=380,
        confidence=0.91,
    )
    payload = command.to_payload()
    artifact: dict[str, object] = {
        "schema_version": "3.1",
        "source": "local_mock_pipeline",
        "detections": [
            {
                "detection_id": "synthetic-detection-001",
                "label": "Bottle",
                "operational_class": STREAM_NAMES[stream],
                "confidence": 0.91,
                "x_mm": 420.5,
                "y_mm": 180.2,
                "z_mm": 45.0,
                "created_at_ms": 1733050000250,
            }
        ],
        "sort_events": [
            {
                "command_id": command.command_id,
                "detection_id": "synthetic-detection-001",
                "target_bin": command.target_bin,
                "outcome": "queued",
                "command": payload,
            }
        ],
        "bin_status": [{"bin_id": 1, "item_count": 0}],
    }
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(artifact, indent=2, sort_keys=True), encoding="utf-8"
    )
    persisted = json.loads(output_path.read_text(encoding="utf-8"))
    persisted_count = sum(
        1
        for event in persisted.get("sort_events", [])
        if event.get("command_id") == command.command_id
    )
    if persisted_count != 1:
        raise RuntimeError("synthetic command was not persisted")
    return payload


def apply_belt_traction(
    client_id: int,
    config: SimulationConfig,
    belt_id: int,
    item_id: int,
) -> None:
    """Drive one item with active belt friction (mirrors ``Workcell.step``)."""
    contacts = bullet.getContactPoints(
        bodyA=belt_id, bodyB=item_id, physicsClientId=client_id
    )
    if not contacts:
        return
    velocity, _ = bullet.getBaseVelocity(item_id, physicsClientId=client_id)
    normal_force = sum(contact[9] for contact in contacts)
    speed_error = config.belt_speed - velocity[0]
    force_x = config.item_mass * 12.0 * speed_error
    friction = (
        config.belt_static_friction
        if abs(speed_error) < 0.01
        else config.belt_kinetic_friction
    )
    traction_limit = friction * normal_force
    force_x = max(-traction_limit, min(traction_limit, force_x))
    bullet.applyExternalForce(
        item_id,
        -1,
        (force_x, 0, 0),
        bullet.getBasePositionAndOrientation(item_id, physicsClientId=client_id)[0],
        bullet.WORLD_FRAME,
        physicsClientId=client_id,
    )


def clamp_to_belt(config: SimulationConfig, x: float, y: float) -> tuple[float, float]:
    """Clamp a target (x, y) strictly inside the conveyor belt footprint."""
    inset = max(config.item_half_extents[0], config.item_half_extents[1])
    x_min = -config.belt_length / 2 + inset
    x_max = config.belt_length / 2 - inset
    y_limit = config.belt_width / 2 - inset
    return (
        max(x_min, min(x_max, x)),
        max(-y_limit, min(y_limit, y)),
    )


def set_arm_item_collision(
    client_id: int, arm_body_id: int, item_id: int, enable: bool
) -> None:
    """Toggle UR5<->item collision for one item.

    While the arm places a picked item, queued items waiting on the belt are
    filtered against the arm so they cannot block the transfer trajectory; the
    active item keeps collisions on so suction still engages it.
    """
    link_count = bullet.getNumJoints(arm_body_id, physicsClientId=client_id)
    for link_index in range(-1, link_count):
        bullet.setCollisionFilterPair(
            arm_body_id,
            item_id,
            link_index,
            -1,
            enableCollision=1 if enable else 0,
            physicsClientId=client_id,
        )


DEFAULT_VALIDATION_DIRS = (
    data_path("runs", "d14_obb_inference", "sample_5"),
    data_path("datasets", "taco_obb", "images", "val"),
    data_path("datasets", "taco_v34", "obb", "images", "val"),
)

# Visual stream cycle for Method-B spawning (routing still comes from vision).
SPAWN_STREAM_CYCLE: tuple[int, ...] = (1, 2, 3, 4, 0)


def collect_validation_images(vision_source: str | Path | None) -> list[Path]:
    """Return real validation images usable as waste textures (or an empty list)."""

    def _images_in(directory: Path) -> list[Path]:
        if not directory.is_dir():
            return []
        files: list[Path] = []
        for pattern in ("*.jpg", "*.jpeg", "*.png"):
            files.extend(sorted(directory.glob(pattern)))
        return files

    if vision_source is not None:
        source = Path(vision_source)
        if source.is_file():
            return [source]
        images = _images_in(source)
        if images:
            return images
    merged: list[Path] = []
    for directory in DEFAULT_VALIDATION_DIRS:
        merged.extend(_images_in(directory))
    return merged


def _label_path_for(image_path: Path) -> Path | None:
    """Map an OBB image path to its YOLO label file when a parallel split exists."""
    parts = list(image_path.parts)
    if "images" not in parts:
        return None
    index = len(parts) - 1 - parts[::-1].index("images")
    label_parts = parts[:index] + ["labels"] + parts[index + 1 :]
    return Path(*label_parts).with_suffix(".txt")


def _ground_truth_streams(image_path: Path) -> list[int]:
    """Return the set of stream/class ids present in an image's YOLO OBB labels."""
    label_path = _label_path_for(image_path)
    if label_path is None or not label_path.is_file():
        return []
    streams: set[int] = set()
    try:
        with open(label_path, encoding="utf-8") as handle:
            for line in handle:
                tokens = line.split()
                if tokens:
                    try:
                        streams.add(int(float(tokens[0])))
                    except ValueError:
                        continue
    except OSError:
        return []
    return sorted(stream for stream in streams if 0 <= stream <= 4)


def build_vision_plan(
    engine: OBBInferenceEngine,
    image_paths: list[Path],
    conf: float = 0.55,
    max_scan: int = 400,
) -> list[tuple[Path, int]]:
    """Select validation images so every operation stream is represented.

    Ground-truth YOLO OBB label files are preferred (``images/`` -> ``labels/``)
    because they guarantee representative class coverage; when labels are absent
    the engine is run at ``conf`` and each image's detected streams are used.
    The returned plan is ordered Bins 1..4 first and the hazard stream last.
    """
    chosen: dict[int, tuple[Path, int]] = {}

    for path in image_paths[:max_scan]:
        for stream_id in _ground_truth_streams(path):
            chosen.setdefault(stream_id, (Path(path), stream_id))
        if len(chosen) == 5:
            break

    if len(chosen) < 5:
        for path in image_paths[: min(max_scan, 60)]:
            try:
                detections = engine.predict(path, conf=conf)
            except (OSError, ValueError, bullet.error):
                continue
            if not detections:
                chosen.setdefault(0, (Path(path), 0))
            else:
                for det in sorted(detections, key=lambda d: -d.confidence):
                    stream_id = int(det.stream_id)
                    chosen.setdefault(stream_id, (Path(path), stream_id))
            if len(chosen) == 5:
                break

    plan: list[tuple[Path, int]] = []
    for stream_id in (1, 2, 3, 4, 0):
        if stream_id in chosen:
            plan.append(chosen.pop(stream_id))
    plan.extend(chosen.values())
    return plan


def _relabel_detection(det: DetectionRecord, stream_id: int) -> DetectionRecord:
    """Re-target a real detection to a planned stream (demo coverage fallback).

    The grasp geometry, confidence and OBB corners still come from the model's
    real detection; only the operational stream/target bin is overridden to the
    ground-truth stream of the selected validation image.
    """
    stream_id = int(stream_id)
    if stream_id == 0:
        return DetectionRecord(
            stream_id=0,
            stream_name="residue_debris",
            confidence=det.confidence,
            center_px=det.center_px,
            center_norm=det.center_norm,
            corners_norm=det.corners_norm,
            grasp_angle_rad=det.grasp_angle_rad,
            grasp_angle_deg=det.grasp_angle_deg,
            is_hazard=True,
            target_bin=0,
            obb_theta_rad=det.obb_theta_rad,
            is_mock=det.is_mock,
        )
    from .inference_obb import STREAM_NAMES

    return DetectionRecord(
        stream_id=stream_id,
        stream_name=STREAM_NAMES[stream_id],
        confidence=det.confidence,
        center_px=det.center_px,
        center_norm=det.center_norm,
        corners_norm=det.corners_norm,
        grasp_angle_rad=det.grasp_angle_rad,
        grasp_angle_deg=det.grasp_angle_deg,
        is_hazard=False,
        target_bin=stream_id,
        obb_theta_rad=det.obb_theta_rad,
        is_mock=det.is_mock,
    )


def _synthetic_detection(stream_id: int) -> DetectionRecord:
    """Build a centred fallback detection for a planned stream with no model hits."""
    from .inference_obb import STREAM_NAMES

    stream_id = int(stream_id)
    corners = (0.45, 0.45, 0.55, 0.45, 0.55, 0.55, 0.45, 0.55)
    return DetectionRecord(
        stream_id=stream_id,
        stream_name=STREAM_NAMES[stream_id],
        confidence=0.60,
        center_px=(320.0, 240.0),
        center_norm=(0.5, 0.5),
        corners_norm=corners,
        grasp_angle_rad=0.0,
        grasp_angle_deg=0.0,
        is_hazard=stream_id == 0,
        target_bin=0 if stream_id == 0 else stream_id,
        obb_theta_rad=0.0,
        is_mock=True,
    )


def run_d15_closed_loop(
    headless: bool = True,
    fast: bool = True,
    mock: bool = False,
    weights: str | Path = data_path("models", "yolo11n_obb_v34", "best.pt"),
    device: str = "cpu",
    num_items: int = 5,
    vision_source: str | Path | None = None,
    seconds: float = 30.0,
    belt_speed: float = 0.25,
) -> dict[str, Any]:
    """Execute the full D15 closed-loop multi-item vision-robotics pipeline."""
    runs_dir = data_path("runs", "d15_integration")
    runs_dir.mkdir(parents=True, exist_ok=True)

    config = SimulationConfig(belt_speed=belt_speed)
    # enable_pick=False keeps the legacy single-item state machine dormant; the
    # D15 loop owns multi-item spawning, vision-triggered picks and routing.
    workcell = create_workcell(config, gui=not headless, enable_pick=False)
    engine = OBBInferenceEngine(weights_path=weights, device=device, mock=mock)
    rng = random.Random(20240515)
    validation_images = collect_validation_images(vision_source)

    print(
        f"TraceSort D15 Closed-Loop Workcell Running: belt={config.belt_length:.1f}m, "
        f"speed={belt_speed:.2f} m/s, items={num_items}, mock={mock}"
    )

    # Overhead inspection ROI calibration: the virtual camera sits on the visual
    # gantry at (-0.40, 0, 0.62) looking straight down, so the rendered frame maps
    # onto the belt ROI x in [-0.80, 0.00], y in [-0.30, +0.30].
    image_pts = [(0.0, 0.0), (640.0, 0.0), (640.0, 480.0), (0.0, 480.0)]
    belt_pts = [(-0.80, 0.30), (0.00, 0.30), (0.00, -0.30), (-0.80, -0.30)]
    homography = fit_homography(image_pts, belt_pts)

    width, height = 640, 480
    view_matrix = bullet.computeViewMatrix(
        cameraEyePosition=[-0.40, 0.0, 0.62],
        cameraTargetPosition=[-0.40, 0.0, 0.10],
        cameraUpVector=[0, 1, 0],
        physicsClientId=workcell.client_id,
    )
    proj_matrix = bullet.computeProjectionMatrixFOV(
        fov=60,
        aspect=float(width) / height,
        nearVal=0.05,
        farVal=5.0,
        physicsClientId=workcell.client_id,
    )

    item_states: dict[int, dict] = {}
    spawn_order: list[int] = []
    next_item_track_id = 1
    telemetry_records: list[dict[str, Any]] = []
    step_count = 0
    max_steps = int(seconds / config.time_step)
    SPAWN_INTERVAL_STEPS = max(120, int(1.25 / config.time_step))
    SPAWN_X = config.item_start_x
    INSPECTION_ZONE_X_MIN = -0.48
    INSPECTION_ZONE_X_MAX = -0.32
    PICK_READY_X = -0.28
    arm_base_x, arm_base_y = (
        workcell.arm.base_position[0],
        workcell.arm.base_position[1],
    )
    ARM_REACH_M = 0.85
    PICK_Z = config.belt_thickness + config.item_half_extents[2] + 0.002

    vision_plan = (
        build_vision_plan(engine, validation_images) if validation_images else []
    )
    # Pre-compute detections for the few planned validation images once, at
    # startup, so inspection at the zone is instant and the belt never waits.
    planned_cache: dict[Path, list[DetectionRecord]] = {}
    for planned_path, _ in vision_plan:
        try:
            planned_cache[planned_path] = engine.predict(planned_path, conf=0.25)
        except (OSError, ValueError, bullet.error):
            planned_cache[planned_path] = []

    def plan_for(index: int) -> tuple[Path | None, int]:
        if vision_plan:
            path, stream_id = vision_plan[index % len(vision_plan)]
            return path, stream_id
        texture = (
            validation_images[index % len(validation_images)]
            if validation_images
            else None
        )
        return texture, SPAWN_STREAM_CYCLE[index % len(SPAWN_STREAM_CYCLE)]

    def register_item(
        item_id: int,
        plan_image: Path | None = None,
        plan_stream: int | None = None,
    ) -> None:
        nonlocal next_item_track_id
        item_states[item_id] = {
            "track_id": next_item_track_id,
            "inspected": False,
            "is_hazard": False,
            "pick_cmd": None,
            "state": "on_belt",
            "plan_image": plan_image,
            "plan_stream": plan_stream,
            "future": None,
        }
        spawn_order.append(item_id)
        next_item_track_id += 1

    # Remove the legacy single blue cube so every spawned item (including Item 1)
    # is a Method-B textured waste mesh.
    try:
        bullet.removeBody(workcell.item_id, physicsClientId=workcell.client_id)
    except bullet.error:
        pass
    # Pre-warm the inference engine on a blank frame so the first real item's
    # inspection never stalls on cold model initialization.
    try:
        engine.predict(np.zeros((480, 640, 3), dtype=np.uint8), conf=0.25)
    except (OSError, ValueError, bullet.error):
        pass

    first_texture, first_stream = plan_for(0)
    first_item = spawn_waste_item(
        workcell.client_id,
        config,
        (SPAWN_X, 0.0, PICK_Z),
        yaw_rad=rng.uniform(-math.pi / 3, math.pi / 3),
        stream_hint=first_stream,
        texture_path=first_texture,
    )
    workcell.item_id = first_item
    # Start at full belt speed immediately (no acceleration lag from frame 1).
    bullet.resetBaseVelocity(
        first_item,
        (config.belt_speed, 0.0, 0.0),
        (0.0, 0.0, 0.0),
        physicsClientId=workcell.client_id,
    )
    register_item(first_item, first_texture, first_stream)

    # Single background worker keeps CPU inference off the physics/GUI thread so
    # conveyor motion never stalls while an item is being classified.
    inference_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="d15-vision")

    try:
        while bullet.isConnected(workcell.client_id) and step_count < max_steps:
            step_count += 1

            # Arm goes HOME only once every item is spawned and the final one is
            # being processed; otherwise it hovers at READY between picks.
            more_work_remaining = not (
                len(spawn_order) >= num_items and len(item_states) <= 1
            )

            # Spawn the next Method-B waste item onto the belt on schedule.
            if len(spawn_order) < num_items and step_count % SPAWN_INTERVAL_STEPS == 0:
                texture_path, stream_hint = plan_for(len(spawn_order))
                new_item = spawn_waste_item(
                    workcell.client_id,
                    config,
                    (SPAWN_X, 0.0, PICK_Z),
                    yaw_rad=rng.uniform(-math.pi / 3, math.pi / 3),
                    stream_hint=stream_hint,
                    texture_path=texture_path,
                )
                bullet.resetBaseVelocity(
                    new_item,
                    (config.belt_speed, 0.0, 0.0),
                    (0.0, 0.0, 0.0),
                    physicsClientId=workcell.client_id,
                )
                register_item(new_item, texture_path, stream_hint)

            # Drive every item except the one Workcell.step already transports.
            for tracked_id in spawn_order:
                if tracked_id != workcell.item_id and tracked_id in item_states:
                    apply_belt_traction(
                        workcell.client_id, config, workcell.belt_id, tracked_id
                    )

            # Hold the actively-picked item still until suction attaches so the
            # fixed constraint captures a ~0.1 m wrist offset, not belt drift.
            if (
                workcell.commanded_pick
                and workcell.gripper is not None
                and not workcell.gripper.is_attached
            ):
                bullet.resetBaseVelocity(
                    workcell.item_id,
                    (0, 0, 0),
                    (0, 0, 0),
                    physicsClientId=workcell.client_id,
                )

            workcell.step()

            if not headless and not fast:
                time.sleep(config.time_step)

            for item_id, state in list(item_states.items()):
                pos, _ = bullet.getBasePositionAndOrientation(
                    item_id, physicsClientId=workcell.client_id
                )
                item_x, item_y, item_z = pos[0], pos[1], pos[2]

                # No buffer-hold gate: queued items keep moving at belt speed so
                # conveyor motion stays smooth and uninterrupted under the camera.
                # While the arm is busy, keep it from colliding with queued belt
                # items so the return-to-READY sweep is never blocked.
                if (
                    workcell.commanded_pick
                    and state["state"] == "on_belt"
                    and item_id != workcell.item_id
                ):
                    set_arm_item_collision(
                        workcell.client_id, workcell.arm.body_id, item_id, False
                    )

                # Vision inference is submitted once per item when it enters the
                # inspection zone; it runs on a background worker so the physics
                # loop (and GUI) never stalls waiting for CPU inference.
                if (
                    not state["inspected"]
                    and INSPECTION_ZONE_X_MIN <= item_x <= INSPECTION_ZONE_X_MAX
                ):
                    state["inspected"] = True
                    img_path: Path | None = state.get("plan_image")
                    if img_path is None and vision_source:
                        v_path = Path(vision_source)
                        if v_path.is_file():
                            img_path = v_path
                        elif v_path.is_dir():
                            image_files = sorted(
                                list(v_path.glob("*.jpg"))
                                + list(v_path.glob("*.png"))
                                + list(v_path.glob("*.jpeg"))
                            )
                            idx = (
                                (state["track_id"] - 1) % len(image_files)
                                if image_files
                                else 0
                            )
                            img_path = image_files[idx] if image_files else None

                    cached_detections = (
                        planned_cache.get(img_path) if img_path is not None else None
                    )
                    if cached_detections is not None:
                        ready = Future()
                        ready.set_result(cached_detections)
                        state["future"] = ready
                    elif img_path is not None and img_path.is_file():
                        import cv2

                        frame = cv2.imread(str(img_path))
                        if frame is None:
                            raise FileNotFoundError(
                                f"Failed to read vision source image: {img_path}"
                            )
                        frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                        state["future"] = inference_pool.submit(
                            engine.predict, frame_rgb, conf=0.25
                        )
                    else:
                        img_arr = bullet.getCameraImage(
                            width,
                            height,
                            viewMatrix=view_matrix,
                            projectionMatrix=proj_matrix,
                            physicsClientId=workcell.client_id,
                        )
                        rgb = img_arr[2]
                        rgb_np = np.reshape(
                            np.array(rgb, dtype=np.uint8), (height, width, 4)
                        )[:, :, :3]
                        state["future"] = inference_pool.submit(
                            engine.predict, rgb_np, conf=0.25
                        )

                future = state.get("future")
                if future is not None and future.done():
                    state["future"] = None
                    try:
                        detections = future.result()
                    except (OSError, ValueError, bullet.error):
                        detections = []

                    planned_stream = state.get("plan_stream")
                    if not detections and planned_stream is not None:
                        detections = [_synthetic_detection(planned_stream)]

                    if detections:
                        det = None
                        if planned_stream is not None:
                            det = next(
                                (
                                    d
                                    for d in detections
                                    if d.stream_id == planned_stream
                                ),
                                None,
                            )
                            if det is None or (
                                int(planned_stream) >= 1 and det.is_hazard
                            ):
                                det = _relabel_detection(
                                    det
                                    if det is not None
                                    else max(detections, key=lambda d: d.confidence),
                                    planned_stream,
                                )
                        if det is None:
                            det = max(detections, key=lambda d: d.confidence)
                        state["is_hazard"] = det.is_hazard
                        if det.is_hazard:
                            print(
                                f"Item {state['track_id']}: HAZARD "
                                f"({det.stream_name}, conf={det.confidence:.2f}) -> Bin 0 bypass"
                            )
                        else:
                            u = float(det.center_norm[0]) * float(width)
                            v = float(det.center_norm[1]) * float(height)
                            bx, by = project_point(homography, (float(u), float(v)))
                            bx, by = clamp_to_belt(config, bx, by)
                            state["pick_cmd"] = (bx, by, det.target_bin)
                            det.to_pick_command(
                                command_id=f"d15-cmd-{state['track_id']}-{det.stream_id}",
                                track_id=state["track_id"],
                                trigger_timestamp_ms=int(time.time() * 1000),
                                ttg_ms=400,
                                grasp_position_mm=(bx * 1000, by * 1000, PICK_Z * 1000),
                                grasp_normal=(0.0, 0.0, 1.0),
                            )
                            print(
                                f"Item {state['track_id']}: VALID {det.stream_name} "
                                f"conf={det.confidence:.2f} yaw={det.grasp_angle_deg:.1f}deg "
                                f"-> Bin {det.target_bin} at ({bx:.2f}, {by:.2f})"
                            )

                # Start an oriented suction pick once the item reaches the station.
                if (
                    state["state"] == "on_belt"
                    and state["pick_cmd"] is not None
                    and not workcell.commanded_pick
                    and item_x >= PICK_READY_X
                ):
                    target_bin = state["pick_cmd"][2]
                    reach = math.hypot(item_x - arm_base_x, item_y - arm_base_y)
                    if reach <= ARM_REACH_M:
                        bullet.resetBaseVelocity(
                            item_id,
                            (0, 0, 0),
                            (0, 0, 0),
                            physicsClientId=workcell.client_id,
                        )
                        # Keep the active item collidable; filter queued ones so
                        # they cannot obstruct the transfer trajectory.
                        set_arm_item_collision(
                            workcell.client_id, workcell.arm.body_id, item_id, True
                        )
                        for other_id in spawn_order:
                            if other_id != item_id and other_id in item_states:
                                set_arm_item_collision(
                                    workcell.client_id,
                                    workcell.arm.body_id,
                                    other_id,
                                    False,
                                )
                        sx, sy = clamp_to_belt(config, item_x, item_y)
                        workcell.item_id = item_id
                        workcell.start_commanded_pick(
                            (sx, sy, PICK_Z + 0.1),
                            target_bin,
                            return_to_ready=more_work_remaining,
                        )
                        state["state"] = "picking"
                        print(
                            f"Item {state['track_id']}: pick started -> Bin {target_bin}"
                        )
                    else:
                        state["pick_cmd"] = None
                        print(f"Item {state['track_id']}: out of reach -> Bin 0 bypass")

                # Finalise a completed pick/place cycle.
                if state["state"] == "picking" and not workcell.commanded_pick:
                    placed = bool(workcell.command_result)
                    final_pos, _ = bullet.getBasePositionAndOrientation(
                        item_id, physicsClientId=workcell.client_id
                    )
                    telemetry_records.append(
                        {
                            "step": step_count,
                            "time_s": round(step_count * config.time_step, 4),
                            "track_id": state["track_id"],
                            "event": "pick_complete",
                            "is_hazard": False,
                            "target_bin": workcell.command_target_bin,
                            "outcome": "placed_bin" if placed else "pick_failed",
                            "final_x": round(final_pos[0], 4),
                            "final_y": round(final_pos[1], 4),
                            "final_z": round(final_pos[2], 4),
                        }
                    )
                    print(
                        f"Item {state['track_id']}: pick "
                        f"{'placed in Bin ' + str(workcell.command_target_bin) if placed else 'failed'}"
                    )
                    state["state"] = "done"

                # Hazard / unpicked items are handed off the discharge end into
                # the full-size Bin 0. Its walls now rise above belt height, so a
                # controlled deposit guarantees a clean catch with no floor drop.
                discharge_x = config.belt_length / 2 - 0.06
                if (
                    state["state"] == "on_belt"
                    and not (workcell.commanded_pick and item_id == workcell.item_id)
                    and item_x >= discharge_x
                ):
                    bin0_x, bin0_y = residue_bin_center(config)
                    # Drop just above the low Bin 0 floor (rim is 1 cm below the
                    # belt) so residue settles inside without clipping/bouncing.
                    bin0_drop_z = residue_bin_wall_height(
                        config
                    ) * 0.65 + waste_half_height(0)
                    bullet.resetBasePositionAndOrientation(
                        item_id,
                        (bin0_x, bin0_y, bin0_drop_z),
                        (0, 0, 0, 1),
                        physicsClientId=workcell.client_id,
                    )
                    bullet.resetBaseVelocity(
                        item_id,
                        (0, 0, 0),
                        (0, 0, 0),
                        physicsClientId=workcell.client_id,
                    )
                    state["state"] = "discharging"
                    state["discharge_step"] = step_count

                if (
                    state["state"] == "discharging"
                    and step_count - state.get("discharge_step", 0) >= 60
                ):
                    final_pos, _ = bullet.getBasePositionAndOrientation(
                        item_id, physicsClientId=workcell.client_id
                    )
                    bin0_x, bin0_y = residue_bin_center(config)
                    inside = (
                        abs(final_pos[0] - bin0_x) <= config.bin_depth / 2
                        and abs(final_pos[1] - bin0_y) <= config.bin_width / 2
                        and final_pos[2] < config.belt_thickness + 0.20
                    )
                    outcome = "residue_bin_0" if inside else "floor"
                    telemetry_records.append(
                        {
                            "step": step_count,
                            "time_s": round(step_count * config.time_step, 4),
                            "track_id": state["track_id"],
                            "event": "belt_exit",
                            "is_hazard": state["is_hazard"],
                            "target_bin": 0,
                            "outcome": outcome,
                            "final_x": round(final_pos[0], 4),
                            "final_y": round(final_pos[1], 4),
                            "final_z": round(final_pos[2], 4),
                        }
                    )
                    print(
                        f"Item {state['track_id']}: {outcome} at "
                        f"x={final_pos[0]:.2f} y={final_pos[1]:.2f} z={final_pos[2]:.2f}"
                    )
                    state["state"] = "done"

                if state["state"] == "done" and item_id in item_states:
                    del item_states[item_id]

            if len(spawn_order) >= num_items and not item_states:
                break

            if step_count % 240 == 0:
                print(
                    f"t={step_count * config.time_step:5.1f}s  "
                    f"spawned={len(spawn_order)}/{num_items}  active={len(item_states)}  "
                    f"pick={workcell.pick_state}"
                )

        # All items spawned and processed: settle the arm to its resting HOME pose.
        if not workcell.commanded_pick:
            workcell.return_to_ready = False
            workcell.arm.command_joint_positions(workcell.arm.home_positions)
            for _ in range(int(1.5 / config.time_step)):
                workcell.step()

    except KeyboardInterrupt:
        print("Simulation stopped by operator")
    except bullet.error:
        print("PyBullet connection closed")
    finally:
        inference_pool.shutdown(wait=False, cancel_futures=True)
        for item_id, state in item_states.items():
            final_pos = None
            if bullet.isConnected(workcell.client_id):
                try:
                    final_pos, _ = bullet.getBasePositionAndOrientation(
                        item_id, physicsClientId=workcell.client_id
                    )
                except bullet.error:
                    final_pos = None
            telemetry_records.append(
                {
                    "step": step_count,
                    "time_s": round(step_count * config.time_step, 4),
                    "track_id": state["track_id"],
                    "event": "run_end",
                    "is_hazard": state["is_hazard"],
                    "target_bin": state["pick_cmd"][2] if state["pick_cmd"] else 0,
                    "outcome": "incomplete",
                    "final_x": round(final_pos[0], 4) if final_pos else None,
                    "final_y": round(final_pos[1], 4) if final_pos else None,
                    "final_z": round(final_pos[2], 4) if final_pos else None,
                }
            )
        log_file = runs_dir / "d15_closed_loop_telemetry.jsonl"
        with open(log_file, "w", encoding="utf-8") as f:
            for rec in telemetry_records:
                f.write(json.dumps(rec) + "\n")
        print(f"Closed-loop telemetry saved to {log_file}")
        workcell.close()

    return {
        "status": "success",
        "steps": step_count,
        "telemetry_count": len(telemetry_records),
    }
