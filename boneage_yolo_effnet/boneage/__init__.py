"""Bone-age assessment pipeline: YOLO26-pose epiphysis localization +
EfficientNet ROI regression.

This package is a corrected, runnable re-implementation of the schematic code
in the referenced Doubao thread. Key fixes versus that thread:

* correct Ultralytics pose label format (class cx cy w h + kpt x y v);
* correct YOLO26 weight names (``yolo26s-pose.pt``, no extra "v");
* keypoints are precomputed/cached instead of running a GPU model inside
  ``Dataset.__getitem__`` under multiple DataLoader workers;
* 13 grayscale ROIs are stacked into exactly 13 channels (no 39-channel bug);
* CSV loading keeps zero-padded ids (``001``) and tolerates a missing header;
* mixed-precision training uses autocast + GradScaler with fp32 master weights;
* checkpoints carry the full preprocessing/model configuration for inference.
"""

__version__ = "1.0.0"
