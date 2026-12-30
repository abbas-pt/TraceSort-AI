from __future__ import annotations

import argparse
import json
from pathlib import Path
import cv2
import numpy as np
import pytest
import torch
from torchvision.datasets import ImageFolder

from simulation.notebooks.train_classifier import (
    create_model,
    compute_weights_and_sampler,
    train,
)


def test_create_model() -> None:
    model_eff = create_model("efficientnet_b0", num_classes=3, pretrained=False)
    assert model_eff is not None

    model_conv = create_model("convnext_tiny", num_classes=3, pretrained=False)
    assert model_conv is not None


def test_compute_weights_and_sampler(tmp_path: Path) -> None:
    train_dir = tmp_path / "train"
    for cls_name in ["class_a", "class_b"]:
        c_dir = train_dir / cls_name
        c_dir.mkdir(parents=True)
        img = np.full((32, 32, 3), 128, dtype=np.uint8)
        cv2.imwrite(str(c_dir / "img1.jpg"), img)
        cv2.imwrite(str(c_dir / "img2.jpg"), img)

    ds = ImageFolder(root=str(train_dir))
    weights, sampler = compute_weights_and_sampler(ds, use_sampler=True)
    assert weights is not None
    assert sampler is not None
    assert len(weights) == 2


def test_train_smoke_run(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    out_dir = tmp_path / "runs"

    for split in ["train", "val"]:
        for cls_name in ["cardboard_paper", "metals"]:
            c_dir = data_root / split / cls_name
            c_dir.mkdir(parents=True)
            img = np.full((32, 32, 3), 100, dtype=np.uint8)
            cv2.imwrite(str(c_dir / "test.jpg"), img)

    args = argparse.Namespace(
        data_root=data_root,
        out_dir=out_dir,
        arch="efficientnet_b0",
        pretrained=False,
        epochs=1,
        batch_size=2,
        lr=1e-3,
        weight_decay=1e-4,
        label_smoothing=0.05,
        patience=2,
        seed=42,
        num_workers=0,
        use_sampler=False,
        loss="ce",
        resume="",
    )
    metrics = train(args)
    assert "macro_f1" in metrics
    assert (out_dir / "best.pt").is_file()
    assert (out_dir / "metrics.json").is_file()
    assert (out_dir / "confusion_matrix.json").is_file()

    # Test resume
    args_resume = argparse.Namespace(
        data_root=data_root,
        out_dir=out_dir,
        arch="efficientnet_b0",
        pretrained=False,
        epochs=2,
        batch_size=2,
        lr=1e-3,
        weight_decay=1e-4,
        label_smoothing=0.05,
        patience=2,
        seed=42,
        num_workers=0,
        use_sampler=True,
        loss="ce_weighted",
        resume=str(out_dir / "last.pt"),
    )
    metrics_resume = train(args_resume)
    assert "macro_f1" in metrics_resume
