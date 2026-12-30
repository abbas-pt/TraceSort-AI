from __future__ import annotations

import argparse, json
from pathlib import Path
from typing import Any
import cv2, numpy as np
try:
    from simulation.obb_converter import OBB_STREAM_NAMES
    from simulation.paths import data_path
    DEFAULT_SRC_ROOT = data_path("datasets", "taco_v34", "obb")
    DEFAULT_OUT_ROOT = data_path("datasets", "taco_v34", "crops_224")
except ImportError:
    OBB_STREAM_NAMES = {
        0: "residue_debris",
        1: "rigid_plastics",
        2: "soft_plastics",
        3: "cardboard_paper",
        4: "metals",
    }
    DEFAULT_SRC_ROOT = Path("datasets/taco_v34/obb")
    DEFAULT_OUT_ROOT = Path("datasets/taco_v34/crops_224")

def crop_and_letterbox_obb(
    image: np.ndarray, corners: np.ndarray | list[float],
    target_size: int = 224, margin_ratio: float = 0.15, min_side_px: float = 8.0,
) -> np.ndarray | None:
    pts = np.array(corners, dtype=np.float32).reshape(-1, 2)
    if pts.shape != (4, 2) or np.any(pts < -0.05) or np.any(pts > 1.05):
        return None
    h, w = image.shape[:2]
    pts_px = pts * np.array([w, h], dtype=np.float32)
    pw, ph = int(w * 0.5), int(h * 0.5)
    padded = cv2.copyMakeBorder(image, ph, ph, pw, pw, cv2.BORDER_CONSTANT, value=(114, 114, 114))
    cx, cy = float(pts_px[:, 0].mean()), float(pts_px[:, 1].mean())
    cx_p, cy_p = cx + pw, cy + ph
    pts_p = pts_px + np.array([pw, ph], dtype=np.float32)
    _, (bw, bh), angle = cv2.minAreaRect(pts_p)
    if bw < min_side_px or bh < min_side_px:
        return None
    w_exp, h_exp = bw * (1.0 + 2.0 * margin_ratio), bh * (1.0 + 2.0 * margin_ratio)
    M = cv2.getRotationMatrix2D((cx_p, cy_p), angle, 1.0)
    hp, wp = padded.shape[:2]
    rotated = cv2.warpAffine(padded, M, (wp, hp), borderValue=(114, 114, 114))
    x1, y1 = int(round(cx_p - w_exp / 2)), int(round(cy_p - h_exp / 2))
    x2, y2 = int(round(cx_p + w_exp / 2)), int(round(cy_p + h_exp / 2))
    crop = rotated[max(0, y1):min(hp, y2), max(0, x1):min(wp, x2)]
    if crop.size == 0:
        return None
    ch, cw = crop.shape[:2]
    scale = min(target_size / cw, target_size / ch)
    nw, nh = max(1, int(round(cw * scale))), max(1, int(round(ch * scale)))
    resized = cv2.resize(crop, (nw, nh), interpolation=cv2.INTER_LINEAR)
    canvas = np.full((target_size, target_size, 3), 114, dtype=np.uint8)
    dx, dy = (target_size - nw) // 2, (target_size - nh) // 2
    canvas[dy : dy + nh, dx : dx + nw] = resized
    return canvas

def build_crops(
    src_root: Path | str = DEFAULT_SRC_ROOT, out_root: Path | str = DEFAULT_OUT_ROOT,
    splits: list[str] | None = None, min_side_px: float = 8.0,
    margin_ratio: float = 0.15, target_size: int = 224, include_residue: bool = True,
) -> dict[str, Any]:
    src, out = Path(src_root), Path(out_root)
    splits = splits or ["train", "val"]
    manifest = {
        "cli_args": {
            "src_root": str(src),
            "out_root": str(out),
            "splits": splits,
            "min_side_px": min_side_px,
            "margin_ratio": margin_ratio,
            "target_size": target_size,
            "include_residue": include_residue,
        },
        "stats": {}
    }
    total_crops, split_stats = 0, {}
    for split in splits:
        img_dir, lbl_dir = src / "images" / split, src / "labels" / split
        if not img_dir.is_dir() or not lbl_dir.is_dir():
            split_stats[split] = {"status": "missing", "classes": {}}
            print(f"Split {split}: missing directories")
            continue
        class_counts, split_count = {}, 0
        for img_path in img_dir.glob("*.*"):
            if img_path.suffix.lower() not in (".jpg", ".jpeg", ".png", ".bmp"):
                continue
            lbl_path = lbl_dir / f"{img_path.stem}.txt"
            if not lbl_path.is_file():
                continue
            img = cv2.imread(str(img_path))
            if img is None:
                continue
            for idx, line in enumerate(lbl_path.read_text(encoding="utf-8").splitlines()):
                parts = line.strip().split()
                if len(parts) != 9:
                    continue
                try:
                    cls_id, coords = int(parts[0]), [float(x) for x in parts[1:]]
                except ValueError:
                    continue
                if cls_id == 0 and not include_residue:
                    continue
                stream_name = OBB_STREAM_NAMES.get(cls_id)
                if not stream_name:
                    continue
                patch = crop_and_letterbox_obb(
                    img, coords, target_size=target_size,
                    margin_ratio=margin_ratio, min_side_px=min_side_px,
                )
                if patch is None:
                    continue
                out_dir = out / split / stream_name
                out_dir.mkdir(parents=True, exist_ok=True)
                cv2.imwrite(str(out_dir / f"{img_path.stem}__obj{idx:03d}.jpg"), patch, [cv2.IMWRITE_JPEG_QUALITY, 95])
                class_counts[stream_name] = class_counts.get(stream_name, 0) + 1
                split_count += 1
        split_stats[split] = {"total_crops": split_count, "classes": class_counts}
        total_crops += split_count
        print(f"Split {split}: total_crops={split_count}, classes={class_counts}")
    manifest["stats"] = split_stats
    manifest["total_crops"] = total_crops
    out.mkdir(parents=True, exist_ok=True)
    (out / "crop_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Build complete. Total crops: {total_crops}. Manifest saved to {out / 'crop_manifest.json'}")
    return manifest

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--src-root", type=Path, default=DEFAULT_SRC_ROOT)
    parser.add_argument("--out-root", type=Path, default=DEFAULT_OUT_ROOT)
    parser.add_argument("--splits", type=str, default="train,val")
    parser.add_argument("--min-side-px", type=float, default=8.0)
    parser.add_argument("--margin-ratio", type=float, default=0.15)
    parser.add_argument("--target-size", type=int, default=224)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--include-residue", dest="include_residue", action="store_true")
    group.add_argument("--exclude-residue", dest="include_residue", action="store_false")
    parser.set_defaults(include_residue=True)
    args = parser.parse_args(argv)
    splits = [s.strip() for s in args.splits.split(",") if s.strip()]
    build_crops(
        src_root=args.src_root, out_root=args.out_root, splits=splits,
        min_side_px=args.min_side_px, margin_ratio=args.margin_ratio,
        target_size=args.target_size, include_residue=args.include_residue,
    )
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
