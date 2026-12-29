"""Shared constants for the 13-epiphysis TW3-RUS style setup."""

NUM_KEYPOINTS = 13

# YOLO pose labels carry x, y, visibility per keypoint.
# visibility: 0 = missing, 1 = occluded, 2 = visible.
KEYPOINT_DIM = 3

IMG_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp")

# Default ImageNet-style channel statistics are *not* appropriate for 13
# stacked grayscale ROIs; 0.5/0.5 is a safer neutral default.
DEFAULT_MEAN = 0.5
DEFAULT_STD = 0.5
