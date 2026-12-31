"""Step 6: Two-Stage OBB Detector + 5-Stream EfficientNet-B0 Classifier Pipeline.

Integrates Stage-1 class-agnostic OBB detector (YOLO) with Stage-2 5-stream
EfficientNet-B0 classifier and rectified oriented crop extraction.
Strict alignment with Roadmap v3.5 §6.2 and SR-03 latency budget (<= 50 ms).
"""

from __future__ import annotations

import argparse
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import torch
import torch.nn as nn
import torchvision.transforms as transforms

from simulation.paths import data_path
from simulation.notebooks.build_crops_224 import crop_and_letterbox_obb
from simulation.notebooks.train_classifier import create_model

STREAM_NAMES: dict[int, str] = {
    0: "residue_debris",
    1: "rigid_plastics",
    2: "soft_plastics",
    3: "cardboard_paper",
    4: "metals",
}

DEFAULT_DETECTOR_WEIGHTS = data_path("models", "step3_1cls_ft_zw", "best.pt")
DEFAULT_CLASSIFIER_WEIGHTS = data_path("models", "step5_effnet_b0_crops_v2", "best.pt")
SAFETY_CONF_THRESHOLD = 0.55

@dataclass(frozen=True)
class TwoStageDetectionRecord:
    stream_id: int
    stream_name: str
    confidence: float
    detector_confidence: float
    classifier_confidence: float
    center_px: tuple[float, float]
    center_norm: tuple[float, float]
    corners_norm: tuple[float, ...]
    grasp_angle_rad: float
    grasp_angle_deg: float
    is_hazard: bool
    target_bin: int
    obb_theta_rad: float
    is_mock: bool = False

def grasp_angle_from_corners(corners_norm: tuple[float, ...]) -> tuple[float, float]:
    if len(corners_norm) != 8:
        raise ValueError(f"Expected 8 corner coordinates, got {len(corners_norm)}")
    pts = np.array(corners_norm, dtype=np.float64).reshape(4, 2)
    e1 = pts[1] - pts[0]
    e2 = pts[2] - pts[1]
    len1 = float(np.hypot(e1[0], e1[1]))
    len2 = float(np.hypot(e2[0], e2[1]))
    principal = e1 if len1 >= len2 else e2
    theta = math.atan2(principal[1], principal[0])
    while theta > math.pi / 2:
        theta -= math.pi
    while theta < -math.pi / 2:
        theta += math.pi
    return theta, math.degrees(theta)

def center_from_corners(corners_norm: tuple[float, ...]) -> tuple[float, float]:
    pts = np.array(corners_norm, dtype=np.float64).reshape(4, 2)
    return float(pts[:, 0].mean()), float(pts[:, 1].mean())


def _to_numpy(val: Any) -> np.ndarray:
    """Safely convert tensor or array to numpy ndarray."""
    if hasattr(val, "cpu"):
        return val.detach().cpu().numpy()
    return np.asarray(val)


class TwoStageOBBPipeline:
    def __init__(
        self,
        detector_weights: Path | str = DEFAULT_DETECTOR_WEIGHTS,
        classifier_weights: Path | str = DEFAULT_CLASSIFIER_WEIGHTS,
        conf: float = 0.25,
        iou: float = 0.45,
        device: str = "cpu",
        imgsz: int = 640,
        mock: bool = False,
        allow_mock: bool = False,
    ) -> None:
        self.detector_weights = Path(detector_weights)
        self.classifier_weights = Path(classifier_weights)
        self.conf = conf
        self.iou = iou
        self.device = torch.device(device if torch.cuda.is_available() or device == "cpu" else "cpu")
        self.imgsz = imgsz
        self.mock = bool(mock)
        self.allow_mock = bool(allow_mock)

        self._detector = None
        self._classifier = None
        self.ckpt_to_stream_map: dict[int, int] = {i: i for i in range(5)}
        self._init_models()

        self.transform = transforms.Compose([
            transforms.ToPILImage(),
            transforms.Resize((224, 224)),
            transforms.ToTensor(),
            transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
        ])

    def _init_models(self) -> None:
        if self.mock:
            self.ckpt_to_stream_map = {i: i for i in range(5)}
            return
        try:
            from ultralytics import YOLO
            if self.detector_weights.is_file():
                self._detector = YOLO(str(self.detector_weights))
            else:
                if not self.allow_mock:
                    raise FileNotFoundError(f"Detector weights not found: {self.detector_weights}")
                print(f"Warning: Detector weights not found at {self.detector_weights}. Enabling mock mode.")
                self.mock = True
        except Exception as e:
            if not self.allow_mock:
                raise RuntimeError(f"Failed to load detector model: {e}") from e
            print(f"Warning: Failed to load detector ({e}). Enabling mock mode.")
            self.mock = True

        if not self.mock:
            try:
                self._classifier = create_model("efficientnet_b0", num_classes=5, pretrained=False).to(self.device)
                if self.classifier_weights.is_file():
                    ckpt = torch.load(self.classifier_weights, map_location=self.device)
                    state_dict = ckpt.get("model_state_dict", ckpt)
                    self._classifier.load_state_dict(state_dict, strict=True)

                    val_metrics = ckpt.get("val_metrics", {})
                    ckpt_class_names = val_metrics.get("class_names", None)
                    if ckpt_class_names is None:
                        raise ValueError("Checkpoint val_metrics does not contain 'class_names'")

                    roadmap_map = {
                        "residue_debris": 0,
                        "rigid_plastics": 1,
                        "soft_plastics": 2,
                        "cardboard_paper": 3,
                        "metals": 4,
                    }
                    self.ckpt_to_stream_map = {}
                    for ckpt_idx, cname in enumerate(ckpt_class_names):
                        if cname not in roadmap_map:
                            raise ValueError(f"Unknown checkpoint class name '{cname}' in val_metrics['class_names']")
                        self.ckpt_to_stream_map[ckpt_idx] = roadmap_map[cname]
                else:
                    if not self.allow_mock:
                        raise FileNotFoundError(f"Classifier weights not found: {self.classifier_weights}")
                    print(f"Warning: Classifier weights not found at {self.classifier_weights}. Using uninitialized classifier.")
                self._classifier.eval()
            except Exception as e:
                if not self.allow_mock:
                    raise RuntimeError(f"Failed to load classifier model: {e}") from e
                print(f"Warning: Failed to load classifier ({e}). Enabling mock mode.")
                self.mock = True
                self.ckpt_to_stream_map = {i: i for i in range(5)}

    def predict(
        self,
        source: np.ndarray | str | Path,
        *,
        imgsz: int | None = None,
    ) -> tuple[list[TwoStageDetectionRecord], dict[str, float]]:
        if isinstance(source, (str, Path)):
            img = cv2.imread(str(source))
            if img is None:
                raise FileNotFoundError(f"Could not read image from {source}")
        elif isinstance(source, np.ndarray):
            img = source
        else:
            raise TypeError("Source must be an image path, Path, or numpy ndarray")

        h, w = img.shape[:2]
        effective_imgsz = imgsz if imgsz is not None else self.imgsz

        t_start = time.perf_counter()

        # Stage 1: OBB
        t1_start = time.perf_counter()
        raw_boxes = []
        if self.mock or self._detector is None:
            raw_boxes = [
                {"corners": (0.1, 0.1, 0.3, 0.1, 0.3, 0.3, 0.1, 0.3), "conf": 0.90},
                {"corners": (0.4, 0.4, 0.7, 0.45, 0.68, 0.65, 0.38, 0.6), "conf": 0.88}
            ]
        else:
            results = self._detector.predict(
                source=img, conf=self.conf, iou=self.iou, imgsz=effective_imgsz,
                device="cpu", verbose=False, stream=True,
            )
            for res in results:
                obb = getattr(res, "obb", None)
                if obb is None:
                    continue
                xyxyxyxn = getattr(obb, "xyxyxyxn", None)
                xyxyxyxy = getattr(obb, "xyxyxyxy", None)
                if xyxyxyxn is not None:
                    corners_arr = _to_numpy(xyxyxyxn)
                elif xyxyxyxy is not None:
                    corners_arr = _to_numpy(xyxyxyxy).copy()
                    corners_arr[:, 0::2] = np.clip(corners_arr[:, 0::2], 0.0, float(w)) / w
                    corners_arr[:, 1::2] = np.clip(corners_arr[:, 1::2], 0.0, float(h)) / h
                else:
                    continue
                raw_conf = getattr(obb, "conf", None)
                confs = _to_numpy(raw_conf) if raw_conf is not None else np.ones(len(corners_arr))
                for c_arr, c_conf in zip(corners_arr, confs):
                    raw_boxes.append({"corners": tuple(float(x) for x in c_arr), "conf": float(c_conf)})
        t1_end = time.perf_counter()
        stage1_ms = (t1_end - t1_start) * 1000.0

        # Crop extraction
        t_crop_start = time.perf_counter()
        crops = []
        valid_boxes = []
        for box in raw_boxes:
            patch = crop_and_letterbox_obb(
                img, box["corners"], target_size=224, margin_ratio=0.15, min_side_px=8.0
            )
            if patch is not None:
                crops.append(patch)
                valid_boxes.append(box)
        t_crop_end = time.perf_counter()
        crop_ms = (t_crop_end - t_crop_start) * 1000.0

        # Stage 2: Classifier
        t2_start = time.perf_counter()
        classifications = []
        if len(crops) > 0:
            if self.mock or self._classifier is None:
                for i in range(len(crops)):
                    classifications.append(((i % 4) + 1, 0.95))
            else:
                batch_tensors = []
                for patch_bgr in crops:
                    patch_rgb = cv2.cvtColor(patch_bgr, cv2.COLOR_BGR2RGB)
                    batch_tensors.append(self.transform(patch_rgb))
                batch = torch.stack(batch_tensors).to(self.device)
                with torch.no_grad():
                    logits = self._classifier(batch)
                    probs = torch.softmax(logits, dim=1)
                    conf_vals, preds = torch.max(probs, dim=1)
                    for sid, sc in zip(preds.cpu().tolist(), conf_vals.cpu().tolist()):
                        mapped_sid = self.ckpt_to_stream_map.get(int(sid), int(sid))
                        classifications.append((int(mapped_sid), float(sc)))
        t2_end = time.perf_counter()
        stage2_ms = (t2_end - t2_start) * 1000.0

        t_end = time.perf_counter()
        total_ms = (t_end - t_start) * 1000.0

        detections = []
        for box, (stream_id, cls_conf) in zip(valid_boxes, classifications):
            stream_name = STREAM_NAMES.get(stream_id, "residue_debris")
            corners_norm = box["corners"]
            cx_norm, cy_norm = center_from_corners(corners_norm)
            cx_norm = float(np.clip(cx_norm, 0.0, 1.0))
            cy_norm = float(np.clip(cy_norm, 0.0, 1.0))
            center_px = (cx_norm * w, cy_norm * h)
            angle_rad, angle_deg = grasp_angle_from_corners(corners_norm)
            det_conf = box["conf"]

            is_hazard = (stream_id == 0) or (cls_conf < SAFETY_CONF_THRESHOLD) or (det_conf < SAFETY_CONF_THRESHOLD)
            target_bin = 0 if is_hazard else stream_id

            detections.append(TwoStageDetectionRecord(
                stream_id=stream_id,
                stream_name=stream_name,
                confidence=cls_conf,
                detector_confidence=det_conf,
                classifier_confidence=cls_conf,
                center_px=center_px,
                center_norm=(cx_norm, cy_norm),
                corners_norm=corners_norm,
                grasp_angle_rad=angle_rad,
                grasp_angle_deg=angle_deg,
                is_hazard=bool(is_hazard),
                target_bin=target_bin,
                obb_theta_rad=angle_rad,
                is_mock=self.mock,
            ))

        timings = {
            "stage1_ms": stage1_ms,
            "crop_ms": crop_ms,
            "stage2_ms": stage2_ms,
            "total_ms": total_ms,
        }
        return detections, timings

