"""Dataset that turns each hand X-ray into a 13-channel ROI volume."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import torch
from torch.utils.data import Dataset

from .constants import NUM_KEYPOINTS, DEFAULT_MEAN, DEFAULT_STD
from .keypoints import KeypointProvider, KeypointUnavailable
from .labels import load_age_table, find_image
from .roi import load_gray, extract_rois, rois_to_tensor, augment_roi_tensor


class BoneAgeROIDataset(Dataset):
    def __init__(
        self,
        images_dir: str | Path,
        csv_path: str | Path,
        keypoint_provider: KeypointProvider,
        img_size: int = 640,
        roi_size: int = 128,
        num_kpts: int = NUM_KEYPOINTS,
        mean: float = DEFAULT_MEAN,
        std: float = DEFAULT_STD,
        train: bool = False,
        augment: bool = True,
    ):
        self.images_dir = Path(images_dir)
        self.keypoint_provider = keypoint_provider
        self.img_size = img_size
        self.roi_size = roi_size
        self.num_kpts = num_kpts
        self.mean = mean
        self.std = std
        self.train = train
        self.augment = augment and train
        self.rng = np.random.default_rng(0)

        table = load_age_table(csv_path)
        self.samples: list[dict] = []
        missing_images = 0
        for row in table.itertuples(index=False):
            image_path = find_image(self.images_dir, row.stem)
            if image_path is None:
                missing_images += 1
                continue
            self.samples.append(
                {"stem": row.stem, "age_month": float(row.age_month), "image_path": image_path}
            )
        if missing_images:
            print(
                f"[BoneAgeROIDataset] {missing_images} id(s) from CSV have no image "
                f"under {self.images_dir}"
            )
        if not self.samples:
            raise RuntimeError(
                f"No (image, age) samples found: images={self.images_dir}, csv={csv_path}"
            )

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, idx: int):
        sample = self.samples[idx]
        stem = sample["stem"]
        gray = load_gray(sample["image_path"])
        # Squash-resize to the canonical size; normalized keypoints remain valid.
        if gray.shape[0] != self.img_size or gray.shape[1] != self.img_size:
            import cv2

            gray = cv2.resize(gray, (self.img_size, self.img_size), interpolation=cv2.INTER_AREA)

        try:
            kpts = self.keypoint_provider.get(stem, gray)
        except KeypointUnavailable:
            if not self.train:
                raise
            # During training, fall back to zero ROIs rather than killing the
            # worker; precompute/cache + QC is the recommended production path.
            kpts = np.full((self.num_kpts, 2), np.nan, dtype=np.float32)

        roi_fused = extract_rois(
            gray,
            kpts,
            img_size=self.img_size,
            roi_size=self.roi_size,
            num_kpts=self.num_kpts,
        )
        x = rois_to_tensor(roi_fused, mean=self.mean, std=self.std)
        if self.augment:
            # Deterministic-per-worker seeding without touching global RNG.
            x = augment_roi_tensor(x, self.rng)

        age = torch.tensor(sample["age_month"], dtype=torch.float32)
        return x, age, stem
