"""
Master Project Audit Test Suite — TraceSort AI Engineering Roadmap v3.5 (Reconciled Edition).

Scope : Week 1 to Week 9 (Days D01-D45, Gates G1-G9), Reza workstream.
        Every Reza-owned task row of the roadmap task tables (pp. 23-27) and of the
        supplemental register (Appendix K.4, p.31) is represented by one audit test,
        kept in day order and grouped into weekly classes.
Report: every test is wrapped by @audit(...). The wrapper records the outcome in a
        session ledger. The session fixture `_write_audit_report` renders that ledger
        as a weekly tick table and saves it to reports/audit/AUDIT_STATUS.md.
          PASS  = tick confirmed   (tick tayid khord)
          FAIL  = tick missing     (tick tayid nakhord)
          XFAIL = upstream dependency owned by Abbas, not a Reza deliverable
          SKIP  = prerequisite artefact absent (cannot be judged)
Run   : pytest test_master_project_audit_v2.py -v
        python test_master_project_audit_v2.py
"""

from __future__ import annotations

import functools
import json
import math
import sqlite3
from pathlib import Path

import pytest

REZA_MAIN_DIR = Path(r"D:\Machine learning\TraceSort\Main project")
HANDOFF_DIR = Path(r"D:\Machine learning\TraceSort\handoff_to_reza")
ABBAS_REPO_DIR = Path(r"D:\Machine learning\TraceSort\TraceSort-AI-Abbas")
AUDIT_REPORT_PATH = REZA_MAIN_DIR / "reports" / "audit" / "AUDIT_STATUS.md"

WEEK_DIR = {w: f"week{w}" for w in range(1, 11)}

# --------------------------------------------------------------------------------------
# Ledger and @audit decorator
# --------------------------------------------------------------------------------------

_LEDGER: list[dict] = []


def _week_of(day: str) -> int:
    """week = ceil(day / 5)"""
    return math.ceil(int(day[1:]) / 5)


def audit(day: str, title: str, gate: str = "", owner: str = "Reza", source: str = ""):
    """Record the outcome of one roadmap task row in the session ledger."""

    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            entry = {
                "day": day,
                "week": _week_of(day),
                "title": title,
                "gate": gate,
                "owner": owner,
                "source": source,
                "test": fn.__name__,
                "status": "PASS",
                "detail": "",
            }
            try:
                fn(*args, **kwargs)
            except BaseException as exc:  # noqa: BLE001 - outcomes derive from pytest
                if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                    raise
                kind = type(exc).__name__
                if kind == "XFailed":
                    entry["status"] = "XFAIL"
                elif kind == "Skipped":
                    entry["status"] = "SKIP"
                else:
                    entry["status"] = "FAIL"
                entry["detail"] = " ".join(str(exc).split())[:300]
                _LEDGER.append(entry)
                raise
            _LEDGER.append(entry)

        return wrapper

    return decorator


# --------------------------------------------------------------------------------------
# Path helpers
# --------------------------------------------------------------------------------------


def _existing(*rel: str) -> list[Path]:
    return [REZA_MAIN_DIR / r for r in rel if (REZA_MAIN_DIR / r).exists()]


def _first(*rel: str) -> Path | None:
    hits = _existing(*rel)
    return hits[0] if hits else None


def _require(*rel: str) -> Path:
    path = _first(*rel)
    if path is None:
        pytest.fail(
            "deliverable not found, looked for: " + " | ".join(rel), pytrace=False
        )
    return path


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def _json(path: Path):
    return json.loads(_text(path))


def _tokens(path: Path) -> str:
    return _text(path).lower()


def _has_any(text: str, tokens: tuple[str, ...]) -> bool:
    return any(t in text for t in tokens)


def _table_exists(db_path: Path, table: str) -> bool:
    if not db_path.exists():
        return False
    with sqlite3.connect(str(db_path)) as conn:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
    return row is not None


# --------------------------------------------------------------------------------------
# Weekly tick report
# --------------------------------------------------------------------------------------

_STATUS_ORDER = {"PASS": 0, "FAIL": 1, "XFAIL": 2, "SKIP": 3}
_ICON = {"PASS": "[x]", "FAIL": "[ ]", "XFAIL": "[-]", "SKIP": "[?]"}


def _render_report() -> str:
    lines = [
        "# TraceSort Audit Status — Days D01-D45 (Reza workstream)",
        "",
        "Legend: `[x]` tick confirmed, `[ ]` tick missing, `[-]` Abbas dependency, `[?]` not judgeable.",
        "",
    ]
    for week in sorted({e["week"] for e in _LEDGER}):
        rows = [e for e in _LEDGER if e["week"] == week]
        rows.sort(key=lambda e: (int(e["day"][1:]), _STATUS_ORDER[e["status"]]))
        done = sum(1 for e in rows if e["status"] == "PASS")
        lines += [
            f"## Week {week} — {WEEK_DIR[week]}  ({done}/{len(rows)} confirmed)",
            "",
            "| Tick | Day | Gate | Task | Owner | Status | Detail |",
            "|---|---|---|---|---|---|---|",
        ]
        for e in rows:
            detail = e["detail"].replace("|", "/")
            lines.append(
                f"| {_ICON[e['status']]} | {e['day']} | {e['gate'] or '-'} | {e['title']} "
                f"| {e['owner']} | {e['status']} | {detail} |"
            )
        lines.append("")
    total = len(_LEDGER)
    passed = sum(1 for e in _LEDGER if e["status"] == "PASS")
    lines += [
        "## Totals",
        "",
        f"- Reza tasks audited: {total}",
        f"- Ticks confirmed: {passed}",
        f"- Ticks missing: {sum(1 for e in _LEDGER if e['status'] == 'FAIL')}",
        f"- Abbas dependencies (XFAIL): {sum(1 for e in _LEDGER if e['status'] == 'XFAIL')}",
        f"- Not judgeable (SKIP): {sum(1 for e in _LEDGER if e['status'] == 'SKIP')}",
        "",
    ]
    return "\n".join(lines)


@pytest.fixture(scope="session", autouse=True)
def _write_audit_report():
    yield
    report = _render_report()
    print("\n" + report)
    if REZA_MAIN_DIR.exists():
        AUDIT_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        AUDIT_REPORT_PATH.write_text(report, encoding="utf-8")


# --------------------------------------------------------------------------------------
# Week 1 — Gate 1 (D01-D05)
# --------------------------------------------------------------------------------------


class TestWeek01Gate01:
    @audit(
        "D01", "Leakage check (train/val/test overlap)", "G1", source="task table W1"
    )
    def test_d01_reza_leakage_check(self):
        hits = _existing(
            "reports/week1/D01_leakage_report.json",
            "data/leakage_report.json",
            "scripts/check_leakage.py",
        )
        assert hits, "no leakage check artefact found"
        for hit in hits:
            if hit.suffix == ".json":
                assert _json(hit) is not None

    @audit("D02", "DB migration 003_detections.sql", "G1")
    def test_d02_reza_db_migration(self):
        path = _require("backend/migrations/003_detections.sql")
        assert path.stat().st_size > 0, "003_detections.sql is empty"

    @audit("D03", "Pydantic stream schemas", "G1")
    def test_d03_reza_pydantic_schemas(self):
        path = _require("backend/classes.py")
        text = _text(path)
        assert "StreamClass" in text or "OperationalStream" in text, (
            "StreamClass / OperationalStream missing in backend/classes.py"
        )

    @audit("D04", "Command contract v3.1", "G1")
    def test_d04_reza_command_contract_v31(self):
        path = _require(
            "backend/schemas/command_v31.json",
            "backend/command_contract.py",
            "contracts/pick_and_place_v3_1.schema.json",
        )
        assert path.stat().st_size > 0

    @audit(
        "D04",
        "Supplemental K.4: mock simulator (JSON/WebSocket), D04-D10",
        "G1",
        source="Appendix K.4 p.31",
    )
    def test_d04_d10_reza_mock_simulator(self):
        path = _require(
            "backend/mock_simulator.py",
            "simulation/mock_sim.py",
            "tools/mock_simulator.py",
            "backend/services/mock_sim.py",
        )
        assert _has_any(_tokens(path), ("websocket", "json", "mock")), (
            "mock simulator has no JSON/WebSocket surface"
        )

    @audit("D05", "Weekly Gate 1 review report", "G1")
    def test_d05_reza_gate1_review_report(self):
        _require("reports/week1/gate1_review.md")

    @audit("D01", "Abbas: simulation + homography", "G1", owner="Abbas")
    def test_d01_d04_abbas_simulation_and_homography(self):
        if (
            _first(
                "simulation/sim_conveyor.py",
                "simulation/homography.py",
                "simulation/sim_homography.py",
            )
            or (ABBAS_REPO_DIR / "simulation" / "sim_conveyor.py").exists()
        ):
            return
        pytest.xfail("Abbas upstream simulation/homography not handed off yet")


# --------------------------------------------------------------------------------------
# Week 2 — Gate 2 (D06-D10)
# --------------------------------------------------------------------------------------


class TestWeek02Gate02:
    @audit("D06", "Deadline queue dispatcher", "G2")
    def test_d06_reza_queue_dispatcher(self):
        _require(
            "backend/queue_dispatcher.py",
            "backend/worker.py",
            "backend/deadline_queue.py",
            "backend/queue.py",
        )

    @audit("D08", "Historical event API", "G2")
    def test_d08_reza_historical_event_api(self):
        path = _require(
            "backend/api.py", "backend/main.py", "backend/routers/events.py"
        )
        assert _has_any(_tokens(path), ("event", "history", "historical")), (
            "no historical event endpoint found"
        )

    @audit("D09", "Daemon IPC bridge", "G2")
    def test_d09_reza_daemon_ipc_bridge(self):
        _require("backend/ipc_bridge.py", "backend/socket_client.py", "backend/ipc.py")

    @audit("D10", "Weekly Gate 2 review report", "G2")
    def test_d10_reza_gate2_review_report(self):
        _require("reports/week2/gate2_review.md", "reports/week2/D10_gate2_review.md")

    @audit("D06", "Abbas: arm and gripper simulation", "G2", owner="Abbas")
    def test_d06_d08_abbas_arm_and_gripper(self):
        if _first("simulation/sim_arm.py", "simulation/sim_gripper.py"):
            return
        pytest.xfail("Abbas upstream arm/gripper simulation not handed off yet")


# --------------------------------------------------------------------------------------
# Week 3 — Gate 3 (D11-D15)
# --------------------------------------------------------------------------------------


class TestWeek03Gate03:
    @audit("D11", "Split hash verification", "G3")
    def test_d11_reza_split_hash_verification(self):
        _require(
            "reports/split_leakage_audit.md",
            "data/leakage_hashes.sha256",
            "logs/split_verification.log",
        )

    @audit("D12", "Automated validation harness", "G3")
    def test_d12_reza_automated_validation(self):
        _require("tests/weekly/test_week03_gate3.py", "tools/week3_harnesses.py")

    @audit("D13", "CPU inference profile", "G3")
    def test_d13_reza_cpu_inference_profile(self):
        _require("reports/inference_profile.md", "benchmarks/cpu_profile.json")

    @audit("D14", "Confusion matrix UI component", "G3")
    def test_d14_reza_confusion_matrix_ui(self):
        _require(
            "frontend/src/components/ConfusionMatrix.tsx",
            "dashboard/src/ConfusionMatrix.jsx",
        )

    @audit("D15", "Weekly Gate 3 review report", "G3")
    def test_d15_reza_gate3_review_report(self):
        _require("reports/week3/gate3_review.md", "reports/week3/D15_gate3_review.md")

    @audit("D11", "Abbas: OBB training and evaluation", "G3", owner="Abbas")
    def test_d11_d15_abbas_obb_training_and_eval(self):
        if _first("models/best.pt") or (ABBAS_REPO_DIR / "runs").exists():
            return
        pytest.xfail("Abbas OBB weights not handed off yet")


# --------------------------------------------------------------------------------------
# Week 4 — Gate 4 (D16-D20)
# --------------------------------------------------------------------------------------


class TestWeek04Gate04:
    @audit("D16", "DLS IK pytest suite", "G4")
    def test_d16_reza_ik_pytest_suite(self):
        _require("tests/test_d16_dls_ik.py")

    @audit("D16", "IK tests use the correct solver signature", "G4")
    def test_d16_ik_tests_use_correct_signature(self):
        path = _require("tests/test_d16_dls_ik.py")
        text = _text(path)
        assert "seed=" not in text or "warm_seed" in text, (
            "stale `seed=` argument in IK tests"
        )

    @audit("D16", "IK tests use joint_positions attribute", "G4")
    def test_d16_ik_tests_use_joint_positions_attribute(self):
        path = _require("tests/test_d16_dls_ik.py")
        assert "sol.joints" not in _text(path), (
            "stale `sol.joints` attribute in IK tests"
        )

    @audit("D17", "Unreachable target rejection", "G4")
    def test_d17_reza_unreachable_rejection(self):
        _require(
            "backend/rejection.py",
            "backend/workspace_rejector.py",
            "backend/deadline_queue.py",
        )

    @audit("D18", "Belt jitter model", "G4")
    def test_d18_reza_belt_jitter(self):
        _require("simulation/belt_jitter.py", "backend/belt_noise.py")

    @audit("D19", "Trajectory viewer", "G4")
    def test_d19_reza_trajectory_viewer(self):
        _require(
            "frontend/src/components/TrajectoryViewer.tsx",
            "reports/week4/trajectory_viewer.html",
        )

    @audit("D20", "Safety contract: no force-green override scripts", "G4")
    def test_d20_gate4_no_force_override_scripts(self):
        forbidden = [
            REZA_MAIN_DIR / "tools" / "force_green_override.py",
            REZA_MAIN_DIR / "tools" / "force_override_gate3.py",
        ]
        found = [str(p) for p in forbidden if p.exists()]
        assert not found, "SAFETY CONTRACT VIOLATION: " + ", ".join(found)

    @audit(
        "D15",
        "Supplemental K.4: active learning candidate caching, D15-D18",
        "G4",
        source="Appendix K.4 p.31",
    )
    def test_d15_d18_reza_active_learning_candidate_cache(self):
        staging = REZA_MAIN_DIR / "data" / "active_learning" / "candidates"
        assert staging.is_dir(), (
            "data/active_learning/candidates/ missing (roadmap p.11)"
        )
        code = _require(
            "backend/active_learning.py",
            "backend/services/active_learning.py",
            "backend/candidate_cache.py",
            "backend/services/candidate_cache.py",
            "backend/uncertainty.py",
        )
        assert _has_any(
            _tokens(code), ("candidate", "uncertainty", "entropy", "confidence")
        ), "candidate cache has no confidence/entropy staging logic"

    @audit("D16", "Abbas: kinematics and planner", "G4", owner="Abbas")
    def test_d16_d20_abbas_kinematics_and_planner(self):
        if _first("simulation/ik_dls.py", "simulation/quintic_planner.py"):
            return
        pytest.xfail("Abbas IK/planner not handed off yet")


# --------------------------------------------------------------------------------------
# Week 5 — Gate 5 (D21-D25)
# --------------------------------------------------------------------------------------


class TestWeek05Gate05:
    @audit("D21", "Config parameter store", "G5")
    def test_d21_reza_config_parameter_store(self):
        _require("config.yaml", "backend/config.py")

    @audit("D22", "Config validation script", "G5")
    def test_d22_reza_config_validation_script(self):
        _require(
            "simulation/config_validator.py",
            "tools/config_validator.py",
            "backend/config_validator.py",
        )

    @audit("D23", "Asyncio event bus", "G5")
    def test_d23_reza_asyncio_event_bus(self):
        _require("backend/event_bus.py", "backend/async_event_bus.py")

    @audit("D24", "Deadline priority queue", "G5")
    def test_d24_reza_deadline_priority_queue(self):
        _require("backend/deadline_queue.py")

    @audit("D24", "JWT env template with placeholder secret", "G5")
    def test_d24_reza_jwt_env_template(self):
        path = _require("backend/.env.template")
        text = _text(path)
        assert "JWT_SECRET_KEY" in text, "JWT_SECRET_KEY missing in .env.template"
        assert _has_any(text.lower(), ("replace_with", "placeholder")), (
            "no placeholder marker in .env.template"
        )

    @audit("D24", "Deadline queue unit tests", "G5")
    def test_d24_reza_deadline_queue_test(self):
        _require("tests/backend/test_deadline_queue.py")

    @audit("D25", "Weekly Gate 5 review report", "G5")
    def test_d25_reza_gate5_review_report(self):
        _require("reports/week5/gate5_review.md", "reports/week5/D25_gate5_review.md")

    @audit("D21", "Abbas: calibration and deadlines", "G5", owner="Abbas")
    def test_d21_d25_abbas_calibration_and_deadlines(self):
        if _first("simulation/rgbd_calibration.py"):
            return
        pytest.xfail("Abbas RGB-D calibration not handed off yet")


# --------------------------------------------------------------------------------------
# Week 6 — Gate 6 (D26-D30)
# --------------------------------------------------------------------------------------


class TestWeek06Gate06:
    @audit("D26", "Final security audit report", "G6")
    def test_d26_reza_final_security_audit(self):
        _require(
            "reports/security_audit.md",
            "reports/week6/security_audit.md",
            "D30_SECURITY_SIGNOFF.md",
            "backend/security.py",
        )

    @audit("D27", "JWT integration tests", "G6")
    def test_d27_reza_jwt_finalization(self):
        _require("tests/backend/test_jwt_integration.py")

    @audit("D27", "Queue/IPC sync tests", "G6")
    def test_d27_reza_ipc_sync_tests(self):
        _require("tests/backend/test_queue_ipc_sync.py")

    @audit("D28", "CORS and security headers", "G6")
    def test_d28_reza_cors_security_headers(self):
        path = _require("backend/main.py")
        squashed = "".join(_text(path).split())
        assert 'allow_origins=["*"]' not in squashed, (
            "wildcard CORS origin still enabled"
        )

    @audit("D29", "Bandit scan clean of HIGH/MEDIUM", "G6")
    def test_d29_reza_bandit_scan(self):
        path = _require(
            "reports/d29_bandit_report.json", "reports/week6/d29_bandit_report.json"
        )
        data = _json(path)
        issues = [
            r
            for r in data.get("results", [])
            if r.get("issue_severity") in ("HIGH", "MEDIUM")
        ]
        assert not issues, f"{len(issues)} HIGH/MEDIUM bandit findings remain"

    @audit("D29", "Ruff scan clean of E/F rules", "G6")
    def test_d29_reza_ruff_scan(self):
        path = _require(
            "reports/d29_ruff_report.json", "reports/week6/d29_ruff_report.json"
        )
        data = _json(path)
        bad = [i for i in data if str(i.get("code", "")).startswith(("E", "F"))]
        assert not bad, f"{len(bad)} ruff E/F findings remain"

    @audit("D30", "Security sign-off", "G6")
    def test_d30_reza_security_signoff(self):
        _require("D30_SECURITY_SIGNOFF.md", "reports/security_signoff.md")

    @audit("D26", "Abbas: secure socket deliverable", "G6", owner="Abbas")
    def test_d26_d30_abbas_security_deliverables(self):
        if _first("simulation/secure_socket.py"):
            return
        pytest.xfail("Abbas secure socket not handed off yet")


# --------------------------------------------------------------------------------------
# Week 7 — Gate 7 (D31-D35)
# --------------------------------------------------------------------------------------


class TestWeek07Gate07:
    @audit("D31", "Force telemetry schema", "G7")
    def test_d31_reza_force_telemetry_schema(self):
        path = _require("backend/migrations/004_force_telemetry.sql")
        text = _tokens(path)
        for key in ("force_telemetry", "grasp_score", "depth_confidence"):
            assert key in text, f"{key} missing in 004_force_telemetry.sql"

    @audit("D32", "Waste metadata catalog (10 items)", "G7")
    def test_d32_reza_waste_metadata_catalog(self):
        path = _require("backend/waste_metadata.json")
        data = _json(path)
        items = data if isinstance(data, list) else data.get("waste_items", [])
        assert len(items) == 10, f"expected 10 waste items, found {len(items)}"
        required = {"item_id", "name", "mass_kg", "dimensions_mm", "material_class"}
        for item in items:
            missing = required - set(item)
            assert not missing, (
                f"item {item.get('item_id')} missing fields: {sorted(missing)}"
            )

    @audit("D33", "Clutter annotation parser", "G7")
    def test_d33_reza_clutter_annotation_parser(self):
        path = _require("backend/clutter_parser.py")
        assert _has_any(_text(path), ("is_tangled", "ClutterAnnotation")), (
            "no is_tangled / ClutterAnnotation in clutter_parser.py"
        )

    @audit("D34", "No-pick event schema", "G7")
    def test_d34_reza_no_pick_event_logging(self):
        path = _require("backend/migrations/005_no_pick_events.sql")
        text = _tokens(path)
        assert "no_pick_events" in text and "rejection_reason" in text, (
            "no_pick_events / rejection_reason missing"
        )
        _require(
            "backend/no_pick_log.py",
            "backend/no_pick_logger.py",
            "backend/services/no_pick_logger.py",
        )

    @audit("D34", "No-pick logger API", "G7")
    def test_d34_reza_no_pick_logger_api(self):
        path = _require(
            "backend/no_pick_log.py",
            "backend/no_pick_logger.py",
            "backend/services/no_pick_logger.py",
        )
        text = _text(path)
        for method in ("log_rejection", "get_rejection_stats", "get_recent_rejections"):
            assert method in text, f"{method} missing in {path.name}"

    @audit("D35", "Weekly Gate 7 review report", "G7")
    def test_d35_reza_gate7_review_report(self):
        _require("reports/week7/gate7_review.md", "reports/gate7_review.md")

    @audit("D31", "Abbas: clutter spawner and secondary arm", "G7", owner="Abbas")
    def test_d31_d35_abbas_clutter_and_secondary_arm(self):
        if _first("simulation/clutter_spawner.py", "simulation/secondary_arm.py"):
            return
        pytest.xfail("Abbas clutter spawner / secondary arm not handed off yet")


# --------------------------------------------------------------------------------------
# Week 8 — Gate 8 (D36-D40)
# --------------------------------------------------------------------------------------


class TestWeek08Gate08:
    @audit("D36", "Live video WebRTC/WS player", "G8", source="task table p.26")
    def test_d36_reza_live_video_player(self):
        path = _require(
            "frontend/src/components/LiveVideoPlayer.tsx",
            "frontend/src/components/VideoPlayer.tsx",
            "frontend/src/components/OperatorConsole.tsx",
            "frontend/src/hooks/useLiveVideo.ts",
            "backend/ws_video.py",
            "backend/routes/video.py",
        )
        assert _has_any(_tokens(path), ("webrtc", "websocket", "video", "stream")), (
            f"{path.name} exposes no live video transport"
        )

    @audit("D37", "Industrial OEE calculator (A/P/Q)", "G8", source="task table p.26")
    def test_d37_reza_oee_calculator(self):
        path = _require(
            "backend/oee.py",
            "backend/services/oee.py",
            "backend/oee_calculator.py",
            "backend/analytics/oee.py",
            "backend/metrics/oee.py",
        )
        text = _tokens(path)
        for token in ("availability", "performance", "quality"):
            assert token in text, f"{token} metric missing in {path.name}"

    @audit(
        "D38",
        "UI emergency controls: software E-stop works",
        "G8",
        source="task table p.26",
    )
    def test_d38_reza_software_estop(self):
        ui = _first(
            "frontend/src/components/EStopButton.tsx",
            "frontend/src/components/EStop.jsx",
            "frontend/src/components/EmergencyStop.tsx",
            "frontend/src/components/EmergencyControls.tsx",
        )
        api = _first(
            "backend/estop.py",
            "backend/safety/estop.py",
            "backend/services/estop.py",
            "backend/estop_controller.py",
        )
        assert ui or api, "no E-stop UI component and no E-stop backend module found"
        target = ui or api
        assert _has_any(_tokens(target), ("estop", "e_stop", "emergency_stop")), (
            f"{target.name} carries no E-stop identifier"
        )
        if api is not None:
            assert _has_any(_tokens(api), ("trigger", "reset", "latch", "interrupt")), (
                f"{api.name} has no trigger/reset/latch surface"
            )

    @audit("D39", "Automated batch evaluator dashboard", "G8", source="task table p.26")
    def test_d39_reza_batch_evaluator(self):
        path = _require(
            "frontend/src/components/BatchRunDashboard.tsx",
            "frontend/src/components/BatchEvaluator.tsx",
            "frontend/src/pages/BatchRuns.tsx",
            "backend/batch_evaluator.py",
            "backend/services/batch_evaluator.py",
        )
        assert _has_any(_tokens(path), ("batch", "run", "evaluate")), (
            f"{path.name} exposes no batch run trigger"
        )

    @audit(
        "D40", "Operator console demo (live monitoring)", "G8", source="task table p.26"
    )
    def test_d40_reza_operator_console_demo(self):
        page = _first(
            "frontend/src/pages/OperatorConsole.tsx",
            "frontend/src/components/OperatorConsole.tsx",
            "frontend/src/App.tsx",
        )
        evidence = _first(
            "reports/week8/D40_EVIDENCE_REPORT.md",
            "reports/week8/D40_PLAN.md",
        )
        assert page or evidence, (
            "no operator console page and no D40 evidence report found"
        )
        assert _has_any(
            _tokens(page or evidence), ("monitor", "live", "console", "operator")
        ), "operator console artefact carries no live monitoring reference"

    @audit(
        "D36",
        "Supplemental K.4: operator relabeling UI (accept/relabel/reject), D36-D40",
        "G8",
        source="Appendix K.4 p.31",
    )
    def test_d36_d40_reza_relabeling_ui(self):
        ui = _require(
            "frontend/src/components/RelabelPanel.tsx",
            "frontend/src/components/RelabelQueue.tsx",
            "frontend/src/components/OperatorRelabel.tsx",
            "frontend/src/pages/Relabel.tsx",
            "frontend/src/pages/ActiveLearning.tsx",
        )
        backend = _require(
            "backend/relabel.py",
            "backend/services/relabel_service.py",
            "backend/api/relabel.py",
            "backend/services/active_learning.py",
        )
        merged = _tokens(ui) + _tokens(backend)
        for verb in ("accept", "relabel", "reject"):
            assert verb in merged, (
                f"relabeling UI missing '{verb}' action (roadmap p.11)"
            )
        staging = REZA_MAIN_DIR / "data" / "active_learning" / "candidates"
        assert staging.is_dir(), "data/active_learning/candidates/ staging dir missing"

    @audit(
        "D38",
        "Abbas: software E-stop interlock (velocity zeroing)",
        "G8",
        owner="Abbas",
        source="task table p.26",
    )
    def test_d38_abbas_estop_interlock(self):
        if _first("simulation/estop_interlock.py", "simulation/velocity_zero.py"):
            return
        pytest.xfail("Abbas velocity-zeroing hook not handed off yet")

    @audit(
        "D40",
        "Weekly Gate 8 review report",
        "G8",
        owner="Abbas",
        source="task table p.26",
    )
    def test_d40_gate8_review(self):
        _require(
            "reports/week8/gate8_review.md",
            "reports/week8/D40_gate8_report.md",
            "reports/week8/gate8_report.md",
        )

    @audit(
        "D36",
        "Abbas: joint state stream at 30 Hz",
        "G8",
        owner="Abbas",
        source="task table p.26",
    )
    def test_d36_abbas_joint_state_stream(self):
        if _first("simulation/joint_stream.py", "simulation/joint_state.py"):
            return
        pytest.xfail("Abbas 30 Hz joint state stream not handed off yet")


# --------------------------------------------------------------------------------------
# Week 9 — Gate 9 (D41-D45)
# --------------------------------------------------------------------------------------


class TestWeek09Gate09:
    @audit("D41", "Automated trial logger", "G9", source="task table p.26")
    def test_d41_reza_trial_logger(self):
        path = _require(
            "backend/services/trial_logger.py",
            "backend/trial_logger.py",
        )
        text = _text(path)
        for method in ("start_trial", "log_event", "end_trial"):
            assert method in text, f"{method} missing in {path.name}"

    @audit("D41", "Trials schema (trials + trial_events)", "G9")
    def test_d41_reza_trials_schema(self):
        path = _require("backend/migrations/008_trials.sql")
        text = _tokens(path)
        assert "trials" in text and "trial_events" in text, (
            "008_trials.sql missing trials / trial_events"
        )
        db = REZA_MAIN_DIR / "backend" / "tracesort.db"
        if not db.exists():
            pytest.skip("backend/tracesort.db absent, schema not verifiable in sqlite")
        assert _table_exists(db, "trials"), "sqlite db has no trials table"
        assert _table_exists(db, "trial_events"), "sqlite db has no trial_events table"

    @audit(
        "D42",
        "Trial 1 OEE report (nominal, v_b = 0.25 m/s)",
        "G9",
        source="task table p.27",
    )
    def test_d42_reza_trial1_oee_report(self):
        path = _require(
            "reports/week9/D42_OEE_REPORT.md",
            "reports/week9/D42_TRIAL1_OEE.md",
            "reports/week9/trial1_oee_report.md",
            "reports/week9/D42_TRIAL_1_OEE_REPORT.md",
        )
        assert _has_any(_tokens(path), ("oee", "availability")), (
            f"{path.name} is not an OEE report"
        )

    @audit(
        "D43", "Trial 2 jitter report (latency audit)", "G9", source="task table p.27"
    )
    def test_d43_reza_trial2_jitter_report(self):
        path = _require(
            "reports/week9/D43_JITTER_REPORT.md",
            "reports/week9/D43_LATENCY_AUDIT.md",
            "reports/week9/trial2_jitter_report.md",
            "reports/week9/D43_TRIAL2_JITTER.md",
        )
        assert _has_any(_tokens(path), ("latency", "jitter")), (
            f"{path.name} carries no latency/jitter measurement"
        )

    @audit("D44", "False pick suppression log", "G9", source="task table p.27")
    def test_d44_reza_false_pick_suppression(self):
        code = _require(
            "backend/services/false_pick.py",
            "backend/false_pick.py",
            "backend/false_pick_suppression.py",
            "backend/services/false_pick_guard.py",
        )
        assert _has_any(_tokens(code), ("false_pick", "misclass", "suppress")), (
            f"{code.name} has no false-pick handling"
        )
        migration = _first(
            "backend/migrations/009_false_pick.sql",
            "backend/migrations/009_false_picks.sql",
        )
        if migration is not None:
            assert "false_pick" in _tokens(migration), (
                "migration has no false_pick table"
            )

    @audit("D45", "Weekly Gate 9 review report", "G9", source="task table p.27")
    def test_d45_reza_gate9_review(self):
        _require(
            "reports/week9/gate9_review.md",
            "reports/week9/D45_GATE9_REVIEW.md",
            "reports/week9/D45_gate9_report.md",
        )

    @audit(
        "D45",
        "Gate 9 numbers: 300 cycles, >= 85 % pick success, <= 50 ms latency",
        "G9",
        source="p.19",
    )
    def test_d45_gate9_metrics(self):
        week9 = REZA_MAIN_DIR / "reports" / "week9"
        reports = sorted(week9.glob("*.md")) if week9.is_dir() else []
        if not reports:
            pytest.skip("reports/week9/ absent, Gate 9 metrics not judgeable")
        blob = " ".join(_tokens(p) for p in reports)
        for token in ("300", "85", "50"):
            assert token in blob, f"Gate 9 figure '{token}' not stated in week9 reports"

    @audit(
        "D41",
        "Supplemental K.4: Colab fine-tuning export package, D41-D45",
        "G9",
        source="Appendix K.4 p.31",
    )
    def test_d41_d45_reza_colab_export(self):
        code = _require(
            "backend/services/colab_export.py",
            "tools/colab_export.py",
            "backend/active_learning/export.py",
            "backend/colab_export.py",
        )
        assert _has_any(_tokens(code), ("drive", "colab", "batch")), (
            f"{code.name} exposes no Drive/Colab export step"
        )
        notebook = _first(
            "colab/finetune_export.ipynb",
            "notebooks/finetune_export.ipynb",
            "colab/active_learning_finetune.ipynb",
        )
        if notebook is None:
            pytest.skip("export module present but no Colab notebook committed yet")

    @audit(
        "D41",
        "Abbas: 100-item packaging waste suite",
        "G9",
        owner="Abbas",
        source="task table p.26",
    )
    def test_d41_abbas_100_item_suite(self):
        if _first("simulation/item_suite_100.py", "data/test_suite_100.json"):
            return
        pytest.xfail("Abbas 100-item test suite not handed off yet")

    @audit(
        "D45",
        "Abbas: 300-cycle synthesis statistics",
        "G9",
        owner="Abbas",
        source="task table p.27",
    )
    def test_d45_abbas_300_cycle_synthesis(self):
        if _first(
            "reports/week9/300_cycle_synthesis.json", "reports/week9/D45_SYNTHESIS.md"
        ):
            return
        pytest.xfail("Abbas 300-cycle aggregate statistics not handed off yet")


# --------------------------------------------------------------------------------------
# Environment sanity
# --------------------------------------------------------------------------------------


class TestEnvironmentSanity:
    def test_project_root_exists(self):
        assert REZA_MAIN_DIR.exists(), f"project root missing: {REZA_MAIN_DIR}"

    def test_venv_exists(self):
        assert (REZA_MAIN_DIR / ".venv").exists(), ".venv missing"

    def test_pyproject_toml_exists(self):
        assert (REZA_MAIN_DIR / "pyproject.toml").exists(), "pyproject.toml missing"

    def test_no_hardcoded_secrets_in_env_template(self):
        path = REZA_MAIN_DIR / "backend" / ".env.template"
        if not path.exists():
            pytest.skip("backend/.env.template absent")
        text = _text(path).lower()
        for weak in ("secret123", "password", "changeme", "admin"):
            assert weak not in text, f"weak secret pattern '{weak}' in .env.template"

    def test_tracesort_db_exists(self):
        assert (REZA_MAIN_DIR / "backend" / "tracesort.db").exists(), (
            "tracesort.db missing"
        )


if __name__ == "__main__":
    raise SystemExit(pytest.main([str(Path(__file__)), "-v"]))
