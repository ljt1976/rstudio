"""Losses and metrics for bone-age regression (target unit: months)."""

from __future__ import annotations

import torch
import torch.nn as nn


class HybridLoss(nn.Module):
    """0.7 * MSE + 0.3 * L1, matching the thread's stated mix.

    MSE punishes large errors; L1 is robust to outlier ages.
    """

    def __init__(self, mse_weight: float = 0.7, l1_weight: float = 0.3):
        super().__init__()
        self.mse = nn.MSELoss()
        self.l1 = nn.L1Loss()
        self.mse_weight = mse_weight
        self.l1_weight = l1_weight

    def forward(self, pred: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
        return self.mse_weight * self.mse(pred, target) + self.l1_weight * self.l1(
            pred, target
        )


def build_loss(name: str) -> nn.Module:
    name = name.lower()
    if name == "mse":
        return nn.MSELoss()
    if name in ("l1", "mae"):
        return nn.L1Loss()
    if name in ("huber", "smooth_l1"):
        return nn.SmoothL1Loss(beta=10.0)  # beta in months
    if name == "hybrid":
        return HybridLoss()
    raise ValueError(f"Unknown loss: {name!r} (mse/l1/huber/hybrid)")


@torch.no_grad()
def mean_absolute_error(pred: torch.Tensor, target: torch.Tensor) -> float:
    return float((pred.float() - target.float()).abs().mean().item())
