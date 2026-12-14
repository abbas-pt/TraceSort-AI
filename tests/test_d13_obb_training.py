"""Portable unit tests for D13 training, dry-run markers, and export."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from simulation.train_obb import (
    enforce_d_drive_path,
    export_production_weights,
    train_obb,
)


DATA_ROOT = Path(os.environ.get("TRACESORT_DATA_ROOT", r"D:\TraceSort-Data"))


def test_enforce_d_drive_path(tmp_path: Path) -> None:
    if os.name == "nt":
        valid_path = Path(r"D:\TraceSort-Data\runs\test")
        assert enforce_d_drive_path(valid_path, "test") == valid_path.resolve()
        with pytest.raises(ValueError, match="Strict D: drive isolation violated"):
            enforce_d_drive_path(Path(r"C:\Windows\System32"), "invalid")
    else:
        assert enforce_d_drive_path(tmp_path, "test") == tmp_path.resolve()


def test_real_data_yaml_if_the_optional_dataset_is_present() -> None:
    yaml_path = DATA_ROOT / "datasets/taco_v34/obb/data.yaml"
    if not yaml_path.is_file():
        pytest.skip(f"optional D13 dataset is not present at {yaml_path}")
    content = yaml_path.read_text(encoding="utf-8")
    assert "nc: 5" in content
    assert "residue_debris" in content
    assert "rigid_plastics" in content


def test_train_obb_dry_run_returns_explicit_mock_markers(tmp_path: Path) -> None:
    metrics = train_obb(
        data=tmp_path / "missing-data.yaml",
        model="yolo11n-obb.pt",
        epochs=1,
        imgsz=320,
        batch=2,
        device="cpu",
        project=tmp_path / "runs",
        name="smoke_test",
        dry_run=True,
    )

    assert metrics["status"] == "dry_run"
    assert metrics["dry_run"] is True
    assert metrics["mock"] is True
    assert metrics["mAP50"] is None
    assert metrics["mAP50_95"] is None
    assert metrics["per_class_ap50"] is None
    assert metrics["weights"] is None
    # Dry-run must not create fake metrics files or dummy weight files.
    assert not (tmp_path / "runs").exists()


def test_export_production_weights_copies_real_weights_only(tmp_path: Path) -> None:
    source_weights = tmp_path / "best.pt"
    source_weights.write_bytes(b"REAL_BEST_WEIGHTS")
    export_dir = tmp_path / "export"
    exported = export_production_weights(
        source_weights, export_dir, strict_drive=False
    )
    assert exported.is_file()
    assert exported.read_bytes() == b"REAL_BEST_WEIGHTS"

    with pytest.raises(FileNotFoundError, match="Source weights not found"):
        export_production_weights(
            tmp_path / "missing.pt", tmp_path / "export_missing", strict_drive=False
        )
    assert not (tmp_path / "export_missing" / "best.pt").exists()
