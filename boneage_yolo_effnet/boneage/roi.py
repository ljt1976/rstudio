"""Grayscale loading, 13-ROI cropping and tensor conversion.

The thread's B3 example reads 3-channel colour images and concatenates 13
colour ROIs along the channel axis, producing 39 channels while the model is
built with ``in_chans=13``. Here everything is explicitly single-channel:
each epiphysis yields one channel, so the fused array is exactly
``(roi_size, roi_size, 13)`` and the tensor is ``(13, roi_size, roi_size)``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence, Union

import cv2
import numpy as np
import torch

from .constants import NUM_KEYPOINTS, DEFAULT_MEAN, DEFAULT_STD

MeanStd = Union[float, Sequence[float], None]


def load_gray(image_path: str | Path) -> np.ndarray:
    """Load an image as grayscale via imdecode (also handles non-ASCII paths)."""
    data = np.fromfile(str(image_path), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise FileNotFoundError(f"Could not read image: {image_path}")
    return img


def crop_roi(
    gray: np.ndarray,
    x_norm: float,
    y_norm: float,
    img_size: int,
    roi_size: int,
) -> np.ndarray:
    """Crop one square ROI around a normalized keypoint.

    Out-of-image regions are zero-padded, then the crop is resized to
    ``roi_size x roi_size`` so every channel has identical spatial size.
    """
    x = int(round(float(x_norm) * img_size))
    y = int(round(float(y_norm) * img_size))
    half = roi_size // 2

    x1, y1 = x - half, y - half
    x2, y2 = x + half, y + half
    h_img, w_img = gray.shape[:2]

    # Intersection with the image, then place into a zero canvas.
    ix1, iy1 = max(0, x1), max(0, y1)
    ix2, iy2 = min(w_img, x2), min(h_img, y2)
    canvas = np.zeros((roi_size, roi_size), dtype=gray.dtype)

    if ix2 > ix1 and iy2 > iy1:
        crop = gray[iy1:iy2, ix1:ix2]
        # Destination offsets inside the canvas.
        dx1, dy1 = ix1 - x1, iy1 - y1
        canvas[dy1 : dy1 + crop.shape[0], dx1 : dx1 + crop.shape[1]] = crop

    if canvas.shape[0] != roi_size or canvas.shape[1] != roi_size:
        canvas = cv2.resize(canvas, (roi_size, roi_size), interpolation=cv2.INTER_AREA)
    return canvas


def extract_rois(
    gray: np.ndarray,
    kpts_xy: np.ndarray,
    img_size: int = 640,
    roi_size: int = 128,
    visibility: np.ndarray | None = None,
    num_kpts: int = NUM_KEYPOINTS,
) -> np.ndarray:
    """Return ``(roi_size, roi_size, K)`` uint8 fused ROI volume.

    Missing / non-finite keypoints produce an all-zero channel so channel
    indices stay aligned across all samples.
    """
    kpts_xy = np.asarray(kpts_xy, dtype=np.float32).reshape(-1, 2)
    channels = []
    for i in range(num_kpts):
        if i >= len(kpts_xy):
            channels.append(np.zeros((roi_size, roi_size), dtype=np.uint8))
            continue
        x, y = kpts_xy[i]
        missing = (
            (visibility is not None and i < len(visibility) and visibility[i] == 0)
            or not np.isfinite(x)
            or not np.isfinite(y)
        )
        if missing:
            channels.append(np.zeros((roi_size, roi_size), dtype=np.uint8))
        else:
            channels.append(crop_roi(gray, x, y, img_size, roi_size))
    return np.stack(channels, axis=-1)


def rois_to_tensor(
    roi_fused: np.ndarray,
    mean: MeanStd = None,
    std: MeanStd = None,
) -> torch.Tensor:
    """Convert HWC uint8 ROI volume to normalized CHW float tensor."""
    if mean is None:
        mean = DEFAULT_MEAN
    if std is None:
        std = DEFAULT_STD
    x = torch.from_numpy(np.ascontiguousarray(roi_fused)).permute(2, 0, 1).float()
    x = x / 255.0
    if isinstance(mean, (int, float)):
        mean_t = torch.full((x.shape[0], 1, 1), float(mean))
    else:
        mean_t = torch.as_tensor(mean, dtype=torch.float32).view(-1, 1, 1)
    if isinstance(std, (int, float)):
        std_t = torch.full((x.shape[0], 1, 1), float(std))
    else:
        std_t = torch.as_tensor(std, dtype=torch.float32).view(-1, 1, 1)
    return (x - mean_t) / std_t


def augment_roi_tensor(
    x: torch.Tensor,
    rng: np.random.Generator,
    brightness: float = 0.15,
    contrast: float = 0.15,
    noise_std: float = 0.02,
) -> torch.Tensor:
    """Safe intensity augmentation applied *after* ROI extraction.

    Geometric augmentation is intentionally avoided here because it would
    require transforming the keypoints as well (that belongs in the YOLO
    stage-1 pipeline). Photometric jitter is applied with one shared factor
    across all 13 channels to preserve inter-ROI consistency.
    """
    if brightness > 0:
        x = x + float(rng.uniform(-brightness, brightness))
    if contrast > 0:
        factor = 1.0 + float(rng.uniform(-contrast, contrast))
        mean = x.mean()
        x = (x - mean) * factor + mean
    if noise_std > 0:
        x = x + torch.randn_like(x) * float(rng.uniform(0.0, noise_std))
    return x
