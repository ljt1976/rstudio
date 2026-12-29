"""Single-image bone-age inference.

The regressor checkpoint stores all preprocessing settings; only the
keypoint source needs choosing:

* ``yolo`` (default in production): trained YOLO26-pose weights;
* ``gt``   : a label file next to / named after the image (debug/oracle mode);
* ``cache``: an .npz keypoint cache.

Example::

    python -m boneage.predict --image data/test/001.jpg \\
        --checkpoint outputs/regressor/best.pt \\
        --keypoint-source yolo --pose-weights outputs/pose/weights/best.pt \\
        --vis outputs/001_vis.jpg
"""

from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np
import torch

from .constants import NUM_KEYPOINTS
from .evaluate import load_checkpoint
from .keypoints import build_provider, KeypointUnavailable
from .roi import load_gray, extract_rois, rois_to_tensor


def draw_visualization(bgr, kpts_xy, bone_age_month: float, img_size: int):
    vis = bgr.copy()
    for i, (x, y) in enumerate(kpts_xy):
        if not np.isfinite(x) or not np.isfinite(y):
            continue
        cx, cy = int(x * img_size), int(y * img_size)
        cv2.circle(vis, (cx, cy), 5, (0, 220, 0), -1)
        cv2.putText(vis, str(i), (cx + 6, cy - 6),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 220, 220), 1, cv2.LINE_AA)
    text = f"bone age: {bone_age_month:.1f} mo ({bone_age_month / 12:.2f} yr)"
    font, scale, thickness = cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2
    (tw, th), baseline = cv2.getTextSize(text, font, scale, thickness)
    pad = 8
    x2 = min(vis.shape[1] - 1, tw + 2 * pad)
    y2 = th + baseline + 2 * pad
    cv2.rectangle(vis, (0, 0), (x2, y2), (0, 0, 0), -1)
    cv2.putText(vis, text, (pad, pad + th), font, scale, (255, 255, 255), thickness, cv2.LINE_AA)
    return vis


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--image", required=True)
    p.add_argument("--checkpoint", required=True)
    p.add_argument("--keypoint-source", choices=["yolo", "gt", "cache"], default="yolo")
    p.add_argument("--pose-weights", default=None)
    p.add_argument("--labels-dir", default=None, help="For gt source")
    p.add_argument("--cache", default=None, help="For cache source")
    p.add_argument("--kpt-conf", type=float, default=0.25)
    p.add_argument("--device", default="auto")
    p.add_argument("--vis", default=None, help="Optional output path for annotated image")
    args = p.parse_args(argv)

    if args.device == "auto":
        device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    else:
        device = torch.device(args.device)

    image_path = Path(args.image)
    stem = image_path.stem
    model, ckpt, saved_args = load_checkpoint(args.checkpoint, device)
    img_size = int(ckpt.get("img_size", 640))
    roi_size = int(ckpt.get("roi_size", 128))
    mean = float(ckpt.get("mean", 0.5))
    std = float(ckpt.get("std", 0.5))

    if args.keypoint_source == "yolo":
        pose_weights = args.pose_weights or saved_args.get(
            "pose_weights", "outputs/pose/weights/best.pt"
        )
        provider = build_provider(
            "yolo", pose_weights=pose_weights, device=str(device),
            conf=args.kpt_conf, imgsz=img_size,
        )
    elif args.keypoint_source == "gt":
        labels_dir = args.labels_dir or image_path.parent.parent / "labels"
        provider = build_provider("gt", labels_dir=labels_dir)
    else:
        if not args.cache:
            raise SystemExit("--cache is required for cache source")
        provider = build_provider("cache", cache_path=args.cache)

    gray = load_gray(image_path)
    gray_resized = gray
    if gray.shape[0] != img_size or gray.shape[1] != img_size:
        gray_resized = cv2.resize(gray, (img_size, img_size), interpolation=cv2.INTER_AREA)

    try:
        kpts = provider.get(stem, gray_resized)
        roi_fused = extract_rois(
            gray_resized, kpts, img_size=img_size, roi_size=roi_size, num_kpts=NUM_KEYPOINTS
        )
        x = rois_to_tensor(roi_fused, mean=mean, std=std).unsqueeze(0).to(device)
    except KeypointUnavailable as exc:
        raise SystemExit(f"Keypoint/ROI extraction failed for '{image_path}': {exc}") from exc

    with torch.no_grad():
        bone_age_month = float(model(x).cpu().item())

    print(f"image       : {image_path}")
    print(f"bone age    : {bone_age_month:.1f} months")
    print(f"            : {bone_age_month / 12:.2f} years")

    if args.vis:
        bgr = cv2.cvtColor(gray_resized, cv2.COLOR_GRAY2BGR)
        vis = draw_visualization(bgr, kpts, bone_age_month, img_size)
        out_path = Path(args.vis)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        # imencode + tofile keeps non-ASCII output paths working.
        ok, buf = cv2.imencode(out_path.suffix or ".jpg", vis)
        if not ok:
            raise SystemExit(f"Failed to encode visualization: {out_path}")
        buf.tofile(str(out_path))
        print(f"visualization: {out_path}")


if __name__ == "__main__":
    main()
