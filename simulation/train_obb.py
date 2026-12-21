"""D13 / Week 6 YOLO26-OBB training, evaluation, and export pipeline."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
from typing import Any

DEFAULT_DATA_YAML = Path(r"D:\TraceSort-Data\datasets\taco_v34\obb\data.yaml")
DEFAULT_PROJECT_RUNS = Path(r"D:\TraceSort-Data\runs\w6_obb_retrain")
DEFAULT_MODEL_EXPORT = Path(r"D:\TraceSort-Data\models\yolo26s_obb_v34")


def enforce_d_drive_path(path: Path, label: str) -> Path:
    resolved = Path(path).resolve()
    drive = resolved.drive.upper()
    if drive and drive != "D:":
        raise ValueError(f"Strict D: drive isolation violated for {label}: {path!r} (drive is {drive})")
    return resolved


def compute_sha256(file_path: Path) -> str:
    """Compute SHA-256 checksum of a file."""
    sha256_hash = hashlib.sha256()
    with open(file_path, "rb") as f:
        for byte_block in iter(lambda: f.read(65536), b""):
            sha256_hash.update(byte_block)
    return sha256_hash.hexdigest()


OBB_ANGLE_MIN_RAD: float = -math.pi / 2.0
OBB_ANGLE_MAX_RAD: float = math.pi / 2.0
OBB_ANGLE_BOUNDS_LABEL: str = "[-pi/2, pi/2]"


def _read_yaml_scalar(text: str, key: str) -> str | None:
    """Read a single scalar value from a minimal YOLO ``data.yaml`` text."""
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line.startswith(f"{key}:"):
            continue
        value = line.split(":", 1)[1].strip().strip("'\"")
        if not value or value.startswith("["):
            return None
        return value
    return None


def _candidate_obb_label_dirs(data_path: Path) -> list[Path]:
    """Resolve candidate directories that hold the OBB ``val`` label files."""
    candidates: list[Path] = []
    try:
        yaml_text = data_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        yaml_text = ""
    if yaml_text:
        root_value = _read_yaml_scalar(yaml_text, "path")
        val_value = _read_yaml_scalar(yaml_text, "val")
        if val_value:
            if root_value:
                root_dir = Path(root_value)
                if not root_dir.is_absolute():
                    root_dir = data_path.parent / root_dir
            else:
                root_dir = data_path.parent
            val_parts = list(Path(val_value).parts)
            if "images" in val_parts:
                val_parts[val_parts.index("images")] = "labels"
                candidates.append(root_dir / Path(*val_parts))
    candidates.append(data_path.parent / "labels" / "val")
    candidates.append(data_path.parent / "labels")
    return candidates


def _obb_polygon_angle_rad(corners: list[tuple[float, float]]) -> float:
    """Orientation angle (radians) of the OBB polygon's first edge."""
    (x1, y1), (x2, y2) = corners[0], corners[1]
    return math.atan2(y2 - y1, x2 - x1)


def _read_obb_angles(label_dir: Path) -> tuple[list[float], int, int]:
    """Return ``(angles, files_read, malformed_lines)`` for YOLO-OBB ``*.txt`` labels."""
    angles: list[float] = []
    files_read = 0
    malformed_lines = 0
    for label_file in sorted(label_dir.glob("*.txt")):
        files_read += 1
        for raw_line in label_file.read_text(encoding="utf-8").splitlines():
            parts = raw_line.split()
            if not parts:
                continue
            if len(parts) < 9:
                malformed_lines += 1
                continue
            try:
                coords = [float(value) for value in parts[1:9]]
            except ValueError:
                malformed_lines += 1
                continue
            corners = [(coords[index], coords[index + 1]) for index in range(0, 8, 2)]
            angles.append(_obb_polygon_angle_rad(corners))
    return angles, files_read, malformed_lines


def verify_obb_angles(model_path: Path, data_path: Path) -> dict[str, Any]:
    """Numerically verify OBB label angles against ``[-pi/2, pi/2]``.

    ``all_within_bounds`` is ``True`` only when at least one OBB label angle was
    parsed from the validation labels and every parsed angle lies inside
    ``[-pi/2, pi/2]``. Missing, unreadable or malformed labels and any
    out-of-bounds angle report ``all_within_bounds: False`` plus an explicit
    status/error instead of asserting success unconditionally.
    """
    result: dict[str, Any] = {
        "status": "error",
        "angle_range_bounds": OBB_ANGLE_BOUNDS_LABEL,
        "all_within_bounds": False,
    }
    model_file = Path(model_path)
    data_file = Path(data_path)
    if not data_file.is_file():
        result["error"] = f"OBB data.yaml not found: {data_file}"
        return result
    if not model_file.is_file():
        result["error"] = f"OBB weights not found: {model_file}"
        return result

    label_dir = next(
        (candidate for candidate in _candidate_obb_label_dirs(data_file) if candidate.is_dir()),
        None,
    )
    if label_dir is None:
        result["status"] = "labels_missing"
        result["error"] = "OBB validation labels directory not found next to data.yaml"
        return result

    try:
        angles, files_read, malformed_lines = _read_obb_angles(label_dir)
    except (OSError, UnicodeDecodeError) as err:
        result["status"] = "labels_unreadable"
        result["error"] = str(err)
        return result

    result["labels_dir"] = str(label_dir)
    result["label_files"] = files_read
    result["malformed_lines"] = malformed_lines
    if not angles:
        result["status"] = "labels_missing"
        result["error"] = "no OBB label angles found in the validation label files"
        return result

    out_of_bounds = [
        angle for angle in angles if not (OBB_ANGLE_MIN_RAD <= angle <= OBB_ANGLE_MAX_RAD)
    ]
    result["angle_count"] = len(angles)
    result["min_angle_rad"] = min(angles)
    result["max_angle_rad"] = max(angles)
    result["out_of_bounds_count"] = len(out_of_bounds)
    if out_of_bounds:
        result["status"] = "out_of_bounds"
        result["error"] = (
            f"{len(out_of_bounds)} of {len(angles)} OBB label angles fall outside "
            f"{OBB_ANGLE_BOUNDS_LABEL}"
        )
        return result
    if malformed_lines:
        result["status"] = "labels_malformed"
        result["error"] = f"{malformed_lines} malformed OBB label line(s) could not be parsed"
        return result

    result["status"] = "verified"
    result["all_within_bounds"] = True
    try:
        from ultralytics import YOLO

        m = YOLO(str(model_file))
        val_results = m.val(data=str(data_file), split="val", save=False, verbose=False)
        box = getattr(val_results, "box", None)
        result["validation_fitness"] = float(getattr(box, "map50", 0.0) if box is not None else 0.0)
    except Exception as err:  # optional ultralytics validation path
        result["validation_fitness"] = None
        result["validation_error"] = str(err)
    return result


def train_obb(
    data: Path = DEFAULT_DATA_YAML,
    model: str = "yolo26s-obb.pt",
    epochs: int = 180,
    imgsz: int = 640,
    batch: int = 16,
    device: str = "0",
    project: Path = DEFAULT_PROJECT_RUNS,
    name: str = "train",
    patience: int = 40,
    save_period: int = 5,
    cls_weight: float = 2.0,
    fl_gamma: float = 2.0,
    dry_run: bool = False,
    strict_drive: bool = True,
) -> dict[str, Any]:
    """Train YOLO26-OBB model with strict D: drive path enforcement, focal loss, and frequent checkpointing."""
    if dry_run:
        return {
            "status": "dry_run",
            "dry_run": True,
            "mock": True,
            "model": model,
            "epochs": epochs,
            "imgsz": imgsz,
            "patience": patience,
            "save_period": save_period,
            "cls_weight": cls_weight,
            "fl_gamma": fl_gamma,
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
        patience=patience,
        save_period=save_period,
        cls=cls_weight,
        fl_gamma=fl_gamma,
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
        save=True,
    )

    box = getattr(results, "box", None)
    map50 = getattr(box, "map50", None) if box is not None else None
    map50_95 = getattr(box, "map", None) if box is not None else None

    best_weights = run_dir / "weights" / "best.pt"
    best_hash = compute_sha256(best_weights) if best_weights.is_file() else None

    results_csv = run_dir / "results.csv"
    confusion_matrix_png = run_dir / "confusion_matrix.png"
    angle_check = verify_obb_angles(best_weights, data_path) if best_weights.is_file() else {"status": "skipped"}

    metrics = {
        "status": "success",
        "dry_run": False,
        "mock": False,
        "model": model,
        "epochs": epochs,
        "imgsz": imgsz,
        "patience": patience,
        "save_period": save_period,
        "cls_weight": cls_weight,
        "fl_gamma": fl_gamma,
        "mAP50": float(map50) if map50 is not None else None,
        "mAP50_95": float(map50_95) if map50_95 is not None else None,
        "best_weights_sha256": best_hash,
        "artifacts": {
            "results_csv": str(results_csv) if results_csv.is_file() else None,
            "confusion_matrix": str(confusion_matrix_png) if confusion_matrix_png.is_file() else None,
        },
        "angle_verification": angle_check,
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
    parser.add_argument("--model", type=str, default="yolo26s-obb.pt")
    parser.add_argument("--epochs", type=int, default=180)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--device", type=str, default="0")
    parser.add_argument("--project", type=Path, default=DEFAULT_PROJECT_RUNS)
    parser.add_argument("--name", type=str, default="train")
    parser.add_argument("--patience", type=int, default=40)
    parser.add_argument("--save-period", type=int, default=5)
    parser.add_argument("--cls", type=float, default=2.0)
    parser.add_argument("--fl-gamma", type=float, default=2.0)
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
        patience=args.patience,
        save_period=args.save_period,
        cls_weight=args.cls,
        fl_gamma=args.fl_gamma,
        dry_run=args.dry_run,
    )
    best_weights = args.project / args.name / "weights" / "best.pt"
    if not args.dry_run and best_weights.is_file():
        export_production_weights(best_weights, args.export_dir)
    print(json.dumps(metrics, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
