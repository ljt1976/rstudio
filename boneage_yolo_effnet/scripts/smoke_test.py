"""End-to-end smoke test on a tiny generated synthetic dataset.

Run from the project root::

    python scripts/smoke_test.py

It generates 20 images, precomputes GT keypoints, trains the regressor for one
epoch on CPU, evaluates with both gt and cache keypoint sources, runs single
image prediction + visualization, and finally runs an overfit learnability
check. The synthetic images only validate the plumbing (labels, channels,
gradients, checkpointing) - they have no clinical meaning.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
DATA = ROOT / "data" / "synthetic_smoke"
OUT = ROOT / "outputs" / "smoke"
IMG_SIZE, ROI_SIZE = 320, 64


def run(title: str, args: list[str]) -> None:
    print("\n" + "=" * 78, flush=True)
    print(f"SMOKE STEP: {title}", flush=True)
    print("CMD:", " ".join(args), flush=True)
    print("=" * 78, flush=True)
    proc = subprocess.run([args[0], "-u", *args[1:]], cwd=ROOT)
    if proc.returncode != 0:
        raise SystemExit(f"Smoke step failed ({title}) with code {proc.returncode}")


def main() -> None:
    # 1. Synthetic dataset (train/val/test with images + 13-point labels + CSV).
    run("generate synthetic dataset", [
        PY, "-m", "boneage.synthetic",
        "--root", str(DATA),
        "--n-train", "12", "--n-val", "4", "--n-test", "4",
        "--img-size", str(IMG_SIZE), "--seed", "7",
    ])

    # 2. Precompute keypoint cache from ground-truth labels.
    run("precompute GT keypoint cache", [
        PY, "-m", "boneage.prepare_keypoints",
        "--source", "gt",
        "--images-dir", str(DATA / "test" / "images"),
        "--csv", str(DATA / "test" / "bone_age.csv"),
        "--labels-dir", str(DATA / "test" / "labels"),
        "--out", str(OUT / "kpts_test_gt.npz"),
    ])

    # 3. Train the regressor for a single CPU epoch (no pretrained download).
    run("train regressor (1 epoch, efficientnet_b0)", [
        PY, "-m", "boneage.train_regressor",
        "--data-root", str(DATA),
        "--keypoint-source", "gt",
        "--backbone", "efficientnet_b0",
        "--no-pretrained",
        "--img-size", str(IMG_SIZE), "--roi-size", str(ROI_SIZE),
        "--epochs", "1", "--batch-size", "4", "--workers", "0",
        "--out", str(OUT / "regressor"),
    ])

    best_ckpt = OUT / "regressor" / "best.pt"
    if not best_ckpt.exists():
        raise SystemExit(f"Expected checkpoint missing: {best_ckpt}")

    # 4a. Evaluate with ground-truth keypoints.
    run("evaluate on GT keypoints", [
        PY, "-m", "boneage.evaluate",
        "--checkpoint", str(best_ckpt),
        "--data-root", str(DATA),
        "--split", "test",
        "--keypoint-source", "gt",
        "--predictions-csv", str(OUT / "test_predictions_gt.csv"),
    ])

    # 4b. Evaluate with the precomputed cache (validates npz round-trip).
    run("evaluate on cached keypoints", [
        PY, "-m", "boneage.evaluate",
        "--checkpoint", str(best_ckpt),
        "--data-root", str(DATA),
        "--split", "test",
        "--keypoint-source", "cache",
        "--cache", str(OUT / "kpts_test_gt.npz"),
        "--predictions-csv", str(OUT / "test_predictions_cache.csv"),
    ])

    # 5. Single-image prediction + visualization.
    vis_path = OUT / "001_vis.jpg"
    run("single-image predict with visualization", [
        PY, "-m", "boneage.predict",
        "--image", str(DATA / "test" / "images" / "001.jpg"),
        "--checkpoint", str(best_ckpt),
        "--keypoint-source", "gt",
        "--vis", str(vis_path),
    ])
    if not vis_path.exists():
        raise SystemExit(f"Expected visualization missing: {vis_path}")

    # 6. Learnability check: the model must overfit a tiny fixed batch.
    run("learnability regression check (overfit one batch)", [
        PY, str(ROOT / "scripts" / "overfit_check.py"),
        "--data-root", str(DATA),
    ])

    print("\nSMOKE TEST PASSED ✅")
    print("Note: synthetic data validates the pipeline only; MAE numbers are not "
          "clinically meaningful.")


if __name__ == "__main__":
    main()
