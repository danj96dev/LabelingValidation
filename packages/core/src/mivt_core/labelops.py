"""Mask editing operations on a label array. Pure NumPy: no Qt, no jobs, no files.

Arrays are indexed z, y, x. A *plane axis* names the slice an operation works in, in the
display convention: 0 = sagittal (x fixed), 1 = coronal (y fixed), 2 = axial (z fixed).

Rules, the same for every tool:
- Painting writes the active label into background voxels and into voxels that already hold
  it. With `overwrite`, it also replaces other labels, except locked ones.
- Erasing clears voxels of the active label. With `overwrite`, it clears any label that is not
  locked.
- A locked active label is never painted or erased.

Every operation changes the array in place and returns a `Change` that holds only the touched
box, before and after, so undo costs memory in proportion to the edit, not the volume.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np
from scipy import ndimage

Box = tuple[slice, slice, slice]


@dataclass
class Change:
    box: Box
    before: np.ndarray
    after: np.ndarray

    @property
    def voxels(self) -> int:
        return int(np.count_nonzero(self.before != self.after))

    def undo(self, labels: np.ndarray) -> None:
        labels[self.box] = self.before

    def redo(self, labels: np.ndarray) -> None:
        labels[self.box] = self.after

    def label_deltas(self) -> dict[int, int]:
        """Voxel count change per label value (background included as 0)."""
        n = int(max(self.before.max(initial=0), self.after.max(initial=0))) + 1
        d = (np.bincount(self.after.ravel(), minlength=n).astype(np.int64)
             - np.bincount(self.before.ravel(), minlength=n))
        return {int(v): int(c) for v, c in enumerate(d) if c}


def _array_axis(plane_axis: int) -> int:
    return 2 - plane_axis


def _apply(labels: np.ndarray, box: Box, region: np.ndarray, value: int, erase: bool,
           overwrite: bool, locked: Iterable[int]) -> Change | None:
    locked = set(locked)
    if value in locked or not region.any():
        return None
    sub = labels[box]
    lock = np.isin(sub, list(locked)) if locked else np.zeros(sub.shape, bool)
    if erase:
        target = region & ((sub == value) | (overwrite & (sub != 0) & ~lock))
        new_value = 0
    else:
        target = region & ((sub == 0) | (sub == value) | (overwrite & ~lock))
        target &= sub != value
        new_value = value
    if not target.any():
        return None
    before = sub.copy()
    sub[target] = new_value
    return Change(box, before, sub.copy())


def disk_region(shape_zyx: Sequence[int], center_zyx: Sequence[int], plane_axis: int,
                diameter: int, spacing_xyz: Sequence[float]) -> tuple[Box, np.ndarray] | None:
    """A filled disc in the slice through `center_zyx`. `diameter` counts voxels along the
    finer in-plane axis; the disc is round in millimetres, so it stays round on anisotropic
    pixels. Returns the box and the region inside it, or None when it misses the array."""
    ax = _array_axis(plane_axis)
    sp_zyx = (spacing_xyz[2], spacing_xyz[1], spacing_xyz[0])
    in_plane = [a for a in range(3) if a != ax]
    fine = min(sp_zyx[a] for a in in_plane)
    r_mm = max(diameter, 1) / 2 * fine
    box, grids = [], []
    for a in range(3):
        c = int(center_zyx[a])
        if a == ax:
            if not 0 <= c < shape_zyx[a]:
                return None
            box.append(slice(c, c + 1))
            grids.append(np.zeros(1))
            continue
        h = int(np.floor(r_mm / sp_zyx[a] - 1e-9 + 0.5))
        lo, hi = max(c - h, 0), min(c + h + 1, shape_zyx[a])
        if lo >= hi:
            return None
        box.append(slice(lo, hi))
        grids.append((np.arange(lo, hi) - c) * sp_zyx[a])
    zz, yy, xx = np.meshgrid(*grids, indexing="ij")
    region = zz ** 2 + yy ** 2 + xx ** 2 <= r_mm ** 2 + 1e-9
    return tuple(box), region


def _segment_points(p0: Sequence[int], p1: Sequence[int], step: float) -> list[tuple[int, ...]]:
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    n = max(int(np.ceil(np.abs(p1 - p0).max() / max(step, 1e-6))), 1)
    pts = [tuple(int(round(v)) for v in p0 + (p1 - p0) * k / n) for k in range(n + 1)]
    return list(dict.fromkeys(pts))


def stroke(labels: np.ndarray, points_zyx: Sequence[Sequence[int]], plane_axis: int,
           diameter: int, spacing_xyz: Sequence[float], value: int, *, erase: bool = False,
           overwrite: bool = False, locked: Iterable[int] = ()) -> Change | None:
    """Brush (or eraser) along a polyline of voxel positions in one slice. Gaps between the
    points are filled, so fast mouse moves leave a continuous stroke."""
    if not points_zyx:
        return None
    pts = [tuple(int(v) for v in points_zyx[0])]
    step = max(diameter / 3, 1.0)
    for a, b in zip(points_zyx, points_zyx[1:], strict=False):
        pts += _segment_points(a, b, step)[1:]
    regions = [r for p in pts if (r := disk_region(labels.shape, p, plane_axis, diameter,
                                                   spacing_xyz)) is not None]
    if not regions:
        return None
    lo = [min(b[a].start for b, _ in regions) for a in range(3)]
    hi = [max(b[a].stop for b, _ in regions) for a in range(3)]
    box = tuple(slice(lo[a], hi[a]) for a in range(3))
    mask = np.zeros(tuple(hi[a] - lo[a] for a in range(3)), bool)
    for b, r in regions:
        mask[tuple(slice(b[a].start - lo[a], b[a].stop - lo[a]) for a in range(3))] |= r
    return _apply(labels, box, mask, value, erase, overwrite, locked)


def fill(labels: np.ndarray, seed_zyx: Sequence[int], plane_axis: int, value: int, *,
         overwrite: bool = False, locked: Iterable[int] = ()) -> Change | None:
    """Flood-fill, in the seed's slice, the 4-connected region of voxels equal to the seed
    voxel with the active label. Typical use: fill the inside of a drawn outline."""
    ax = _array_axis(plane_axis)
    seed = tuple(int(v) for v in seed_zyx)
    if any(not 0 <= s < n for s, n in zip(seed, labels.shape, strict=True)):
        return None
    old = int(labels[seed])
    if old == value or (old != 0 and (not overwrite or old in set(locked))):
        return None
    box = tuple(slice(seed[a], seed[a] + 1) if a == ax else slice(0, labels.shape[a])
                for a in range(3))
    plane = np.take(labels, seed[ax], axis=ax) == old
    comp, _ = ndimage.label(plane)  # default structure: 4-connected in 2D
    seed2d = tuple(s for a, s in enumerate(seed) if a != ax)
    region = np.expand_dims(comp == comp[seed2d], ax)
    return _apply(labels, box, region, value, False, overwrite, locked)


def combine(changes: Sequence[Change], labels: np.ndarray) -> Change | None:
    """One undo step for several changes applied in order (for example the parts of a
    stroke). `labels` must hold the state after the last change."""
    if not changes:
        return None
    lo = [min(c.box[a].start for c in changes) for a in range(3)]
    hi = [max(c.box[a].stop for c in changes) for a in range(3)]
    box = tuple(slice(lo[a], hi[a]) for a in range(3))
    after = labels[box].copy()
    before = after.copy()
    for c in reversed(changes):
        before[tuple(slice(c.box[a].start - lo[a], c.box[a].stop - lo[a]) for a in range(3))] \
            = c.before
    return Change(box, before, after)


class History:
    """Undo and redo stacks of changes. A new change clears the redo stack."""

    def __init__(self, limit_bytes: int = 512 * 2 ** 20):
        self.undo_stack: list[Change] = []
        self.redo_stack: list[Change] = []
        self.limit = limit_bytes

    def push(self, change: Change | None) -> None:
        if change is None:
            return
        self.undo_stack.append(change)
        self.redo_stack.clear()
        while len(self.undo_stack) > 1 and self.nbytes > self.limit:
            self.undo_stack.pop(0)

    @property
    def nbytes(self) -> int:
        return sum(c.before.nbytes * 2 for c in (*self.undo_stack, *self.redo_stack))

    def undo(self, labels: np.ndarray) -> Change | None:
        if not self.undo_stack:
            return None
        c = self.undo_stack.pop()
        c.undo(labels)
        self.redo_stack.append(c)
        return c

    def redo(self, labels: np.ndarray) -> Change | None:
        if not self.redo_stack:
            return None
        c = self.redo_stack.pop()
        c.redo(labels)
        self.undo_stack.append(c)
        return c
