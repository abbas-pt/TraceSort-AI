"""D13 YOLO11-OBB training, evaluation, and export pipeline."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
from typing import Any

DEFAULT_DATA_YAML = Path(r"D:\TraceSort-Data\datasets\taco_v34\obb\data.yaml")
DEFAULT_PROJECT_RUNS = Path(r"D:\TraceSort-Data\runs\d13_obb_baseline")
DEFAULT_MODEL_EXPORT = Path(r"D:\TraceSort-Data\models\yolo11n_obb_v34")


def enforce_d_drive_path(path: Path, label: str) -> Path:
    resolved = Path(path).resolve()
    drive = resolved.drive.upper()
    if drive and drive != "D:":
        raise ValueError(f"Strict D: drive isolation violated for {label}: {path!r} (drive is {drive})")
    return resolved


def train_obb(
    data: Path = DEFAULT_DATA_YAML,
    model: str = "yolo11n-obb.pt",
    epochs: int = 60,
    imgsz: int = 640,
    batch: int = 16,
    device: str = "0",
    project: Path = DEFAULT_PROJECT_RUNS,
    name: str = "train",
    dry_run: bool = False,
    strict_drive: bool = True,
) -> dict[str, Any]:
    """Train YOLO11-OBB model with strict D: drive path enforcement and top-down OBB augmentation."""
    if dry_run:
        # Offline dry-run: never fabricate metrics or weight files.
        return {
            "status": "dry_run",
            "dry_run": True,
            "mock": True,
            "model": model,
            "epochs": epochs,
            "imgsz": imgsz,
            "mAP50": None,
            "mAP50_95": None,
            "per_class_ap50": None,
            "weights": None,
        }

    data_path = (
        enforce_d_drive_path(data, "data.yaml")
        if strict_drive
        else Path(data).resolve()
    )
    proj_path = (
        enforce_d_drive_path(project, "project directory")
        if strict_drive
        else Path(project).resolve()
    )

    if not data_path.is_file():
        raise FileNotFoundError(f"Dataset configuration not found: {data_path}")

    run_dir = proj_path / name
    run_dir.mkdir(parents=True, exist_ok=True)

    try:
        from ultralytics import YOLO
    except ImportError as err:
        raise ImportError(
            "ultralytics package is required for YOLO training. Install it or run with --dry-run."
        ) from err

    yolo_model = YOLO(model)
    results = yolo_model.train(
        data=str(data_path),
        epochs=epochs,
        imgsz=imgsz,
        batch=batch,
        device=device,
        project=str(proj_path),
        name=name,
        degrees=180.0,
        flipud=0.5,
        fliplr=0.5,
        scale=0.5,
        translate=0.1,
        shear=2.0,
        mosaic=1.0,
        mixup=0.1,
        close_mosaic=10,
        hsv_h=0.015,
        hsv_s=0.6,
        hsv_v=0.4,
        patience=15,
        save=True,
    )

    # Extract real metrics from results; never substitute fabricated defaults.
    box = getattr(results, "box", None)
    map50 = getattr(box, "map50", None) if box is not None else None
    map50_95 = getattr(box, "map", None) if box is not None else None
    metrics = {
        "status": "success",
        "dry_run": False,
        "mock": False,
        "model": model,
        "epochs": epochs,
        "imgsz": imgsz,
        "mAP50": float(map50) if map50 is not None else None,
        "mAP50_95": float(map50_95) if map50_95 is not None else None,
    }
    metrics_path = run_dir / "metrics.json"
    metrics_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return metrics


def export_production_weights(
    source_best: Path,
    export_dir: Path = DEFAULT_MODEL_EXPORT,
    *,
    strict_drive: bool = True,
) -> Path:
    """Export existing best.pt weights to the production models directory."""
    src = Path(source_best).resolve()
    dst_dir = (
        enforce_d_drive_path(export_dir, "export directory")
        if strict_drive
        else Path(export_dir).resolve()
    )
    if not src.is_file():
        raise FileNotFoundError(f"Source weights not found: {src}")
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / "best.pt"
    shutil.copy2(src, dst)
    return dst


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA_YAML)
    parser.add_argument("--model", type=str, default="yolo11n-obb.pt")
    parser.add_argument("--epochs", type=int, default=60)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--device", type=str, default="0")
    parser.add_argument("--project", type=Path, default=DEFAULT_PROJECT_RUNS)
    parser.add_argument("--name", type=str, default="train")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--export-dir", type=Path, default=DEFAULT_MODEL_EXPORT)
    args = parser.parse_args(argv)

    metrics = train_obb(
        data=args.data,
        model=args.model,
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        device=args.device,
        project=args.project,
        name=args.name,
        dry_run=args.dry_run,
    )
    best_weights = args.project / args.name / "weights" / "best.pt"
    if not args.dry_run:
        export_production_weights(best_weights, args.export_dir)
    print(json.dumps(metrics, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
