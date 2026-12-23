"""Loading and hashing. SimpleITK is the single canonical reader; physical space is LPS.

An input is a file (NIfTI, NRRD, MHA, ...) or a folder holding a DICOM series.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import SimpleITK as sitk

from mivt_core.schemas import FileRef

_CHUNK = 1 << 20


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def is_dicom_input(path: str | Path) -> bool:
    return Path(path).is_dir()


def sha256_input(path: str | Path) -> tuple[str, int]:
    """(sha256, bytes) of a file, or of a DICOM series folder (see dicom.series_sha256)."""
    p = Path(path)
    if p.is_dir():
        from mivt_core.dicom import series_sha256

        return series_sha256(p)
    return sha256_file(p), p.stat().st_size


def read_image(path: str | Path) -> sitk.Image:
    p = Path(path)
    if p.is_dir():
        from mivt_core.dicom import read_series

        return read_series(p)
    return sitk.ReadImage(str(p))


Grid = tuple[tuple, tuple, tuple, tuple]  # size, spacing, origin, direction


def image_grid(path: str | Path) -> Grid:
    """Size, spacing, origin and direction without reading pixels (a DICOM series is read in
    full: GDCM computes its geometry from all instances)."""
    p = Path(path)
    if p.is_dir():
        img = read_image(p)
        return img.GetSize(), img.GetSpacing(), img.GetOrigin(), img.GetDirection()
    r = sitk.ImageFileReader()
    r.SetFileName(str(p))
    r.ReadImageInformation()
    return r.GetSize(), r.GetSpacing(), r.GetOrigin(), r.GetDirection()


def grid_of(img: sitk.Image) -> Grid:
    return img.GetSize(), img.GetSpacing(), img.GetOrigin(), img.GetDirection()


SPACING_TOL, ORIGIN_TOL, DIRECTION_TOL = 1e-4, 1e-3, 1e-5


def grid_difference(a: Grid, b: Grid) -> str | None:
    """None when two grids match (within the default geometry tolerances), else why not."""
    (sa, pa, oa, da), (sb, pb, ob, db) = a, b
    if tuple(sa) != tuple(sb):
        return f"size {tuple(sa)} vs {tuple(sb)}"
    if any(abs(x - y) > SPACING_TOL for x, y in zip(pa, pb, strict=True)):
        return f"spacing {tuple(pa)} vs {tuple(pb)}"
    if any(abs(x - y) > ORIGIN_TOL for x, y in zip(oa, ob, strict=True)):
        return f"origin {tuple(oa)} vs {tuple(ob)}"
    if any(abs(x - y) > DIRECTION_TOL for x, y in zip(da, db, strict=True)):
        return "direction differs"
    return None


def is_nifti(path: str | Path) -> bool:
    name = str(path).lower()
    return name.endswith(".nii") or name.endswith(".nii.gz")


@dataclass
class Loaded:
    image: sitk.Image
    ref: FileRef


def load(path: str | Path, role: str) -> Loaded:
    """Hash first, then read, so the hash describes exactly the bytes that were read."""
    p = Path(path)
    sha, size = sha256_input(p)
    ref = FileRef(role=role, path=str(p), sha256=sha, size_bytes=size)
    return Loaded(image=read_image(p), ref=ref)
