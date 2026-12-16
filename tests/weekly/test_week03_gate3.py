"""Gate 3 acceptance tests (D11-D15, K.4), Reza workstream.

Week 3 tests are marked ``week3`` only. Missing Abbas-owned inputs must assert
``BLOCKED`` / ``NO_DATA``, never PASS and never an exception. Synthetic inputs
must be reported as ``FIXTURE_BASED``. A skip is not a pass.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tools.week3_harnesses import (
    profile_inference,
    render_confusion_matrix,
    run_all,
    stage_uncertain_detections,
    verify_split_manifest,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ALLOWED_STATUSES = {"PASS", "FAIL", "BLOCKED", "NO_DATA", "FIXTURE_BASED", "REVIEW"}
REQUIRED_KEYS = {"task", "status", "reason", "owner", "evidence"}


def _write_image(path: Path, payload: bytes) -> Path:
    """Write a tiny byte payload standing in for a dataset image."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


@pytest.mark.week3
def test_D11_split_manifest_missing_inputs_blocked() -> None:
    """A missing Abbas split manifest must report BLOCKED, not PASS."""
    result = verify_split_manifest(PROJECT_ROOT / "data" / "splits" / "manifest.json")

    assert result["status"] == "BLOCKED"
    assert result["owner"] == "Abbas"
    assert result["certificate_issued"] is False
    assert result["sha256_only_sufficient"] is False
    assert result["missing_inputs"]


@pytest.mark.week3
def test_D11_split_manifest_sha256_fixture_behavior(tmp_path: Path) -> None:
    """SHA-256 cross-split detection must be real and never certify a fixture."""
    clean_root = tmp_path / "clean"
    _write_image(clean_root / "a.png", b"scene-one")
    _write_image(clean_root / "b.png", b"scene-two")
    clean_manifest = tmp_path / "clean.json"
    clean_manifest.write_text(
        json.dumps(
            {
                "splits": {
                    "train": ["a.png"],
                    "val": ["b.png"],
                    "test": [],
                }
            }
        ),
        encoding="utf-8",
    )

    clean = verify_split_manifest(
        clean_manifest,
        image_root=clean_root,
        check_perceptual=False,
        fixture_label="clean tmp_path fixture",
    )
    assert clean["status"] == "FIXTURE_BASED"
    assert clean["exact_duplicates"] == []
    assert clean["certificate_issued"] is False
    assert clean["files_present"] == 2

    leak_root = tmp_path / "leak"
    _write_image(leak_root / "a.png", b"same-bytes")
    _write_image(leak_root / "copy.png", b"same-bytes")
    leak_manifest = tmp_path / "leak.json"
    leak_manifest.write_text(
        json.dumps(
            {"splits": {"train": ["a.png"], "val": ["copy.png"], "test": []}}
        ),
        encoding="utf-8",
    )

    leaky = verify_split_manifest(
        leak_manifest,
        image_root=leak_root,
        check_perceptual=False,
        fixture_label="duplicate tmp_path fixture",
    )
    assert leaky["status"] == "FIXTURE_BASED"
    assert len(leaky["exact_duplicates"]) == 1
    assert leaky["exact_duplicates"][0]["members"] == ["train:a.png", "val:copy.png"]
    assert leaky["certificate_issued"] is False


@pytest.mark.week3
def test_D12_week3_harness_public_contract() -> None:
    """Every public result must carry the honest contract and stay serialisable."""
    results: list[dict[str, Any]] = [
        verify_split_manifest(PROJECT_ROOT / "data" / "splits" / "manifest.json"),
        profile_inference(),
        render_confusion_matrix(),
        stage_uncertain_detections(),
        run_all(),
    ]

    for result in results:
        assert REQUIRED_KEYS <= set(result)
        assert result["status"] in ALLOWED_STATUSES
        assert isinstance(result["reason"], str) and result["reason"]
        assert result["owner"] in {"Reza", "Abbas"}
        assert isinstance(result["evidence"], list)
        json.dumps(result)


@pytest.mark.week3
def test_D13_cpu_inference_missing_model_blocked() -> None:
    """A missing model artifact must block the latency report, not fake it."""
    result = profile_inference(PROJECT_ROOT / "models" / "perception.onnx")

    assert result["status"] == "BLOCKED"
    assert result["owner"] == "Abbas"
    assert result["real_latency"] is False
    assert "latency" not in result
    assert result["missing_inputs"] == ["models/perception.onnx"]


@pytest.mark.week3
def test_D13_cpu_inference_fixture_callable_behavior() -> None:
    """A synthetic callable must be measured but labelled FIXTURE_BASED."""
    counter = {"calls": 0}

    def fake_forward() -> int:
        counter["calls"] += 1
        return counter["calls"]

    result = profile_inference(
        callable_fn=fake_forward,
        warmup=2,
        iterations=5,
        fixture_label="tmp_path fake_forward",
    )

    assert result["status"] == "FIXTURE_BASED"
    assert result["fixture_based"] is True
    assert result["real_latency"] is False
    assert result["iterations"] == 5
    assert counter["calls"] == 2 + 5
    assert result["latency"]["min_ms"] >= 0.0
    assert result["latency"]["max_ms"] >= result["latency"]["min_ms"]
    assert "IPC" in result["measurement_boundary"]


@pytest.mark.week3
def test_D14_confusion_matrix_missing_evaluation_logs_blocked() -> None:
    """Missing evaluation logs must block the real render."""
    result = render_confusion_matrix(PROJECT_ROOT / "runs" / "eval" / "latest.jsonl")

    assert result["status"] == "BLOCKED"
    assert result["owner"] == "Abbas"
    assert result["real_evaluation"] is False
    assert "matrix" not in result
    assert "runs/eval/latest.jsonl" in result["missing_inputs"]


@pytest.mark.week3
def test_D14_confusion_matrix_fixture_render_behavior() -> None:
    """The fixture renderer must produce a correct, clearly-labelled matrix."""
    result = render_confusion_matrix(
        fixture={
            "labels": ["CARDBOARD_PAPER", "METALS"],
            "pairs": [
                ["METALS", "METALS"],
                ["METALS", "CARDBOARD_PAPER"],
                ["CARDBOARD_PAPER", "CARDBOARD_PAPER"],
            ],
        }
    )

    assert result["status"] == "FIXTURE_BASED"
    assert result["real_evaluation"] is False
    assert result["labels"] == ["CARDBOARD_PAPER", "METALS"]
    assert result["matrix"] == [[1, 0], [1, 1]]
    assert result["total"] == 3


@pytest.mark.week3
def test_K4_active_learning_no_real_detections_blocked() -> None:
    """With no detections, staging must block and must not create the directory."""
    target = PROJECT_ROOT / "data" / "active_learning"

    result = stage_uncertain_detections()

    assert result["status"] == "BLOCKED"
    assert result["owner"] == "Abbas"
    assert result["staged_count"] == 0
    assert result["dir_created"] is False
    assert result["real_accumulation"] is False
    assert not target.exists()


@pytest.mark.week3
def test_K4_active_learning_fixture_staging_tmp_path(tmp_path: Path) -> None:
    """Fixture staging must write only under tmp_path and stage uncertain only."""
    output_dir = tmp_path / "candidates"
    detections = [
        {"frame": 1, "label": "METALS", "confidence": 0.20},
        {"frame": 2, "label": "METALS", "confidence": 0.90},
        {"frame": 3, "label": "RESIDUE", "confidence": 0.34},
    ]

    result = stage_uncertain_detections(
        detections=detections,
        output_dir=output_dir,
        confidence_threshold=0.35,
        fixture_label="tmp_path detections",
    )

    assert result["status"] == "FIXTURE_BASED"
    assert result["provided_count"] == 3
    assert result["staged_count"] == 2
    assert result["real_accumulation"] is False
    written = sorted(output_dir.glob("*.json"))
    assert [path.name for path in written] == [
        "candidate_00000.json",
        "candidate_00002.json",
    ]
    payload = json.loads(written[0].read_text(encoding="utf-8"))
    assert payload["frame"] == 1
    assert not (PROJECT_ROOT / "data" / "active_learning").exists()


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
    counts = [
        int(match.group(1))
        for match in re.finditer(r":\s*(\d+)\s*$", completed.stdout, re.MULTILINE)
    ]
    assert counts, completed.stdout
    assert sum(counts) == 25
    assert "week03" not in completed.stdout
