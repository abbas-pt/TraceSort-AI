"""D22 Config validation script — schema validator for config.yaml.

Reads ``config.yaml``, parses it with PyYAML, validates the schema against
``CalibrationArtifact.from_dict()``, and checks the homography acceptance
criteria (mean reprojection error < 1.0 mm, max <= 2.0 mm). Exits with code 0
on zero parsing errors; non-zero otherwise.
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

# Ensure the project root is importable when run as a standalone script.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from simulation.rgbd_calibration import CalibrationArtifact  # noqa: E402

CONFIG_PATH: Path = Path("config.yaml")

# Gate 5 / Appendix I.1 homography acceptance thresholds (mm).
HOMOGRAPHY_MEAN_LIMIT_MM: float = 1.0
HOMOGRAPHY_MAX_LIMIT_MM: float = 2.0


def validate_config_yaml(path: Path = CONFIG_PATH) -> dict:
    """Validate ``config.yaml`` and return the parsed artifact dict.

    Raises:
        FileNotFoundError: If the config file does not exist.
        ValueError: If the YAML cannot be parsed or the schema is invalid.
    """
    if not path.exists():
        raise FileNotFoundError(f"config file not found: {path}")

    text = path.read_text(encoding="utf-8")
    parsed = yaml.safe_load(text)

    if not isinstance(parsed, dict):
        raise ValueError("config.yaml must parse to a YAML mapping")

    # Full schema validation via CalibrationArtifact.from_dict.
    artifact = CalibrationArtifact.from_dict(parsed)

    # Gate 5 homography acceptance criteria (Appendix I.1).
    audit = artifact.audit
    if not audit.accepted:
        raise ValueError(f"homography not accepted: {audit.reason}")
    if audit.mean_error_mm >= HOMOGRAPHY_MEAN_LIMIT_MM:
        raise ValueError(
            f"mean reprojection error {audit.mean_error_mm:.4f} mm "
            f">= {HOMOGRAPHY_MEAN_LIMIT_MM:.1f} mm limit"
        )
    if audit.max_error_mm > HOMOGRAPHY_MAX_LIMIT_MM:
        raise ValueError(
            f"max reprojection error {audit.max_error_mm:.4f} mm "
            f"> {HOMOGRAPHY_MAX_LIMIT_MM:.1f} mm limit"
        )

    return artifact.to_dict()


def main() -> int:
    """CLI entry point: validate config.yaml and print a summary."""
    try:
        result = validate_config_yaml()
    except (FileNotFoundError, ValueError) as exc:
        print(f"FAIL: {exc}")
        return 1

    reprojection = result["reprojection"]
    plane = result["plane"]
    camera = result["camera"]
    print("PASS: config.yaml validated with zero parsing errors")
    print(f"  schema_version: {result['schema_version']}")
    print(f"  calibration_id: {result['calibration_id']}")
    print(
        f"  camera: {camera['width']}x{camera['height']}, fx={camera['fx']}, fy={camera['fy']}"
    )
    print(f"  belt_corners: {len(result['belt_corners'])} corners")
    print(
        f"  plane: normal=({plane['a']:.6f}, {plane['b']:.6f}, {plane['c']:.6f}), "
        f"d={plane['d']:.6f}, confidence={plane['confidence']:.4f}"
    )
    print(
        f"  homography mean: {reprojection['mean_error_mm']:.4f} mm "
        f"(limit < {HOMOGRAPHY_MEAN_LIMIT_MM:.1f} mm)"
    )
    print(
        f"  homography max: {reprojection['max_error_mm']:.4f} mm "
        f"(limit <= {HOMOGRAPHY_MAX_LIMIT_MM:.1f} mm)"
    )
    print(f"  accepted: {reprojection['accepted']}")
    print(f"  correspondences: {reprojection.get('correspondence_count', 'N/A')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
