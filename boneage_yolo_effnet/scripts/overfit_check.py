"""Learnability regression check: the model must overfit a tiny batch.

This guards against silent breakage of the tensor/channel/gradient pipeline
(a plumbing-only smoke test would stay green even if labels and ROIs were
misaligned). Runs on CPU in under a minute on a normal developer machine.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Allow running directly: python scripts/overfit_check.py
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import torch

from boneage.dataset import BoneAgeROIDataset
from boneage.keypoints import GTKeypointProvider
from boneage.model import build_regressor


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--data-root", default="data/synthetic_smoke")
    p.add_argument("--steps", type=int, default=80)
    p.add_argument("--batch-size", type=int, default=8)
    p.add_argument("--max-final-mse", type=float, default=500.0)
    args = p.parse_args()

    root = Path(args.data_root)
    ds = BoneAgeROIDataset(
        root / "train" / "images",
        root / "train" / "bone_age.csv",
        GTKeypointProvider(root / "train" / "labels"),
        img_size=320,
        roi_size=64,
        train=False,
        augment=False,
    )
    n = min(args.batch_size, len(ds))
    x = torch.stack([ds[i][0] for i in range(n)])
    y = torch.tensor([float(ds[i][1]) for i in range(n)])

    torch.manual_seed(0)
    model = build_regressor("efficientnet_b0", 13, pretrained=False, dropout=0.0)
    opt = torch.optim.AdamW(model.parameters(), lr=3e-3)
    loss_fn = torch.nn.MSELoss()

    first = last = float("inf")
    model.train()
    for step in range(args.steps):
        opt.zero_grad()
        pred = model(x)
        loss = loss_fn(pred, y)
        loss.backward()
        opt.step()
        if step == 0:
            first = float(loss.item())
        last = float(loss.item())

    corr = float(torch.corrcoef(torch.stack([pred.detach(), y]))[0, 1])
    print(f"overfit MSE: first={first:.1f} -> final={last:.1f} | pred-target corr={corr:.3f}")

    if not (first > 3000 and last < args.max_final_mse and corr > 0.9):
        raise SystemExit(
            f"Learnability check FAILED: first={first:.1f}, last={last:.1f}, corr={corr:.3f}"
        )
    print("LEARNABILITY CHECK PASSED")


if __name__ == "__main__":
    main()
