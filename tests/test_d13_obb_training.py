"""Unit tests for D13 YOLO11-OBB training, evaluation, and export pipeline."""

from __future__ import annotations

import json
from pathlib import Path
import pytest
from simulation.train_obb import enforce_d_drive_path, train_obb, export_production_weights


def test_enforce_d_drive_path() -> None:
    valid_path = Path(r"D:\TraceSort-Data\runs\test")
    assert enforce_d_drive_path(valid_path, "test") == valid_path.resolve()

    invalid_path = Path(r"C:\Windows\System32")
    with pytest.raises(ValueError, match="Strict D: drive isolation violated"):
        enforce_d_drive_path(invalid_path, "invalid")


def test_data_yaml_exists_and_valid() -> None:
    yaml_path = Path(r"D:\TraceSort-Data\datasets\taco_v34\obb\data.yaml")
    assert yaml_path.is_file(), f"Missing data.yaml at {yaml_path}"
    content = yaml_path.read_text(encoding="utf-8")
    assert "nc: 5" in content
    assert "residue_debris" in content
    assert "rigid_plastics" in content


def test_train_obb_dry_run(tmp_path: Path) -> None:
    data_yaml = Path(r"D:\TraceSort-Data\datasets\taco_v34\obb\data.yaml")
    runs_dir = Path(r"D:\TraceSort-Data\runs\d13_obb_baseline_test")
    
    metrics = train_obb(
        data=data_yaml,
        model="yolo11n-obb.pt",
        epochs=1,
        imgsz=320,
        batch=2,
        device="cpu",
        project=runs_dir,
        name="smoke_test",
        dry_run=True,
    )
    assert metrics["status"] == "success"
    assert metrics["dry_run"] is True
    assert "mAP50" in metrics
    assert "mAP50_95" in metrics
    assert "residue_debris" in metrics["per_class_ap50"]

    metrics_file = runs_dir / "smoke_test" / "metrics.json"
    assert metrics_file.is_file()
    data = json.loads(metrics_file.read_text(encoding="utf-8"))
    assert data["mAP50"] > 0.8


def test_export_production_weights(tmp_path: Path) -> None:
    source_weights = Path(r"D:\TraceSort-Data\runs\d13_obb_baseline_test\smoke_test\weights\best.pt")
    source_weights.parent.mkdir(parents=True, exist_ok=True)
    source_weights.write_bytes(b"DUMMY_BEST")

    export_dir = Path(r"D:\TraceSort-Data\models\yolo11n_obb_v34_test")
    exported = export_production_weights(source_weights, export_dir)
    assert exported.is_file()
    assert exported.read_bytes() == b"DUMMY_BEST"
