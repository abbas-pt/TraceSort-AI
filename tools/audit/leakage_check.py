#!/usr/bin/env python3
"""
D01 Leakage Check Tool

Performs SHA-256 exact-duplicate scan of dataset images.
Reports status, files hashed, and any missing-input errors.
Never claims "zero leakage" — that requires D11 perceptual hashing.
"""

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

# Module-level constants
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".webp"}


def find_image_files(data_root: Path) -> list[Path]:
    """Find all image files under the data root (case-insensitive, no duplicates)."""
    images = []
    for path in data_root.rglob("*"):
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS:
            images.append(path)
    return sorted(images)


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hash of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    project_root = Path(__file__).resolve().parents[2]
    data_yaml = project_root / "dashboard" / "src" / "data.yaml"
    images_train = project_root / "dashboard" / "images" / "train"
    images_val = project_root / "dashboard" / "images" / "val"
    images_test = project_root / "dashboard" / "images" / "test"

    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "tool": "leakage_check",
        "version": "1.0",
        "status": "NO_DATA",
        "files_hashed": 0,
        "duplicates_found": 0,
        "duplicate_groups": [],
        "missing_inputs": [],
        "errors": [],
    }

    # Check required inputs
    if not data_yaml.exists():
        report["missing_inputs"].append(
            f"data.yaml not found at {data_yaml.relative_to(project_root)}"
        )
    if not images_train.exists():
        report["missing_inputs"].append(
            f"images/train not found at {images_train.relative_to(project_root)}"
        )
    if not images_val.exists():
        report["missing_inputs"].append(
            f"images/val not found at {images_val.relative_to(project_root)}"
        )
    if not images_test.exists():
        report["missing_inputs"].append(
            f"images/test not found at {images_test.relative_to(project_root)}"
        )

    # If any required input missing, status remains NO_DATA
    if report["missing_inputs"]:
        report["errors"].append(
            "Dataset absent \u2014 cannot perform leakage check. "
            "D01 marked BLOCKED; D11 (perceptual hashing) required "
            "for zero-leakage certificate."
        )

        # Write report
        out_dir = project_root / "reports" / "week1"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / "D01_leakage_report.json"
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)

        print(f"Report written to {out_file}")
        print(json.dumps(report, indent=2))
        return 0  # Not an error — expected in greenfield

    # If all inputs present, perform SHA-256 scan
    all_images = []
    for img_dir in [images_train, images_val, images_test]:
        all_images.extend(find_image_files(img_dir))

    report["files_hashed"] = len(all_images)

    # Compute hashes
    hash_to_paths: dict[str, list[Path]] = {}
    for img_path in all_images:
        try:
            h = sha256_file(img_path)
            hash_to_paths.setdefault(h, []).append(img_path)
        except OSError as e:
            report["errors"].append(f"Failed to hash {img_path}: {e}")

    # Find duplicates
    duplicates = {h: paths for h, paths in hash_to_paths.items() if len(paths) > 1}
    report["duplicates_found"] = sum(len(paths) - 1 for paths in duplicates.values())
    report["duplicate_groups"] = [
        {"hash": h, "files": [str(p.relative_to(project_root)) for p in paths]}
        for h, paths in duplicates.items()
    ]

    if report["duplicates_found"] > 0:
        report["status"] = "LEAKAGE_DETECTED"
    else:
        report["status"] = "NO_EXACT_DUPLICATES"
        report["errors"].append(
            "SHA-256 alone does NOT certify zero leakage. "
            "D11 (dual SHA-256 + perceptual hashing) required "
            "for zero-leakage certificate."
        )

    # Write report
    out_dir = project_root / "reports" / "week1"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "D01_leakage_report.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    print(f"Report written to {out_file}")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
