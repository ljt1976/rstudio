"""Generate a tiny synthetic hand-like dataset for pipeline self-tests.

The images are NOT anatomically meaningful and must never be used to claim any
accuracy. They only verify the full plumbing:

image + correct YOLO-pose label + bone_age.csv -> ROI dataset -> model
train step -> checkpoint -> evaluation -> prediction.

Age drives blob radius/intensity so a model *can* overfit the smoke set,
which gives the end-to-end test a non-trivial signal.
"""

from __future__ import annotations

import argparse
import zlib
from pathlib import Path

import cv2
import numpy as np

from .constants import NUM_KEYPOINTS
from .labels import write_pose_label


# Canonical normalized anchor layout: 13 TW3-RUS style epiphyses.
# radius/ulna (2) + metacarpals I/III/V (3) + proximal phalanges I/III/V (3)
# + middle phalanges III/V (2) + distal phalanges I/III/V (3) = 13.
_BASE_LAYOUT = np.array(
    [
        [0.43, 0.88], [0.57, 0.88],                    # distal radius / ulna
        [0.30, 0.64], [0.50, 0.62], [0.70, 0.64],      # metacarpals I / III / V
        [0.32, 0.46], [0.50, 0.44], [0.68, 0.46],      # proximal phalanges I / III / V
        [0.46, 0.33], [0.62, 0.33],                    # middle phalanges III / V
        [0.36, 0.21], [0.50, 0.19], [0.64, 0.21],      # distal phalanges I / III / V
    ],
    dtype=np.float32,
)
assert _BASE_LAYOUT.shape[0] == NUM_KEYPOINTS == 13


def _make_image(img_size: int, age_month: float, rng: np.random.Generator):
    # Smooth gray background with a vertical gradient + noise.
    grad = np.linspace(40, 90, img_size, dtype=np.float32)[:, None]
    img = np.repeat(grad, img_size, axis=1)
    img += rng.normal(0, 6.0, size=(img_size, img_size))

    # Age-dependent ossification: older "hands" have larger/brighter blobs.
    t = (age_month - 24.0) / (216.0 - 24.0)
    t = float(np.clip(t, 0.0, 1.0))

    jitter = rng.normal(0, 0.015, size=_BASE_LAYOUT.shape).astype(np.float32)
    kpts = np.clip(_BASE_LAYOUT + jitter, 0.03, 0.97)

    for i, (xn, yn) in enumerate(kpts):
        cx, cy = int(xn * img_size), int(yn * img_size)
        base_r = 0.018 + 0.028 * t + rng.uniform(-0.004, 0.004)
        radius = max(4, int(base_r * img_size))
        brightness = 120 + int(90 * t) + int(rng.integers(-12, 12))
        cv2.circle(img, (cx, cy), radius, brightness, thickness=-1)
        cv2.circle(img, (cx, cy), max(2, radius // 2), min(255, brightness + 30), -1)

    img = np.clip(img, 0, 255).astype(np.uint8)
    # Mild blur/contrast to resemble a low-dose X-ray.
    img = cv2.GaussianBlur(img, (3, 3), 0)
    return img, kpts


def generate_split(root: Path, split: str, n: int, img_size: int, seed: int):
    # Deterministic per-split offset (Python's built-in hash() is salted per process).
    split_seed = seed + zlib.crc32(split.encode("utf-8")) % 10000
    rng = np.random.default_rng(split_seed)
    images_dir = root / split / "images"
    labels_dir = root / split / "labels"
    images_dir.mkdir(parents=True, exist_ok=True)
    labels_dir.mkdir(parents=True, exist_ok=True)

    rows = []
    width = max(3, len(str(max(n, 1))))
    for i in range(n):
        stem = str(i + 1).zfill(width)
        age = int(rng.integers(24, 217))  # 2..18 years in months
        img, kpts = _make_image(img_size, age, rng)
        cv2.imwrite(str(images_dir / f"{stem}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
        write_pose_label(labels_dir / f"{stem}.txt", kpts)
        rows.append(f"{stem},{age}")

    # Intentionally NO header, matching the thread's documented CSV shape.
    (root / split / "bone_age.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    return n


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=str, default="data/synthetic")
    p.add_argument("--n-train", type=int, default=16)
    p.add_argument("--n-val", type=int, default=8)
    p.add_argument("--n-test", type=int, default=8)
    p.add_argument("--img-size", type=int, default=640)
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args(argv)

    if NUM_KEYPOINTS != 13:
        raise SystemExit("This generator is fixed to the 13-epiphysis layout.")

    root = Path(args.root)
    for split, n in [("train", args.n_train), ("val", args.n_val), ("test", args.n_test)]:
        if n > 0:
            count = generate_split(root, split, n, args.img_size, args.seed)
            print(f"[synthetic] {split}: {count} samples -> {root / split}")
    print("[synthetic] done.")


if __name__ == "__main__":
    main()
