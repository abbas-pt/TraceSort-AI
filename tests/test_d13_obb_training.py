"""Portable unit tests for D13 training, dry-run markers, and export."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from typing import Any

import pytest

import simulation.train_obb as train_obb_module
from simulation.paths import data_root
from simulation.train_obb import (
    build_conveyor_augmentations,
    build_train_kwargs,
    enforce_d_drive_path,
    export_production_weights,
    resolve_resume,
    train_obb,
)


DATA_ROOT = data_root()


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


def test_build_train_kwargs_passes_freeze_and_cls_without_fl_gamma(tmp_path: Path) -> None:
    base: dict[str, Any] = dict(
        data_path=tmp_path / "data.yaml",
        epochs=180,
        imgsz=640,
        batch=16,
        device="0",
        project=tmp_path / "runs",
        name="retrain",
        patience=40,
    )

    kwargs = build_train_kwargs(**base, save_period=5, cls_weight=2.0, freeze=10)

    assert kwargs["cls"] == 2.0
    assert kwargs["freeze"] == 10
    assert kwargs["save_period"] == 5
    assert kwargs["degrees"] == 180.0
    assert kwargs["save"] is True
    assert "fl_gamma" not in kwargs
    assert "resume" not in kwargs

    defaults = build_train_kwargs(**base)
    assert "freeze" not in defaults
    assert defaults["cls"] == 2.0
    assert defaults["save_period"] == 5
    assert "fl_gamma" not in defaults

    resumed = build_train_kwargs(**base, resume=True)
    assert resumed["resume"] is True
    assert "fl_gamma" not in resumed


def test_train_obb_never_passes_fl_gamma_to_the_training_api() -> None:
    source = Path(train_obb_module.__file__).read_text(encoding="utf-8")
    assert "fl_gamma=" not in source


def test_train_obb_dry_run_exposes_freeze_and_cls_without_fl_gamma(tmp_path: Path) -> None:
    metrics = train_obb(
        data=tmp_path / "missing-data.yaml",
        model="yolo26s-obb.pt",
        epochs=1,
        imgsz=320,
        batch=2,
        device="cpu",
        project=tmp_path / "runs",
        name="resume_probe",
        dry_run=True,
        freeze=8,
    )

    assert metrics["status"] == "dry_run"
    assert metrics["model"] == "yolo26s-obb.pt"
    assert metrics["freeze"] == 8
    assert metrics["cls_weight"] == 2.0
    assert metrics["save_period"] == 5
    assert metrics["resume"] is False
    assert "fl_gamma" not in metrics
    assert not (tmp_path / "runs").exists()


def test_resolve_resume_requires_an_existing_last_checkpoint(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"

    assert resolve_resume(None, run_dir) is False
    assert resolve_resume(False, run_dir) is False
    with pytest.raises(FileNotFoundError, match="Cannot resume"):
        resolve_resume(True, run_dir)

    weights = run_dir / "weights"
    weights.mkdir(parents=True)
    (weights / "last.pt").write_bytes(b"LAST_CHECKPOINT")

    assert resolve_resume(None, run_dir) is True
    assert resolve_resume(True, run_dir) is True
    assert resolve_resume(False, run_dir) is False


def test_conveyor_augmentation_hook_is_optional_and_never_breaks_local_tests() -> None:
    pipeline = build_conveyor_augmentations()

    if (
        importlib.util.find_spec("albumentations") is None
        or importlib.util.find_spec("cv2") is None
    ):
        assert pipeline is None
        return

    assert pipeline is not None
    assert callable(pipeline)
    assert len(list(getattr(pipeline, "transforms"))) == 3

