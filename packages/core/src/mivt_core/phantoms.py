"""Synthetic phantoms with analytically known properties (for tests and demos)."""

from __future__ import annotations

import math

import numpy as np
import SimpleITK as sitk


def sphere_mask(
    size: tuple[int, int, int] = (96, 96, 96),
    spacing: tuple[float, float, float] = (1.0, 1.0, 1.0),
    center_mm: tuple[float, float, float] | None = None,
    radius_mm: float = 30.0,
    label: int = 1,
) -> sitk.Image:
    """Binary sphere in physical space (identity direction, origin 0). Array order is z, y, x."""
    if center_mm is None:
        center_mm = tuple(s * sp / 2 for s, sp in zip(size, spacing, strict=True))
    zz, yy, xx = np.indices(size[::-1], dtype=np.float64)
    x = xx * spacing[0] - center_mm[0]
    y = yy * spacing[1] - center_mm[1]
    z = zz * spacing[2] - center_mm[2]
    arr = ((x * x + y * y + z * z) <= radius_mm**2).astype(np.uint8) * label
    img = sitk.GetImageFromArray(arr)
    img.SetSpacing(spacing)
    return img


def intensity_from_mask(mask: sitk.Image, seed: int = 0) -> sitk.Image:
    """CT-like intensity image: background -1000 HU, object 40 HU, Gaussian noise."""
    rng = np.random.default_rng(seed)
    arr = sitk.GetArrayFromImage(mask).astype(np.float32)
    img_arr = np.where(arr > 0, 40.0, -1000.0) + rng.normal(0, 20, arr.shape)
    img = sitk.GetImageFromArray(img_arr.astype(np.int16))
    img.CopyInformation(mask)
    return img


def analytic_dice_offset_spheres(radius: float, offset: float) -> float:
    """Dice of two equal spheres of radius r whose centres are d apart."""
    if offset >= 2 * radius:
        return 0.0
    lens = math.pi * (4 * radius + offset) * (2 * radius - offset) ** 2 / 12
    return lens / (4 / 3 * math.pi * radius**3)
