"""Evaluate a trained bone-age regressor on a held-out split.

The checkpoint stores every preprocessing/model setting (img_size, roi_size,
mean/std, backbone, ...), so evaluation only needs ``--checkpoint`` and
``--data-root``. Keypoint source defaults to whatever was used for training but
can be overridden (e.g. evaluate a GT-oracle model with live YOLO keypoints).

Example
-------
::

    python -m boneage.evaluate --checkpoint outputs/regressor/best.pt \\
        --data-root data/bone_age_dataset --split test \\
        --keypoint-source yolo --pose-weights outputs/pose/weights/best.pt
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader

from .constants import NUM_KEYPOINTS
from .dataset import BoneAgeROIDataset
from .keypoints import build_provider
from .model import build_regressor


def load_checkpoint(checkpoint_path: str | Path, device: torch.device):
    """Rebuild the regressor from a training checkpoint and load weights."""
    ckpt = torch.load(str(checkpoint_path), map_location=device, weights_only=False)
    saved_args = ckpt.get("args", {}) or {}

    backbone_name = ckpt.get(
        "backbone", saved_args.get("backbone", "efficientnet_b3")
    )
    in_channels = int(ckpt.get("in_channels", NUM_KEYPOINTS))
    dropout = float(saved_args.get("dropout", 0.2))

    model = build_regressor(
        backbone_name=backbone_name,
        in_channels=in_channels,
        pretrained=False,
        dropout=dropout,
    )
    state = ckpt.get("model_state", ckpt)
    model.load_state_dict(state)
    model.to(device).eval()
    return model, ckpt


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--checkpoint", required=True)
    p.add_argument("--data-root", required=True)
    p.add_argument("--split", default="test")
    p.add_argument("--csv-name", default="bone_age.csv")
    p.add_argument("--images-subdir", default="images")
    p.add_argument("--labels-subdir", default="labels")
    # Keypoints (override the checkpoint's training-time source if desired).
    p.add_argument(
        "--keypoint-source", choices=["gt", "cache", "yolo"], default=None,
        help="Defaults to the checkpoint's training-time source.",
    )
    p.add_argument("--labels-dir", default=None)
    p.add_argument("--cache", default=None, help="Path to the .npz keypoint cache")
    p.add_argument("--pose-weights", default=None)
    p.add_argument("--kpt-conf", type=float, default=0.25)
    # Runtime
    p.add_argument("--batch-size", type=int, default=8)
    p.add_argument("--workers", type=int, default=0)
    p.add_argument("--device", default="auto")
    p.add_argument("--predictions-csv", default=None)
    args = p.parse_args(argv)

    if args.device == "auto":
        device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    else:
        device = torch.device(args.device)

    split_dir = Path(args.data_root) / args.split
    if not split_dir.exists():
        raise SystemExit(f"Split directory not found: {split_dir}")

    model, ckpt = load_checkpoint(args.checkpoint, device)
    saved_args = ckpt.get("args", {}) or {}

    img_size = int(ckpt.get("img_size", saved_args.get("img_size", 640)))
    roi_size = int(ckpt.get("roi_size", saved_args.get("roi_size", 128)))
    mean = float(ckpt.get("mean", saved_args.get("mean", 0.5)))
    std = float(ckpt.get("std", saved_args.get("std", 0.5)))

    source = args.keypoint_source or saved_args.get("keypoint_source", "gt")
    if source == "gt":
        labels_dir = args.labels_dir or str(split_dir / args.labels_subdir)
        provider = build_provider("gt", labels_dir=labels_dir)
    elif source == "cache":
        if not args.cache:
            raise SystemExit("--cache <file.npz> is required for --keypoint-source cache")
        provider = build_provider("cache", cache_path=args.cache)
    else:  # yolo
        pose_weights = (
            args.pose_weights
            or saved_args.get("pose_weights")
            or "outputs/pose/weights/best.pt"
        )
        provider = build_provider(
            "yolo",
            pose_weights=pose_weights,
            device=str(device),
            conf=args.kpt_conf,
            imgsz=img_size,
        )

    dataset = BoneAgeROIDataset(
        images_dir=split_dir / args.images_subdir,
        csv_path=split_dir / args.csv_name,
        keypoint_provider=provider,
        img_size=img_size,
        roi_size=roi_size,
        mean=mean,
        std=std,
        train=False,
    )
    loader = DataLoader(
        dataset,
        batch_size=args.batch_size,
        shuffle=False,
        num_workers=args.workers,
    )

    preds: list[float] = []
    targets: list[float] = []
    stems: list[str] = []
    with torch.no_grad():
        for x, age, batch_stems in loader:
            x = x.to(device)
            with torch.autocast(device_type="cuda", enabled=(device.type == "cuda")):
                pred = model(x)
            preds.extend(pred.float().cpu().numpy().reshape(-1).tolist())
            targets.extend(age.numpy().reshape(-1).tolist())
            stems.extend(list(batch_stems))

    pred_arr = np.asarray(preds, dtype=np.float64)
    true_arr = np.asarray(targets, dtype=np.float64)
    errors = pred_arr - true_arr

    n = len(pred_arr)
    mae = float(np.mean(np.abs(errors)))
    rmse = float(np.sqrt(np.mean(errors ** 2)))
    bias = float(np.mean(errors))  # positive => model over-estimates bone age

    print("=" * 60)
    print(f"Split: {args.split} ({split_dir}) | keypoints: {source}")
    print(f"Samples: {n}")
    print(f"MAE:  {mae:.3f} months ({mae / 12.0:.3f} years)")
    print(f"RMSE: {rmse:.3f} months ({rmse / 12.0:.3f} years)")
    print(f"Bias: {bias:+.3f} months (positive = over-estimation)")
    print("=" * 60)

    if args.predictions_csv:
        out_csv = Path(args.predictions_csv)
        out_csv.parent.mkdir(parents=True, exist_ok=True)
        with out_csv.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["stem", "age_month_true", "age_month_pred", "error_month"])
            for stem, t, p, e in zip(stems, true_arr, pred_arr, errors):
                writer.writerow([stem, f"{t:.2f}", f"{p:.2f}", f"{e:+.2f}"])
        print(f"Predictions written to {out_csv}")


if __name__ == "__main__":
    main()
