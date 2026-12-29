"""Evaluate a trained checkpoint on a held-out split.

Metrics: MAE, RMSE, mean signed bias (all in months). Per-sample predictions
can be exported to CSV. Keypoint source defaults to whatever training used,
but can be overridden (e.g. evaluate a model trained on GT ROIs using YOLO
detections to measure the cascade gap).

Example::

    python -m boneage.evaluate --checkpoint outputs/regressor/best.pt \\
        --data-root data/bone_age_dataset --split test \\
        --keypoint-source yolo --pose-weights outputs/pose/weights/best.pt \\
        --predictions-csv outputs/test_predictions.csv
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
    ckpt = torch.load(checkpoint_path, map_location=device, weights_only=False)
    saved_args = ckpt.get("args", {})
    model = build_regressor(
        backbone_name=ckpt.get("backbone", saved_args.get("backbone", "efficientnet_b3")),
        in_channels=ckpt.get("in_channels", NUM_KEYPOINTS),
        pretrained=False,  # weights come from the checkpoint
        dropout=saved_args.get("dropout", 0.2),
    )
    model.load_state_dict(ckpt["model_state"])
    model.to(device).eval()
    return model, ckpt, saved_args


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--checkpoint", required=True)
    p.add_argument("--data-root", required=True)
    p.add_argument("--split", default="test")
    p.add_argument("--csv-name", default="bone_age.csv")
    p.add_argument("--images-subdir", default="images")
    p.add_argument("--labels-subdir", default="labels")
    p.add_argument("--keypoint-source", choices=["gt", "cache", "yolo"], default=None)
    p.add_argument("--labels-dir", default=None)
    p.add_argument("--cache", default=None)
    p.add_argument("--pose-weights", default=None)
    p.add_argument("--kpt-conf", type=float, default=0.25)
    p.add_argument("--batch-size", type=int, default=8)
    p.add_argument("--workers", type=int, default=0)
    p.add_argument("--device", default="auto")
    p.add_argument("--predictions-csv", default=None)
    args = p.parse_args(argv)

    if args.device == "auto":
        device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    else:
        device = torch.device(args.device)

    model, ckpt, saved_args = load_checkpoint(args.checkpoint, device)
    img_size = int(ckpt.get("img_size", saved_args.get("img_size", 640)))
    roi_size = int(ckpt.get("roi_size", saved_args.get("roi_size", 128)))
    mean = float(ckpt.get("mean", saved_args.get("mean", 0.5)))
    std = float(ckpt.get("std", saved_args.get("std", 0.5)))

    source = args.keypoint_source or saved_args.get("keypoint_source", "gt")
    split_dir = Path(args.data_root) / args.split
    if source == "gt":
        labels_dir = args.labels_dir or (split_dir / args.labels_subdir)
        provider = build_provider("gt", labels_dir=labels_dir)
    elif source == "cache":
        if not args.cache:
            raise SystemExit("--cache is required for --keypoint-source cache")
        provider = build_provider("cache", cache_path=args.cache)
    else:
        pose_weights = args.pose_weights or saved_args.get(
            "pose_weights", "outputs/pose/weights/best.pt"
        )
        provider = build_provider(
            "yolo", pose_weights=pose_weights, device=str(device),
            conf=args.kpt_conf, imgsz=img_size,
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
    loader = DataLoader(dataset, batch_size=args.batch_size, shuffle=False, num_workers=args.workers)

    preds, targets, stems = [], [], []
    with torch.no_grad():
        for x, age, stem in loader:
            x = x.to(device)
            pred = model(x).cpu().numpy()
            preds.extend(pred.tolist())
            targets.extend(age.numpy().tolist())
            stems.extend(list(stem))

    preds_arr = np.asarray(preds, dtype=np.float64)
    targets_arr = np.asarray(targets, dtype=np.float64)
    errors = preds_arr - targets_arr
    mae = float(np.mean(np.abs(errors)))
    rmse = float(np.sqrt(np.mean(errors**2)))
    bias = float(np.mean(errors))

    print(f"Samples : {len(preds_arr)}")
    print(f"MAE     : {mae:.3f} months ({mae / 12:.3f} years)")
    print(f"RMSE    : {rmse:.3f} months")
    print(f"Bias    : {bias:+.3f} months (positive = over-estimation)")

    if args.predictions_csv:
        out = Path(args.predictions_csv)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["stem", "age_month_true", "age_month_pred", "error_month"])
            for s, t, p, e in zip(stems, targets_arr, preds_arr, errors):
                writer.writerow([s, f"{t:.2f}", f"{p:.2f}", f"{e:+.2f}"])
        print(f"Predictions written to {out}")


if __name__ == "__main__":
    main()
