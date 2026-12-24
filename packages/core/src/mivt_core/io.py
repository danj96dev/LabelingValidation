"""Loading and hashing. SimpleITK is the single canonical reader; physical space is LPS.

An input is a file (NIfTI, NRRD, MHA, PNG, JPEG, TIFF, BMP, ...) or a folder holding a DICOM
series. 2D images (photos, X-rays, slides) are read as 2D and turned into one-slice volumes
with `as_volume`, so metrics and tools share one code path. `image_info` says what an input
is: its dimension, colour, and whether its pixel spacing is known (PNG and JPEG carry none:
distances are then in pixels, never in mm).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import SimpleITK as sitk

from mivt_core.schemas import FileRef

_CHUNK = 1 << 20

# 2D image files. Masks must be lossless, so JPEG is an image format only.
IMAGE_2D_EXT = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")
MASK_2D_EXT = (".png", ".tif", ".tiff", ".bmp")


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def is_dicom_input(path: str | Path) -> bool:
    return Path(path).is_dir()


def sha256_input(path: str | Path, series_uid: str | None = None) -> tuple[str, int]:
    """(sha256, bytes) of a file, or of a DICOM series in a folder (the largest unless
    `series_uid` is given; see dicom.series_sha256)."""
    p = Path(path)
    if p.is_dir():
        from mivt_core.dicom import series_sha256

        return series_sha256(p, series_uid)
    return sha256_file(p), p.stat().st_size


def read_image(path: str | Path, series_uid: str | None = None) -> sitk.Image:
    """An image file, or a DICOM series in a folder: the largest unless `series_uid` is
    given."""
    p = Path(path)
    if p.is_dir():
        from mivt_core.dicom import read_series

        return read_series(p, series_uid)
    return sitk.ReadImage(str(p))


Grid = tuple[tuple, tuple, tuple, tuple]  # size, spacing, origin, direction


def image_grid(path: str | Path, series_uid: str | None = None) -> Grid:
    """Size, spacing, origin and direction without reading pixels (a DICOM series is read in
    full: GDCM computes its geometry from all instances)."""
    p = Path(path)
    if p.is_dir():
        img = read_image(p, series_uid)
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


def is_2d_file(path: str | Path) -> bool:
    """A PNG, JPEG, TIFF or BMP file: a 2D image without physical spacing."""
    return Path(path).suffix.lower() in IMAGE_2D_EXT


@dataclass(frozen=True)
class ImageInfo:
    """What an image is, beyond its grid. See the labeling plan, "Image model"."""

    dims: int = 3                 # 2 for a single image (or a one-slice volume), else 3
    components: int = 1           # 1 greyscale, 3/4 colour (display only; masks are scalar)
    spacing_known: bool = True    # False: lengths are in pixels, never in mm
    invert: bool = False          # DICOM MONOCHROME1: low values are bright

    @property
    def length_unit(self) -> str:
        return "mm" if self.spacing_known else "px"

    @property
    def size_unit(self) -> str:
        """Unit of a label's size: mL for volumes, mm² or pixels for 2D."""
        if self.dims == 3:
            return "mL" if self.spacing_known else "voxels"
        return "mm²" if self.spacing_known else "px"

    def size_per_voxel(self, spacing_xyz) -> float:
        if not self.spacing_known:
            return 1.0
        if self.dims == 3:
            return float(spacing_xyz[0] * spacing_xyz[1] * spacing_xyz[2]) / 1000.0
        return float(spacing_xyz[0] * spacing_xyz[1])


def image_info(path: str | Path, img: sitk.Image, series_uid: str | None = None) -> ImageInfo:
    """Facts about an input that the pixel grid alone does not tell."""
    p = Path(path)
    dims = 2 if img.GetDimension() == 2 or img.GetSize()[2] == 1 else 3
    comps = img.GetNumberOfComponentsPerPixel()
    if p.is_dir():
        from mivt_core.dicom import display_facts

        known, invert = display_facts(p, series_uid)
        return ImageInfo(dims, comps, known or dims == 3, invert)
    return ImageInfo(dims, comps, not is_2d_file(p))


def as_volume(img: sitk.Image) -> sitk.Image:
    """A 2D image as a one-slice volume (spacing 1 along the new axis); 3D images unchanged."""
    return sitk.JoinSeries(img) if img.GetDimension() == 2 else img


def as_scalar(img: sitk.Image) -> sitk.Image:
    """Colour to grey (ITU-R BT.601 luma) for tools and metrics; greyscale unchanged."""
    n = img.GetNumberOfComponentsPerPixel()
    if n == 1:
        return img
    arr = sitk.GetArrayViewFromImage(img).astype(np.float32)
    grey = arr[..., 0] * 0.299 + arr[..., 1] * 0.587 + arr[..., 2] * 0.114 if n >= 3 \
        else arr[..., 0]
    out = sitk.GetImageFromArray(grey)
    out.CopyInformation(img)
    return out


def read_mask(path: str | Path, img: sitk.Image | None = None) -> tuple[sitk.Image, str | None]:
    """A label mask (read from `path` unless `img` is given), and a note when it was read in
    a way worth telling: a 2D mask saved as 0/255 (the common "binary PNG") becomes label 1.
    Colour masks are refused."""
    img = read_image(path) if img is None else img
    if img.GetNumberOfComponentsPerPixel() != 1:
        raise ValueError(f"{Path(path).name}: a colour mask; save masks as greyscale label "
                         "images (0 = background, 1, 2, ... = labels)")
    if is_2d_file(path) and img.GetPixelID() == sitk.sitkUInt8:
        arr = sitk.GetArrayViewFromImage(img)
        values = np.unique(arr)
        if values.size == 2 and values[0] == 0 and values[1] == 255:
            out = sitk.GetImageFromArray((np.asarray(arr) == 255).astype(np.uint8))
            out.CopyInformation(img)
            return out, "0/255 mask read as label 1"
    return img, None


@dataclass
class Loaded:
    image: sitk.Image
    ref: FileRef


def load(path: str | Path, role: str, series_uid: str | None = None) -> Loaded:
    """Hash first, then read, so the hash describes exactly the bytes that were read."""
    p = Path(path)
    sha, size = sha256_input(p, series_uid)
    ref = FileRef(role=role, path=str(p), sha256=sha, size_bytes=size, series_uid=series_uid)
    return Loaded(image=read_image(p, series_uid), ref=ref)
