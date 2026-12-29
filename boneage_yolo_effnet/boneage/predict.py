"""Single-image bone-age inference with optional keypoint visualization.

Example
-------
::

    python -m boneage.predict --image path/to/hand.jpg \\
        --checkpoint outputs/regressor/best.pt \\
        --keypoint-source yolo --vis outputs/pred_vis.jpg
"""

from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np
import torch

from .evaluate import load_checkpoint
from .keypoints import KeypointUnavailable, build_provider
from .roi import extract_rois, rois_to_tensor


def draw_visualization(
    bgr: np.ndarray,
    kpts_xy: np.ndarray,
    bone_age_month: float,
    img_size: int,
) -> np.ndarray:
    """Draw the 13 epiphysis points, indices and the predicted bone age."""
    vis = bgr.copy()
    for i, (x, y) in enumerate(np.asarray(kpts_xy, dtype=np.float32).reshape(-1, 2)):
        if not np.isfinite(x) or not np.isfinite(y):
            continue
        px = int(round(float(x) * img_size))
        py = int(round(float(y) * img_size))
        cv2.circle(vis, (px, py), 4, (0, 255, 0), -1, cv2.LINE_AA)
        cv2.putText(
            vis, str(i), (px + 5, py - 5),
            cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 255), 1, cv2.LINE_AA,
        )

    text = f"bone age: {bone_age_month:.1f} mo ({bone_age_month / 12.0:.2f} yr)"
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale, thickness = 0.6, 2
    (tw, th), baseline = cv2.getTextSize(text, font, scale, thickness)
    h, w = vis.shape[:2]
    cv2.rectangle(
        vis,
        (0, 0),
        (min(w - 1, tw + 16), min(h - 1, th + baseline + 16)),
        (0, 0, 0),
        thickness=-1,
    )
    cv2.putText(
        vis, text, (8, 8 + th), font, scale,
        (255, 255, 255), thickness, cv2.LINE_AA,
    )
    return vis


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--image", required=True)
    p.add_argument("--checkpoint", required=True)
    p.add_argument("--keypoint-source", choices=["yolo", "gt", "cache"], default="yolo")
    p.add_argument("--pose-weights", default=None)
    p.add_argument("--labels-dir", default=None)
    p.add_argument("--cache", default=None)
    p.add_argument("--kpt-conf", type=float, default=0.25)
    p.add_argument("--device", default="auto")
    p.add_argument("--vis", default=None, help="Optional output path for a visualized JPG/PNG")
    args = p.parse_args(argv)

    if args.device == "auto":
        device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    else:
        device = torch.device(args.device)

    image_path = Path(args.image)
    if not image_path.exists():
        raise SystemExit(f"Image not found: {image_path}")

    model, ckpt = load_checkpoint(args.checkpoint, device)
    saved_args = ckpt.get("args", {}) or {}
    img_size = int(ckpt.get("img_size", saved_args.get("img_size", 640)))
    roi_size = int(ckpt.get("roi_size", saved_args.get("roi_size", 128)))
    mean = float(ckpt.get("mean", saved_args.get("mean", 0.5)))
    std = float(ckpt.get("std", saved_args.get("std", 0.5)))

    # Decode color image via imdecode (non-ASCII path safe) and derive gray.
    raw = np.fromfile(str(image_path), dtype=np.uint8)
    bgr = cv2.imdecode(raw, cv2.IMREAD_COLOR)
    if bgr is None:
        raise SystemExit(f"Could not read image: {image_path}")
    bgr = cv2.resize(bgr, (img_size, img_size), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

    source = args.keypoint_source
    if source == "gt":
        labels_dir = args.labels_dir or (image_path.parent.parent / "labels")
        provider = build_provider("gt", labels_dir=labels_dir)
    elif source == "cache":
        if not args.cache:
            raise SystemExit("--cache <file.npz> is required for --keypoint-source cache")
        provider = build_provider("cache", cache_path=args.cache)
    else:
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

    try:
        kpts = provider.get(image_path.stem, gray)
        roi_fused = extract_rois(
            gray, kpts, img_size=img_size, roi_size=roi_size
        )
        x = rois_to_tensor(roi_fused, mean=mean, std=std).unsqueeze(0).to(device)
    except KeypointUnavailable as exc:
        raise SystemExit(
            f"Keypoint/ROI extraction failed for '{image_path}': {exc}"
        ) from exc

    with torch.no_grad():
        bone_age_month = float(model(x).cpu().item())

    print(f"Image: {image_path}")
    print(
        f"Predicted bone age: {bone_age_month:.2f} months "
        f"({bone_age_month / 12.0:.2f} years)"
    )

    if args.vis:
        vis = draw_visualization(bgr, kpts, bone_age_month, img_size)
        out_path = Path(args.vis)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        ok, buf = cv2.imencode(out_path.suffix or ".jpg", vis)
        if not ok:
            raise SystemExit(f"Failed to encode visualization: {out_path}")
        buf.tofile(str(out_path))
        print(f"Visualization saved to {out_path}")


if __name__ == "__main__":
    main()
