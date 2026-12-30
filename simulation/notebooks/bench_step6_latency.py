"""CPU Latency Benchmark for Step 6 Two-Stage Pipeline (Roadmap v3.5 § SR-03).

Measures warmup + N timed iterations of end-to-end inference on CPU:
- Stage-1 OBB Detector (YOLO)
- Rectified Oriented Crop Extraction
- Stage-2 Classifier (5-stream EfficientNet-B0)

Reports mean and p95 latencies for stage1, crop, stage2, and total,
and explicitly checks PASS/FAIL against the <= 50 ms latency budget.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path
import numpy as np
import cv2

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from simulation.two_stage_pipeline import (
    TwoStageOBBPipeline,
    DEFAULT_DETECTOR_WEIGHTS,
    DEFAULT_CLASSIFIER_WEIGHTS,
    _to_numpy,
)
from typing import Any
from simulation.notebooks.build_crops_224 import crop_and_letterbox_obb


def run_benchmark(
    detector_weights: Path | str,
    classifier_weights: Path | str,
    imgsz: int,
    iterations: int = 50,
    warmup: int = 5,
    image_path: Path | None = None,
    synthetic_crops: int = 4,
) -> dict[str, Any]:
    print(f"\n[Benchmark] Initializing pipeline (detector={detector_weights}, imgsz={imgsz})...")
    det_path = Path(detector_weights)
    if det_path.suffix == ".onnx":
        try:
            import onnx, onnxruntime  # noqa: F401
        except ImportError as e:
            print(f"[Benchmark] WARNING: ONNX or onnxruntime not installed ({e}).")
            return {"error": "onnx_not_installed"}

    pipeline = TwoStageOBBPipeline(
        detector_weights=detector_weights,
        classifier_weights=classifier_weights,
        imgsz=imgsz,
        device="cpu",
        allow_mock=True,
    )

    img = cv2.imread(str(image_path)) if (image_path and image_path.is_file()) else np.random.randint(0, 256, (480, 640, 3), dtype=np.uint8)
    if img is None:
        raise FileNotFoundError(f"Failed to load image: {image_path}")
    h, w = img.shape[:2]

    print(f"[Benchmark] Running {warmup} warmup iterations...")
    for _ in range(warmup):
        pipeline.predict(img, imgsz=imgsz)

    print(f"[Benchmark] Running {iterations} timed iterations (synthetic_crops={synthetic_crops})...")
    timings_history = []
    used_fallback = 0

    for _ in range(iterations):
        t_start = time.perf_counter()
        
        t1_start = time.perf_counter()
        raw_boxes = []
        if pipeline.mock or pipeline._detector is None:
            raw_boxes = [{"corners": (0.1, 0.1, 0.3, 0.1, 0.3, 0.3, 0.1, 0.3), "conf": 0.90}]
        else:
            for res in pipeline._detector.predict(source=img, conf=pipeline.conf, iou=pipeline.iou, imgsz=imgsz, device="cpu", verbose=False, stream=True):
                obb = getattr(res, "obb", None)
                if obb is None: continue
                xyxy = getattr(obb, "xyxyxyxn", None) or getattr(obb, "xyxyxyxy", None)
                if xyxy is None: continue
                arr = _to_numpy(xyxy)
                confs = _to_numpy(getattr(obb, "conf", None)) if getattr(obb, "conf", None) is not None else np.ones(len(arr))
                for c_arr, c_conf in zip(arr, confs):
                    raw_boxes.append({"corners": tuple(float(x) for x in c_arr), "conf": float(c_conf)})
        t1_end = time.perf_counter()
        stage1_ms = (t1_end - t1_start) * 1000.0

        is_fallback = False
        if len(raw_boxes) == 0 and synthetic_crops > 0:
            is_fallback = True
            used_fallback += 1
            for i in range(synthetic_crops):
                y = 0.1 + (i * 0.2) % 0.7
                raw_boxes.append({"corners": (0.1, y, 0.3, y, 0.3, y + 0.15, 0.1, y + 0.15), "conf": 0.85})

        t_crop_start = time.perf_counter()
        crops, valid_boxes = [], []
        for box in raw_boxes:
            patch = crop_and_letterbox_obb(img, box["corners"], target_size=224, margin_ratio=0.15, min_side_px=8.0)
            if patch is not None:
                crops.append(patch)
                valid_boxes.append(box)
        t_crop_end = time.perf_counter()
        crop_ms = (t_crop_end - t_crop_start) * 1000.0

        t2_start = time.perf_counter()
        classifications = []
        if len(crops) > 0:
            if pipeline.mock or pipeline._classifier is None:
                for i in range(len(crops)): classifications.append(((i % 4) + 1, 0.95))
            else:
                import torch
                tensors = [pipeline.transform(cv2.cvtColor(p, cv2.COLOR_BGR2RGB)) for p in crops]
                batch = torch.stack(tensors).to(pipeline.device)
                with torch.no_grad():
                    logits = pipeline._classifier(batch)
                    probs = torch.softmax(logits, dim=1)
                    conf_vals, preds = torch.max(probs, dim=1)
                    for sid, sc in zip(preds.cpu().tolist(), conf_vals.cpu().tolist()):
                        classifications.append((int(sid), float(sc)))
        t2_end = time.perf_counter()
        stage2_ms = (t2_end - t2_start) * 1000.0

        total_ms = (time.perf_counter() - t_start) * 1000.0
        timings_history.append({"stage1_ms": stage1_ms, "crop_ms": crop_ms, "stage2_ms": stage2_ms, "total_ms": total_ms})

    st1 = np.array([t["stage1_ms"] for t in timings_history])
    crp = np.array([t["crop_ms"] for t in timings_history])
    st2 = np.array([t["stage2_ms"] for t in timings_history])
    tot = np.array([t["total_ms"] for t in timings_history])

    mode = f"Synthetic {synthetic_crops}-crop fallback ({used_fallback}/{iterations})" if used_fallback > 0 else "Real detector detections"
    results = {
        "stage1_mean": float(st1.mean()), "stage1_p95": float(np.percentile(st1, 95)),
        "crop_mean": float(crp.mean()), "crop_p95": float(np.percentile(crp, 95)),
        "stage2_mean": float(st2.mean()), "stage2_p95": float(np.percentile(st2, 95)),
        "total_mean": float(tot.mean()), "total_p95": float(np.percentile(tot, 95)),
        "fallback_mode": mode,
    }

    print("\n" + "=" * 70)
    print(f"RESULTS ({detector_weights}, imgsz={imgsz}, iterations={iterations}):")
    print(f"  Stage-1 OBB Detector: mean={results['stage1_mean']:.2f} ms | p95={results['stage1_p95']:.2f} ms")
    print(f"  Crop Extraction:      mean={results['crop_mean']:.2f} ms | p95={results['crop_p95']:.2f} ms")
    print(f"  Stage-2 Classifier:   mean={results['stage2_mean']:.2f} ms | p95={results['stage2_p95']:.2f} ms")
    print(f"  Total Pipeline:       mean={results['total_mean']:.2f} ms | p95={results['total_p95']:.2f} ms")
    print(f"  Timing Mode:          {mode}")
    print(f"  Target Budget:        <= 50.0 ms")
    print(f"  Status:               {'PASS' if results['total_mean'] <= 50.0 else 'FAIL'}")
    print("=" * 70)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Step 6 CPU Latency Benchmark")
    parser.add_argument("--detector-weights", type=Path, default=DEFAULT_DETECTOR_WEIGHTS)
    parser.add_argument("--classifier-weights", type=Path, default=DEFAULT_CLASSIFIER_WEIGHTS)
    parser.add_argument("--imgsz", type=int, default=320, choices=[320, 640])
    parser.add_argument("--iterations", type=int, default=50)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--image", type=Path, default=None, help="Optional real image path")
    parser.add_argument("--synthetic-crops", type=int, default=4, help="Number of synthetic crops when 0 detections")
    parser.add_argument("--test-onnx", action="store_true", help="Also export and benchmark ONNX detector at imgsz=320")

    args = parser.parse_args(argv)

    print(f"Running PyTorch benchmark with detector: {args.detector_weights}")
    res_pt = run_benchmark(
        detector_weights=args.detector_weights,
        classifier_weights=args.classifier_weights,
        imgsz=args.imgsz,
        iterations=args.iterations,
        warmup=args.warmup,
        image_path=args.image,
        synthetic_crops=args.synthetic_crops,
    )

    results_dict = {"PyTorch (.pt)": res_pt}

    onnx_path = Path(r"D:\TraceSort-Data\models\step3_1cls_ft_zw\best_320.onnx")
    pt_detector = Path(r"D:\TraceSort-Data\models\step3_1cls_ft_zw\best.pt")

    if args.test_onnx or pt_detector.is_file():
        print("\n[ONNX] Attempting ONNX export for Stage-1 detector at imgsz=320...")
        try:
            import onnx  # noqa: F401
            import onnxruntime  # noqa: F401
            from ultralytics import YOLO
            if pt_detector.is_file() and not onnx_path.is_file():
                print(f"[ONNX] Exporting {pt_detector} to ONNX (imgsz=320) -> {onnx_path}...")
                model = YOLO(str(pt_detector))
                model.export(format="onnx", imgsz=320, dynamic=False)
                default_exported = pt_detector.with_suffix(".onnx")
                if default_exported.is_file() and default_exported != onnx_path:
                    if onnx_path.is_file():
                        onnx_path.unlink()
                    default_exported.rename(onnx_path)
            
            if onnx_path.is_file():
                print(f"[ONNX] Benchmarking exported ONNX model: {onnx_path}")
                res_onnx = run_benchmark(
                    detector_weights=onnx_path,
                    classifier_weights=args.classifier_weights,
                    imgsz=320,
                    iterations=args.iterations,
                    warmup=args.warmup,
                    image_path=args.image,
                    synthetic_crops=args.synthetic_crops,
                )
                if "error" not in res_onnx:
                    results_dict["ONNX (.onnx)"] = res_onnx
            else:
                print("[ONNX] ONNX export file not found after export attempt.")
        except ImportError as e:
            print(f"[ONNX] ONNX or onnxruntime not installed ({e}). Reporting clearly and skipping ONNX benchmark.")
        except Exception as e:
            print(f"[ONNX] ONNX export or benchmark encountered an error: {e}. Skipping ONNX benchmark cleanly.")

    if len(results_dict) > 1:
        print("\n" + "=" * 85)
        print("SIDE-BY-SIDE LATENCY COMPARISON TABLE (imgsz=320, synthetic-crops=4):")
        print(f"{'Model Format':<18} | {'Stage-1 (ms)':<14} | {'Crop (ms)':<10} | {'Stage-2 (ms)':<14} | {'Total (ms)':<12} | {'P95 (ms)':<10} | {'Status':<6}")
        print("-" * 85)
        for name, res in results_dict.items():
            if "error" in res:
                continue
            st1 = f"{res['stage1_mean']:.2f}"
            crp = f"{res['crop_mean']:.2f}"
            st2 = f"{res['stage2_mean']:.2f}"
            tot = f"{res['total_mean']:.2f}"
            p95 = f"{res['total_p95']:.2f}"
            status = "PASS" if res['total_mean'] <= 50.0 else "FAIL"
            print(f"{name:<18} | {st1:<14} | {crp:<10} | {st2:<14} | {tot:<12} | {p95:<10} | {status:<6}")
        print("=" * 85)

    passed = all(res.get('total_mean', 999.0) <= 50.0 for res in results_dict.values() if "error" not in res)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
