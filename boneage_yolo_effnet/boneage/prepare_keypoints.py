"""Precompute keypoints for a split into a single .npz cache.

Examples
--------
Ground-truth keypoints (oracle ROIs / unit tests)::

    python -m boneage.prepare_keypoints --source gt \\
        --images-dir data/bone_age_dataset/train/images \\
        --csv data/bone_age_dataset/train/bone_age.csv \\
        --labels-dir data/bone_age_dataset/train/labels \\
        --out outputs/kpts/train_gt.npz

Live YOLO26-pose detections (run once, reuse for every training epoch)::

    python -m boneage.prepare_keypoints --source yolo \\
        --images-dir data/bone_age_dataset/train/images \\
        --csv data/bone_age_dataset/train/bone_age.csv \\
        --pose-weights outputs/pose/weights/best.pt \\
        --device 0 --out outputs/kpts/train_yolo.npz
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from tqdm import tqdm

from .constants import NUM_KEYPOINTS
from .keypoints import build_provider, KeypointUnavailable
from .labels import load_age_table, find_image
from .roi import load_gray


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", choices=["gt", "yolo"], default="gt")
    p.add_argument("--images-dir", required=True)
    p.add_argument("--csv", required=True)
    p.add_argument("--labels-dir", default=None, help="Required for --source gt")
    p.add_argument("--pose-weights", default="yolo26s-pose.pt")
    p.add_argument("--device", default=None)
    p.add_argument("--conf", type=float, default=0.25)
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--out", required=True)
    args = p.parse_args(argv)

    table = load_age_table(args.csv)
    provider = build_provider(
        args.source,
        labels_dir=args.labels_dir,
        pose_weights=args.pose_weights,
        device=args.device,
        conf=args.conf,
        imgsz=args.imgsz,
    )

    stems: list[str] = []
    rows: list[np.ndarray] = []
    failures: list[str] = []

    for row in tqdm(table.itertuples(index=False), total=len(table), desc="Keypoints"):
        image_path = find_image(args.images_dir, row.stem)
        if image_path is None:
            failures.append(f"{row.stem} (image missing)")
            continue
        gray = load_gray(image_path)
        try:
            xy = provider.get(row.stem, gray)
            vis = np.full((NUM_KEYPOINTS, 1), 2.0, dtype=np.float32)
            xy = np.asarray(xy, dtype=np.float32).reshape(NUM_KEYPOINTS, 2)
            bad = ~np.isfinite(xy).all(axis=1)
            vis[bad] = 0.0
            xy = np.nan_to_num(xy, nan=0.0)
        except KeypointUnavailable as exc:
            failures.append(f"{row.stem} ({exc})")
            xy = np.zeros((NUM_KEYPOINTS, 2), dtype=np.float32)
            vis = np.zeros((NUM_KEYPOINTS, 1), dtype=np.float32)

        stems.append(row.stem)
        rows.append(np.concatenate([xy, vis], axis=1))

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_path,
        stems=np.asarray(stems),
        kpts=np.stack(rows, axis=0) if rows else np.zeros((0, NUM_KEYPOINTS, 3), np.float32),
        source=np.asarray(args.source),
    )
    print(f"Saved {len(stems)} samples -> {out_path}")
    if failures:
        print(f"WARNING: {len(failures)} failure(s), first 5: {failures[:5]}")


if __name__ == "__main__":
    main()
