from __future__ import annotations
import argparse, json, random, sys
from pathlib import Path
from typing import Any
import numpy as np
import torch, torch.nn as nn
from torch.utils.data import DataLoader, WeightedRandomSampler
import torchvision.models as models, torchvision.transforms as transforms
from torchvision.datasets import ImageFolder

def create_model(arch: str, num_classes: int, pretrained: bool = True) -> nn.Module:
    m = models.efficientnet_b0(weights=models.EfficientNet_B0_Weights.DEFAULT if pretrained else None) if arch == "efficientnet_b0" else models.convnext_tiny(weights=models.ConvNeXt_Tiny_Weights.DEFAULT if pretrained else None)
    layer = m.classifier[1] if arch == "efficientnet_b0" else m.classifier[2]
    assert isinstance(layer, nn.Linear)
    inf = int(layer.in_features)
    if arch == "efficientnet_b0": m.classifier[1] = nn.Linear(inf, num_classes)
    else: m.classifier[2] = nn.Linear(inf, num_classes)
    return m

def compute_weights_and_sampler(ds: ImageFolder, use_sampler: bool):
    targets = [s[1] for s in ds.samples]
    counts = torch.bincount(torch.tensor(targets), minlength=len(ds.classes))
    weights = [float(len(targets)) / (len(ds.classes) * max(1, c.item())) for c in counts]
    return torch.tensor(weights, dtype=torch.float32), (WeightedRandomSampler([weights[t] for t in targets], len(targets), replacement=True) if use_sampler else None)

def evaluate(model: nn.Module, loader: DataLoader, device: torch.device, class_names: list[str]) -> dict[str, Any]:
    model.eval()
    preds, targets_list = [], []
    with torch.no_grad():
        for x, y in loader:
            bp = torch.argmax(model(x.to(device)), dim=1).cpu().tolist()
            preds.extend([int(p) for p in bp] if isinstance(bp, list) else [int(bp)])
            targets_list.extend([int(t) for t in y.tolist()])
    yt, yp, nc = np.array(targets_list), np.array(preds), len(class_names)
    cm = np.zeros((nc, nc), dtype=int)
    for t, p in zip(yt, yp):
        if 0 <= t < nc and 0 <= p < nc: cm[t, p] += 1
    per_class, f1_list, recall_list = {}, [], []
    for i in range(nc):
        tp, fp, fn = int(cm[i, i]), int(cm[:, i].sum() - cm[i, i]), int(cm[i, :].sum() - cm[i, i])
        rec = float(tp / (tp + fn)) if (tp + fn) > 0 else 0.0
        prec = float(tp / (tp + fp)) if (tp + fp) > 0 else 0.0
        f1 = float(2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
        recall_list.append(rec); f1_list.append(f1)
        per_class[class_names[i]] = {"precision": prec, "recall": rec, "f1": f1, "support": int(cm[i, :].sum())}
    macro_f1, balanced_acc = float(np.mean(f1_list)) if f1_list else 0.0, float(np.mean(recall_list)) if recall_list else 0.0
    return {
        "accuracy": float((yt == yp).mean()) if len(yt) > 0 else 0.0, "balanced_accuracy": balanced_acc, "macro_f1": macro_f1, "per_class": per_class,
        "confusion_matrix": cm.tolist(), "class_names": class_names,
        "gate_checks": {"pass_macro_f1": macro_f1 >= 0.82, "pass_min_class_f1": all(v["f1"] >= 0.70 for v in per_class.values())}
    }

def train(args: argparse.Namespace) -> dict[str, Any]:
    random.seed(args.seed); np.random.seed(args.seed); torch.manual_seed(args.seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    use_amp = device.type == "cuda"

    train_tf = transforms.Compose([
        transforms.Resize((224, 224)),
        transforms.RandomHorizontalFlip(0.5),
        transforms.RandomVerticalFlip(0.5),
        transforms.RandomAffine(degrees=15, translate=(0.05, 0.05), scale=(0.9, 1.1), shear=5),
        transforms.ColorJitter(brightness=0.15, contrast=0.15, saturation=0.15),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])
    val_tf = transforms.Compose([
        transforms.Resize((224, 224)),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])

    train_ds = ImageFolder(root=str(Path(args.data_root) / "train"), transform=train_tf)
    val_ds = ImageFolder(root=str(Path(args.data_root) / "val"), transform=val_tf)

    cw, sampler = compute_weights_and_sampler(train_ds, args.use_sampler)
    train_loader = DataLoader(train_ds, batch_size=args.batch_size, sampler=sampler, shuffle=(sampler is None), num_workers=args.num_workers, pin_memory=use_amp)
    val_loader = DataLoader(val_ds, batch_size=args.batch_size, shuffle=False, num_workers=args.num_workers, pin_memory=use_amp)

    model = create_model(args.arch, len(train_ds.classes), pretrained=args.pretrained).to(device)
    criterion = nn.CrossEntropyLoss(
        weight=cw.to(device) if args.loss == "ce_weighted" else None,
        label_smoothing=args.label_smoothing,
    )
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=args.weight_decay)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs)
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    best_macro_f1, patience_cnt, best_metrics, start_epoch = -1.0, 0, {}, 0

    if args.resume and Path(args.resume).is_file():
        print(f"Resuming from checkpoint: {args.resume}")
        ckpt = torch.load(args.resume, map_location=device)
        model.load_state_dict(ckpt["model_state_dict"])
        if "val_metrics" in ckpt and isinstance(ckpt["val_metrics"], dict):
            best_metrics = ckpt["val_metrics"]
            best_macro_f1 = best_metrics.get("macro_f1", -1.0)
        if "epoch" in ckpt:
            start_epoch = ckpt["epoch"]

    for epoch in range(start_epoch, args.epochs):
        model.train()
        running_loss = 0.0
        for x, y in train_loader:
            x, y = x.to(device), y.to(device)
            optimizer.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda", enabled=use_amp):
                loss = criterion(model(x), y)
            scaler.scale(loss).backward()
            scaler.step(optimizer)
            scaler.update()
            running_loss += loss.item() * x.size(0)

        scheduler.step()
        epoch_loss = running_loss / len(train_ds)

        vm = evaluate(model, val_loader, device, train_ds.classes)
        print(f"Epoch {epoch+1}/{args.epochs} - loss: {epoch_loss:.4f} - val_acc: {vm['accuracy']:.4f} - bal_acc: {vm['balanced_accuracy']:.4f} - macro_f1: {vm['macro_f1']:.4f}")

        if vm["macro_f1"] > best_macro_f1:
            best_macro_f1, best_metrics, patience_cnt = vm["macro_f1"], vm, 0
            torch.save({"epoch": epoch+1, "model_state_dict": model.state_dict(), "val_metrics": vm}, out_dir / "best.pt")
            print(f"  -> Saved new best.pt with macro_f1: {best_macro_f1:.4f}")
        else:
            patience_cnt += 1

        torch.save({"epoch": epoch+1, "model_state_dict": model.state_dict(), "val_metrics": vm}, out_dir / "last.pt")

        if patience_cnt >= args.patience:
            print(f"Early stopping triggered at epoch {epoch+1} (patience {args.patience})")
            break

    out_dir.joinpath("metrics.json").write_text(json.dumps(best_metrics, indent=2), encoding="utf-8")
    out_dir.joinpath("confusion_matrix.json").write_text(json.dumps({"class_names": train_ds.classes, "confusion_matrix": best_metrics.get("confusion_matrix", [])}, indent=2), encoding="utf-8")
    print(f"Training complete. Best Macro F1: {best_macro_f1:.4f}. Results saved to {out_dir}")
    return best_metrics

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--data-root", type=Path, default=Path("datasets/taco_v34/crops_224"))
    p.add_argument("--out-dir", type=Path, default=Path("runs/train_classifier"))
    p.add_argument("--arch", type=str, default="efficientnet_b0")
    p.add_argument("--epochs", type=int, default=30)
    p.add_argument("--batch-size", type=int, default=64)
    p.add_argument("--lr", type=float, default=3e-4)
    p.add_argument("--weight-decay", type=float, default=1e-4)
    p.add_argument("--label-smoothing", type=float, default=0.05)
    p.add_argument("--num-workers", type=int, default=2)
    p.add_argument("--loss", choices=["ce_weighted", "ce"], default="ce")
    p.add_argument("--resume", type=str, default="")
    p.add_argument("--patience", type=int, default=8)
    p.add_argument("--seed", type=int, default=42)

    group_sampler = p.add_mutually_exclusive_group()
    group_sampler.add_argument("--use-sampler", dest="use_sampler", action="store_true")
    group_sampler.add_argument("--no-sampler", dest="use_sampler", action="store_false")
    p.set_defaults(use_sampler=True)

    group_pretrained = p.add_mutually_exclusive_group()
    group_pretrained.add_argument("--pretrained", dest="pretrained", action="store_true")
    group_pretrained.add_argument("--no-pretrained", dest="pretrained", action="store_false")
    p.set_defaults(pretrained=True)

    train(p.parse_args(argv))
    return 0

if __name__ == "__main__": sys.exit(main())
