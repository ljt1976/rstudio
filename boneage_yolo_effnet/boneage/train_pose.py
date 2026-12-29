"""Stage 1: train a YOLO26-pose model to localize 13 epiphysis keypoints.

The dataset must follow the standard Ultralytics pose layout::

    data_root/
      train/images/*.jpg|png
      train/labels/*.txt      # class cx cy w h x1 y1 v1 ... x13 y13 v13
      val/images, val/labels
      test/images, test/labels   (optional)
      train/bone_age.csv         # not used by this stage

Usage::

    python -m boneage.train_pose --data-root data/bone_age_dataset \\
        --weights yolo26s-pose.pt --epochs 100 --batch 16 --device 0

Requires ``pip install -r requirements-yolo.txt`` (ultralytics>=8.4.0).
"""

from __future__ import annotations

import argparse
from pathlib import Path

import yaml

from .constants import NUM_KEYPOINTS


def write_dataset_yaml(data_root: Path, out_yaml: Path) -> Path:
    config = {
        "path": str(data_root.resolve()),
        "train": "train/images",
        "val": "val/images",
        "test": "test/images",
        "nc": 1,
        "names": {0: "epiphysis"},
        "kpt_shape": [NUM_KEYPOINTS, 3],  # x, y, visibility
        # No flip_idx: we disable horizontal flip during training so that
        # left/right-specific epiphysis indices are never permuted wrongly.
    }
    out_yaml.parent.mkdir(parents=True, exist_ok=True)
    out_yaml.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return out_yaml


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data-root", required=True)
    p.add_argument("--weights", default="yolo26s-pose.pt",
                   help="Any yolo26{n,s,m,l,x}-pose.pt; yolo26s-pose.pt is the balanced default")
    p.add_argument("--epochs", type=int, default=100)
    p.add_argument("--batch", type=int, default=16)
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--lr0", type=float, default=1e-3)
    p.add_argument("--weight-decay", type=float, default=5e-4)
    p.add_argument("--device", default=None, help="0 / 0,1 / cpu; empty = auto")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--patience", type=int, default=20)
    p.add_argument("--out", default="outputs/pose")
    p.add_argument("--skip-val", action="store_true")
    args = p.parse_args(argv)

    try:
        from ultralytics import YOLO
        import ultralytics
    except ImportError as exc:
        raise SystemExit(
            "ultralytics>=8.4.0 is required. Install: pip install -r requirements-yolo.txt"
        ) from exc

    print(f"[train_pose] ultralytics {ultralytics.__version__}")
    if tuple(int(x) for x in ultralytics.__version__.split(".")[:2]) < (8, 4):
        print("[train_pose] WARNING: YOLO26 weights need ultralytics>=8.4.0; "
              "older versions cannot load yolo26*-pose.pt.")

    data_root = Path(args.data_root)
    for sub in ("train/images", "val/images"):
        if not (data_root / sub).exists():
            raise SystemExit(f"Missing required directory: {data_root / sub}")

    # Resolve to absolute: Ultralytics may anchor relative ``project`` against
    # its global ``runs_dir`` setting (see ~/.config/Ultralytics/settings.json).
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    resolved_yaml = write_dataset_yaml(data_root.resolve(), out_dir / "boneage_pose.resolved.yaml")
    print(f"[train_pose] dataset config: {resolved_yaml}")
    print(f"[train_pose] run output dir : {out_dir}")

    model = YOLO(args.weights)
    model.train(
        data=str(resolved_yaml),
        epochs=args.epochs,
        batch=args.batch,
        imgsz=args.imgsz,
        lr0=args.lr0,
        weight_decay=args.weight_decay,
        device=args.device,
        workers=args.workers,
        patience=args.patience,
        fliplr=0.0,          # see flip_idx note above
        mosaic=0.5,
        project=str(out_dir.parent),
        name=out_dir.name,
        exist_ok=True,
    )

    best_pt = out_dir / "weights" / "best.pt"
    if not args.skip_val and best_pt.exists():
        best = YOLO(str(best_pt))
        metrics = best.val(
            data=str(resolved_yaml),
            imgsz=args.imgsz,
            device=args.device,
            project=str(out_dir),
            name="val",
            exist_ok=True,
        )
        box_map50 = float(getattr(metrics.box, "map50", float("nan")))
        pose_metric = getattr(metrics, "pose", None) or getattr(metrics, "kpt", None)
        pose_map50 = float(getattr(pose_metric, "map50", float("nan"))) if pose_metric else float("nan")
        print(f"[train_pose] box mAP50={box_map50:.4f} | pose mAP50={pose_map50:.4f}")
        print("[train_pose] NOTE: mAP numbers are dataset-dependent; do not assume "
              "the thread's 99.5%/99.8% figures.")


if __name__ == "__main__":
    main()
