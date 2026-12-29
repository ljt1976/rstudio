"""Learnability / wiring check: the regressor must overfit one tiny batch.

If 13-channel ROI construction, normalization, the model head or the gradient
chain were broken, loss would not collapse on a fixed batch. This script is
deliberately dependency-light and CPU-friendly.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import torch  # noqa: E402

from boneage.dataset import BoneAgeROIDataset  # noqa: E402
from boneage.keypoints import GTKeypointProvider  # noqa: E402
from boneage.model import build_regressor  # noqa: E402


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", default="data/synthetic_smoke")
    parser.add_argument("--steps", type=int, default=80)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--max-final-mse", type=float, default=500.0)
    args = parser.parse_args()

    data_root = Path(args.data_root)
    split_dir = data_root / "train"
    provider = GTKeypointProvider(split_dir / "labels")
    dataset = BoneAgeROIDataset(
        images_dir=split_dir / "images",
        csv_path=split_dir / "bone_age.csv",
        keypoint_provider=provider,
        img_size=320,
        roi_size=64,
        train=False,
        augment=False,
    )

    n = min(args.batch_size, len(dataset))
    xs, ys = [], []
    for i in range(n):
        x, y, _stem = dataset[i]
        xs.append(x)
        ys.append(y)
    X = torch.stack(xs, dim=0)
    y = torch.stack(ys, dim=0)

    torch.manual_seed(0)
    model = build_regressor(
        "efficientnet_b0", in_channels=13, pretrained=False, dropout=0.0
    )
    optimizer = torch.optim.AdamW(model.parameters(), lr=3e-3)
    criterion = torch.nn.MSELoss()

    first_loss = None
    final_loss = None
    for step in range(args.steps):
        model.train()
        optimizer.zero_grad(set_to_none=True)
        pred = model(X)
        loss = criterion(pred, y)
        loss.backward()
        optimizer.step()
        value = float(loss.item())
        if first_loss is None:
            first_loss = value
        final_loss = value
        if step % 20 == 0 or step == args.steps - 1:
            print(f"overfit step {step:03d}: mse={value:.4f}")

    model.eval()
    with torch.no_grad():
        pred = model(X)
    corr = float(torch.corrcoef(torch.stack([pred.detach(), y]))[0, 1])

    print(
        f"overfit MSE: first={first_loss:.1f} -> final={final_loss:.2f} "
        f"| corr={corr:.3f}"
    )

    if not (first_loss > 3000.0 and final_loss < args.max_final_mse and corr > 0.9):
        raise SystemExit(
            "LEARNABILITY CHECK FAILED: expected first_loss>3000, "
            f"final_loss<{args.max_final_mse}, corr>0.9; got "
            f"first={first_loss:.1f}, final={final_loss:.2f}, corr={corr:.3f}"
        )
    print("LEARNABILITY CHECK PASSED")


if __name__ == "__main__":
    main()
