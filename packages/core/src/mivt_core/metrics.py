"""Overlap metrics. M0 placeholder; the full spec lands in M1 (docs/reference/metrics.md)."""

from __future__ import annotations

import numpy as np
import SimpleITK as sitk


def dice(a: sitk.Image, b: sitk.Image, label: int = 1) -> float:
    """Dice coefficient for one label. Both masks empty is defined as 1.0."""
    x = sitk.GetArrayViewFromImage(a) == label
    y = sitk.GetArrayViewFromImage(b) == label
    denom = int(x.sum()) + int(y.sum())
    if denom == 0:
        return 1.0
    return float(2 * np.logical_and(x, y).sum() / denom)
