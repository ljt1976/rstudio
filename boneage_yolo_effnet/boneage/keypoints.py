"""Keypoint providers decouple the dataset from the detector.

Three sources are supported:

* ``gt``    : read 13 keypoints directly from YOLO-pose labels (also used by
              the synthetic self-test and for oracle-ROI experiments);
* ``cache`` : read precomputed keypoints from an ``.npz`` file produced by
              ``python -m boneage.prepare_keypoints``;
* ``yolo``  : run a trained YOLO26-pose model live.

Precomputing keypoints once (gt/cache) avoids the thread's design where a GPU
model is invoked inside ``Dataset.__getitem__`` with ``num_workers=4``, which
duplicates the model per worker and serializes on one GPU.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

import numpy as np

from .constants import NUM_KEYPOINTS
from .labels import parse_pose_label, pick_largest_instance


class KeypointUnavailable(RuntimeError):
    """Raised when no usable keypoints can be obtained for a sample."""


class KeypointProvider(Protocol):
    def get(self, stem: str, image_gray: np.ndarray | None = None) -> np.ndarray:
        """Return ``(K, 2)`` normalized keypoint coordinates."""
        ...


class GTKeypointProvider:
    def __init__(self, labels_dir: str | Path, num_kpts: int = NUM_KEYPOINTS):
        self.labels_dir = Path(labels_dir)
        self.num_kpts = num_kpts

    def get(self, stem: str, image_gray: np.ndarray | None = None) -> np.ndarray:
        label_path = self.labels_dir / f"{stem}.txt"
        instances = parse_pose_label(label_path, self.num_kpts)
        inst = pick_largest_instance(instances)
        if inst is None:
            raise KeypointUnavailable(f"No pose label for '{stem}' at {label_path}")
        return inst["kpts"][:, :2].astype(np.float32)


class NpzKeypointProvider:
    """Reads the cache written by :mod:`boneage.prepare_keypoints`.

    Cache layout: ``stems`` (N,) str array, ``kpts`` (N, K, 3) float array
    with x, y, visibility. Rows with visibility 0 are treated as missing.
    """

    def __init__(self, cache_path: str | Path, num_kpts: int = NUM_KEYPOINTS):
        self.cache_path = Path(cache_path)
        data = np.load(self.cache_path, allow_pickle=False)
        stems = data["stems"].astype(str)
        kpts = data["kpts"].astype(np.float32)
        if kpts.shape[1] != num_kpts:
            raise ValueError(
                f"Cache has {kpts.shape[1]} keypoints, expected {num_kpts}"
            )
        self._index = {stem: i for i, stem in enumerate(stems)}
        self._kpts = kpts

    def get(self, stem: str, image_gray: np.ndarray | None = None) -> np.ndarray:
        if stem not in self._index:
            raise KeypointUnavailable(f"Stem '{stem}' missing from cache {self.cache_path}")
        row = self._kpts[self._index[stem]]
        xy = row[:, :2].copy()
        vis = row[:, 2] if row.shape[1] >= 3 else np.full(len(row), 2.0)
        xy[vis == 0] = np.nan
        if not np.isfinite(xy).all():
            # Still return partial keypoints; ROI extractor zeroes NaN channels.
            pass
        return xy


class YOLOKeypointProvider:
    """Live YOLO26-pose detector wrapper (requires ``ultralytics>=8.4.0``)."""

    def __init__(
        self,
        weights: str = "yolo26s-pose.pt",
        device: str | None = None,
        conf: float = 0.25,
        imgsz: int = 640,
        num_kpts: int = NUM_KEYPOINTS,
    ):
        try:
            from ultralytics import YOLO
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise ImportError(
                "ultralytics>=8.4.0 is required for the YOLO keypoint provider. "
                "Install with: pip install -r requirements-yolo.txt"
            ) from exc

        self.device = device
        self.conf = conf
        self.imgsz = imgsz
        self.num_kpts = num_kpts
        self.model = YOLO(weights)

    def get(self, stem: str, image_gray: np.ndarray | None = None) -> np.ndarray:
        if image_gray is None:
            raise KeypointUnavailable(
                "YOLOKeypointProvider needs the loaded image array"
            )
        results = self.model.predict(
            source=image_gray,
            imgsz=self.imgsz,
            conf=self.conf,
            device=self.device,
            verbose=False,
        )
        if not results:
            raise KeypointUnavailable(f"YOLO returned no result for '{stem}'")
        r0 = results[0]
        if r0.keypoints is None or len(r0.keypoints) == 0:
            raise KeypointUnavailable(f"No hand/epiphysis keypoints detected for '{stem}'")

        # Pick the highest-confidence instance when several hands are present.
        idx = 0
        if r0.boxes is not None and len(r0.boxes.conf) > 0:
            idx = int(r0.boxes.conf.argmax().item())

        kp = r0.keypoints
        if getattr(kp, "xyn", None) is not None:
            xy = kp.xyn[idx].cpu().numpy().astype(np.float32)
        else:
            xy_px = kp.xy[idx].cpu().numpy().astype(np.float32)
            h, w = r0.orig_shape
            xy = xy_px / np.array([w, h], dtype=np.float32)

        if xy.shape[0] != self.num_kpts:
            raise KeypointUnavailable(
                f"Detector outputs {xy.shape[0]} keypoints but the pipeline expects "
                f"{self.num_kpts}. Train the stage-1 pose model on the 13-epiphysis "
                "dataset first (python -m boneage.train_pose)."
            )
        return xy


def build_provider(
    source: str,
    *,
    labels_dir: str | Path | None = None,
    cache_path: str | Path | None = None,
    pose_weights: str = "yolo26s-pose.pt",
    device: str | None = None,
    conf: float = 0.25,
    imgsz: int = 640,
) -> KeypointProvider:
    """Factory used by the training/evaluation/prediction CLIs."""
    source = source.lower()
    if source == "gt":
        if labels_dir is None:
            raise ValueError("--labels-dir is required for keypoint source 'gt'")
        return GTKeypointProvider(labels_dir)
    if source == "cache":
        if cache_path is None:
            raise ValueError("--keypoint-cache is required for source 'cache'")
        return NpzKeypointProvider(cache_path)
    if source == "yolo":
        return YOLOKeypointProvider(
            weights=pose_weights, device=device, conf=conf, imgsz=imgsz
        )
    raise ValueError(f"Unknown keypoint source: {source!r} (expected gt/cache/yolo)")
