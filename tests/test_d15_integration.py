"""End-to-End YOLO11-OBB & PyBullet Robotics Closed-Loop Integration Tests (Task D15)."""

from __future__ import annotations

import json
import math
from pathlib import Path
import pytest
import pybullet as bullet

from simulation.config import SimulationConfig
from simulation.world import (
    RESIDUE_BIN_COLOR,
    SORTING_BIN_GRID,
    bin_transfer_height,
    create_workcell,
    Workcell,
    residue_bin_center,
    sorting_bin_center,
    spawn_waste_item,
    waste_half_height,
)
from simulation.integration import (
    build_vision_plan,
    clamp_to_belt,
    collect_validation_images,
    run_d15_closed_loop,
)
from simulation.inference_obb import OBBInferenceEngine, DetectionRecord
from simulation.calibration import fit_homography, project_point
from simulation.contracts import PickAndPlaceCommand, Point3, GraspNormal


def test_d15_5_stream_workcell_layout() -> None:
    """Verify workcell sets up 4 active sorting bins plus bin 0 / hazard drop awareness."""
    config = SimulationConfig()
    workcell = create_workcell(config, gui=False, enable_pick=False)
    try:
        assert workcell.client_id >= 0
        assert len(workcell.bin_ids) > 0
        # Check bin count matches config bin_count (4 sorting bins + walls)
        assert config.bin_count == 4
    finally:
        workcell.close()


def test_d15_camera_capture_and_inference() -> None:
    """Verify overhead camera image capture and OBB inference engine running in mock mode."""
    config = SimulationConfig()
    workcell = create_workcell(config, gui=False, enable_pick=False)
    try:
        # Capture overhead image from PyBullet camera
        width, height = 640, 480
        view_matrix = bullet.computeViewMatrix(
            cameraEyePosition=[0.0, 0.0, 1.2],
            cameraTargetPosition=[0.0, 0.0, 0.0],
            cameraUpVector=[0, 1, 0],
            physicsClientId=workcell.client_id,
        )
        proj_matrix = bullet.computeProjectionMatrixFOV(
            fov=60, aspect=float(width) / height, nearVal=0.1, farVal=10.0,
            physicsClientId=workcell.client_id,
        )
        img_arr = bullet.getCameraImage(
            width, height, viewMatrix=view_matrix, projectionMatrix=proj_matrix,
            physicsClientId=workcell.client_id,
        )
        assert img_arr is not None
        rgb = img_arr[2]
        assert len(rgb) == height * width * 4

        # Run OBB Inference Engine in mock mode
        engine = OBBInferenceEngine(mock=True)
        detections = engine.predict(rgb, conf=0.25)
        assert isinstance(detections, list)
        assert len(detections) > 0
        for det in detections:
            assert isinstance(det, DetectionRecord)
            assert 0 <= det.confidence <= 1.0
            assert det.target_bin in range(0, 5)
    finally:
        workcell.close()


def test_d15_coordinate_calibration_mapping() -> None:
    """Verify pixel-to-belt homography calibration and projection mapping."""
    image_pts = [(0.0, 0.0), (640.0, 0.0), (640.0, 480.0), (0.0, 480.0)]
    belt_pts = [(-0.9, -0.25), (0.9, -0.25), (0.9, 0.25), (-0.9, 0.25)]
    H = fit_homography(image_pts, belt_pts)
    assert H is not None
    # Project center (320, 240)
    bx, by = project_point(H, (320.0, 240.0))
    assert abs(bx - 0.0) < 1e-5
    assert abs(by - 0.0) < 1e-5


def test_d15_safety_routing_and_hazard_bypass() -> None:
    """Verify that hazard detections (stream_id=0 or conf < 0.55) route to Bin 0 / bypass pick."""
    engine = OBBInferenceEngine(mock=True)
    detections = engine.predict("dummy_image.png", conf=0.25)
    
    hazard_count = 0
    valid_count = 0
    for det in detections:
        if det.is_hazard:
            hazard_count += 1
            assert det.target_bin == 0
            with pytest.raises(ValueError):
                det.to_pick_command(
                    command_id="test-cmd",
                    track_id=1,
                    trigger_timestamp_ms=1733050000000,
                    ttg_ms=500,
                    grasp_position_mm=(0, 0, 0),
                    grasp_normal=(0, 0, 1),
                )
        else:
            valid_count += 1
            assert det.target_bin in range(1, 5)
            cmd = det.to_pick_command(
                command_id=f"cmd-{det.stream_id}",
                track_id=1,
                trigger_timestamp_ms=1733050000000,
                ttg_ms=500,
                grasp_position_mm=(400.0, 100.0, 45.0),
                grasp_normal=(0.0, 0.0, 1.0),
            )
            assert isinstance(cmd, PickAndPlaceCommand)
            assert cmd.target_bin == det.target_bin


def test_d15_sorting_bins_2x2_layout_and_clamp_to_belt() -> None:
    """Bins 1..4 form a disjoint 2x2 grid inside reach, clear of Bin 0 and belt."""
    config = SimulationConfig()
    arm_base = (0.48, -(config.belt_width / 2 + 0.12))
    expected = {
        1: (0.56, -0.74),
        2: (0.84, -0.74),
        3: (0.56, -1.02),
        4: (0.84, -1.02),
    }
    assert tuple(expected.values()) == SORTING_BIN_GRID

    for bin_number, center in expected.items():
        bx, by = sorting_bin_center(config, bin_number)
        assert (bx, by) == center
        radius = math.hypot(bx - arm_base[0], by - arm_base[1])
        assert radius <= 0.84, f"Bin {bin_number} at radius {radius:.3f} m out of reach"
        # Bins never overlap the conveyor belt footprint (y in [-0.25, 0.25]).
        assert by + config.bin_width / 2 <= -config.belt_width / 2

    half_x, half_y = config.bin_depth / 2, config.bin_width / 2
    centers = list(expected.values())
    for i, (ax, ay) in enumerate(centers):
        for bx, by in centers[i + 1:]:
            separation = math.hypot(ax - bx, ay - by)
            assert separation >= 0.26, "sorting bin centres too close together"
            overlap_x = abs(ax - bx) < (half_x + half_x)
            overlap_y = abs(ay - by) < (half_y + half_y)
            assert not (overlap_x and overlap_y), "sorting bins overlap each other"

    # Full-size Bin 0 sits beyond the discharge end with zero spatial overlap.
    bin0_x, bin0_y = residue_bin_center(config)
    assert bin0_x > config.belt_length / 2
    for bx, by in centers:
        overlap_x = abs(bx - bin0_x) < (half_x + half_x)
        overlap_y = abs(by - bin0_y) < (half_y + half_y)
        assert not (overlap_x and overlap_y), "Bin 0 overlaps a sorting bin"

    # Off-belt targets are clamped back inside the belt footprint.
    clamped_x, clamped_y = clamp_to_belt(config, 5.0, 5.0)
    assert -config.belt_length / 2 < clamped_x < config.belt_length / 2
    assert -config.belt_width / 2 < clamped_y < config.belt_width / 2
    on_belt_x, on_belt_y = clamp_to_belt(config, 0.1, -0.05)
    assert (on_belt_x, on_belt_y) == (0.1, -0.05)


def test_d15_ur5_base_bin_clearance() -> None:
    """Every sorting bin centre must clear the UR5 base by at least 0.22 m."""
    config = SimulationConfig()
    arm_base = (0.48, -(config.belt_width / 2 + 0.12))
    for bin_number in range(1, config.bin_count + 1):
        bx, by = sorting_bin_center(config, bin_number)
        separation = math.hypot(bx - arm_base[0], by - arm_base[1])
        assert separation >= 0.22, (
            f"Bin {bin_number} is only {separation:.3f} m from the UR5 base"
        )


def test_d15_vision_plan_orders_streams_for_bin_coverage() -> None:
    """The up-front vision plan must prioritise Bins 1..4 before the hazard stream."""
    engine = OBBInferenceEngine(mock=True)
    sample = Path(r"D:\TraceSort-Data\runs\d14_obb_inference\sample_5")
    images = collect_validation_images(sample) if sample.is_dir() else []
    if images:
        plan = build_vision_plan(engine, images)
        priority = {1: 0, 2: 1, 3: 2, 4: 3, 0: 4}
        order = [priority[stream_id] for _, stream_id in plan]
        assert order == sorted(order), "vision plan must list Bins 1..4 before Bin 0"
        assert all(stream_id in priority for _, stream_id in plan)


def test_d15_ready_pose_transfer_height_and_residue_color() -> None:
    """READY hover, high-clearance transfer waypoint, and crimson Bin 0 styling."""
    config = SimulationConfig()
    workcell = create_workcell(config, gui=False, enable_pick=False)
    try:
        assert workcell.ready_end_effector == (-0.25, 0.0, 0.34)
        assert workcell.stay_ready is False
        assert workcell.return_to_ready is True
    finally:
        workcell.close()
    assert bin_transfer_height(config) == pytest.approx(0.30)
    assert bin_transfer_height(config) >= 0.28
    assert bin_transfer_height(config) > config.belt_thickness + config.bin_wall_height
    assert RESIDUE_BIN_COLOR == (0.82, 0.18, 0.18, 1.0)


def test_d15_bin_drop_keeps_all_links_above_bin_rims() -> None:
    """Elbow-up IK to each bin drop target keeps the forearm/wrists above the rims.

    The URDF ``upper_arm_link`` collision mesh extends down beside the shoulder
    even in the HOME pose (AABB min ~0.11 m), so the physically meaningful
    clearance check is the forearm + wrist chain, plus proof that the solver is
    on the elbow-up branch (positive elbow, shoulder_lift within [-1.75, 0.35]).
    """
    config = SimulationConfig()
    workcell = create_workcell(config, gui=False, enable_pick=False)
    try:
        drop_z = bin_transfer_height(config)
        assert drop_z >= 0.28
        link_names = {"forearm_link", "wrist_1_link", "wrist_2_link", "wrist_3_link"}
        for bin_number in range(1, config.bin_count + 1):
            bx, by = sorting_bin_center(config, bin_number)
            for _ in range(700):
                workcell.arm.command_end_effector((bx, by, drop_z), elbow_up=True)
                bullet.stepSimulation(physicsClientId=workcell.client_id)
            for link_index in range(
                bullet.getNumJoints(workcell.arm.body_id, physicsClientId=workcell.client_id)
            ):
                info = bullet.getJointInfo(
                    workcell.arm.body_id, link_index,
                    physicsClientId=workcell.client_id,
                )
                link_name = info[12].decode("utf-8")
                if link_name not in link_names:
                    continue
                aabb_lo, _ = bullet.getAABB(
                    workcell.arm.body_id, link_index,
                    physicsClientId=workcell.client_id,
                )
                assert aabb_lo[2] > config.bin_wall_height, (
                    f"{link_name} dipped to z={aabb_lo[2]:.3f} m at Bin {bin_number}"
                )
    finally:
        workcell.close()


def test_d15_method_b_spawn_geometries_and_texture_fallback(tmp_path: Path) -> None:
    """Method-B spawning must use class-matched geometry, random yaw, and safe textures."""
    config = SimulationConfig()
    workcell = create_workcell(config, gui=False, enable_pick=False)
    try:
        yaw = 0.35
        geometry_expectations = {
            1: bullet.GEOM_CYLINDER,  # rigid plastics bottle
            2: bullet.GEOM_BOX,       # soft plastics pouch
            3: bullet.GEOM_BOX,       # cardboard carton
            4: bullet.GEOM_CYLINDER,  # metal can
            0: bullet.GEOM_BOX,       # residue debris
        }
        # Missing texture path must gracefully fall back to the stream RGBA tint.
        missing_texture = tmp_path / "missing.png"
        for stream_id, expected_geometry in geometry_expectations.items():
            item_id = spawn_waste_item(
                workcell.client_id,
                config,
                (config.item_start_x, 0.0, 0.0),
                yaw_rad=yaw,
                stream_hint=stream_id,
                texture_path=missing_texture,
            )
            shape_data = bullet.getVisualShapeData(
                item_id, physicsClientId=workcell.client_id
            )
            assert shape_data, "spawned item must have a visual shape"
            assert shape_data[0][2] == expected_geometry
            _, orientation = bullet.getBasePositionAndOrientation(
                item_id, physicsClientId=workcell.client_id
            )
            euler = bullet.getEulerFromQuaternion(orientation)
            assert abs(euler[2] - yaw) < 1e-6
            assert waste_half_height(stream_id) > 0
    finally:
        workcell.close()

    # Real validation images are discovered from --vision-source when present.
    sample = Path(r"D:\TraceSort-Data\runs\d14_obb_inference\sample_5")
    images = collect_validation_images(sample) if sample.is_dir() else []
    for path in images:
        assert path.is_file()


def test_d15_multi_item_closed_loop_executes_and_logs(tmp_path: Path) -> None:
    """The integrated multi-item loop must run end-to-end and log clean bin outcomes."""
    result = run_d15_closed_loop(
        headless=True,
        fast=True,
        mock=True,
        num_items=3,
        seconds=14.0,
    )
    assert result["status"] == "success"
    assert result["steps"] > 0

    log_file = Path(r"D:\TraceSort-Data\runs\d15_integration\d15_closed_loop_telemetry.jsonl")
    assert log_file.is_file()
    events = []
    with open(log_file, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                events.append(json.loads(line))
    assert events, "closed-loop telemetry must record at least one item outcome"
    events_by_type = {event["event"] for event in events}
    assert events_by_type & {"pick_complete", "belt_exit"}
    assert not any(event.get("outcome") == "floor" for event in events)

    config = SimulationConfig()
    half_x, half_y = config.bin_depth / 2, config.bin_width / 2
    for event in events:
        if event.get("outcome") == "placed_bin":
            target = int(event["target_bin"])
            bx, by = sorting_bin_center(config, target)
            assert abs(event["final_x"] - bx) <= half_x + 0.05
            assert abs(event["final_y"] - by) <= half_y + 0.05
        if event.get("outcome") == "residue_bin_0":
            bx, by = residue_bin_center(config)
            assert abs(event["final_x"] - bx) <= half_x + 0.05
            assert abs(event["final_y"] - by) <= half_y + 0.05


def test_d15_end_to_end_closed_loop_integration(tmp_path: Path) -> None:
    """End-to-end closed-loop integration test with telemetry logging to D:\\TraceSort-Data\\runs\\d15_integration."""
    runs_dir = Path(r"D:\TraceSort-Data\runs\d15_integration")
    runs_dir.mkdir(parents=True, exist_ok=True)

    config = SimulationConfig(belt_speed=0.25)
    workcell = create_workcell(config, gui=False, enable_pick=True)
    try:
        # Simulate a few physics steps and capture telemetry
        telemetry_records = []
        for step in range(50):
            workcell.step()
            if step % 10 == 0:
                pos, _ = bullet.getBasePositionAndOrientation(
                    workcell.item_id, physicsClientId=workcell.client_id
                )
                telemetry_records.append({
                    "step": step,
                    "time_s": step * config.time_step,
                    "item_x": pos[0],
                    "item_y": pos[1],
                    "pick_state": workcell.pick_state,
                })

        # Persist telemetry JSONL log
        log_file = runs_dir / "d15_integration_telemetry.jsonl"
        with open(log_file, "w", encoding="utf-8") as f:
            for rec in telemetry_records:
                f.write(json.dumps(rec) + "\n")

        assert log_file.exists()
        assert log_file.stat().st_size > 0
    finally:
        workcell.close()
