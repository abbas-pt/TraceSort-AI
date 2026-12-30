"""D32 waste-item URDFs: assets, PyBullet load, coverage, catalog export and suction hints."""

from __future__ import annotations

import dataclasses
import json
import math
import pathlib
import shutil
import xml.etree.ElementTree as ET

import pybullet as bullet
import pytest

from simulation.sim_gripper import GripperConfig, SurfaceQualityInput, SuctionGripper
from simulation.streams import OperationalStream
from simulation.waste_items import (
    AABB_TOLERANCE_M,
    CONDITIONS,
    CYLINDER_AABB_MARGIN_M,
    D32_WASTE_ITEMS_SCHEMA_VERSION,
    FRICTION_TOLERANCE,
    ITEM_FIELD_ORDER,
    MASS_TOLERANCE_KG,
    PAYLOAD_FIELD_ORDER,
    ROW_FIELD_ORDER,
    SHAPES,
    STREAM_NAMES,
    SUCTION_GATE_REASON_ACCEPTED,
    SUCTION_GATE_REASON_FLATNESS_BELOW_MIN,
    SUCTION_GATE_REASON_TILT_ABOVE_MAX,
    WASTE_ITEM_COUNT,
    WASTE_ITEM_SPECS,
    WASTE_ITEM_VERDICT_PASS,
    WASTE_ITEMS_JSON_PATH,
    WASTE_ITEMS_REPORT_PATH,
    WasteItemProbeResult,
    WasteItemSpec,
    _assemble_catalog,
    catalog_digest,
    catalog_payload,
    get_waste_item,
    items_by_condition,
    items_by_stream,
    load_waste_item,
    primitive_inertia,
    render_waste_item_urdf,
    rigid_counterpart,
    run_waste_item_probe,
    suction_hint,
    urdf_path,
    urdf_relative_path,
    write_waste_item_urdfs,
    write_waste_items_json,
    write_waste_items_report,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]
ASSET_DIR = ROOT / "simulation" / "assets" / "waste_items"

ITEM_IDS = tuple(spec.item_id for spec in WASTE_ITEM_SPECS)
PROBE_CRITERIA = (
    "assets_present",
    "assets_parse",
    "assets_match_catalog",
    "all_items_load",
    "positive_mass",
    "inertia_from_file_matches_catalog",
    "default_flag_inertia_positive",
    "contact_properties_match_catalog",
    "single_visual_and_collision_primitive",
    "aabb_matches_dimensions",
    "no_external_references",
    "condition_and_stream_coverage",
    "crushed_deformed_thinner_than_rigid",
    "suction_hint_matches_d08",
    "catalog_payload_deterministic",
)
FORBIDDEN_XML_TAGS = ("joint", "sensor", "actuator", "transmission", "mesh")


@pytest.fixture
def direct_client():
    client = bullet.connect(bullet.DIRECT)
    try:
        yield client
    finally:
        bullet.disconnect(client)


@pytest.fixture(scope="module")
def probe_result() -> WasteItemProbeResult:
    return run_waste_item_probe()


@pytest.fixture
def in_repo_tmp():
    directory = ROOT / "runs" / "waste_items" / "_pytest_tmp"
    shutil.rmtree(directory, ignore_errors=True)
    directory.mkdir(parents=True, exist_ok=True)
    try:
        yield directory
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def _item(item_id: str) -> WasteItemSpec:
    return get_waste_item(item_id)


def test_exactly_ten_waste_item_urdfs_exist_with_the_catalog_file_names():
    files = sorted(path.name for path in ASSET_DIR.glob("*.urdf"))
    expected = sorted(spec.urdf_file for spec in WASTE_ITEM_SPECS)
    assert len(WASTE_ITEM_SPECS) == WASTE_ITEM_COUNT == 10
    assert files == expected
    assert ITEM_IDS == tuple(f"W{index:02d}" for index in range(1, 11))
    assert len({spec.name for spec in WASTE_ITEM_SPECS}) == 10
    assert len({spec.urdf_file for spec in WASTE_ITEM_SPECS}) == 10
    for spec in WASTE_ITEM_SPECS:
        assert spec.urdf_file == f"w{int(spec.item_id[1:]):02d}_{spec.name}.urdf"
        assert urdf_relative_path(spec.item_id) == (
            f"simulation/assets/waste_items/{spec.urdf_file}"
        )


@pytest.mark.parametrize("item_id", ITEM_IDS)
def test_every_urdf_parses_as_a_single_link_primitive_asset(item_id):
    spec = _item(item_id)
    path = urdf_path(item_id)
    assert path.is_file()
    root = ET.parse(path).getroot()
    assert root.tag == "robot"
    assert root.attrib["name"] == f"tracesort_waste_{item_id.lower()}_{spec.name}"
    links = root.findall("link")
    assert len(links) == 1
    link = links[0]
    assert link.attrib["name"] == spec.name
    for tag in ("inertial", "visual", "collision", "contact"):
        assert link.find(tag) is not None
    for tag in FORBIDDEN_XML_TAGS:
        assert root.find(f".//{tag}") is None
    text = path.read_text(encoding="utf-8")
    for token in ("http://", "https://", "file://", "filename="):
        assert token not in text
    geometry = link.find("./collision/geometry")
    assert geometry is not None and len(list(geometry)) == 1
    assert list(geometry)[0].tag == spec.shape
    assert link.find("./visual/geometry")[0].tag == spec.shape


def test_robot_names_are_unique_across_the_ten_assets():
    names = [ET.parse(urdf_path(item_id)).getroot().attrib["name"] for item_id in ITEM_IDS]
    assert len(set(names)) == 10


@pytest.mark.parametrize("item_id", ITEM_IDS)
def test_committed_urdf_bytes_equal_the_rendered_spec(item_id):
    spec = _item(item_id)
    assert urdf_path(item_id).read_bytes() == render_waste_item_urdf(spec).encode("utf-8")


def test_writer_regenerates_byte_identical_assets_in_a_temporary_directory(tmp_path):
    written = write_waste_item_urdfs(tmp_path)
    assert len(written) == 10
    for spec, destination in zip(WASTE_ITEM_SPECS, written):
        assert destination.name == spec.urdf_file
        assert destination.read_bytes() == urdf_path(spec.item_id).read_bytes()


@pytest.mark.parametrize("item_id", ITEM_IDS)
def test_every_item_loads_in_a_headless_direct_client(item_id, direct_client):
    body = load_waste_item(item_id, direct_client)
    try:
        assert body >= 0
        assert bullet.getNumJoints(body, physicsClientId=direct_client) == 0
        assert bullet.getNumBodies(physicsClientId=direct_client) == 1
        position, _ = bullet.getBasePositionAndOrientation(body, physicsClientId=direct_client)
        assert position == pytest.approx((0.0, 0.0, 0.0), abs=1e-12)
    finally:
        bullet.removeBody(body, physicsClientId=direct_client)
    assert bullet.getNumBodies(physicsClientId=direct_client) == 0


def test_load_waste_item_honours_a_custom_base_pose(direct_client):
    body = load_waste_item("W05", direct_client, base_position=(0.1, -0.2, 0.4))
    try:
        position, _ = bullet.getBasePositionAndOrientation(body, physicsClientId=direct_client)
        assert position == pytest.approx((0.1, -0.2, 0.4), abs=1e-9)
    finally:
        bullet.removeBody(body, physicsClientId=direct_client)


def test_load_waste_item_validates_the_pose_and_the_item_id(direct_client):
    with pytest.raises(KeyError):
        load_waste_item("W99", direct_client)
    with pytest.raises(ValueError):
        load_waste_item("W01", direct_client, base_position=(0.0, 0.0))
    with pytest.raises(ValueError):
        load_waste_item("W01", direct_client, base_orientation=(0.0, 0.0, 0.0))


@pytest.mark.parametrize("item_id", ITEM_IDS)
def test_loaded_physics_matches_the_catalog(item_id, direct_client):
    spec = _item(item_id)
    body = load_waste_item(item_id, direct_client)
    try:
        info = bullet.getDynamicsInfo(body, -1, physicsClientId=direct_client)
        assert info[0] > 0.0
        assert info[0] == pytest.approx(spec.mass_kg, rel=0.0, abs=MASS_TOLERANCE_KG)
        expected_inertia = primitive_inertia(spec.shape, spec.dimensions_m, spec.mass_kg)
        assert all(value > 0.0 for value in info[2])
        assert tuple(info[2]) == pytest.approx(expected_inertia, abs=1e-9)
        assert info[1] == pytest.approx(spec.lateral_friction, rel=0.0, abs=FRICTION_TOLERANCE)
        assert info[7] == pytest.approx(spec.spinning_friction, rel=0.0, abs=FRICTION_TOLERANCE)
        assert info[6] == pytest.approx(spec.rolling_friction, rel=0.0, abs=FRICTION_TOLERANCE)
        assert info[5] == pytest.approx(spec.restitution, rel=0.0, abs=FRICTION_TOLERANCE)
    finally:
        bullet.removeBody(body, physicsClientId=direct_client)


@pytest.mark.parametrize("item_id", ITEM_IDS)
def test_a_default_flag_load_keeps_a_positive_inertia(item_id, direct_client):
    body = load_waste_item(item_id, direct_client, use_urdf_inertia=False)
    try:
        info = bullet.getDynamicsInfo(body, -1, physicsClientId=direct_client)
        assert all(math.isfinite(value) and value > 0.0 for value in info[2])
        assert info[0] == pytest.approx(_item(item_id).mass_kg, rel=0.0, abs=MASS_TOLERANCE_KG)
    finally:
        bullet.removeBody(body, physicsClientId=direct_client)


@pytest.mark.parametrize("item_id", ITEM_IDS)
def test_loaded_geometry_matches_the_declared_dimensions(item_id, direct_client):
    spec = _item(item_id)
    body = load_waste_item(item_id, direct_client)
    try:
        visual = bullet.getVisualShapeData(body, physicsClientId=direct_client)
        collision = bullet.getCollisionShapeData(body, -1, physicsClientId=direct_client)
        aabb_min, aabb_max = bullet.getAABB(body, physicsClientId=direct_client)
    finally:
        bullet.removeBody(body, physicsClientId=direct_client)
    expected_visual_type = {
        "box": bullet.GEOM_BOX,
        "cylinder": bullet.GEOM_CYLINDER,
        "sphere": bullet.GEOM_SPHERE,
    }[spec.shape]
    assert len(visual) == 1
    assert visual[0][2] == expected_visual_type
    assert len(collision) == 1
    allowed_collision = (
        (bullet.GEOM_CYLINDER, bullet.GEOM_MESH)
        if spec.shape == "cylinder"
        else (expected_visual_type,)
    )
    assert collision[0][2] in allowed_collision
    dimensions = visual[0][3]
    if spec.shape == "box":
        assert tuple(dimensions) == pytest.approx(spec.dimensions_m, abs=1e-9)
    elif spec.shape == "cylinder":
        assert dimensions[0] == pytest.approx(spec.dimensions_m[2], abs=1e-9)
        assert dimensions[1] == pytest.approx(spec.dimensions_m[0] / 2.0, abs=1e-9)
    else:
        assert dimensions[0] == pytest.approx(spec.dimensions_m[0] / 2.0, abs=1e-9)
    margin = CYLINDER_AABB_MARGIN_M if spec.shape == "cylinder" else 0.0
    expected_half = tuple((value + 2.0 * margin) / 2.0 for value in spec.dimensions_m)
    assert tuple(aabb_min) == pytest.approx(
        tuple(-value for value in expected_half), abs=AABB_TOLERANCE_M
    )
    assert tuple(aabb_max) == pytest.approx(expected_half, abs=AABB_TOLERANCE_M)


def test_primitive_inertia_matches_the_analytic_formulas():
    box = primitive_inertia("box", (0.170, 0.120, 0.045), 0.026)
    assert box == pytest.approx(
        (
            0.026 * (0.120**2 + 0.045**2) / 12.0,
            0.026 * (0.170**2 + 0.045**2) / 12.0,
            0.026 * (0.170**2 + 0.120**2) / 12.0,
        ),
        abs=1e-15,
    )
    cylinder = primitive_inertia("cylinder", (0.066, 0.066, 0.220), 0.032)
    radius = 0.033
    assert cylinder[0] == cylinder[1] == pytest.approx(
        0.032 * (3.0 * radius**2 + 0.220**2) / 12.0, abs=1e-15
    )
    assert cylinder[2] == pytest.approx(0.032 * radius**2 / 2.0, abs=1e-15)
    sphere = primitive_inertia("sphere", (0.090, 0.090, 0.090), 0.022)
    assert sphere == pytest.approx((2.0 * 0.022 * 0.045**2 / 5.0,) * 3, abs=1e-15)
    assert all(value > 0.0 for value in box + cylinder + sphere)


def test_primitive_inertia_rejects_invalid_shapes_and_masses():
    with pytest.raises(ValueError):
        primitive_inertia("cone", (0.05, 0.05, 0.05), 0.01)
    with pytest.raises(ValueError):
        primitive_inertia("box", (0.05, 0.05, 0.05), 0.0)
    with pytest.raises(ValueError):
        primitive_inertia("cylinder", (0.05, 0.06, 0.05), 0.01)
    with pytest.raises(ValueError):
        primitive_inertia("sphere", (0.05, 0.05, 0.06), 0.01)


def test_conditions_streams_and_shapes_are_all_covered():
    by_condition = {condition: 0 for condition in CONDITIONS}
    by_stream = {stream_id: 0 for stream_id in STREAM_NAMES}
    by_shape = {shape: 0 for shape in SHAPES}
    valid_streams = {member.value for member in OperationalStream}
    for spec in WASTE_ITEM_SPECS:
        by_condition[spec.condition] += 1
        by_stream[spec.stream_id] += 1
        by_shape[spec.shape] += 1
        assert spec.stream_id in valid_streams
        assert spec.stream_name == STREAM_NAMES[spec.stream_id]
        assert OperationalStream(spec.stream_id) == spec.stream_id
    assert all(count >= 1 for count in by_condition.values())
    assert all(count >= 1 for count in by_stream.values())
    assert all(count >= 1 for count in by_shape.values())
    assert sum(by_condition.values()) == 10
    assert sum(by_stream.values()) == 10


def test_crushed_and_deformed_items_are_thinner_and_not_heavier_than_their_rigid_counterpart():
    compared = 0
    for spec in WASTE_ITEM_SPECS:
        if spec.condition == "rigid":
            assert rigid_counterpart(spec) is None
            continue
        counterpart = rigid_counterpart(spec)
        assert counterpart is not None, f"{spec.item_id} has no rigid counterpart"
        assert counterpart.stream_id == spec.stream_id
        assert counterpart.condition == "rigid"
        assert spec.smallest_dimension_m < counterpart.smallest_dimension_m
        assert spec.mass_kg <= counterpart.mass_kg
        compared += 1
    assert compared == sum(1 for spec in WASTE_ITEM_SPECS if spec.condition != "rigid")


def test_grouping_helpers_and_unknown_lookup_contract():
    assert items_by_stream(1) == (get_waste_item("W01"), get_waste_item("W02"))
    assert items_by_stream(OperationalStream.METALS) == (
        get_waste_item("W08"),
        get_waste_item("W09"),
    )
    assert items_by_condition("deformed") == (get_waste_item("W06"), get_waste_item("W07"))
    assert len(items_by_condition("rigid")) == 5
    assert sum(len(items_by_stream(stream_id)) for stream_id in STREAM_NAMES) == 10
    assert get_waste_item("W05").display_name == "Rigid Cardboard Box"
    with pytest.raises(KeyError):
        get_waste_item("W99")
    with pytest.raises(KeyError):
        urdf_relative_path("W99")
    with pytest.raises(KeyError):
        urdf_path("w01")
    with pytest.raises(ValueError):
        items_by_stream(5)
    with pytest.raises(ValueError):
        items_by_stream(True)
    with pytest.raises(ValueError):
        items_by_condition("melted")


INVALID_MUTATIONS = (
    {"condition": "melted"},
    {"shape": "cone"},
    {"stream_id": 5},
    {"stream_id": -1},
    {"stream_id": True},
    {"mass_kg": 0.0},
    {"mass_kg": -0.1},
    {"mass_kg": float("nan")},
    {"mass_kg": float("inf")},
    {"dimensions_m": (0.005, 0.05, 0.05)},
    {"dimensions_m": (0.05, 0.05)},
    {"dimensions_m": (float("nan"), 0.05, 0.05)},
    {"shape": "cylinder", "dimensions_m": (0.05, 0.06, 0.10)},
    {"shape": "sphere", "dimensions_m": (0.09, 0.09, 0.08)},
    {"lateral_friction": -0.1},
    {"spinning_friction": -0.01},
    {"rolling_friction": -0.001},
    {"restitution": 1.5},
    {"restitution": -0.1},
    {"C_flat": 1.2},
    {"C_flat": -0.1},
    {"C_tilt_rad": 3.5},
    {"C_tilt_rad": -0.1},
    {"item_id": "X01"},
    {"item_id": "W1"},
    {"name": ""},
    {"display_name": "  "},
    {"notes": ""},
    {"urdf_file": "sub/w01.urdf"},
    {"urdf_file": "w01.stl"},
)


@pytest.mark.parametrize(
    "mutation", INVALID_MUTATIONS, ids=[",".join(sorted(case)) for case in INVALID_MUTATIONS]
)
def test_invalid_spec_values_raise_value_error(mutation):
    with pytest.raises(ValueError):
        dataclasses.replace(get_waste_item("W05"), **mutation)


def test_catalog_assembly_rejects_duplicate_ids_names_or_files_and_wrong_counts():
    base = WASTE_ITEM_SPECS[:9]
    with pytest.raises(ValueError):
        _assemble_catalog((*base, dataclasses.replace(base[1], item_id=base[0].item_id)))
    with pytest.raises(ValueError):
        _assemble_catalog((*base, dataclasses.replace(base[1], name=base[0].name)))
    with pytest.raises(ValueError):
        _assemble_catalog((*base, dataclasses.replace(base[1], urdf_file=base[0].urdf_file)))
    with pytest.raises(ValueError):
        _assemble_catalog(base)
    assert _assemble_catalog(reversed(WASTE_ITEM_SPECS)) == WASTE_ITEM_SPECS


def test_catalog_payload_is_deterministic_json_and_key_ordered():
    first = catalog_payload()
    second = catalog_payload()
    compact = lambda payload: json.dumps(payload, separators=(",", ":"), sort_keys=False)
    assert compact(first) == compact(second)
    assert first["schema_version"] == D32_WASTE_ITEMS_SCHEMA_VERSION == "1.0"
    assert first["item_count"] == WASTE_ITEM_COUNT == 10
    assert tuple(first) == PAYLOAD_FIELD_ORDER
    assert first["condition_summary"] == {"rigid": 5, "crushed": 3, "deformed": 2}
    assert [entry["stream_id"] for entry in first["stream_summary"]] == [0, 1, 2, 3, 4]
    assert [entry["item_count"] for entry in first["stream_summary"]] == [1, 2, 2, 3, 2]
    assert first["stream_summary"][0]["stream_name"] == "Residue / Debris"
    assert [record["item_id"] for record in first["items"]] == list(ITEM_IDS)
    for record in first["items"]:
        assert tuple(record) == ITEM_FIELD_ORDER
        assert isinstance(record["dimensions_m"], list) and len(record["dimensions_m"]) == 3
    assert json.loads(json.dumps(first)) == first
    assert first["catalog_sha256"] == catalog_digest(WASTE_ITEM_SPECS)
    assert first["catalog_sha256"] == catalog_digest(second_items := list(WASTE_ITEM_SPECS))
    assert second_items == list(WASTE_ITEM_SPECS)
    assert len(first["catalog_sha256"]) == 64


def test_catalog_values_are_json_scalars_lists_or_dicts_only():
    def walk(value):
        if isinstance(value, dict):
            for key, child in value.items():
                assert isinstance(key, str)
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)
        else:
            assert value is None or isinstance(value, (str, int, float, bool)), type(value)

    walk(catalog_payload())
    for record in catalog_payload()["items"]:
        assert record["urdf_path"].startswith("simulation/assets/waste_items/")
        assert (ROOT / record["urdf_path"]).is_file()
        assert record["suction_gate_reason"] in (
            SUCTION_GATE_REASON_ACCEPTED,
            SUCTION_GATE_REASON_FLATNESS_BELOW_MIN,
            SUCTION_GATE_REASON_TILT_ABOVE_MAX,
        )


def test_suction_hint_matches_the_unchanged_d08_gate_exactly():
    config = GripperConfig()
    accepted = 0
    rejected = 0
    for spec in WASTE_ITEM_SPECS:
        hint = suction_hint(spec)
        quality = SurfaceQualityInput(spec.C_flat, spec.C_tilt_rad)
        expected = SuctionGripper.attachment_probability(quality, config)
        assert hint["suction_attachment_probability"] == expected
        assert spec.suction_attachment_probability == expected
        if spec.C_flat <= config.min_flatness:
            reason = SUCTION_GATE_REASON_FLATNESS_BELOW_MIN
        elif spec.C_tilt_rad >= config.max_tilt_rad:
            reason = SUCTION_GATE_REASON_TILT_ABOVE_MAX
        else:
            reason = SUCTION_GATE_REASON_ACCEPTED
        assert hint["suction_gate_reason"] == reason
        assert spec.suction_gate_reason == reason
        assert hint["suction_compatible"] is spec.suction_compatible
        assert hint["suction_compatible"] is (reason == SUCTION_GATE_REASON_ACCEPTED)
        if reason == SUCTION_GATE_REASON_ACCEPTED:
            accepted += 1
            assert expected > 0.0
        else:
            rejected += 1
            assert expected == 0.0
    assert accepted == 7
    assert rejected == 3
    assert accepted + rejected == 10


def test_suction_hints_stay_in_range_and_never_get_flatter_under_collapse():
    for spec in WASTE_ITEM_SPECS:
        assert 0.0 <= spec.C_flat <= 1.0
        assert 0.0 <= spec.C_tilt_rad <= math.pi
        counterpart = rigid_counterpart(spec)
        if counterpart is not None:
            assert spec.C_flat <= counterpart.C_flat
    reasons = {spec.suction_gate_reason for spec in WASTE_ITEM_SPECS}
    assert SUCTION_GATE_REASON_ACCEPTED in reasons
    assert SUCTION_GATE_REASON_FLATNESS_BELOW_MIN in reasons
    with pytest.raises(TypeError):
        suction_hint("W01")  # type: ignore[arg-type]


def test_probe_verdict_passes_with_every_named_criterion(probe_result):
    assert probe_result.schema_version == D32_WASTE_ITEMS_SCHEMA_VERSION
    assert probe_result.verdict == WASTE_ITEM_VERDICT_PASS
    assert probe_result.verdict_passed is True
    assert tuple(criterion.name for criterion in probe_result.criteria) == PROBE_CRITERIA
    assert all(criterion.passed for criterion in probe_result.criteria)
    assert len(probe_result.rows) == 10
    assert tuple(row.item_id for row in probe_result.rows) == ITEM_IDS
    for row, spec in zip(probe_result.rows, WASTE_ITEM_SPECS):
        assert row.loaded is True
        assert row.body_id >= 0
        assert row.num_joints == 0
        assert row.error is None
        assert row.file_exists is True
        assert row.urdf_bytes_match is True
        assert row.mass_kg == pytest.approx(spec.mass_kg, rel=0.0, abs=MASS_TOLERANCE_KG)
        assert row.inertia_diagonal == pytest.approx(
            primitive_inertia(spec.shape, spec.dimensions_m, spec.mass_kg), abs=1e-9
        )
        assert row.default_flag_inertia_positive is True
        assert row.visual_shape_count == 1
        assert row.collision_shape_count == 1
        assert tuple(row.to_dict()) == ROW_FIELD_ORDER
    assert probe_result.payload["item_count"] == 10
    assert len(probe_result.payload["catalog_sha256"]) == 64
    serialised = probe_result.to_dict()
    assert json.loads(json.dumps(serialised)) == serialised
    assert tuple(serialised) == ("schema_version", "verdict", "criteria", "rows", "payload")


def test_default_artifact_paths_are_the_documented_ones():
    assert WASTE_ITEMS_JSON_PATH == pathlib.Path("runs/waste_items/d32_waste_items.json")
    assert WASTE_ITEMS_REPORT_PATH == pathlib.Path("simulation/reports/d32_waste_items_report.md")


def test_json_and_report_writers_are_deterministic(probe_result, in_repo_tmp):
    json_path = in_repo_tmp / "d32_waste_items.json"
    report_path = in_repo_tmp / "d32_waste_items_report.md"
    written_json = write_waste_items_json(json_path, result=probe_result)
    written_report = write_waste_items_report(
        report_path,
        result=probe_result,
        json_path=json_path,
        pytest_pass_count=30,
        pytest_total=30,
    )
    assert written_json == json_path.resolve()
    assert written_report == report_path.resolve()
    json_text = json_path.read_text(encoding="utf-8")
    assert json_text == json.dumps(probe_result.payload, separators=(",", ":"))
    assert json_text == write_waste_items_json(json_path, result=probe_result).read_text(
        encoding="utf-8"
    )
    report_text = report_path.read_text(encoding="utf-8")
    again = write_waste_items_report(
        report_path,
        result=probe_result,
        json_path=json_path,
        pytest_pass_count=30,
        pytest_total=30,
    ).read_text(encoding="utf-8")
    assert report_text == again
    for needle in (
        "# D32 Waste-Item URDF Report (Week 7)",
        "## 2. The Ten Waste Items",
        "## 3. Stream & Condition Coverage",
        "## 4. PyBullet Load Verification",
        "## 5. Metadata Schema for Reza's D32 Catalog",
        "## 6. Surface-Quality Hints (D31 Suction Compatibility)",
        "## 7. Probe Criteria & Verdict",
        "**Probe verdict**: **PASS**",
        "**30 passed** out of **30 collected**, 0 failures, 0 skipped.",
        probe_result.payload["catalog_sha256"],
    ):
        assert needle in report_text
    for item_id in ITEM_IDS:
        assert f"| {item_id} |" in report_text
    for spec in WASTE_ITEM_SPECS:
        assert spec.urdf_file in report_text


def test_json_writer_defaults_to_the_catalog_payload(in_repo_tmp):
    destination = write_waste_items_json(in_repo_tmp / "catalog_only.json")
    assert destination.read_text(encoding="utf-8") == json.dumps(
        catalog_payload(), separators=(",", ":")
    )


def test_writers_refuse_paths_outside_the_repository(tmp_path, probe_result):
    with pytest.raises(ValueError):
        write_waste_items_json(tmp_path / "out.json", result=probe_result)
    with pytest.raises(ValueError):
        write_waste_items_report(tmp_path / "out.md", result=probe_result)
    with pytest.raises(ValueError):
        write_waste_items_report(pathlib.Path("../d32_outside.md"), result=probe_result)
    assert not (ROOT.parent / "d32_outside.md").exists()


def test_writers_validate_their_arguments(in_repo_tmp, probe_result):
    with pytest.raises(ValueError):
        write_waste_items_report(in_repo_tmp / "bad.md", result="not-a-result")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        write_waste_items_report(in_repo_tmp / "bad.md", result=probe_result, pytest_pass_count=-1)
    with pytest.raises(ValueError):
        write_waste_items_report(
            in_repo_tmp / "bad.md", result=probe_result, pytest_pass_count=5, pytest_total=4
        )
    with pytest.raises(ValueError):
        write_waste_items_json(in_repo_tmp / "bad.json", result="not-a-payload")  # type: ignore[arg-type]
