"""D14 YOLO11-OBB Inference Engine, Grasp Angle Extraction & Safety Routing."""

from __future__ import annotations

import argparse
import json
import math
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from collections.abc import Iterable
import numpy as np

from simulation.contracts import PickAndPlaceCommand
from simulation.obb_converter import OBB_STREAM_NAMES
from simulation.paths import data_path, data_root
from simulation.train_obb import enforce_d_drive_path

# ──────────────────────────────────────────────────────────────────────────────
# Constants
# ──────────────────────────────────────────────────────────────────────────────

SAFETY_CONF_THRESHOLD = 0.55
DEFAULT_WEIGHTS = data_path("models", "yolo11n_obb_v34", "best.pt")
# Retained for backward compatibility; never used as a silent fallback (T-5).
FALLBACK_WEIGHTS = "yolo11n-obb.pt"
DEFAULT_OUTPUT_ROOT = data_path("runs", "d14_obb_inference")

# Stream ID → name mapping (0..4)
STREAM_NAMES: dict[int, str] = {int(k): v for k, v in OBB_STREAM_NAMES.items()}


# ──────────────────────────────────────────────────────────────────────────────
# Data Structures
# ──────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class DetectionRecord:
    """Standardized OBB detection record compatible with contracts.py v3.1."""
    stream_id: int                    # 0..4
    stream_name: str                  # "residue_debris", "rigid_plastics", ...
    confidence: float                 # 0.0..1.0
    center_px: tuple[float, float]    # (cx, cy) in pixels
    center_norm: tuple[float, float]  # (cx, cy) normalized 0..1
    corners_norm: tuple[float, ...]   # 8 normalized coords (x1,y1,x2,y2,x3,y3,x4,y4)
    grasp_angle_rad: float            # [-pi/2, pi/2]
    grasp_angle_deg: float            # [-90, 90]
    is_hazard: bool                   # True if stream_id==0 or confidence<0.55
    target_bin: int                   # 0 for hazard, 1..4 for sort bins
    obb_theta_rad: float              # alias for grasp_angle_rad (contracts.py field)
    is_mock: bool = False             # True only for deterministic mock detections

    def to_pick_command(
        self,
        command_id: str,
        track_id: int,
        trigger_timestamp_ms: int,
        ttg_ms: float,
        grasp_position_mm: tuple[float, float, float],
        grasp_normal: tuple[float, float, float],
        grasp_score: float = 1.0,
        contact_coverage: float = 1.0,
        surface_flatness: float = 1.0,
        edge_distance_mm: float = 0.0,
        depth_confidence: float = 1.0,
    ) -> PickAndPlaceCommand:
        """Convert to PickAndPlaceCommand (schema v3.1) for robot daemon."""
        if self.is_hazard:
            raise ValueError("Cannot create pick command for hazardous detection")
        from simulation.contracts import Point3, GraspNormal
        return PickAndPlaceCommand(
            command_id=command_id,
            track_id=track_id,
            target_bin=self.target_bin,
            operational_stream=self.stream_name,
            grasp_position_mm=Point3(*grasp_position_mm),
            grasp_normal=GraspNormal(*grasp_normal),
            obb_theta_rad=self.obb_theta_rad,
            grasp_score=grasp_score,
            contact_coverage=contact_coverage,
            surface_flatness=surface_flatness,
            edge_distance_mm=edge_distance_mm,
            depth_confidence=depth_confidence,
            trigger_timestamp_ms=trigger_timestamp_ms,
            ttg_ms=ttg_ms,
            confidence=self.confidence,
        )


# ──────────────────────────────────────────────────────────────────────────────
# Geometry Utilities
# ──────────────────────────────────────────────────────────────────────────────

def grasp_angle_from_corners(corners_norm: tuple[float, ...]) -> tuple[float, float]:
    """Extract grasp angle from 4-corner normalized OBB coordinates."""
    if len(corners_norm) != 8:
        raise ValueError(f"Expected 8 corner coordinates, got {len(corners_norm)}")

    pts = np.array(corners_norm, dtype=np.float64).reshape(4, 2)

    # Center
    cx = float(pts[:, 0].mean())
    cy = float(pts[:, 1].mean())

    # Edge vectors (clockwise order from obb_converter)
    e1 = pts[1] - pts[0]  # edge 0→1
    e2 = pts[2] - pts[1]  # edge 1→2

    # Select longer edge as principal axis (major side of OBB)
    len1 = float(np.hypot(e1[0], e1[1]))
    len2 = float(np.hypot(e2[0], e2[1]))

    if len1 >= len2:
        principal = e1
    else:
        principal = e2

    # Angle in [-pi, pi]
    theta = math.atan2(principal[1], principal[0])

    # Normalize to gripper symmetry [-pi/2, pi/2]
    # Parallel-jaw gripper has 180° rotational symmetry
    while theta > math.pi / 2:
        theta -= math.pi
    while theta < -math.pi / 2:
        theta += math.pi

    return theta, math.degrees(theta)


def center_from_corners(corners_norm: tuple[float, ...]) -> tuple[float, float]:
    """Compute center (cx, cy) from 4-corner normalized coordinates."""
    pts = np.array(corners_norm, dtype=np.float64).reshape(4, 2)
    return float(pts[:, 0].mean()), float(pts[:, 1].mean())


# ──────────────────────────────────────────────────────────────────────────────
# Mock Predictor (deterministic, no Ultralytics dependency)
# ──────────────────────────────────────────────────────────────────────────────

def _mock_detections(source: str, conf: float, iou: float) -> list[DetectionRecord]:
    """Generate deterministic synthetic detections for offline/CI testing."""
    seed = hash(source) % 2**32
    rng = np.random.default_rng(seed)

    detections = []

    # Detection 1: residue_debris (stream_id=0) → hazard
    corners1 = (0.1, 0.1, 0.3, 0.1, 0.3, 0.3, 0.1, 0.3)
    cx1, cy1 = center_from_corners(corners1)
    ang1_rad, ang1_deg = grasp_angle_from_corners(corners1)
    detections.append(DetectionRecord(
        stream_id=0, stream_name=STREAM_NAMES[0], confidence=0.85,
        center_px=(cx1 * 640, cy1 * 480), center_norm=(cx1, cy1),
        corners_norm=corners1, grasp_angle_rad=ang1_rad, grasp_angle_deg=ang1_deg,
        is_hazard=True, target_bin=0, obb_theta_rad=ang1_rad, is_mock=True,
    ))

    # Detection 2: rigid_plastics (stream_id=1), high confidence
    corners2 = (0.5, 0.2, 0.7, 0.25, 0.68, 0.45, 0.48, 0.4)
    cx2, cy2 = center_from_corners(corners2)
    ang2_rad, ang2_deg = grasp_angle_from_corners(corners2)
    detections.append(DetectionRecord(
        stream_id=1, stream_name=STREAM_NAMES[1], confidence=0.92,
        center_px=(cx2 * 640, cy2 * 480), center_norm=(cx2, cy2),
        corners_norm=corners2, grasp_angle_rad=ang2_rad, grasp_angle_deg=ang2_deg,
        is_hazard=False, target_bin=1, obb_theta_rad=ang2_rad, is_mock=True,
    ))

    # Detection 3: soft_plastics (stream_id=2), low confidence → hazard
    corners3 = (0.6, 0.6, 0.85, 0.55, 0.8, 0.75, 0.55, 0.8)
    cx3, cy3 = center_from_corners(corners3)
    ang3_rad, ang3_deg = grasp_angle_from_corners(corners3)
    detections.append(DetectionRecord(
        stream_id=2, stream_name=STREAM_NAMES[2], confidence=0.45,
        center_px=(cx3 * 640, cy3 * 480), center_norm=(cx3, cy3),
        corners_norm=corners3, grasp_angle_rad=ang3_rad, grasp_angle_deg=ang3_deg,
        is_hazard=True, target_bin=0, obb_theta_rad=ang3_rad, is_mock=True,
    ))

    return [d for d in detections if d.confidence >= conf]


# ──────────────────────────────────────────────────────────────────────────────
# Inference Engine
# ──────────────────────────────────────────────────────────────────────────────

class OBBInferenceEngine:
    """YOLO11-OBB inference engine with grasp extraction and safety routing.

    Inference fails closed (T-5): a missing/unreadable weights file raises
    ``FileNotFoundError``, and a missing Ultralytics runtime or a model load
    failure raises ``RuntimeError``.  The deterministic mock predictor is used
    only when explicitly opted into with ``mock=True`` (or, for offline
    tooling, ``allow_mock=True`` to accept a mock fallback on load failure).
    """

    def __init__(
        self,
        weights_path: Path | str = DEFAULT_WEIGHTS,
        conf: float = 0.25,
        iou: float = 0.45,
        device: str = "0",
        mock: bool = False,
        allow_mock: bool = False,
    ) -> None:
        self.weights_path = Path(weights_path)
        self.conf = conf
        self.iou = iou
        self.device = device
        self.mock = bool(mock)
        self.allow_mock = bool(allow_mock)
        self._model = None
        self._ultralytics_available = False
        self._load_error: str | None = None

        if not self.mock:
            try:
                self._load_model()
            except (FileNotFoundError, RuntimeError) as error:
                if not self.allow_mock:
                    raise
                self._load_error = str(error)
                print(
                    f"Warning: {error} Falling back to mock mode because allow_mock=True."
                )
                self.mock = True
                self._model = None

    def _load_model(self) -> None:
        """Load the YOLO-OBB model; fail closed on missing weights or runtime."""
        weights = self.weights_path
        if not weights.is_file():
            raise FileNotFoundError(
                f"OBB model weights not found: {weights}. Provide an existing weights "
                "path or opt into the deterministic mock predictor with mock=True."
            )
        try:
            from ultralytics import YOLO
        except ImportError as error:
            self._ultralytics_available = False
            raise RuntimeError(
                "ultralytics is required for real OBB inference; install it or opt "
                "into the deterministic mock predictor with mock=True."
            ) from error
        self._ultralytics_available = True
        try:
            self._model = YOLO(str(weights))
        except Exception as error:
            self._model = None
            raise RuntimeError(
                f"failed to load OBB model weights from {weights}: {error}"
            ) from error
        print(f"Loaded model: {weights}")

    def predict(
        self,
        source: str | Path | np.ndarray,
        *,
        conf: float | None = None,
        iou: float | None = None,
    ) -> list[DetectionRecord]:
        """Run inference on source (image path, directory, video, numpy array, etc.)."""
        effective_conf = self.conf if conf is None else conf
        effective_iou = self.iou if iou is None else iou

        if isinstance(source, np.ndarray):
            source_key = f"ndarray_{source.shape}_{source.mean()}"
            predict_source = source
        else:
            source_key = str(source)
            predict_source = source_key

        if self.mock:
            return _mock_detections(source_key, effective_conf, effective_iou)
        if self._model is None:
            raise RuntimeError(
                "OBB inference model is not loaded; refusing to fall back to mock "
                "detections (pass mock=True to opt in explicitly)."
            )

        # Real Ultralytics inference
        results = self._model.predict(
            source=predict_source,
            conf=effective_conf,
            iou=effective_iou,
            device=self.device,
            verbose=False,
            stream=True,
        )

        return self._postprocess_results(results, source_key)

    def _postprocess_results(self, results: Iterable[Any], source: str) -> list[DetectionRecord]:
        """Convert Ultralytics OBB results to DetectionRecord list."""
        detections = []

        for result in results:
            if not hasattr(result, "obb") or result.obb is None:
                continue

            obb = result.obb
            # Get image dimensions for pixel coordinates
            orig_shape = result.orig_shape  # (H, W)
            h, w = orig_shape[0], orig_shape[1]

            # Ultralytics OBB provides xyxyxyxn (normalized 8-vector) or xyxyxyxy (pixel 8-vector)
            if hasattr(obb, "xyxyxyxn") and obb.xyxyxyxn is not None:
                corners_array = obb.xyxyxyxn.cpu().numpy()  # (N, 8) normalized [0, 1]
            elif hasattr(obb, "xyxyxyxy") and obb.xyxyxyxy is not None:
                corners_array = obb.xyxyxyxy.cpu().numpy()  # (N, 8) in pixels
                corners_array = corners_array.astype(float, copy=True)
                # Clip pixel coordinates strictly to image bounds [0, w] and [0, h] before normalization
                corners_array[:, 0::2] = np.clip(corners_array[:, 0::2], 0.0, float(w))
                corners_array[:, 1::2] = np.clip(corners_array[:, 1::2], 0.0, float(h))
                corners_array[:, 0::2] /= w
                corners_array[:, 1::2] /= h
            elif hasattr(obb, "xywhr") and obb.xywhr is not None:
                # Convert normalized xywhr to 8 normalized corners
                xywhr = obb.xywhr.cpu().numpy()  # (N, 5) cx, cy, w, h, angle
                corners_array = self._xywhr_to_corners(xywhr)
            else:
                continue

            confs = obb.conf.cpu().numpy() if obb.conf is not None else np.ones(len(corners_array))
            clss = obb.cls.cpu().numpy().astype(int) if obb.cls is not None else np.zeros(len(corners_array))

            for i, (raw_corners, conf, cls_id) in enumerate(zip(corners_array, confs, clss)):
                stream_id = int(cls_id)
                if stream_id not in STREAM_NAMES:
                    continue

                stream_name = STREAM_NAMES[stream_id]
                corners_norm_arr = np.asarray(raw_corners, dtype=float).reshape(-1)
                cx_norm, cy_norm = center_from_corners(tuple(corners_norm_arr))

                # Runtime range validation with floating-point tolerance (edge overflow tolerance 0.02).
                # Explicit checks (not bare asserts) so validation still runs under ``python -O``.
                tol = 0.02
                if not -tol <= cx_norm <= 1.0 + tol:
                    raise ValueError(f"cx_norm {cx_norm} out of [0, 1] range")
                if not -tol <= cy_norm <= 1.0 + tol:
                    raise ValueError(f"cy_norm {cy_norm} out of [0, 1] range")

                cx_norm = float(np.clip(cx_norm, 0.0, 1.0))
                cy_norm = float(np.clip(cy_norm, 0.0, 1.0))
                corners_norm = tuple(float(np.clip(c, 0.0, 1.0)) for c in corners_norm_arr)

                center_px = (
                    float(np.clip(cx_norm * w, 0.0, float(w))),
                    float(np.clip(cy_norm * h, 0.0, float(h))),
                )

                angle_rad, angle_deg = grasp_angle_from_corners(corners_norm)

                # Safety routing
                is_hazard = (stream_id == 0) or (conf < SAFETY_CONF_THRESHOLD)
                target_bin = 0 if is_hazard else stream_id

                detections.append(DetectionRecord(
                    stream_id=stream_id,
                    stream_name=stream_name,
                    confidence=float(conf),
                    center_px=center_px,
                    center_norm=(cx_norm, cy_norm),
                    corners_norm=corners_norm,
                    grasp_angle_rad=angle_rad,
                    grasp_angle_deg=angle_deg,
                    is_hazard=bool(is_hazard),
                    target_bin=target_bin,
                    obb_theta_rad=angle_rad,
                    is_mock=False,
                ))

        return detections

    @staticmethod
    def _xywhr_to_corners(xywhr: np.ndarray) -> np.ndarray:
        """Convert (cx, cy, w, h, angle) to 8-corner normalized coordinates."""
        corners_list = []
        for cx, cy, w, h, angle in xywhr:
            # Half dimensions
            hw, hh = w / 2, h / 2
            # Local corners (before rotation)
            local = np.array([[-hw, -hh], [hw, -hh], [hw, hh], [-hw, hh]], dtype=np.float64)
            # Rotation matrix
            cos_a, sin_a = math.cos(angle), math.sin(angle)
            rot = np.array([[cos_a, -sin_a], [sin_a, cos_a]], dtype=np.float64)
            # Rotate and translate
            rotated = local @ rot.T + np.array([cx, cy])
            corners_list.append(rotated.reshape(-1))
        return np.array(corners_list, dtype=np.float64)


# ──────────────────────────────────────────────────────────────────────────────
# CLI & Output
# ──────────────────────────────────────────────────────────────────────────────

def save_detections_jsonl(detections: list[DetectionRecord], output_path: Path) -> None:
    """Save detections as JSON Lines (one JSON object per line)."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        for det in detections:
            # Convert to dict with serializable types
            data = asdict(det)
            # Convert tuples to lists for JSON
            data["center_px"] = list(det.center_px)
            data["center_norm"] = list(det.center_norm)
            data["corners_norm"] = list(det.corners_norm)
            f.write(json.dumps(data) + "\n")


def save_annotated_image(
    source: str,
    detections: list[DetectionRecord],
    output_path: Path,
) -> None:
    """Save annotated image with OBB boxes and labels (mock implementation)."""
    # For mock mode or when OpenCV not available, create a placeholder
    try:
        import cv2
    except ImportError:
        # Write a minimal placeholder
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(f"Annotated image placeholder for {source}\nDetections: {len(detections)}")
        return

    # Real annotation would go here - for now create a simple visual
    img = np.zeros((480, 640, 3), dtype=np.uint8)
    for det in detections:
        # Draw center point
        cx, cy = int(det.center_px[0]), int(det.center_px[1])
        cv2.circle(img, (cx, cy), 5, (0, 255, 0), -1)
        # Draw label
        label = f"{det.stream_name} {det.confidence:.2f} {'HAZARD' if det.is_hazard else ''}"
        cv2.putText(img, label, (cx + 10, cy - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(output_path), img)


def run_inference_cli(
    source: str,
    weights: Path,
    conf: float,
    iou: float,
    device: str,
    output_dir: Path,
    mock: bool,
    allow_mock: bool = False,
) -> list[DetectionRecord]:
    """Run inference and save outputs."""
    # The roadmap HDD isolation rule only applies while the configured data
    # volume really is the D: layout; the portable repo fallback (and a custom
    # TRACESORT_DATA_DIR on another drive) stays writable.
    if data_root().drive.upper() == "D:":
        output_dir = enforce_d_drive_path(output_dir, "output directory")
    else:
        output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    engine = OBBInferenceEngine(
        weights_path=weights,
        conf=conf,
        iou=iou,
        device=device,
        mock=mock,
        allow_mock=allow_mock,
    )

    print(f"Running inference on: {source}")
    start = time.time()
    detections = engine.predict(source)
    elapsed = time.time() - start
    print(f"Inference completed in {elapsed*1000:.1f} ms. Found {len(detections)} detections.")

    # Save JSON Lines
    jsonl_path = output_dir / "detections.jsonl"
    save_detections_jsonl(detections, jsonl_path)
    print(f"Saved detections to: {jsonl_path}")

    # Save annotated image (for single image source)
    source_path = Path(source)
    if source_path.is_file() and source_path.suffix.lower() in (".jpg", ".jpeg", ".png", ".bmp"):
        annotated_path = output_dir / f"annotated_{source_path.stem}.jpg"
        save_annotated_image(source, detections, annotated_path)
        print(f"Saved annotated image to: {annotated_path}")

    # Print summary
    for det in detections:
        hazard_str = " [HAZARD]" if det.is_hazard else ""
        print(f"  Stream {det.stream_id} ({det.stream_name}): conf={det.confidence:.3f}, "
              f"angle={det.grasp_angle_deg:.1f}°, bin={det.target_bin}{hazard_str}")

    return detections


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="D14 YOLO11-OBB Inference Engine")
    parser.add_argument("--source", type=str, required=True, help="Input source (image, dir, video, webcam index)")
    parser.add_argument("--weights", type=Path, default=DEFAULT_WEIGHTS, help="Model weights path")
    parser.add_argument("--conf", type=float, default=0.25, help="Confidence threshold")
    parser.add_argument("--iou", type=float, default=0.45, help="IoU threshold for NMS")
    parser.add_argument("--device", type=str, default="0", help="Device (0, cpu, etc.)")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_ROOT / "run_latest", help="Output directory")
    parser.add_argument("--mock", action="store_true", help="Use deterministic mock predictor (no weights needed)")
    parser.add_argument(
        "--allow-mock",
        action="store_true",
        help="Opt in to mock fallback when real weights/runtime fail (fails closed by default)",
    )
    args = parser.parse_args(argv)

    run_inference_cli(
        source=args.source,
        weights=args.weights,
        conf=args.conf,
        iou=args.iou,
        device=args.device,
        output_dir=args.output_dir,
        mock=args.mock,
        allow_mock=args.allow_mock,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())