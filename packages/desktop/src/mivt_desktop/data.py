"""Cases on disk and the display-ready data derived from them. No Qt widgets here.

Display space: every volume is reoriented to LPS with an axis-aligned direction
(`sitk.DICOMOrient`), so VTK can treat it as an origin + spacing grid. Physical positions are
unchanged by the reorientation, so finding locations (LPS mm) map directly.

A 2D image (PNG, JPEG, TIFF, a single DICOM image) is a one-slice volume here. Without a
pixel spacing its grid has spacing 1, so "mm" positions are pixel positions: the UI then says
px, never mm (see `CaseData.info`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import SimpleITK as sitk
from scipy import ndimage

from mivt_core import dataset as _ds
from mivt_core.io import ImageInfo, as_scalar, as_volume, image_info, read_image, read_mask
from mivt_core.metrics import boundary
from mivt_core.objects import ObjectSet, read_objects

# Overlay codes in the uint8 display volume. 1..199 are label ids.
CODE_MISSED_STRIPE = 201   # reference-only voxel on a hatch stripe
CODE_MISSED = 202          # reference-only voxel between stripes
CODE_EXTRA = 210           # prediction-only voxel between stripes
CODE_EXTRA_STRIPE = 211    # prediction-only voxel on the opposite-diagonal stripe
CODE_REF_OUTLINE = 220     # reference boundary (outline mode)

# Discovery lives in core (the CLI and projects use it too); re-exported for the UI.
CaseRef = _ds.CaseRef
discover = _ds.discover


def image_source(ref: CaseRef) -> str:
    """"DICOM CT · arterial · 101 images", "NIfTI", or "" when there is no image. Never shows
    patient identifiers."""
    if ref.image is None:
        return ""
    if ref.image.is_dir():
        from mivt_core.dicom import list_series

        series = list_series(ref.image)
        if not series:
            return "DICOM (no image series)"
        shown = next((s for s in series if s.uid == ref.image_series), series[0])
        more = (f" · {len(series)} series (Case ▸ Choose series)" if len(series) > 1 else "")
        return f"DICOM {shown.summary}{more}"
    if ref.image.name.lower().endswith((".nii", ".nii.gz")):
        return "NIfTI"
    return {".jpg": "JPEG", ".jpeg": "JPEG", ".tif": "TIFF", ".tiff": "TIFF"}.get(
        ref.image.suffix.lower(), ref.image.suffix.lstrip(".").upper())


def _orient(img: sitk.Image) -> sitk.Image:
    out = sitk.DICOMOrient(img, "LPS")
    return out


@dataclass
class CaseData:
    ref: CaseRef
    image: np.ndarray            # z, y, x float32 (or the prediction if no image)
    prediction: np.ndarray       # z, y, x uint16 labels
    reference: np.ndarray | None
    spacing: tuple[float, float, float]   # x, y, z mm
    origin: tuple[float, float, float]    # LPS mm of voxel (0,0,0)
    oblique: bool
    labels: list[int]
    intensity_range: tuple[float, float]
    source: str = ""             # where the image came from, for the status bar
    # How to put an edited mask back on the grid it came from (see `mask_image`).
    display_direction: tuple = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
    source_orientation: str = "LPS"
    source_grid: tuple | None = None   # (size, spacing, origin, direction) of the source
    info: ImageInfo = ImageInfo()      # 2D or 3D, colour, units
    rgb: np.ndarray | None = None      # z, y, x, 3 uint8 for colour images (display only)
    note: str = ""                     # how the mask was read, when worth saying
    objects: ObjectSet = field(default_factory=ObjectSet)  # boxes, points, ... and case tags
    ref_objects: ObjectSet | None = None                   # reference objects, Review mode
    overlays: dict[str, np.ndarray] = field(default_factory=dict)  # mode -> uint8 code volume
    # Overview ruler data per axis (0=x sagittal, 1=y coronal, 2=z axial): per-slice counts.
    missed: dict[int, np.ndarray] = field(default_factory=dict)
    extra: dict[int, np.ndarray] = field(default_factory=dict)
    extent: dict[int, np.ndarray] = field(default_factory=dict)

    @property
    def dims(self) -> int:
        return self.info.dims

    @property
    def per_voxel(self) -> float:
        """Size of one voxel in `info.size_unit` (mL, mm² or 1 pixel)."""
        return self.info.size_per_voxel(self.spacing)

    def length(self, mm: float) -> str:
        """A length for display: mm, or pixels when the image has no spacing."""
        return f"{mm:.1f} mm" if self.info.spacing_known else f"{mm:.0f} px"

    @property
    def shape_xyz(self) -> tuple[int, int, int]:
        z, y, x = self.prediction.shape
        return x, y, z

    def center_mm(self) -> tuple[float, float, float]:
        return tuple(o + (n - 1) * s / 2 for o, n, s in
                     zip(self.origin, self.shape_xyz, self.spacing, strict=True))

    def to_index(self, p_mm) -> tuple[int, int, int]:
        """LPS mm -> clamped voxel index (x, y, z)."""
        return tuple(int(np.clip(round((p - o) / s), 0, n - 1)) for p, o, s, n in
                     zip(p_mm, self.origin, self.spacing, self.shape_xyz, strict=True))

    def to_mm(self, idx_xyz) -> tuple[float, float, float]:
        return tuple(o + i * s for i, o, s in zip(idx_xyz, self.origin, self.spacing, strict=True))

    def label_centroid_mm(self, label: int) -> tuple[float, float, float] | None:
        m = self.prediction == label
        if not m.any() and self.reference is not None:
            m = self.reference == label
        if not m.any():
            return None
        z, y, x = ndimage.center_of_mass(m)
        return self.to_mm((x, y, z))


def _default_window(image: np.ndarray) -> tuple[float, float]:
    """Robust display range. When a dark background (air, padding) dominates one end of the
    histogram, window on the foreground instead, so tissue contrast is visible on open."""
    sample = image[::2, ::2, ::2] if image.size > 2_000_000 else image
    lo, hi = np.percentile(sample, [0.5, 99.5])
    if hi <= lo:
        return float(lo), float(lo) + 1.0
    fg = sample[sample > lo + 0.25 * (hi - lo)]
    if 0.05 * sample.size < fg.size < 0.95 * sample.size:
        f_lo, f_hi = np.percentile(fg, [1.0, 99.5])
        pad = 0.5 * (f_hi - f_lo)
        return float(f_lo - pad), float(f_hi + pad)
    return float(lo), float(hi)


def _to_uint8(arr: np.ndarray) -> np.ndarray:
    """Colour pixels as 0..255 (16-bit colour TIFFs are scaled down)."""
    if arr.dtype == np.uint8:
        return arr
    hi = float(arr.max(initial=0)) or 1.0
    return (arr.astype(np.float32) * (255.0 / hi)).clip(0, 255).astype(np.uint8)


def read_mask_lps(path) -> np.ndarray:
    """A saved mask (any version) as a z, y, x label array in display orientation."""
    return sitk.GetArrayFromImage(_orient(as_volume(read_mask(path)[0]))).astype(np.uint16)


def mask_suffix(d: CaseData) -> str:
    """File type for a saved mask: PNG for 2D image files, NIfTI otherwise."""
    return ".png" if d.source_grid is not None and len(d.source_grid[0]) == 2 else ".nii.gz"


def load_case(ref: CaseRef) -> CaseData:
    """Read, reorient and derive everything the views need. Runs off the UI thread."""
    if ref.prediction is None and ref.image is None:
        raise ValueError(f"case {ref.id} has neither an image nor a mask")
    raw_image = read_image(ref.image, ref.image_series) if ref.image is not None else None
    note = ""
    if ref.prediction is not None:
        raw, note = read_mask(ref.prediction)
        note = note or ""
    else:
        raw = raw_image
    info = image_info(ref.image if ref.image is not None else ref.prediction,
                      raw_image if raw_image is not None else raw, ref.image_series)
    raw3 = as_volume(raw)  # 2D images are one-slice volumes from here on
    pred_img = _orient(raw3)
    raw_dir = np.array(raw3.GetDirection()).reshape(3, 3)
    oblique = bool(np.max(np.abs(np.abs(raw_dir) - np.round(np.abs(raw_dir)))) > 1e-3)
    if ref.prediction is not None:
        pred = sitk.GetArrayFromImage(pred_img).astype(np.uint16)
    else:  # no mask yet: an empty one on the image grid
        pred = np.zeros(sitk.GetArrayViewFromImage(pred_img).shape[:3], np.uint16)

    ref_arr = None
    if ref.reference is not None:
        r_img = _orient(as_volume(read_mask(ref.reference)[0]))
        if r_img.GetSize() == pred_img.GetSize():
            ref_arr = sitk.GetArrayFromImage(r_img).astype(np.uint16)

    rgb = None
    image = pred.astype(np.float32)
    if raw_image is not None:
        im = _orient(as_volume(raw_image))
        if im.GetSize() == pred_img.GetSize():
            if info.components > 1:  # colour: shown as is; tools work on its brightness
                rgb = np.ascontiguousarray(_to_uint8(sitk.GetArrayFromImage(im))[..., :3])
            image = sitk.GetArrayFromImage(as_scalar(im)).astype(np.float32)
            if info.invert:  # MONOCHROME1: low values are bright
                image = image.max() + image.min() - image
    lo, hi = (0.0, 255.0) if rgb is not None else _default_window(image)

    labels = sorted({int(v) for v in np.unique(pred)} - {0})
    if ref_arr is not None:
        labels = sorted(set(labels) | ({int(v) for v in np.unique(ref_arr)} - {0}))

    source = image_source(ref)
    if info.dims == 2:  # "PNG · colour · 1024 × 768 px · no pixel spacing"
        z, y, x = pred.shape
        parts = [source, "colour" if rgb is not None else "",
                 f"{x} × {y} px", "" if info.spacing_known else "no pixel spacing",
                 "inverted (MONOCHROME1)" if info.invert else ""]
        source = " · ".join(p for p in parts if p)
    data = CaseData(ref=ref, image=image, prediction=pred, reference=ref_arr,
                    spacing=tuple(pred_img.GetSpacing()), origin=tuple(pred_img.GetOrigin()),
                    oblique=oblique, labels=labels, intensity_range=(float(lo), float(hi)),
                    source=source, display_direction=tuple(pred_img.GetDirection()),
                    source_orientation=sitk.DICOMOrientImageFilter
                    .GetOrientationFromDirectionCosines(raw3.GetDirection()),
                    source_grid=(raw.GetSize(), raw.GetSpacing(), raw.GetOrigin(),
                                 raw.GetDirection()),
                    info=info, rgb=rgb, note=note)
    for path, key in ((ref.prediction_objects, "objects"), (ref.reference_objects,
                                                           "ref_objects")):
        if path is not None and Path(path).is_file():
            try:
                setattr(data, key, read_objects(path))
            except (OSError, ValueError) as exc:
                data.note = "; ".join(x for x in (data.note, f"{Path(path).name} not read: "
                                                  f"{str(exc).splitlines()[0]}") if x)
    _build_overlays(data)
    return data


def mask_image(d: CaseData, labels: np.ndarray | None = None) -> sitk.Image:
    """The (edited) label array as an image on the case's source grid: the display
    reorientation undone, then the source geometry copied exactly, so the mask passes the
    project's grid check and verification sees it as stored."""
    arr = d.prediction if labels is None else labels
    dtype = np.uint8 if int(arr.max(initial=0)) < 256 else np.uint16
    img = sitk.GetImageFromArray(arr.astype(dtype, copy=False))
    img.SetSpacing(d.spacing)
    img.SetOrigin(d.origin)
    img.SetDirection(d.display_direction)
    out = sitk.DICOMOrient(img, d.source_orientation)
    if d.source_grid is not None and len(d.source_grid[0]) == 2:  # back to a 2D image
        out = out[:, :, 0]
    if d.source_grid is not None:
        size, spacing, origin, direction = d.source_grid
        if tuple(out.GetSize()) != tuple(size):
            raise ValueError(f"mask size {out.GetSize()} does not match the source {size}")
        out.SetSpacing(spacing)
        out.SetOrigin(origin)
        out.SetDirection(direction)
    return out


def refresh_overlays(d: CaseData) -> None:
    """Rebuild the derived overlays and ruler counts after the mask changed."""
    d.labels = sorted(set(d.labels) | ({int(v) for v in np.unique(d.prediction)} - {0}))
    d.overlays.clear()
    _build_overlays(d)


def _build_overlays(d: CaseData) -> None:
    pred = d.prediction
    labels_vol = np.where(pred > 199, 0, pred).astype(np.uint8)
    d.overlays["labels"] = labels_vol
    for axis in (0, 1, 2):
        d.extent[axis] = _per_slice(pred > 0, axis)
    if d.reference is None:
        d.overlays["agreement"] = labels_vol
        d.overlays["outlines"] = _outline(pred)
        for axis in (0, 1, 2):
            zeros = np.zeros(d.shape_xyz[axis], dtype=np.int64)
            d.missed[axis], d.extra[axis] = zeros, zeros
        return

    ref = d.reference
    missed = (ref > 0) & (pred != ref)
    extra = (pred > 0) & (pred != ref)
    agree = np.where((pred == ref) & (pred > 0), labels_vol, 0).astype(np.uint8)
    z, y, x = np.indices(pred.shape, sparse=True)
    stripe = ((x + y + z) % 4) < 2
    anti = ((x - y + z) % 4) < 2  # opposite diagonal: extra and missed differ by pattern too
    agree[extra & anti] = CODE_EXTRA_STRIPE
    agree[extra & ~anti] = CODE_EXTRA
    agree[missed & stripe] = CODE_MISSED_STRIPE
    agree[missed & ~stripe] = CODE_MISSED
    d.overlays["agreement"] = agree

    outl = _outline(pred)
    ref_b = np.zeros(ref.shape, bool)
    for lab in d.labels:
        ref_b |= boundary(ref == lab)
    outl[ref_b & (outl == 0)] = CODE_REF_OUTLINE
    d.overlays["outlines"] = outl

    for axis in (0, 1, 2):
        d.missed[axis] = _per_slice(missed, axis)
        d.extra[axis] = _per_slice(extra, axis)


def _outline(labels: np.ndarray) -> np.ndarray:
    out = np.zeros(labels.shape, np.uint8)
    for lab in sorted({int(v) for v in np.unique(labels)} - {0}):
        if lab > 199:
            continue
        out[boundary(labels == lab)] = lab
    return out


def _per_slice(mask: np.ndarray, axis_xyz: int) -> np.ndarray:
    """Count voxels per slice along x (0), y (1) or z (2); arrays are z, y, x."""
    other = tuple(a for a in (0, 1, 2) if a != 2 - axis_xyz)
    return mask.sum(axis=other)
