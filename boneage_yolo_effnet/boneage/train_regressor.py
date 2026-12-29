"""Stage 2: train the EfficientNet bone-age regressor on 13-ROI volumes.

Keypoints come from one of three sources (``--keypoint-source``):

* ``gt``    : ground-truth pose labels under ``<split>/labels`` (oracle ROIs);
* ``cache`` : an .npz file from ``python -m boneage.prepare_keypoints``;
* ``yolo``  : a trained YOLO26-pose checkpoint (only safe with ``--workers 0``).

All preprocessing/model settings are stored in the checkpoint so evaluation
and inference can rebuild the exact model without extra flags.

Example
-------
::

    python -m boneage.train_regressor --data-root data/bone_age_dataset \\
        --keypoint-source cache --train-cache outputs/kpts/train.npz \\
        --val-cache outputs/kpts/val.npz \\
        --backbone efficientnet_b3 --roi-size 128 --epochs 60 --batch-size 8
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader

from .constants import NUM_KEYPOINTS, DEFAULT_MEAN, DEFAULT_STD
from .dataset import BoneAgeROIDataset
from .keypoints import build_provider
from .losses import build_loss, mean_absolute_error
from .model import build_regressor


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def resolve_split_dir(data_root: Path, split: str) -> Path:
    d = data_root / split
    if not d.exists():
        raise SystemExit(f"Split directory not found: {d}")
    return d


def make_provider(args, split_dir: Path, split: str, device_str: str = "cpu"):
    source = args.keypoint_source
    if source == "gt":
        labels_dir = args.labels_dir or (split_dir / "labels")
        return build_provider("gt", labels_dir=labels_dir)
    if source == "cache":
        cache = args.train_cache if split == "train" else args.val_cache
        if cache is None:
            raise SystemExit(f"--{split}-cache is required for --keypoint-source cache")
        return build_provider("cache", cache_path=cache)
    if source == "yolo":
        return build_provider(
            "yolo",
            pose_weights=args.pose_weights,
            device=device_str,
            conf=args.kpt_conf,
            imgsz=args.img_size,
        )
    raise SystemExit(f"Unknown keypoint source: {source}")


def evaluate(model, loader, criterion, device, amp: bool):
    model.eval()
    total_loss = 0.0
    total_abs = 0.0
    n = 0
    with torch.no_grad():
        for x, age, _stem in loader:
            x = x.to(device, non_blocking=True)
            age = age.to(device, non_blocking=True)
            with torch.autocast(device_type="cuda", enabled=amp):
                pred = model(x)
                loss = criterion(pred, age)
            bs = x.size(0)
            total_loss += float(loss.item()) * bs
            total_abs += mean_absolute_error(pred.float(), age) * bs
            n += bs
    return total_loss / max(n, 1), total_abs / max(n, 1)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    # Data
    p.add_argument("--data-root", required=True)
    p.add_argument("--train-split", default="train")
    p.add_argument("--val-split", default="val")
    p.add_argument("--csv-name", default="bone_age.csv")
    p.add_argument("--images-subdir", default="images")
    p.add_argument("--labels-subdir", default="labels")
    # Keypoints
    p.add_argument("--keypoint-source", choices=["gt", "cache", "yolo"], default="gt")
    p.add_argument("--labels-dir", default=None, help="Override labels dir for gt source")
    p.add_argument("--train-cache", default=None)
    p.add_argument("--val-cache", default=None)
    p.add_argument("--pose-weights", default="outputs/pose/weights/best.pt")
    p.add_argument("--kpt-conf", type=float, default=0.25)
    # Input/model
    p.add_argument("--img-size", type=int, default=640)
    p.add_argument("--roi-size", type=int, default=128)
    p.add_argument("--mean", type=float, default=DEFAULT_MEAN)
    p.add_argument("--std", type=float, default=DEFAULT_STD)
    p.add_argument("--backbone", default="efficientnet_b3")
    p.add_argument("--no-pretrained", action="store_true", help="Disable timm ImageNet weights")
    p.add_argument("--dropout", type=float, default=0.2)
    p.add_argument("--freeze-backbone", action="store_true")
    # Optimization
    p.add_argument("--epochs", type=int, default=60)
    p.add_argument("--batch-size", type=int, default=8)
    p.add_argument("--lr", type=float, default=1e-4)
    p.add_argument("--weight-decay", type=float, default=1e-5)
    p.add_argument("--loss", choices=["mse", "l1", "huber", "hybrid"], default="hybrid")
    p.add_argument("--scheduler", choices=["none", "cosine"], default="cosine")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--device", default="auto", help="auto / cpu / cuda:0")
    p.add_argument("--no-amp", action="store_true", help="Disable mixed precision on CUDA")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--out", default="outputs/regressor")
    args = p.parse_args(argv)

    set_seed(args.seed)

    if args.device == "auto":
        device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    else:
        device = torch.device(args.device)
    amp = (device.type == "cuda") and (not args.no_amp)
    if args.keypoint_source == "yolo" and args.workers != 0:
        print("[train_regressor] WARNING: live YOLO provider with workers>0 duplicates the "
              "model per worker; forcing --workers 0. Precompute a cache for speed.")
        args.workers = 0
    print(f"[train_regressor] device={device} amp={amp} keypoint_source={args.keypoint_source}")

    data_root = Path(args.data_root)
    train_dir = resolve_split_dir(data_root, args.train_split)
    val_dir = resolve_split_dir(data_root, args.val_split)

    train_provider = make_provider(args, train_dir, "train", str(device))
    val_provider = make_provider(args, val_dir, "val", str(device))

    train_ds = BoneAgeROIDataset(
        images_dir=train_dir / args.images_subdir,
        csv_path=train_dir / args.csv_name,
        keypoint_provider=train_provider,
        img_size=args.img_size,
        roi_size=args.roi_size,
        mean=args.mean,
        std=args.std,
        train=True,
    )
    val_ds = BoneAgeROIDataset(
        images_dir=val_dir / args.images_subdir,
        csv_path=val_dir / args.csv_name,
        keypoint_provider=val_provider,
        img_size=args.img_size,
        roi_size=args.roi_size,
        mean=args.mean,
        std=args.std,
        train=False,
    )
    print(f"[train_regressor] train={len(train_ds)} val={len(val_ds)}")

    pin = device.type == "cuda"
    train_dl = DataLoader(
        train_ds, batch_size=args.batch_size, shuffle=True,
        num_workers=args.workers, pin_memory=pin, drop_last=False,
    )
    val_dl = DataLoader(
        val_ds, batch_size=args.batch_size, shuffle=False,
        num_workers=args.workers, pin_memory=pin,
    )

    model = build_regressor(
        backbone_name=args.backbone,
        in_channels=NUM_KEYPOINTS,
        pretrained=not args.no_pretrained,
        dropout=args.dropout,
        freeze_backbone=args.freeze_backbone,
    ).to(device)

    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=args.weight_decay)
    scheduler = (
        torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(args.epochs, 1))
        if args.scheduler == "cosine"
        else None
    )
    criterion = build_loss(args.loss)
    scaler = torch.amp.GradScaler("cuda", enabled=amp)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "train_config.json").write_text(
        json.dumps(vars(args), indent=2, ensure_ascii=False), encoding="utf-8"
    )

    best_val_mae = float("inf")
    for epoch in range(1, args.epochs + 1):
        model.train()
        running_loss = 0.0
        n = 0
        for x, age, _stem in train_dl:
            x = x.to(device, non_blocking=True)
            age = age.to(device, non_blocking=True)

            optimizer.zero_grad(set_to_none=True)
            with torch.autocast(device_type="cuda", enabled=amp):
                pred = model(x)
                loss = criterion(pred, age)
            scaler.scale(loss).backward()
            scaler.step(optimizer)
            scaler.update()

            bs = x.size(0)
            running_loss += float(loss.item()) * bs
            n += bs

        train_loss = running_loss / max(n, 1)
        val_loss, val_mae = evaluate(model, val_dl, criterion, device, amp)
        if scheduler is not None:
            scheduler.step()

        print(
            f"Epoch {epoch:03d}/{args.epochs} | train_loss={train_loss:.4f} "
            f"| val_loss={val_loss:.4f} | val_MAE={val_mae:.3f} months"
        )

        ckpt = {
            "epoch": epoch,
            "model_state": model.state_dict(),
            "backbone": args.backbone,
            "in_channels": NUM_KEYPOINTS,
            "roi_size": args.roi_size,
            "img_size": args.img_size,
            "mean": args.mean,
            "std": args.std,
            "val_mae": val_mae,
            "args": vars(args),
        }
        torch.save(ckpt, out_dir / "last.pt")
        if val_mae < best_val_mae:
            best_val_mae = val_mae
            torch.save(ckpt, out_dir / "best.pt")
            print(f"  -> saved best checkpoint (val_MAE={best_val_mae:.3f}) to {out_dir / 'best.pt'}")

    print(f"[train_regressor] done. best val MAE = {best_val_mae:.3f} months")
    print("[train_regressor] CAUTION: MAE is only meaningful on a real, held-out, "
          "representative cohort; synthetic-data runs validate plumbing only.")


if __name__ == "__main__":
    main()
