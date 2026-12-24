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

    @property
    def nbytes(self) -> int:
        return self.before.nbytes * 2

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


def _in_range(image: np.ndarray | None, window: tuple[float, float] | None, box: Box,
              region: np.ndarray) -> np.ndarray:
    """Limit a region to voxels whose intensity lies in `window` (inclusive)."""
    if image is None or window is None:
        return region
    lo, hi = window
    sub = image[box]
    return region & (sub >= lo) & (sub <= hi)


def _allowed(sub: np.ndarray, value: int, overwrite: bool, locked: set[int]) -> np.ndarray:
    """Voxels that painting `value` may write (the paint rule, without the region)."""
    ok = (sub == 0) | (sub == value)
    if overwrite:
        ok |= ~np.isin(sub, list(locked)) if locked else True
    return ok


def _bbox(mask: np.ndarray, offset: Sequence[int] = (0, 0, 0)) -> Box | None:
    """The smallest box holding every True voxel, shifted by `offset`."""
    if not mask.any():
        return None
    box = []
    for a in range(mask.ndim):
        other = tuple(i for i in range(mask.ndim) if i != a)
        idx = np.flatnonzero(mask.any(axis=other))
        box.append(slice(int(idx[0]) + offset[a], int(idx[-1]) + 1 + offset[a]))
    return tuple(box)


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
                diameter: int, spacing_xyz: Sequence[float], ball: bool = False
                ) -> tuple[Box, np.ndarray] | None:
    """A filled disc in the slice through `center_zyx`. `diameter` counts voxels along the
    finer in-plane axis; the disc is round in millimetres, so it stays round on anisotropic
    pixels. With `ball`, a sphere of the same radius (in mm) instead, across slices.
    Returns the box and the region inside it, or None when it misses the array."""
    ax = _array_axis(plane_axis)
    sp_zyx = (spacing_xyz[2], spacing_xyz[1], spacing_xyz[0])
    in_plane = [a for a in range(3) if a != ax]
    fine = min(sp_zyx[a] for a in in_plane)
    r_mm = max(diameter, 1) / 2 * fine
    box, grids = [], []
    for a in range(3):
        c = int(center_zyx[a])
        if a == ax and not ball:
            if not 0 <= c < shape_zyx[a]:
                return None
            box.append(slice(c, c + 1))
            grids.append(np.zeros(1))
            continue
        h = int(np.floor(r_mm / sp_zyx[a] - 1e-9 + 0.5))
        if a == ax and not 0 <= c < shape_zyx[a]:
            return None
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
           overwrite: bool = False, locked: Iterable[int] = (), ball: bool = False,
           image: np.ndarray | None = None, window: tuple[float, float] | None = None
           ) -> Change | None:
    """Brush (or eraser) along a polyline of voxel positions in one slice. Gaps between the
    points are filled, so fast mouse moves leave a continuous stroke. `ball` paints spheres
    across slices (the 3D brush). With `image` and `window`, only voxels whose intensity lies
    in the window change (the threshold-limited brush)."""
    if not points_zyx:
        return None
    pts = [tuple(int(v) for v in points_zyx[0])]
    step = max(diameter / 3, 1.0)
    for a, b in zip(points_zyx, points_zyx[1:], strict=False):
        pts += _segment_points(a, b, step)[1:]
    regions = [r for p in pts if (r := disk_region(labels.shape, p, plane_axis, diameter,
                                                   spacing_xyz, ball)) is not None]
    if not regions:
        return None
    lo = [min(b[a].start for b, _ in regions) for a in range(3)]
    hi = [max(b[a].stop for b, _ in regions) for a in range(3)]
    box = tuple(slice(lo[a], hi[a]) for a in range(3))
    mask = np.zeros(tuple(hi[a] - lo[a] for a in range(3)), bool)
    for b, r in regions:
        mask[tuple(slice(b[a].start - lo[a], b[a].stop - lo[a]) for a in range(3))] |= r
    mask = _in_range(image, window, box, mask)
    return _apply(labels, box, mask, value, erase, overwrite, locked)


def fill(labels: np.ndarray, seed_zyx: Sequence[int], plane_axis: int, value: int, *,
         overwrite: bool = False, locked: Iterable[int] = (), image: np.ndarray | None = None,
         window: tuple[float, float] | None = None) -> Change | None:
    """Flood-fill, in the seed's slice, the 4-connected region of voxels equal to the seed
    voxel with the active label. Typical use: fill the inside of a drawn outline. With
    `image` and `window`, the region also stays inside the intensity window."""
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
    if image is not None and window is not None:
        ip = np.take(image, seed[ax], axis=ax)
        plane &= (ip >= window[0]) & (ip <= window[1])
        if not plane[tuple(s for a, s in enumerate(seed) if a != ax)]:
            return None
    comp, _ = ndimage.label(plane)  # default structure: 4-connected in 2D
    seed2d = tuple(s for a, s in enumerate(seed) if a != ax)
    region = np.expand_dims(comp == comp[seed2d], ax)
    return _apply(labels, box, region, value, False, overwrite, locked)


def grow(labels: np.ndarray, image: np.ndarray, seed_zyx: Sequence[int], value: int,
         tolerance: float, *, plane_axis: int | None = None, overwrite: bool = False,
         locked: Iterable[int] = (), max_voxels: int | None = None) -> Change | None:
    """Region growing: from the seed, the face-connected voxels whose intensity is within
    `tolerance` of the seed's (the mean of its 3x3x3 neighbourhood, so noise matters less)
    and that painting may write. In the seed's slice when `plane_axis` is given, else in 3D.
    Growth never passes through voxels the paint rule protects. `max_voxels` stops a leak
    into the whole volume: nothing changes and None is returned when the region is larger."""
    seed = tuple(int(v) for v in seed_zyx)
    if any(not 0 <= s < n for s, n in zip(seed, labels.shape, strict=True)):
        return None
    locked = set(locked)
    if value in locked:
        return None
    if plane_axis is None:
        box = tuple(slice(0, n) for n in labels.shape)
    else:
        ax = _array_axis(plane_axis)
        box = tuple(slice(seed[a], seed[a] + 1) if a == ax else slice(0, labels.shape[a])
                    for a in range(3))
    nb = tuple(slice(max(s - 1, 0), s + 2) for s in seed)
    level = float(image[nb].mean())
    sub, isub = labels[box], image[box]
    cand = (np.abs(isub - level) <= tolerance) & _allowed(sub, value, overwrite, locked)
    local = tuple(s - b.start for s, b in zip(seed, box, strict=True))
    if not cand[local]:
        return None
    region = _component(cand, local)
    if max_voxels is not None and int(region.sum()) > max_voxels:
        return None
    rbox = _bbox(region)
    full = tuple(slice(b.start + r.start, b.start + r.stop) for b, r in zip(box, rbox,
                                                                             strict=True))
    return _apply(labels, full, region[rbox], value, False, overwrite, locked)


def _component(mask: np.ndarray, seed: Sequence[int]) -> np.ndarray:
    """The face-connected component of `mask` holding `seed`."""
    import SimpleITK as sitk

    # ConnectedComponent (multi-threaded) is several times faster than a seeded flood fill
    # on large regions; face connectivity (fullyConnected=False) limits leaks.
    img = sitk.GetImageFromArray(mask.view(np.uint8))
    comp = sitk.GetArrayViewFromImage(sitk.ConnectedComponent(img, False))
    return comp == comp[tuple(int(v) for v in seed)]


def interpolate(labels: np.ndarray, value: int, plane_axis: int, *, overwrite: bool = False,
                locked: Iterable[int] = ()) -> Change | None:
    """Fill the empty slices between painted slices of `value`, along the axis normal to
    `plane_axis` (shape-based interpolation: the signed distance maps of the two painted
    slices around each gap are blended linearly). Painted slices stay as they are; the paint
    rule applies to the filled voxels. None when fewer than two slices hold the label or
    there is no gap."""
    ax = _array_axis(plane_axis)
    m = labels == value
    other = tuple(a for a in range(3) if a != ax)
    ks = np.flatnonzero(m.any(axis=other))
    gaps = [(int(a), int(b)) for a, b in zip(ks, ks[1:], strict=False) if b - a > 1]
    if not gaps or value in set(locked):
        return None
    changes = []
    for k0, k1 in gaps:
        s0, s1 = np.take(m, k0, axis=ax), np.take(m, k1, axis=ax)
        pbox = _bbox(s0 | s1)
        d0, d1 = _signed_distance(s0[pbox]), _signed_distance(s1[pbox])
        region = np.zeros((k1 - k0 - 1, *d0.shape), bool)
        for i, k in enumerate(range(k0 + 1, k1)):
            t = (k - k0) / (k1 - k0)
            region[i] = (1 - t) * d0 + t * d1 < 0
        region = np.moveaxis(region, 0, ax)
        it = iter(pbox)
        box = tuple(slice(k0 + 1, k1) if a == ax else next(it) for a in range(3))
        c = _apply(labels, box, region, value, False, overwrite, locked)
        if c is not None:
            changes.append(c)
    return combine(changes, labels)


def _signed_distance(mask: np.ndarray) -> np.ndarray:
    """Negative inside, positive outside, in voxels (pixel centres), 0 never reached."""
    if not mask.any():
        return np.full(mask.shape, np.inf)
    pad = np.pad(mask, 1)  # so a mask touching the box edge still has an outside
    out = ndimage.distance_transform_edt(~pad) - ndimage.distance_transform_edt(pad)
    return out[1:-1, 1:-1]


def remove_islands(labels: np.ndarray, value: int, *, keep_largest: bool = False,
                   min_voxels: int = 0, locked: Iterable[int] = ()) -> Change | None:
    """Erase pieces of `value` (26-connected, as the verification counts components): all but
    the largest with `keep_largest`, else those smaller than `min_voxels`."""
    if value in set(locked):
        return None
    box = _bbox(labels == value)
    if box is None:
        return None
    m = labels[box] == value
    comp, n = ndimage.label(m, structure=np.ones((3, 3, 3), bool))
    if n < 2 and not min_voxels:
        return None
    sizes = np.bincount(comp.ravel())
    sizes[0] = 0
    if keep_largest:
        drop = np.ones(n + 1, bool)
        drop[int(np.argmax(sizes))] = False
    else:
        drop = sizes < min_voxels
    drop[0] = False
    region = drop[comp]
    return _apply(labels, box, region, value, True, False, locked)


def fill_holes(labels: np.ndarray, value: int, plane_axis: int, *, overwrite: bool = False,
               locked: Iterable[int] = ()) -> Change | None:
    """Fill the holes of `value` in each slice of the plane `plane_axis`: the voxels that the
    label encloses in that slice (vessels inside a grown lung, say). Slice by slice, because in
    3D most such holes are open at one end. Follows the paint rule: other labels are filled
    only with `overwrite`, locked ones never."""
    locked = set(locked)
    if value in locked:
        return None
    box = _bbox(labels == value)
    if box is None:
        return None
    m = np.pad(labels[box] == value, 1)  # so holes in the first and last slices count
    ax = _array_axis(plane_axis)
    st = np.zeros((3, 3, 3), bool)  # face neighbours within the slice only
    for a in range(3):
        if a != ax:
            idx = [1, 1, 1]
            idx[a] = slice(None)
            st[tuple(idx)] = True
    inside = ndimage.binary_fill_holes(m, structure=st)[1:-1, 1:-1, 1:-1]
    region = inside & ~m[1:-1, 1:-1, 1:-1] & _allowed(labels[box], value, overwrite, locked)
    if not region.any():
        return None
    return _apply(labels, box, region, value, False, overwrite, locked)


def relabel(labels: np.ndarray, source: int, target: int, *,
            locked: Iterable[int] = ()) -> Change | None:
    """Every voxel of `source` becomes `target` (0 clears the label). Merging two labels is
    relabelling one into the other. Refused (None) when either label is locked."""
    locked = set(locked)
    if source == target or source in locked or target in locked or source == 0:
        return None
    box = _bbox(labels == source)
    if box is None:
        return None
    sub = labels[box]
    before = sub.copy()
    sub[sub == source] = target
    return Change(box, before, sub.copy())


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
        # any entry with `nbytes`, `undo(labels)` and `redo(labels)`: the desktop also keeps
        # object edits here, so one Ctrl+Z history covers masks and objects
        return sum(c.nbytes for c in (*self.undo_stack, *self.redo_stack))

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
