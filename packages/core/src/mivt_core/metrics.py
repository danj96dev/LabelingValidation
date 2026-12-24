"""Segmentation metrics, implemented exactly as specified in docs/reference/metrics.md.

All functions take boolean arrays in SimpleITK array order (z, y, x) and spacing in
(x, y, z) mm, i.e. `img.GetSpacing()`. Computation is float64. A 2D image is a one-slice
volume: its boundary is taken in the plane (MET-2D). Without a known pixel spacing the
caller passes spacing 1 and the lengths are pixels.
Bump METRIC_SPEC_VERSION when any definition changes.
"""

from __future__ import annotations

import numpy as np
import SimpleITK as sitk
from scipy import ndimage

METRIC_SPEC_VERSION = "2"  # 2: one-slice volumes use in-plane boundaries

LIMITATIONS = [
    "Surface distances are measured between boundary-voxel centres (face connectivity), "
    "not between continuous surfaces; expect errors up to about one voxel diagonal.",
    "NSD weights boundary voxels equally rather than by surface area; anisotropic grids bias it.",
    "Masks must share the same voxel grid; no resampling is performed.",
]

_FACE = ndimage.generate_binary_structure(3, 1)
_FULL = ndimage.generate_binary_structure(3, 3)
_FACE_2D = _FACE.copy()
_FACE_2D[0], _FACE_2D[2] = False, False   # in-plane neighbours only


def voxel_volume_ml(spacing_xyz) -> float:
    return float(np.prod(spacing_xyz)) / 1000.0


def boundary(mask: np.ndarray) -> np.ndarray:
    """MET-SURF: foreground voxels with a face-neighbour in background or outside the array.
    MET-2D: in a one-slice volume only the in-plane neighbours count (otherwise every pixel
    would touch the outside above and below)."""
    flat = mask.ndim == 3 and mask.shape[0] == 1
    eroded = ndimage.binary_erosion(mask, structure=_FACE_2D if flat else _FACE, border_value=0)
    return mask & ~eroded


def components(mask: np.ndarray) -> int:
    """Connected components with full (26) connectivity."""
    return int(ndimage.label(mask, structure=_FULL)[1])


def bbox_index(mask: np.ndarray) -> list[int] | None:
    """Inclusive bounding box as [x0, y0, z0, x1, y1, z1] in index space."""
    idx = np.argwhere(mask)
    if idx.size == 0:
        return None
    lo, hi = idx.min(0), idx.max(0)
    return [int(lo[2]), int(lo[1]), int(lo[0]), int(hi[2]), int(hi[1]), int(hi[0])]


def _crop_pair(a: np.ndarray, b: np.ndarray):
    """Crop to the union bounding box plus a one-voxel margin; exact for all surface metrics.

    Returns the cropped arrays and the (z, y, x) offset of the crop.
    """
    idx = np.argwhere(a | b)
    lo = np.maximum(idx.min(0) - 1, 0)
    hi = np.minimum(idx.max(0) + 2, a.shape)
    sl = tuple(slice(int(lo_), int(hi_)) for lo_, hi_ in zip(lo, hi, strict=True))
    return a[sl], b[sl], lo


def surface_points(a: np.ndarray, b: np.ndarray, spacing_xyz):
    """Directed distances plus the (z, y, x) index of each boundary voxel they belong to.

    Returns (d_ab, d_ba, idx_a, idx_b). Both masks must be non-empty.
    """
    a, b, offset = _crop_pair(a, b)
    sampling = tuple(float(s) for s in spacing_xyz[::-1])
    ba, bb = boundary(a), boundary(b)
    dist_to_b = ndimage.distance_transform_edt(~bb, sampling=sampling)
    dist_to_a = ndimage.distance_transform_edt(~ba, sampling=sampling)
    return dist_to_b[ba], dist_to_a[bb], np.argwhere(ba) + offset, np.argwhere(bb) + offset


def surface_distances(a: np.ndarray, b: np.ndarray, spacing_xyz) -> tuple[np.ndarray, np.ndarray]:
    """Directed distances (mm): every boundary voxel of a -> nearest boundary voxel of b, and back.

    Both masks must be non-empty.
    """
    d_ab, d_ba, _, _ = surface_points(a, b, spacing_xyz)
    return d_ab, d_ba


def compare(pred: np.ndarray, ref: np.ndarray, spacing_xyz, nsd_tolerance_mm: float) -> dict:
    """All comparison metrics for one label. Empty-mask rules follow the spec (MET-EMPTY).

    `hd_index` is the (z, y, x) index of the boundary voxel realising HD, or None.
    """
    n_p, n_r = int(pred.sum()), int(ref.sum())
    vml = voxel_volume_ml(spacing_xyz)
    out = {
        "volume_diff_ml": (n_p - n_r) * vml,
        "volume_diff_rel": (n_p - n_r) / n_r if n_r else None,
        "nsd_tolerance_mm": float(nsd_tolerance_mm),
    }
    if n_p == 0 and n_r == 0:
        return out | {"dice": 1.0, "jaccard": 1.0, "hd_mm": 0.0, "hd95_mm": 0.0,
                      "assd_mm": 0.0, "nsd": 1.0, "hd_index": None}
    if n_p == 0 or n_r == 0:
        return out | {"dice": 0.0, "jaccard": 0.0, "hd_mm": None, "hd95_mm": None,
                      "assd_mm": None, "nsd": 0.0, "hd_index": None}

    inter = int(np.logical_and(pred, ref).sum())
    d_pr, d_rp, i_p, i_r = surface_points(pred, ref, spacing_xyz)
    n_surf = d_pr.size + d_rp.size
    worst = i_p[int(np.argmax(d_pr))] if d_pr.max() >= d_rp.max() else i_r[int(np.argmax(d_rp))]
    return out | {
        "hd_index": [int(v) for v in worst],
        "dice": 2.0 * inter / (n_p + n_r),
        "jaccard": inter / (n_p + n_r - inter),
        "hd_mm": float(max(d_pr.max(), d_rp.max())),
        "hd95_mm": float(max(np.percentile(d_pr, 95), np.percentile(d_rp, 95))),
        "assd_mm": float((d_pr.sum() + d_rp.sum()) / n_surf),
        "nsd": float(
            ((d_pr <= nsd_tolerance_mm).sum() + (d_rp <= nsd_tolerance_mm).sum()) / n_surf
        ),
    }


def dice(a: sitk.Image, b: sitk.Image, label: int = 1) -> float:
    """Convenience wrapper on images (used by the smoke job)."""
    x = sitk.GetArrayViewFromImage(a) == label
    y = sitk.GetArrayViewFromImage(b) == label
    return compare(x, y, a.GetSpacing(), 1.0)["dice"]


def label_diff(old: np.ndarray, new: np.ndarray, per_voxel: float) -> list[dict]:
    """What changed per label between two masks on the same grid (two versions of a case):
    size before and after, added and removed size, and Dice between the two. `per_voxel` is
    the size of one voxel in the unit wanted (mL for volumes: `voxel_volume_ml`; mm² or 1 for
    pixels in 2D). Labels with no voxels in either mask are left out."""
    if old.shape != new.shape:
        raise ValueError(f"masks differ in shape: {old.shape} and {new.shape}")
    labels = sorted(({int(v) for v in np.unique(old)} | {int(v) for v in np.unique(new)}) - {0})
    out = []
    for lab in labels:
        a, b = old == lab, new == lab
        n_a, n_b = int(a.sum()), int(b.sum())
        inter = int(np.logical_and(a, b).sum())
        out.append({
            "label": lab,
            "old": n_a * per_voxel,
            "new": n_b * per_voxel,
            "added": (n_b - inter) * per_voxel,
            "removed": (n_a - inter) * per_voxel,
            "dice": 2.0 * inter / (n_a + n_b),
        })
    return out
