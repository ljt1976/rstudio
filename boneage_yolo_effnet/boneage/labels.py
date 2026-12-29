"""Robust loading of bone-age CSV tables and YOLO-pose label files.

CSV conventions supported (the thread's examples mix these):

* no header, zero-padded ids:       ``001,84``
* with header:                      ``image_id,age_month``
* ids with or without extension:    ``001.jpg,84``

Pose label convention (the *valid* Ultralytics format)::

    class cx cy w h  x1 y1 v1  x2 y2 v2 ... x13 y13 v13

All coordinates are normalized to [0, 1]. The thread's
``class x1 y1 ... x13 y13`` (no bounding box, no visibility) is NOT parseable
by Ultralytics and must not be used.
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Dict, Any

import numpy as np
import pandas as pd

from .constants import NUM_KEYPOINTS, KEYPOINT_DIM, IMG_EXTS


def load_age_table(csv_path: str | Path) -> pd.DataFrame:
    """Return a DataFrame with columns ``stem`` (str) and ``age_month`` (float).

    The first row is always read as data; if it is actually a header its
    non-numeric age becomes NaN and the row is dropped. Ids are forced to
    string so ``001`` is not turned into ``1``.
    """
    csv_path = Path(csv_path)
    df = pd.read_csv(
        csv_path,
        header=None,
        names=["image_id", "age_month"],
        dtype={"image_id": str},
    )
    df["image_id"] = df["image_id"].astype(str).str.strip()
    df["age_month"] = pd.to_numeric(df["age_month"], errors="coerce")
    df = df.dropna(subset=["age_month"])
    df = df[df["age_month"] > 0]

    # Normalize "001.jpg" / "001" / "/path/001.png" -> "001".
    def _to_stem(raw: str) -> str:
        name = Path(raw).name
        lower = name.lower()
        for ext in IMG_EXTS:
            if lower.endswith(ext):
                return name[: -len(ext)]
        return name

    df["stem"] = df["image_id"].map(_to_stem)
    df = df[df["stem"].str.len() > 0]
    df = df.drop_duplicates(subset=["stem"], keep="first")
    return df[["stem", "age_month"]].reset_index(drop=True)


def find_image(images_dir: str | Path, stem: str) -> Path | None:
    """Locate ``stem`` with any supported image extension (case-insensitive)."""
    images_dir = Path(images_dir)
    for ext in IMG_EXTS:
        candidate = images_dir / f"{stem}{ext}"
        if candidate.exists():
            return candidate
    # Fallback: case-insensitive directory scan (small datasets / mismatched case).
    if images_dir.exists():
        for p in images_dir.iterdir():
            if p.is_file() and p.stem == stem and p.suffix.lower() in IMG_EXTS:
                return p
    return None


def parse_pose_label(
    label_path: str | Path, num_kpts: int = NUM_KEYPOINTS
) -> List[Dict[str, Any]]:
    """Parse a YOLO-pose ``.txt`` file into a list of instances.

    Each instance is ``{"bbox": (cx, cy, w, h), "kpts": ndarray (K, 3)}``
    where the three columns are x, y, visibility. Labels without visibility
    (2 values per keypoint, ``kpt_shape: [K, 2]``) are accepted and assumed
    visible (2).
    """
    label_path = Path(label_path)
    instances: List[Dict[str, Any]] = []
    if not label_path.exists():
        return instances

    for raw_line in label_path.read_text(encoding="utf-8").splitlines():
        parts = raw_line.split()
        if not parts or parts[0].startswith("#"):
            continue
        values = np.asarray(parts, dtype=np.float64)
        if values.size < 5:
            continue
        cls = int(values[0])
        cx, cy, w, h = values[1:5]
        rest = values[5:]

        if rest.size == num_kpts * KEYPOINT_DIM:
            kpts = rest.reshape(num_kpts, KEYPOINT_DIM)
        elif rest.size == num_kpts * 2:
            xy = rest.reshape(num_kpts, 2)
            vis = np.full((num_kpts, 1), 2.0)
            kpts = np.concatenate([xy, vis], axis=1)
        else:
            # Wrong keypoint count / malformed row: skip rather than misalign.
            continue

        instances.append(
            {
                "cls": cls,
                "bbox": (float(cx), float(cy), float(w), float(h)),
                "kpts": kpts.astype(np.float32),
            }
        )
    return instances


def pick_largest_instance(instances: List[Dict[str, Any]]) -> Dict[str, Any] | None:
    """Pick the instance with the largest normalized bounding-box area."""
    if not instances:
        return None
    return max(instances, key=lambda it: max(it["bbox"][2], 0.0) * max(it["bbox"][3], 0.0))


def bbox_from_keypoints(
    kpts_xy: np.ndarray, margin: float = 0.03
) -> tuple[float, float, float, float]:
    """Build a normalized YOLO bbox (cx, cy, w, h) around visible keypoints."""
    xy = np.asarray(kpts_xy, dtype=np.float64)
    finite = np.isfinite(xy).all(axis=1)
    if finite.any():
        x_min, y_min = xy[finite].min(axis=0)
        x_max, y_max = xy[finite].max(axis=0)
    else:
        x_min = y_min = 0.4
        x_max = y_max = 0.6
    x_min = max(0.0, x_min - margin)
    y_min = max(0.0, y_min - margin)
    x_max = min(1.0, x_max + margin)
    y_max = min(1.0, y_max + margin)
    cx, cy = (x_min + x_max) / 2.0, (y_min + y_max) / 2.0
    return cx, cy, x_max - x_min, y_max - y_min


def write_pose_label(
    label_path: str | Path,
    kpts_xy: np.ndarray,
    visibility: np.ndarray | None = None,
    class_id: int = 0,
    margin: float = 0.03,
) -> None:
    """Write one YOLO-pose label row (used by the synthetic generator)."""
    label_path = Path(label_path)
    label_path.parent.mkdir(parents=True, exist_ok=True)
    kpts_xy = np.asarray(kpts_xy, dtype=np.float64)
    if visibility is None:
        visibility = np.full(kpts_xy.shape[0], 2.0)
    cx, cy, w, h = bbox_from_keypoints(kpts_xy, margin=margin)

    tokens = [str(class_id), f"{cx:.6f}", f"{cy:.6f}", f"{w:.6f}", f"{h:.6f}"]
    for (x, y), v in zip(kpts_xy, visibility):
        tokens += [f"{x:.6f}", f"{y:.6f}", f"{int(v)}"]
    label_path.write_text(" ".join(tokens) + "\n", encoding="utf-8")
