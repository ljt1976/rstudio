"""EfficientNet-based bone-age regressor over stacked epiphysis ROIs.

Differences from the thread's version:

* ``timm.create_model(..., num_classes=0)`` returns pooled features, and the
  true feature width is read from ``backbone.num_features`` (EfficientNet-B3
  is 1536, B4 is 1792; the thread hard-codes 1024/2048 incorrectly).
* No dtype hacking: parameters stay fp32; mixed precision is handled by
  ``torch.autocast`` + ``GradScaler`` in the training loop.
"""

from __future__ import annotations

import torch
import torch.nn as nn


class BoneAgeRegressor(nn.Module):
    def __init__(
        self,
        backbone: nn.Module,
        feature_dim: int,
        hidden_dim: int = 256,
        dropout: float = 0.2,
    ):
        super().__init__()
        self.backbone = backbone
        self.feature_dim = feature_dim
        self.reg_head = nn.Sequential(
            nn.Linear(feature_dim, hidden_dim),
            nn.ReLU(inplace=True),
            nn.Dropout(dropout),
            nn.Linear(hidden_dim, 1),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        features = self.backbone(x)
        if features.ndim > 2:  # defensive: ensure global pooling happened
            features = features.flatten(1)
        return self.reg_head(features).squeeze(-1)


def build_regressor(
    backbone_name: str = "efficientnet_b3",
    in_channels: int = 13,
    pretrained: bool = True,
    dropout: float = 0.2,
    hidden_dim: int = 256,
    freeze_backbone: bool = False,
) -> BoneAgeRegressor:
    """Create a timm backbone with a custom 13-channel input and regression head."""
    import timm

    backbone = timm.create_model(
        backbone_name,
        pretrained=pretrained,
        in_chans=in_channels,
        num_classes=0,  # return pooled features, no ImageNet classifier
        global_pool="avg",
    )
    feature_dim = int(getattr(backbone, "num_features"))
    if freeze_backbone:
        for p in backbone.parameters():
            p.requires_grad = False
    return BoneAgeRegressor(backbone, feature_dim, hidden_dim, dropout)
