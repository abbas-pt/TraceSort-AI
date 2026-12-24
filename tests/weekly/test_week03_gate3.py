"""Gate 3 acceptance tests (D11-D15, K.4), Reza workstream.

Contract enforced here:
  * Week 3 tests are marked ``week3`` ONLY. Adding ``gate`` or ``week2`` would
    pollute the Gate-2 expression ``-m "gate or week2"`` and break its 25-node
    baseline (asserted at the bottom of this file).
  * Missing Abbas-owned inputs must assert BLOCKED / NO_DATA, never PASS and
    never an exception. Synthetic inputs must be reported as FIXTURE_BASED.
  * A skip is not a pass: this file contains no skip / xfail.
  * Hermetic: every "missing input" case runs against monkeypatched directories
    under tmp_path, so the suite stays valid before AND after Abbas delivers.
  * Writes happen only under tmp_path; the real repo is asserted untouched.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tools import week3_harnesses as harness  # noqa: E402

ALLOWED_STATUSES = {"PASS", "FAIL", "BLOCKED", "NO_DATA", "FIXTURE_BASED", "REVIEW"}
REQUIRED_KEYS = {"task", "status", "reason", "owner", "evidence"}
WEEK2_EXPECTED_NODE_COUNT = 25

# The 5-stream taxonomy is the D03 contract, spelled out independently of the
# harness internals so a silent change on either side is caught.
STREAM_BY_LABEL = {
    "residue_debris": "RESIDUE",
    "rigid_plastics": "RIGID_PLASTICS",
    "soft_plastics": "SOFT_PLASTICS",
    "cardboard_paper": "CARDBOARD_PAPER",
    "metals": "METALS",
}
STREAM_ID_BY_LABEL = {
    "residue_debris": 0,
    "rigid_plastics": 1,
    "soft_plastics": 2,
    "cardboard_paper": 3,
    "metals": 4,
}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _assert_contract(result: dict[str, Any], task: str) -> None:
    """Every public result must carry the honest contract and stay serialisable."""
    assert REQUIRED_KEYS <= set(result), sorted(set(result))
    assert result["task"] == task
    assert result["status"] in ALLOWED_STATUSES, result["status"]
    assert isinstance(result["reason"], str) and result["reason"]
    assert result["owner"] in {"Reza", "Abbas"}
    assert isinstance(result["evidence"], list)
    assert result["fixture_based"] is (result["status"] == "FIXTURE_BASED")
    json.dumps(result)


def _write_image(path: Path, payload: bytes) -> Path:
    """Write a tiny byte payload standing in for a dataset image."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


def _write_manifest(
    path: Path, splits: dict[str, list[Any]], *, nested: bool = True
) -> Path:
    """Write a split manifest in the documented (nested or flat) shape."""
    payload = {"splits": splits} if nested else dict(splits)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _fixture_phash(image_path: Path) -> str:
    """Deterministic stand-in for a perceptual hash (FIXTURE ONLY).

    This is not imagehash.phash. It is injected together with ``fixture_label``
    so the harness can only ever return FIXTURE_BASED and never issue a
    zero-leakage certificate from it.
    """
    return hashlib.sha256(image_path.read_bytes()).hexdigest()[:16]


def _constant_phash(image_path: Path) -> str:
    """Fixture hash that collides for every image (near-duplicate scenario)."""
    return "fixture-collision"


def _clean_split_tree(base: Path) -> tuple[Path, Path]:
    """Create three non-empty, byte-disjoint splits and their manifest."""
    images = base / "images"
    layout = {"train": ["a.png", "b.png"], "val": ["c.png"], "test": ["d.png"]}
    for split, names in layout.items():
        for name in names:
            _write_image(images / name, f"{split}-{name}".encode())
    manifest = _write_manifest(base / "manifest.json", layout)
    return manifest, images


def _class_map_payload(extra: list[str] | None = None) -> dict[str, Any]:
    """Build an 18-class Abbas class_map.json payload."""
    targets = list(harness.UNVERIFIED_ALIAS_CANDIDATE)
    if extra:
        targets.extend(extra)
    return {"target_classes": targets, "category_to_target": {"1": targets[0]}}


def _authoritative_alias_payload() -> dict[str, Any]:
    """Build a structurally valid class_stream_alias.json payload."""
    table: dict[str, Any] = {}
    for name, label in harness.UNVERIFIED_ALIAS_CANDIDATE.items():
        stream_id = STREAM_ID_BY_LABEL[label]
        table[name] = {
            "stream_id": stream_id,
            "operational_stream": STREAM_BY_LABEL[label],
            "dataset_label": label,
            "target_bin": None if stream_id == 0 else stream_id,
            "residue_bypass": stream_id == 0,
        }
    return {"class_to_stream": table}


def _audit_payload(**overrides: Any) -> dict[str, Any]:
    """Build a clean split_leakage_report.json payload."""
    payload: dict[str, Any] = {
        "zero_cross_split_leakage": True,
        "sha256_overlap_count": 0,
        "dhash_overlap_count": 0,
        "duplicate_image_count": 0,
        "missing_image_count": 0,
        "split_counts": {"train": 10, "val": 2, "test": 2},
        "unique_image_count": 14,
        "source_image_count": 14,
        "seed": 42,
        "schema_version": "1.0",
    }
    payload.update(overrides)
    return payload


def _gate4_report(mAP: str, *, table: bool = True, provenance: bool = True) -> str:
    """Build a d20_gate4_report.md body with the documented table shape."""
    lines = ["# Gate 4 evaluation", ""]
    if provenance:
        lines += ["weights: yolo11n_obb_v34.pt", "is_mock: false", ""]
    lines += [f"Overall mAP@0.5: **{mAP}%**", ""]
    if table:
        lines += [
            "| class | AP | GT | Preds | TP | FP |",
            "|---|---|---|---|---|---|",
            "| 0: Aluminium foil | 62.10% | 100 | 120 | 70 | 50 |",
            "| 1: Can | 81.00% | 90 | 95 | 75 | 20 |",
            "",
        ]
    return "\n".join(lines)


def _count_collected_nodes(stdout: str) -> int:
    """Count collected nodes from ``--collect-only`` output.

    pytest prints one node id per line with ``-q`` and ``path: count`` lines with
    ``-qq``; both shapes are accepted so the guard survives a pytest upgrade.
    """
    node_ids = [
        line
        for line in stdout.splitlines()
        if "::" in line and not line.startswith((" ", "\t"))
    ]
    if node_ids:
        return len(node_ids)
    return sum(
        int(match.group(1))
        for match in re.finditer(r":\s*(\d+)\s*$", stdout, re.MULTILINE)
    )


@pytest.fixture
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Point every harness directory at empty tmp_path locations."""
    integration = tmp_path / "integration"
    handoff = tmp_path / "handoff"
    project = tmp_path / "project"
    for directory in (integration, handoff, project):
        directory.mkdir()
    monkeypatch.setattr(harness, "INTEGRATION_DIR", integration)
    monkeypatch.setattr(harness, "ABBAS_HANDOFF_DIR", handoff)
    monkeypatch.setattr(harness, "PROJECT_ROOT", project)
    return {"integration": integration, "handoff": handoff, "project": project}


# --------------------------------------------------------------------------- #
# D11a - local dual-hash re-hash path
# --------------------------------------------------------------------------- #
@pytest.mark.week3
def test_D11_missing_manifest_is_blocked(isolated: dict[str, Path]) -> None:
    """A missing Abbas split manifest must report BLOCKED, not PASS."""
    result = harness.verify_split_manifest()
    _assert_contract(result, "D11")
    assert result["status"] == "BLOCKED"
    assert result["owner"] == "Abbas"
    assert result["certificate_issued"] is False
    assert result["sha256_only_sufficient"] is False
    assert result["local_rehash_performed"] is False
    assert result["missing_inputs"]


@pytest.mark.week3
def test_D11_manifest_schema_defect_is_blocked(tmp_path: Path) -> None:
    """A manifest without all three split keys can never look 'clean'."""
    manifest = _write_manifest(tmp_path / "bad.json", {"train": ["a.png"]})
    result = harness.verify_split_manifest(manifest, image_root=tmp_path)
    _assert_contract(result, "D11")
    assert result["status"] == "BLOCKED"
    assert result["owner"] == "Abbas"
    assert "schema" in result["reason"]
    assert result["certificate_issued"] is False


@pytest.mark.week3
def test_D11_empty_split_is_no_data_and_never_certifies(tmp_path: Path) -> None:
    """Regression guard: an empty split must not yield a leakage certificate."""
    images = tmp_path / "images"
    _write_image(images / "a.png", b"scene-one")
    _write_image(images / "b.png", b"scene-two")
    manifest = _write_manifest(
        tmp_path / "empty.json",
        {"train": ["a.png"], "val": ["b.png"], "test": []},
    )
    result = harness.verify_split_manifest(
        manifest,
        image_root=images,
        perceptual_hash_fn=_fixture_phash,
        fixture_label="empty-split fixture",
    )
    _assert_contract(result, "D11")
    assert result["status"] == "NO_DATA"
    assert result["owner"] == "Abbas"
    assert result["certificate_issued"] is False
    assert result["split_counts"]["test"] == 0


@pytest.mark.week3
def test_D11_clean_dual_hash_fixture_never_certifies(tmp_path: Path) -> None:
    """A clean fixture is hashed for real but stays FIXTURE_BASED."""
    manifest, images = _clean_split_tree(tmp_path)
    result = harness.verify_split_manifest(
        manifest,
        image_root=images,
        perceptual_hash_fn=_fixture_phash,
        fixture_label="clean tmp_path fixture",
    )
    _assert_contract(result, "D11")
    assert result["status"] == "FIXTURE_BASED"
    assert result["exact_duplicates"] == []
    assert result["perceptual_duplicates"] == []
    assert result["perceptual_status"] == "COMPLETED"
    assert result["files_present"] == 4
    assert result["full_local_rehash"] is True
    assert result["certificate_issued"] is False


@pytest.mark.week3
def test_D11_cross_split_sha256_duplicate_is_detected(tmp_path: Path) -> None:
    """SHA-256 cross-split detection must be real, not a mocked verdict."""
    images = tmp_path / "leak"
    _write_image(images / "a.png", b"same-bytes")
    _write_image(images / "copy.png", b"same-bytes")
    _write_image(images / "t.png", b"distinct-test")
    manifest = _write_manifest(
        tmp_path / "leak.json",
        {"train": ["a.png"], "val": ["copy.png"], "test": ["t.png"]},
    )
    leaky = harness.verify_split_manifest(
        manifest,
        image_root=images,
        perceptual_hash_fn=_fixture_phash,
        fixture_label="duplicate tmp_path fixture",
    )
    _assert_contract(leaky, "D11")
    assert leaky["status"] == "FIXTURE_BASED"
    assert len(leaky["exact_duplicates"]) == 1
    assert leaky["exact_duplicates"][0]["members"] == ["train:a.png", "val:copy.png"]
    assert leaky["certificate_issued"] is False

    unlabelled = harness.verify_split_manifest(
        manifest, image_root=images, perceptual_hash_fn=_fixture_phash
    )
    assert unlabelled["status"] == "FAIL"
    assert unlabelled["owner"] == "Abbas"
    assert unlabelled["certificate_issued"] is False


@pytest.mark.week3
def test_D11_perceptual_near_duplicate_is_detected(tmp_path: Path) -> None:
    """Perceptual collisions must fail even when SHA-256 differs."""
    manifest, images = _clean_split_tree(tmp_path)
    result = harness.verify_split_manifest(
        manifest, image_root=images, perceptual_hash_fn=_constant_phash
    )
    _assert_contract(result, "D11")
    assert result["exact_duplicates"] == []
    assert result["perceptual_duplicates"]
    assert result["status"] == "FAIL"
    assert result["owner"] == "Abbas"
    assert result["certificate_issued"] is False


@pytest.mark.week3
def test_D11_missing_image_blocks_certificate(tmp_path: Path) -> None:
    """Absent images must block, never silently pass."""
    images = tmp_path / "images"
    _write_image(images / "a.png", b"one")
    _write_image(images / "t.png", b"three")
    manifest = _write_manifest(
        tmp_path / "missing.json",
        {"train": ["a.png"], "val": ["gone.png"], "test": ["t.png"]},
    )
    result = harness.verify_split_manifest(
        manifest, image_root=images, perceptual_hash_fn=_fixture_phash
    )
    _assert_contract(result, "D11")
    assert result["status"] == "BLOCKED"
    assert "val:gone.png" in result["missing_images"]
    assert result["certificate_issued"] is False


@pytest.mark.week3
def test_D11_declared_hash_cannot_substitute_for_local_rehash(tmp_path: Path) -> None:
    """Regression guard: an Abbas-declared SHA-256 is not a local re-hash."""
    images = tmp_path / "images"
    _write_image(images / "a.png", b"one")
    _write_image(images / "t.png", b"three")
    manifest = _write_manifest(
        tmp_path / "declared.json",
        {
            "train": ["a.png"],
            "val": [{"path": "gone.png", "sha256": "deadbeef"}],
            "test": ["t.png"],
        },
    )
    result = harness.verify_split_manifest(
        manifest, image_root=images, perceptual_hash_fn=_fixture_phash
    )
    _assert_contract(result, "D11")
    assert result["status"] == "BLOCKED"
    assert result["declared_hash_only_images"] == ["val:gone.png"]
    assert result["full_local_rehash"] is False
    assert result["certificate_issued"] is False


@pytest.mark.week3
def test_D11_sha256_alone_is_not_sufficient(tmp_path: Path) -> None:
    """Disabling perceptual hashing must block the certificate (owner Reza)."""
    manifest, images = _clean_split_tree(tmp_path)
    result = harness.verify_split_manifest(
        manifest, image_root=images, check_perceptual=False
    )
    _assert_contract(result, "D11")
    assert result["status"] == "BLOCKED"
    assert result["owner"] == "Reza"
    assert result["perceptual_status"] == "DISABLED"
    assert result["sha256_only_sufficient"] is False
    assert result["certificate_issued"] is False


@pytest.mark.week3
def test_D11_path_traversal_record_is_blocked(tmp_path: Path) -> None:
    """Manifest paths escaping image_root must be rejected, not read."""
    images = tmp_path / "images"
    _write_image(images / "a.png", b"one")
    _write_image(images / "c.png", b"two")
    _write_image(images / "d.png", b"three")
    _write_image(tmp_path / "escape.png", b"outside")
    manifest = _write_manifest(
        tmp_path / "traversal.json",
        {"train": ["../escape.png"], "val": ["c.png"], "test": ["d.png"]},
    )
    result = harness.verify_split_manifest(
        manifest, image_root=images, perceptual_hash_fn=_fixture_phash
    )
    _assert_contract(result, "D11")
    assert result["status"] == "BLOCKED"
    assert result["invalid_records"]
    assert result["certificate_issued"] is False


# --------------------------------------------------------------------------- #
# D11b - consumed Abbas audit path
# --------------------------------------------------------------------------- #
@pytest.mark.week3
def test_D11b_missing_audit_is_blocked(isolated: dict[str, Path]) -> None:
    """No audit anywhere must report BLOCKED with no certificate."""
    result = harness.consume_split_leakage_audit()
    _assert_contract(result, "D11")
    assert result["status"] == "BLOCKED"
    assert result["owner"] == "Abbas"
    assert result["certificate_issued"] is False
    assert result["upstream_audit_accepted"] is False


@pytest.mark.week3
def test_D11b_clean_audit_passes_without_local_certificate(tmp_path: Path) -> None:
    """Consumed evidence can PASS but can never issue a LOCAL certificate."""
    audit = tmp_path / "split_leakage_report.json"
    audit.write_text(json.dumps(_audit_payload()), encoding="utf-8")
    result = harness.consume_split_leakage_audit(audit)
    _assert_contract(result, "D11")
    assert result["status"] == "PASS"
    assert result["owner"] == "Abbas"
    assert result["upstream_audit_accepted"] is True
    assert result["certificate_issued"] is False
    assert result["local_rehash_performed"] is False
    assert result["audit_file_sha256"] == hashlib.sha256(audit.read_bytes()).hexdigest()


@pytest.mark.week3
def test_D11b_cross_split_leakage_is_fail(tmp_path: Path) -> None:
    """Reported cross-split leakage is an Abbas-owned FAIL."""
    audit = tmp_path / "leak.json"
    audit.write_text(
        json.dumps(
            _audit_payload(zero_cross_split_leakage=False, sha256_overlap_count=3)
        ),
        encoding="utf-8",
    )
    result = harness.consume_split_leakage_audit(audit)
    _assert_contract(result, "D11")
    assert result["status"] == "FAIL"
    assert result["owner"] == "Abbas"
    assert result["upstream_audit_accepted"] is False


@pytest.mark.week3
def test_D11b_schema_defect_is_fail_not_silent_pass(tmp_path: Path) -> None:
    """Regression guard: missing counters must not default to 'clean'."""
    audit = tmp_path / "partial.json"
    audit.write_text(json.dumps({"zero_cross_split_leakage": True}), encoding="utf-8")
    result = harness.consume_split_leakage_audit(audit)
    _assert_contract(result, "D11")
    assert result["status"] == "FAIL"
    assert result["schema_valid"] is False
    assert result["schema_defects"]


@pytest.mark.week3
def test_D11b_unprovenanced_duplicate_is_review(
    isolated: dict[str, Path], tmp_path: Path
) -> None:
    """One duplicate without provenance stays REVIEW, not PASS."""
    audit = tmp_path / "dup.json"
    audit.write_text(
        json.dumps(_audit_payload(duplicate_image_count=1)), encoding="utf-8"
    )
    result = harness.consume_split_leakage_audit(audit)
    _assert_contract(result, "D11")
    assert result["status"] == "REVIEW"
    assert result["duplicate_provenance"] == "intra-split NOT confirmed"
    assert result["certificate_issued"] is False


@pytest.mark.week3
def test_D11b_intra_split_addendum_clears_single_duplicate(
    isolated: dict[str, Path],
) -> None:
    """The documented train/train addendum resolves the single duplicate."""
    integration = isolated["integration"]
    (integration / "split_leakage_report.json").write_text(
        json.dumps(_audit_payload(duplicate_image_count=1)), encoding="utf-8"
    )
    addendum = integration / "d11_dataset_split_audit.md"
    addendum.write_text(
        "The duplicate pair is intra-split (train / train), not cross-split.\n",
        encoding="utf-8",
    )
    result = harness.consume_split_leakage_audit()
    _assert_contract(result, "D11")
    assert result["status"] == "PASS"
    assert result["certificate_issued"] is False
    assert result["d11_addendum_sha256"] == hashlib.sha256(
        addendum.read_bytes()
    ).hexdigest()


# --------------------------------------------------------------------------- #
# D03 / D12 - class-map reconciliation
# --------------------------------------------------------------------------- #
@pytest.mark.week3
def test_D03_missing_class_map_is_blocked(isolated: dict[str, Path]) -> None:
    """No class_map.json anywhere must report BLOCKED."""
    result = harness.consume_class_map()
    _assert_contract(result, "D03")
    assert result["status"] == "BLOCKED"
    assert result["owner"] == "Abbas"
    assert result["missing_inputs"] == ["class_map.json"]


@pytest.mark.week3
def test_D03_without_authoritative_alias_is_review(
    isolated: dict[str, Path],
) -> None:
    """The embedded candidate map must never be promoted to PASS."""
    (isolated["integration"] / "class_map.json").write_text(
        json.dumps(_class_map_payload()), encoding="utf-8"
    )
    result = harness.consume_class_map()
    _assert_contract(result, "D03")
    assert result["status"] == "REVIEW"
    assert result["owner"] == "Reza"
    assert result["alias_source"] == "unverified_candidate_not_authoritative"


@pytest.mark.week3
def test_D03_caller_alias_is_fixture_not_pass(isolated: dict[str, Path]) -> None:
    """Regression guard: a caller-supplied alias is a fixture, not authority."""
    (isolated["integration"] / "class_map.json").write_text(
        json.dumps(_class_map_payload()), encoding="utf-8"
    )
    result = harness.consume_class_map(
        alias_map=dict(harness.UNVERIFIED_ALIAS_CANDIDATE)
    )
    _assert_contract(result, "D03")
    assert result["status"] == "FIXTURE_BASED"
    assert result["alias_source"] == "caller_provided_fixture"
    assert result["alias_source_sha256"] is None


@pytest.mark.week3
def test_D03_authoritative_alias_full_bijection_passes(
    isolated: dict[str, Path],
) -> None:
    """A valid authoritative alias yields a real 18 -> 5 -> 5 bijection."""
    integration = isolated["integration"]
    (integration / "class_map.json").write_text(
        json.dumps(_class_map_payload()), encoding="utf-8"
    )
    alias_file = integration / "class_stream_alias.json"
    alias_file.write_text(
        json.dumps(_authoritative_alias_payload()), encoding="utf-8"
    )
    result = harness.consume_class_map()
    _assert_contract(result, "D03")
    assert result["status"] == "PASS"
    assert result["target_class_count"] == 18
    assert result["class_count_matches"] is True
    assert result["mapped_streams"] == sorted(STREAM_BY_LABEL)
    assert result["reza_operational_streams_covered"] == sorted(
        STREAM_BY_LABEL.values()
    )
    assert result["missing_streams"] == []
    assert result["unmapped_target_classes"] == []
    assert result["alias_source_sha256"] == hashlib.sha256(
        alias_file.read_bytes()
    ).hexdigest()


@pytest.mark.week3
def test_D03_invalid_authoritative_alias_never_passes(
    isolated: dict[str, Path],
) -> None:
    """A structurally corrupt alias must degrade to REVIEW, never PASS."""
    integration = isolated["integration"]
    (integration / "class_map.json").write_text(
        json.dumps(_class_map_payload()), encoding="utf-8"
    )
    payload = _authoritative_alias_payload()
    first = next(iter(payload["class_to_stream"]))
    payload["class_to_stream"][first]["dataset_label"] = "not_a_stream"
    (integration / "class_stream_alias.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )
    result = harness.consume_class_map()
    _assert_contract(result, "D03")
    assert result["status"] == "REVIEW"
    assert result["alias_source"] == "unverified_candidate_not_authoritative"


@pytest.mark.week3
def test_D03_unknown_label_and_orphan_category_are_fail(
    isolated: dict[str, Path],
) -> None:
    """Non-canonical labels must not raise KeyError; they must FAIL cleanly."""
    class_map = _class_map_payload()
    class_map["category_to_target"] = {"1": "Ghost class"}
    (isolated["integration"] / "class_map.json").write_text(
        json.dumps(class_map), encoding="utf-8"
    )
    alias = dict(harness.UNVERIFIED_ALIAS_CANDIDATE)
    alias["Paper"] = "not_a_stream"
    result = harness.consume_class_map(alias_map=alias)
    _assert_contract(result, "D03")
    assert result["status"] == "FAIL"
    assert result["owner"] == "Reza"
    assert "not_a_stream" in result["unknown_dataset_labels"]
    assert result["orphan_category_targets"] == ["Ghost class"]


# --------------------------------------------------------------------------- #
# D13 - CPU inference profile
# --------------------------------------------------------------------------- #
@pytest.mark.week3
def test_D13_missing_model_is_blocked(isolated: dict[str, Path]) -> None:
    """A missing model artifact must block the latency report, not fake it."""
    result = harness.profile_inference()
    _assert_contract(result, "D13")
    assert result["status"] == "BLOCKED"
    assert result["owner"] == "Abbas"
    assert result["real_latency"] is False
    assert "latency" not in result
    assert result["missing_inputs"] == ["models/perception.onnx"]


@pytest.mark.week3
def test_D13_fixture_callable_is_measured_and_labelled() -> None:
    """A synthetic callable must be measured but labelled FIXTURE_BASED."""
    counter = {"calls": 0}

    def fake_forward() -> int:
        counter["calls"] += 1
        return counter["calls"]

    result = harness.profile_inference(
        callable_fn=fake_forward,
        warmup=2,
        iterations=5,
        fixture_label="tmp_path fake_forward",
    )
    _assert_contract(result, "D13")
    assert result["status"] == "FIXTURE_BASED"
    assert result["real_latency"] is False
    assert result["iterations"] == 5
    assert result["sample_count"] == 5
    assert counter["calls"] == 2 + 5
    assert result["latency"]["min_ms"] >= 0.0
    assert result["latency"]["max_ms"] >= result["latency"]["min_ms"]
    assert result["latency"]["p95_ms"] >= result["latency"]["min_ms"]
    assert "IPC" in result["measurement_boundary"]


@pytest.mark.week3
def test_D13_real_measurement_requires_hashed_artifact(tmp_path: Path) -> None:
    """The real-measurement branch is a caller assertion bound to a digest.

    The tmp artifact below only exercises that branch; it is never used as
    Gate-3 latency evidence.
    """
    rejected = harness.profile_inference(
        callable_fn=lambda: None, real_measurement=True
    )
    _assert_contract(rejected, "D13")
    assert rejected["status"] == "FAIL"
    assert rejected["owner"] == "Reza"
    assert rejected["real_latency"] is False

    artifact = tmp_path / "perception.onnx"
    artifact.write_bytes(b"tmp-artifact-bytes")
    accepted = harness.profile_inference(
        artifact,
        lambda: None,
        warmup=1,
        iterations=3,
        real_measurement=True,
    )
    _assert_contract(accepted, "D13")
    assert accepted["status"] == "PASS"
    assert accepted["real_latency"] is True
    assert accepted["artifact_sha256"] == hashlib.sha256(
        artifact.read_bytes()
    ).hexdigest()


@pytest.mark.week3
def test_D13_callable_exception_is_reported_not_raised() -> None:
    """A broken inference callable must produce an honest Reza FAIL."""

    def broken() -> None:
        raise RuntimeError("session init failed")

    result = harness.profile_inference(callable_fn=broken, warmup=0, iterations=1)
    _assert_contract(result, "D13")
    assert result["status"] == "FAIL"
    assert result["owner"] == "Reza"
    assert result["real_latency"] is False
    assert "session init failed" in result["reason"]


@pytest.mark.week3
def test_D13_invalid_sampling_parameters_are_fail() -> None:
    """Zero iterations cannot produce a latency statistic."""
    result = harness.profile_inference(callable_fn=lambda: None, iterations=0)
    _assert_contract(result, "D13")
    assert result["status"] == "FAIL"
    assert result["owner"] == "Reza"
    assert "latency" not in result


# --------------------------------------------------------------------------- #
# D14 - consumed evaluation tables (d20_gate4_report.md)
# --------------------------------------------------------------------------- #
@pytest.mark.week3
def test_D14_missing_report_is_blocked(isolated: dict[str, Path]) -> None:
    """No evaluation report anywhere must report BLOCKED."""
    result = harness.consume_evaluation_tables()
    _assert_contract(result, "D14")
    assert result["status"] == "BLOCKED"
    assert result["owner"] == "Abbas"
    assert result["real_evaluation"] is False


@pytest.mark.week3
def test_D14_below_interim_threshold_is_fail(tmp_path: Path) -> None:
    """A genuine sub-80% mAP is an Abbas-owned FAIL with parsed evidence."""
    report = tmp_path / "d20_gate4_report.md"
    report.write_text(_gate4_report("71.40"), encoding="utf-8")
    result = harness.consume_evaluation_tables(report)
    _assert_contract(result, "D14")
    assert result["status"] == "FAIL"
    assert result["owner"] == "Abbas"
    assert result["overall_mAP50"] == pytest.approx(71.40)
    assert result["threshold_status"] == "FAIL"
    assert result["render_status"] == "PASS"
    assert result["interim_threshold_met"] is False
    assert result["per_class_count"] == 2


@pytest.mark.week3
def test_D14_threshold_met_is_pass_not_unconditional_fail(tmp_path: Path) -> None:
    """Regression guard: a passing mAP must not be reported as FAIL."""
    report = tmp_path / "d20_gate4_report.md"
    report.write_text(_gate4_report("83.10"), encoding="utf-8")
    result = harness.consume_evaluation_tables(report)
    _assert_contract(result, "D14")
    assert result["status"] == "PASS"
    assert result["threshold_status"] == "PASS"
    assert result["interim_threshold_met"] is True
    assert result["final_threshold_met"] is True
    assert "yolo11n_obb_v34.pt" in result["provenance"]


@pytest.mark.week3
def test_D14_mock_report_is_rejected_as_evidence(tmp_path: Path) -> None:
    """is_mock=true metrics must never be laundered into model evidence."""
    report = tmp_path / "mock.md"
    report.write_text(
        "is_mock: true\nOverall mAP@0.5: **88.32%**\n", encoding="utf-8"
    )
    result = harness.consume_evaluation_tables(report)
    _assert_contract(result, "D14")
    assert result["status"] == "BLOCKED"
    assert result["mock_self_check_rejected"] is True
    assert result["real_evaluation"] is False
    assert "overall_mAP50" not in result


@pytest.mark.week3
def test_D14_provenance_is_read_not_invented(tmp_path: Path) -> None:
    """Regression guard: provenance must come from the report, not a constant."""
    report = tmp_path / "no_provenance.md"
    report.write_text(_gate4_report("85.00", provenance=False), encoding="utf-8")
    result = harness.consume_evaluation_tables(report)
    _assert_contract(result, "D14")
    assert result["weights_artifact"] is None
    assert result["is_mock_flag"] is None
    assert result["provenance_stated_in_report"] is False
    assert "not stated" in result["provenance"]


@pytest.mark.week3
def test_D14_missing_ap_table_is_review(tmp_path: Path) -> None:
    """Threshold met but no per-class table is REVIEW, not PASS."""
    report = tmp_path / "no_table.md"
    report.write_text(_gate4_report("85.00", table=False), encoding="utf-8")
    result = harness.consume_evaluation_tables(report)
    _assert_contract(result, "D14")
    assert result["status"] == "REVIEW"
    assert result["render_status"] == "BLOCKED"
    assert result["threshold_status"] == "PASS"


@pytest.mark.week3
def test_D14_malformed_metric_is_fail_not_crash(tmp_path: Path) -> None:
    """A malformed percentage must be rejected instead of raising."""
    report = tmp_path / "broken.md"
    report.write_text("Overall mAP@0.5: **88.3.2%**\n", encoding="utf-8")
    result = harness.consume_evaluation_tables(report)
    _assert_contract(result, "D14")
    assert result["status"] == "FAIL"
    assert result["real_evaluation"] is False


# --------------------------------------------------------------------------- #
# D14 - confusion-matrix rendering
# --------------------------------------------------------------------------- #
@pytest.mark.week3
def test_D14_matrix_missing_logs_is_blocked(isolated: dict[str, Path]) -> None:
    """Missing evaluation logs must block the real render."""
    result = harness.render_confusion_matrix()
    _assert_contract(result, "D14")
    assert result["status"] == "BLOCKED"
    assert result["owner"] == "Abbas"
    assert result["real_evaluation"] is False
    assert "matrix" not in result
    assert "runs/eval/latest.jsonl" in result["missing_inputs"]


@pytest.mark.week3
def test_D14_matrix_fixture_render_is_labelled() -> None:
    """The fixture renderer must produce a correct, clearly-labelled matrix."""
    result = harness.render_confusion_matrix(
        fixture={
            "labels": ["CARDBOARD_PAPER", "METALS"],
            "pairs": [
                ["METALS", "METALS"],
                ["METALS", "CARDBOARD_PAPER"],
                ["CARDBOARD_PAPER", "CARDBOARD_PAPER"],
            ],
        }
    )
    _assert_contract(result, "D14")
    assert result["status"] == "FIXTURE_BASED"
    assert result["real_evaluation"] is False
    assert result["labels"] == ["CARDBOARD_PAPER", "METALS"]
    assert result["matrix"] == [[1, 0], [1, 1]]
    assert result["total"] == 3


@pytest.mark.week3
def test_D14_matrix_from_real_log_is_pass(tmp_path: Path) -> None:
    """A real JSONL evaluation log renders a PASS matrix with a digest."""
    log = tmp_path / "latest.jsonl"
    log.write_text(
        '{"y_true": "METALS", "y_pred": "METALS"}\n'
        '{"y_true": "METALS", "y_pred": "RESIDUE"}\n',
        encoding="utf-8",
    )
    result = harness.render_confusion_matrix(log)
    _assert_contract(result, "D14")
    assert result["status"] == "PASS"
    assert result["real_evaluation"] is True
    assert result["labels"] == ["METALS", "RESIDUE"]
    assert result["matrix"] == [[1, 1], [0, 0]]
    assert result["total"] == 2
    assert result["evaluation_log_sha256"] == hashlib.sha256(
        log.read_bytes()
    ).hexdigest()


@pytest.mark.week3
def test_D14_matrix_invalid_json_line_is_blocked(tmp_path: Path) -> None:
    """A corrupt log line must block with a line number, not raise."""
    log = tmp_path / "bad.jsonl"
    log.write_text("{not json}\n", encoding="utf-8")
    result = harness.render_confusion_matrix(log)
    _assert_contract(result, "D14")
    assert result["status"] == "BLOCKED"
    assert "line 1" in result["reason"]


@pytest.mark.week3
def test_D14_matrix_empty_log_is_no_data(tmp_path: Path) -> None:
    """An empty evaluation log is NO_DATA, never an empty PASS matrix."""
    log = tmp_path / "empty.jsonl"
    log.write_text("", encoding="utf-8")
    result = harness.render_confusion_matrix(log)
    _assert_contract(result, "D14")
    assert result["status"] == "NO_DATA"
    assert result["real_evaluation"] is False


# --------------------------------------------------------------------------- #
# K.4 - active-learning staging
# --------------------------------------------------------------------------- #
@pytest.mark.week3
def test_K4_no_detections_is_blocked_and_creates_nothing(
    isolated: dict[str, Path],
) -> None:
    """With no detections, staging must block and must not create a directory."""
    real_al = PROJECT_ROOT / "data" / "active_learning"
    before = real_al.exists()
    result = harness.stage_uncertain_detections()
    _assert_contract(result, "K.4")
    assert result["status"] == "BLOCKED"
    assert result["owner"] == "Abbas"
    assert result["staged_count"] == 0
    assert result["dir_created"] is False
    assert result["real_accumulation"] is False
    assert real_al.exists() == before


@pytest.mark.week3
def test_K4_fixture_staging_writes_only_under_tmp_path(tmp_path: Path) -> None:
    """Fixture staging must write only under tmp_path and stage uncertain only."""
    real_al = PROJECT_ROOT / "data" / "active_learning"
    before = real_al.exists()
    output_dir = tmp_path / "candidates"
    detections = [
        {"frame": 1, "label": "METALS", "confidence": 0.20},
        {"frame": 2, "label": "METALS", "confidence": 0.90},
        {"frame": 3, "label": "RESIDUE", "confidence": 0.34},
    ]
    result = harness.stage_uncertain_detections(
        detections=detections,
        output_dir=output_dir,
        confidence_threshold=0.35,
        fixture_label="tmp_path detections",
    )
    _assert_contract(result, "K.4")
    assert result["status"] == "FIXTURE_BASED"
    assert result["provided_count"] == 3
    assert result["staged_count"] == 2
    assert result["real_accumulation"] is False
    written = sorted(output_dir.glob("*.json"))
    assert [path.name for path in written] == [
        "candidate_00000.json",
        "candidate_00002.json",
    ]
    assert json.loads(written[0].read_text(encoding="utf-8"))["frame"] == 1
    assert real_al.exists() == before


@pytest.mark.week3
def test_K4_review_band_is_fixture_not_pass(tmp_path: Path) -> None:
    """The [0.25, 0.55) review band stages 0.4 but stays FIXTURE_BASED."""
    result = harness.stage_uncertain_detections(
        [{"confidence": 0.4}, {"confidence": 0.9}],
        tmp_path / "band",
        min_confidence=0.25,
        confidence_threshold=0.55,
        fixture_label="review-band fixture",
    )
    _assert_contract(result, "K.4")
    assert result["status"] == "FIXTURE_BASED"
    assert result["staged_count"] == 1
    assert result["real_accumulation"] is False


@pytest.mark.week3
def test_K4_nothing_in_band_creates_no_directory(tmp_path: Path) -> None:
    """No qualifying detection means NO_DATA and no empty directory."""
    output_dir = tmp_path / "unused"
    result = harness.stage_uncertain_detections(
        [{"confidence": 0.91}], output_dir
    )
    _assert_contract(result, "K.4")
    assert result["status"] == "NO_DATA"
    assert result["staged_count"] == 0
    assert result["dir_created"] is False
    assert not output_dir.exists()


@pytest.mark.week3
def test_K4_invalid_band_is_fail(tmp_path: Path) -> None:
    """An inverted uncertainty band is a Reza-side configuration defect."""
    result = harness.stage_uncertain_detections(
        [{"confidence": 0.4}],
        tmp_path / "invalid",
        min_confidence=0.8,
        confidence_threshold=0.3,
    )
    _assert_contract(result, "K.4")
    assert result["status"] == "FAIL"
    assert result["owner"] == "Reza"
    assert result["staged_count"] == 0


@pytest.mark.week3
def test_K4_real_source_evidence_is_hashed(tmp_path: Path) -> None:
    """Real accumulation requires an existing, hashed detector output file."""
    source = tmp_path / "detector_output.json"
    detections = [{"frame": 7, "confidence": 0.30}]
    source.write_text(json.dumps(detections), encoding="utf-8")
    result = harness.stage_uncertain_detections(
        detections,
        tmp_path / "real_candidates",
        source_evidence=source,
    )
    _assert_contract(result, "K.4")
    assert result["status"] == "PASS"
    assert result["real_accumulation"] is True
    assert result["source_evidence_sha256"] == hashlib.sha256(
        source.read_bytes()
    ).hexdigest()


@pytest.mark.week3
def test_K4_without_output_dir_refuses_persistent_write() -> None:
    """Detections without an explicit target must not create data/ directories."""
    real_al = PROJECT_ROOT / "data" / "active_learning"
    before = real_al.exists()
    result = harness.stage_uncertain_detections([{"confidence": 0.1}])
    _assert_contract(result, "K.4")
    assert result["status"] == "BLOCKED"
    assert result["owner"] == "Reza"
    assert result["dir_created"] is False
    assert real_al.exists() == before


# --------------------------------------------------------------------------- #
# D15 - aggregation, CLI contract and Week-2 isolation
# --------------------------------------------------------------------------- #
@pytest.mark.week3
def test_D15_public_contract_is_serialisable(isolated: dict[str, Path]) -> None:
    """Every public entry point honours the result contract."""
    results = [
        harness.verify_split_manifest(),
        harness.consume_split_leakage_audit(),
        harness.consume_class_map(),
        harness.profile_inference(),
        harness.consume_evaluation_tables(),
        harness.render_confusion_matrix(),
        harness.stage_uncertain_detections(),
        harness.run_all(),
    ]
    for result in results:
        _assert_contract(result, result["task"])


@pytest.mark.week3
def test_D15_aggregate_counts_match_results(isolated: dict[str, Path]) -> None:
    """The aggregate must be recomputable from its own per-task results."""
    aggregate = harness.run_all()
    _assert_contract(aggregate, "D15")
    results = aggregate["results"]
    assert len(results) == 6
    assert aggregate["blocked_count"] == sum(
        1 for r in results.values() if r["status"] in {"BLOCKED", "NO_DATA"}
    )
    assert aggregate["pass_count"] == sum(
        1 for r in results.values() if r["status"] == "PASS"
    )
    assert aggregate["reza_failed_count"] == sum(
        1 for r in results.values() if r["status"] == "FAIL" and r["owner"] == "Reza"
    )
    assert aggregate["status"] == "BLOCKED"
    assert aggregate["gate3_green"] is False


@pytest.mark.week3
def test_D15_abbas_failure_is_review_not_reza_fail(
    isolated: dict[str, Path],
) -> None:
    """An Abbas-owned FAIL must never be reported as a Reza logic failure."""
    (isolated["integration"] / "split_leakage_report.json").write_text(
        json.dumps(
            _audit_payload(zero_cross_split_leakage=False, dhash_overlap_count=2)
        ),
        encoding="utf-8",
    )
    aggregate = harness.run_all()
    _assert_contract(aggregate, "D15")
    assert aggregate["abbas_failed_count"] >= 1
    assert aggregate["reza_failed_count"] == 0
    assert aggregate["status"] == "REVIEW"
    assert "D11_abbas_audit" in aggregate["abbas_failed_tasks"]


@pytest.mark.week3
def test_D15_reza_failure_makes_aggregate_fail(isolated: dict[str, Path]) -> None:
    """A genuine Reza-side reconciliation defect must turn the aggregate FAIL."""
    integration = isolated["integration"]
    (integration / "class_stream_alias.json").write_text(
        json.dumps(_authoritative_alias_payload()), encoding="utf-8"
    )
    (integration / "class_map.json").write_text(
        json.dumps(_class_map_payload(extra=["Unmapped ghost class"])),
        encoding="utf-8",
    )
    aggregate = harness.run_all()
    _assert_contract(aggregate, "D15")
    assert aggregate["reza_failed_count"] >= 1
    assert aggregate["status"] == "FAIL"
    assert "D03_class_map" in aggregate["reza_failed_tasks"]
    assert aggregate["gate3_green"] is False


@pytest.mark.week3
def test_D15_cli_exit_code_contract() -> None:
    """CLI exit 1 only for a Reza-owned FAIL; BLOCKED/REVIEW must exit 0."""
    completed = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "tools" / "week3_harnesses.py"), "all"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert completed.returncode in (0, 1), completed.stderr
    payload = json.loads(completed.stdout)
    _assert_contract(payload, "D15")
    expected = 1 if payload["status"] == "FAIL" and payload["owner"] == "Reza" else 0
    assert completed.returncode == expected, completed.stdout


@pytest.mark.week3
def test_D15_week2_regression_remains_isolated() -> None:
    """The Week 2 gate expression must still collect exactly 25 nodes."""
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-m",
            "gate or week2",
            "--collect-only",
            "-q",
            "--no-header",
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert completed.returncode == 0, completed.stderr
    assert "week03" not in completed.stdout
    assert _count_collected_nodes(completed.stdout) == WEEK2_EXPECTED_NODE_COUNT, (
        completed.stdout
    )