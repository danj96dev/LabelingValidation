"""Cases on disk and the display-ready data derived from them. No Qt widgets here.

Display space: every volume is reoriented to LPS with an axis-aligned direction
(`sitk.DICOMOrient`), so VTK can treat it as an origin + spacing grid. Physical positions are
unchanged by the reorientation, so finding locations (LPS mm) map directly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import SimpleITK as sitk
from scipy import ndimage

from mivt_core.metrics import boundary

# Overlay codes in the uint8 display volume. 1..199 are label ids.
CODE_MISSED_STRIPE = 201   # reference-only voxel on a hatch stripe
CODE_MISSED = 202          # reference-only voxel between stripes
CODE_EXTRA = 210           # prediction-only voxel between stripes
CODE_EXTRA_STRIPE = 211    # prediction-only voxel on the opposite-diagonal stripe
CODE_REF_OUTLINE = 220     # reference boundary (outline mode)

_NAMES = {
    "image": ("image", "img", "ct", "mri", "volume"),
    "prediction": ("prediction", "pred", "seg", "segmentation", "label", "mask"),
    "reference": ("reference", "ref", "gt", "ground_truth", "groundtruth", "truth"),
}


def _is_nifti(p: Path) -> bool:
    return p.name.lower().endswith((".nii", ".nii.gz"))


def _stem(p: Path) -> str:
    n = p.name.lower()
    return n[:-7] if n.endswith(".nii.gz") else n[:-4]


@dataclass
class CaseRef:
    id: str
    folder: Path
    image: Path | None
    prediction: Path
    reference: Path | None


def _case_in(folder: Path) -> CaseRef | None:
    files = [p for p in folder.iterdir() if p.is_file() and _is_nifti(p)]
    found: dict[str, Path] = {}
    for role, names in _NAMES.items():
        for p in files:
            if _stem(p) in names and role not in found:
                found[role] = p
    if "prediction" not in found:
        return None
    return CaseRef(id=folder.name, folder=folder, image=found.get("image"),
                   prediction=found["prediction"], reference=found.get("reference"))


def discover(folder: str | Path) -> tuple[list[CaseRef], Path | None]:
    """A folder is either one case, or a dataset of case subfolders (sorted by name).

    A case folder holds NIfTI files named image / prediction / reference (common synonyms
    accepted). A `profile.toml` in the dataset (or case) folder is used for verification.
    """
    root = Path(folder)
    profile = root / "profile.toml"
    profile = profile if profile.exists() else None
    single = _case_in(root)
    if single:
        return [single], profile
    cases = [c for d in sorted(p for p in root.iterdir() if p.is_dir()) if (c := _case_in(d))]
    return cases, profile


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
    overlays: dict[str, np.ndarray] = field(default_factory=dict)  # mode -> uint8 code volume
    # Overview ruler data per axis (0=x sagittal, 1=y coronal, 2=z axial): per-slice counts.
    missed: dict[int, np.ndarray] = field(default_factory=dict)
    extra: dict[int, np.ndarray] = field(default_factory=dict)
    extent: dict[int, np.ndarray] = field(default_factory=dict)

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


def load_case(ref: CaseRef) -> CaseData:
    """Read, reorient and derive everything the views need. Runs off the UI thread."""
    pred_img = _orient(sitk.ReadImage(str(ref.prediction)))
    raw_dir = np.array(sitk.ReadImage(str(ref.prediction)).GetDirection()).reshape(3, 3)
    oblique = bool(np.max(np.abs(np.abs(raw_dir) - np.round(np.abs(raw_dir)))) > 1e-3)
    pred = sitk.GetArrayFromImage(pred_img).astype(np.uint16)

    ref_arr = None
    if ref.reference is not None:
        r_img = _orient(sitk.ReadImage(str(ref.reference)))
        if r_img.GetSize() == pred_img.GetSize():
            ref_arr = sitk.GetArrayFromImage(r_img).astype(np.uint16)

    if ref.image is not None:
        im = _orient(sitk.ReadImage(str(ref.image)))
        image = (sitk.GetArrayFromImage(im).astype(np.float32)
                 if im.GetSize() == pred_img.GetSize() else pred.astype(np.float32))
    else:
        image = pred.astype(np.float32)
    lo, hi = _default_window(image)

    labels = sorted({int(v) for v in np.unique(pred)} - {0})
    if ref_arr is not None:
        labels = sorted(set(labels) | ({int(v) for v in np.unique(ref_arr)} - {0}))

    data = CaseData(ref=ref, image=image, prediction=pred, reference=ref_arr,
                    spacing=tuple(pred_img.GetSpacing()), origin=tuple(pred_img.GetOrigin()),
                    oblique=oblique, labels=labels, intensity_range=(float(lo), float(hi)))
    _build_overlays(data)
    return data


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
