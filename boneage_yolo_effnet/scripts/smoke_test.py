"""End-to-end plumbing test on a tiny synthetic dataset (CPU-friendly).

Run from the project root with the project interpreter::

    python scripts/smoke_test.py

It exercises:
  1. synthetic dataset + correct YOLO-pose label generation;
  2. GT keypoint cache export (.npz);
  3. stage-2 regressor training for 1 epoch (tiny backbone, no downloads);
  4. test-set evaluation with both GT and cached keypoints;
  5. single-image prediction in GT-oracle mode.

This does NOT download YOLO26 weights and does NOT validate clinical accuracy.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable

DATA = ROOT / "data" / "synthetic_smoke"
OUT = ROOT / "outputs" / "smoke"
IMG_SIZE = 320
ROI_SIZE = 64


def run(title: str, args: list[str]) -> None:
    print("\n" + "=" * 78, flush=True)
    print(f"SMOKE STEP: {title}", flush=True)
    print("CMD:", " ".join(args), flush=True)
    print("=" * 78, flush=True)
    # -u keeps child logs ordered with the parent's banners.
    proc = subprocess.run([args[0], "-u", *args[1:]], cwd=ROOT)
    if proc.returncode != 0:
        raise SystemExit(f"Smoke step failed ({title}) with code {proc.returncode}")


def main() -> None:
    run(
        "generate synthetic dataset",
        [
            PY, "-m", "boneage.synthetic",
            "--root", str(DATA),
            "--n-train", "12", "--n-val", "4", "--n-test", "4",
            "--img-size", str(IMG_SIZE), "--seed", "7",
        ],
    )

    run(
        "prepare GT keypoint cache (test split)",
        [
            PY, "-m", "boneage.prepare_keypoints",
            "--source", "gt",
            "--images-dir", str(DATA / "test" / "images"),
            "--csv", str(DATA / "test" / "bone_age.csv"),
            "--labels-dir", str(DATA / "test" / "labels"),
            "--out", str(OUT / "kpts_test_gt.npz"),
        ],
    )

    run(
        "train regressor 1 epoch (GT ROIs, efficientnet_b0, random weights)",
        [
            PY, "-m", "boneage.train_regressor",
            "--data-root", str(DATA),
            "--keypoint-source", "gt",
            "--backbone", "efficientnet_b0",
            "--no-pretrained",
            "--img-size", str(IMG_SIZE),
            "--roi-size", str(ROI_SIZE),
            "--epochs", "1",
            "--batch-size", "4",
            "--workers", "0",
            "--out", str(OUT / "regressor"),
        ],
    )

    ckpt = OUT / "regressor" / "best.pt"
    if not ckpt.exists():
        raise SystemExit(f"Checkpoint was not created: {ckpt}")

    run(
        "evaluate on test split with GT keypoints",
        [
            PY, "-m", "boneage.evaluate",
            "--checkpoint", str(ckpt),
            "--data-root", str(DATA),
            "--split", "test",
            "--keypoint-source", "gt",
            "--predictions-csv", str(OUT / "test_predictions_gt.csv"),
        ],
    )

    run(
        "evaluate on test split with cached keypoints",
        [
            PY, "-m", "boneage.evaluate",
            "--checkpoint", str(ckpt),
            "--data-root", str(DATA),
            "--split", "test",
            "--keypoint-source", "cache",
            "--cache", str(OUT / "kpts_test_gt.npz"),
            "--predictions-csv", str(OUT / "test_predictions_cache.csv"),
        ],
    )

    test_image = DATA / "test" / "images" / "001.jpg"
    run(
        "single-image prediction (GT-oracle mode)",
        [
            PY, "-m", "boneage.predict",
            "--image", str(test_image),
            "--checkpoint", str(ckpt),
            "--keypoint-source", "gt",
            "--vis", str(OUT / "001_vis.jpg"),
        ],
    )

    vis = OUT / "001_vis.jpg"
    if not vis.exists():
        raise SystemExit(f"Visualization was not created: {vis}")

    run(
        "learnability regression check (model must overfit tiny batch)",
        [PY, str(ROOT / "scripts" / "overfit_check.py"), "--data-root", str(DATA)],
    )

    print("\n" + "#" * 78)
    print("SMOKE TEST PASSED ✅  (pipeline plumbing verified; accuracy not assessed)")
    print("#" * 78)


if __name__ == "__main__":
    main()
