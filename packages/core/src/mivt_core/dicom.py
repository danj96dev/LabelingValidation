"""DICOM: image series as case images, DICOM SEG for masks, RTSTRUCT contours in.

- A **series folder** holds the single-frame instances of one or more series. The largest
  series is used unless a series UID is given. Pixel data is read with SimpleITK (GDCM), the
  same reader as every other format, so geometry follows one convention (LPS).
- **DICOM SEG** (labelmap-style masks) is written and read with highdicom. Frames are matched
  to source instances one to one: the mask is resampled onto the series grid first, and the
  grid check before that refuses masks that do not belong to the series.

- **RT Structure Sets** (planar contours from radiotherapy planning) are read with pydicom
  and filled slice by slice onto the series grid. They are imported, never written.

Masks inside mivt stay NIfTI. SEG is an exchange format at the edges: export to PACS or
viewers, import from tools that write SEG.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import SimpleITK as sitk

_MAGIC_OFFSET = 128

# Attributes safe to show in the UI and logs. Patient identifiers are never displayed.
SAFE_KEYS = {"0008|0060": "modality", "0008|103e": "description", "0020|0011": "series_number",
             "0018|0050": "slice_thickness", "0008|0070": "manufacturer"}


def is_dicom_file(p: Path) -> bool:
    if p.suffix.lower() == ".dcm":
        return True
    if p.suffix:  # .nii.gz, .toml, .txt, ...
        return False
    try:
        with open(p, "rb") as f:
            f.seek(_MAGIC_OFFSET)
            return f.read(4) == b"DICM"
    except OSError:
        return False


def dicom_files(folder: Path) -> list[Path]:
    return sorted(p for p in Path(folder).iterdir() if p.is_file() and is_dicom_file(p))


def is_series_folder(folder: Path) -> bool:
    folder = Path(folder)
    if not folder.is_dir():
        return False
    for p in folder.iterdir():
        if p.is_file() and is_dicom_file(p):
            return True
    return False


@dataclass
class SeriesInfo:
    uid: str
    files: list[Path]
    modality: str = ""
    description: str = ""
    series_number: str = ""
    slice_thickness: str = ""

    @property
    def summary(self) -> str:
        parts = [self.modality or "DICOM", self.description or "(no description)",
                 f"{len(self.files)} images"]
        return " · ".join(p for p in parts if p)


def list_series(folder: str | Path) -> list[SeriesInfo]:
    """Series in a folder (not recursive), largest first. SEG and other non-image instances
    are skipped by GDCM."""
    folder = str(folder)
    r = sitk.ImageSeriesReader()
    out = []
    for uid in r.GetGDCMSeriesIDs(folder):
        files = [Path(f) for f in r.GetGDCMSeriesFileNames(folder, uid)]
        info = SeriesInfo(uid=uid, files=files)
        meta = _header(files[0])
        info.modality = meta.get("modality", "")
        info.description = meta.get("description", "")
        info.series_number = meta.get("series_number", "")
        info.slice_thickness = meta.get("slice_thickness", "")
        if info.modality == "SEG":
            continue
        out.append(info)
    out.sort(key=lambda s: -len(s.files))
    return out


def _header(path: Path) -> dict[str, str]:
    rd = sitk.ImageFileReader()
    rd.SetFileName(str(path))
    rd.LoadPrivateTagsOff()
    rd.ReadImageInformation()
    return {name: rd.GetMetaData(k).strip() for k, name in SAFE_KEYS.items()
            if rd.HasMetaDataKey(k)}


def pick_series(folder: str | Path, uid: str | None = None) -> SeriesInfo:
    series = list_series(folder)
    if not series:
        raise ValueError(f"no DICOM image series in {folder}")
    if uid is None:
        return series[0]
    for s in series:
        if s.uid == uid:
            return s
    raise ValueError(f"series {uid} not in {folder}")


def read_series(folder: str | Path, uid: str | None = None) -> sitk.Image:
    s = pick_series(folder, uid)
    r = sitk.ImageSeriesReader()
    r.SetFileNames([str(f) for f in s.files])
    img = r.Execute()
    if len(s.files) == 1:  # a 2D image (X-ray, ...): spacing from the header, see below
        spacing = _pixel_spacing(s.files[0])
        if spacing is not None:
            img.SetSpacing((*spacing, *img.GetSpacing()[2:]))
    return img


def _pixel_spacing(path: Path) -> tuple[float, float] | None:
    """(column, row) spacing in mm: Pixel Spacing, else Imager Pixel Spacing (projection
    images: measured at the detector, so it includes the geometric magnification)."""
    import pydicom

    ds = pydicom.dcmread(str(path), stop_before_pixels=True, specific_tags=[
        "PixelSpacing", "ImagerPixelSpacing"])
    for key in ("PixelSpacing", "ImagerPixelSpacing"):
        v = ds.get(key)
        if v is not None and len(v) == 2 and float(v[0]) > 0 and float(v[1]) > 0:
            return float(v[1]), float(v[0])  # DICOM gives row spacing first
    return None


def display_facts(folder: str | Path, uid: str | None = None) -> tuple[bool, bool]:
    """(spacing known, inverted) for the series that would be read: a single image without
    Pixel Spacing has no physical size, and MONOCHROME1 shows low values bright."""
    import pydicom

    s = pick_series(folder, uid)
    ds = pydicom.dcmread(str(s.files[0]), stop_before_pixels=True,
                         specific_tags=["PhotometricInterpretation"])
    invert = str(ds.get("PhotometricInterpretation", "")).strip() == "MONOCHROME1"
    return _pixel_spacing(s.files[0]) is not None, invert


def series_sha256(folder: str | Path, uid: str | None = None) -> tuple[str, int]:
    """One hash for a series: SHA-256 over each instance's name and SHA-256, in reading
    order. Returns (hash, total bytes)."""
    from mivt_core.io import sha256_file

    s = pick_series(folder, uid)
    h = hashlib.sha256()
    size = 0
    for f in s.files:
        h.update(f"{f.name}\0{sha256_file(f)}\n".encode())
        size += f.stat().st_size
    return h.hexdigest(), size


# --- DICOM SEG -----------------------------------------------------------------------------


@dataclass
class SegLabel:
    value: int
    name: str
    color: str | None = None   # "#RRGGBB"


def _on_grid(mask: sitk.Image, grid: sitk.Image) -> sitk.Image:
    from mivt_core.io import grid_difference, grid_of

    why = grid_difference(grid_of(mask), grid_of(grid))
    if why:
        raise ValueError(f"the mask is not on the series grid ({why})")
    return sitk.Resample(mask, grid, sitk.Transform(), sitk.sitkNearestNeighbor, 0,
                         sitk.sitkUInt16)


def write_seg(mask: str | Path | sitk.Image, series_folder: str | Path, out: str | Path,
              labels: list[SegLabel] | None = None, *, series_uid: str | None = None,
              creator: str = "", description: str = "mivt segmentation",
              software_version: str = "") -> Path:
    """Write `mask` (a label image on the series grid) as a labelmap DICOM SEG."""
    import highdicom as hd
    import pydicom
    from highdicom.sr.coding import CodedConcept
    from pydicom.sr.codedict import codes
    from pydicom.uid import RLELossless

    series = pick_series(series_folder, series_uid)
    grid = read_series(series_folder, series.uid)
    img = sitk.ReadImage(str(mask)) if not isinstance(mask, sitk.Image) else mask
    arr = sitk.GetArrayFromImage(_on_grid(img, grid))  # z, y, x in series reading order
    present = sorted({int(v) for v in np.unique(arr)} - {0})
    if not present:
        raise ValueError("the mask is empty; there is nothing to export")
    by_value = {lab.value: lab for lab in labels or []}
    # SEG segment numbers run 1..k; the original label values travel as tracking ids.
    remap = np.zeros(int(arr.max()) + 1, np.uint16)
    descriptions = []
    for number, value in enumerate(present, 1):
        remap[value] = number
        lab = by_value.get(value, SegLabel(value, f"label_{value}"))
        descriptions.append(hd.seg.SegmentDescription(
            segment_number=number,
            segment_label=lab.name[:64],
            segmented_property_category=codes.SCT.Tissue,
            segmented_property_type=CodedConcept("85756007", "SCT", "Tissue"),
            algorithm_type=hd.seg.SegmentAlgorithmTypeValues.MANUAL,
            tracking_id=f"mivt-label-{value}",
            tracking_uid=hd.UID(),
            display_color=hd.color.CIELabColor(*_lab(lab.color)) if lab.color else None,
        ))
    pixels = remap[arr]
    sources = [pydicom.dcmread(f, stop_before_pixels=True) for f in series.files]
    seg = hd.seg.Segmentation(
        source_images=sources,
        pixel_array=pixels.astype(np.uint16),
        segmentation_type=hd.seg.SegmentationTypeValues.LABELMAP,
        segment_descriptions=descriptions,
        series_instance_uid=hd.UID(),
        series_number=9900,
        sop_instance_uid=hd.UID(),
        instance_number=1,
        manufacturer="mivt",
        manufacturer_model_name="mivt",
        software_versions=software_version or _version(),
        device_serial_number="0",
        series_description=description[:64],
        content_description=description[:64],
        content_creator_name=(creator if "^" in creator else creator + "^")[:64]
        if creator else None,
        omit_empty_frames=True,
        transfer_syntax_uid=RLELossless,  # labelmaps compress well; every reader supports RLE
    )
    out = Path(out)
    seg.save_as(str(out))
    return out


def read_seg(seg_path: str | Path, series_folder: str | Path,
             series_uid: str | None = None) -> tuple[sitk.Image, list[SegLabel]]:
    """A DICOM SEG as a label image on the grid of its source series. Label values come from
    mivt tracking ids when present, otherwise from the segment numbers."""
    import highdicom as hd
    import pydicom

    seg = hd.seg.segread(str(seg_path))
    series = pick_series(series_folder, series_uid)
    grid = read_series(series_folder, series.uid)
    uids = [str(pydicom.dcmread(f, stop_before_pixels=True).SOPInstanceUID)
            for f in series.files]
    referenced = {str(u[2]) for u in seg.get_source_image_uids()}
    if not referenced & set(uids):
        raise ValueError("this SEG does not reference the chosen series")
    numbers = list(seg.segment_numbers)
    labels, values = [], {}
    for n in numbers:
        d = seg.get_segment_description(n)
        tid = str(getattr(d, "TrackingID", "") or "")
        value = int(tid.rsplit("-", 1)[1]) if tid.startswith("mivt-label-") else n
        values[n] = value
        labels.append(SegLabel(value, str(d.SegmentLabel)))
    arr = np.zeros(sitk.GetArrayViewFromImage(grid).shape, np.uint16)
    covered = [i for i, u in enumerate(uids) if u in referenced]
    pix = seg.get_pixels_by_source_instance(
        source_sop_instance_uids=[uids[i] for i in covered], segment_numbers=numbers,
        combine_segments=True, skip_overlap_checks=True)
    lut = np.zeros(max(numbers) + 1, np.uint16)
    for n, v in values.items():
        lut[n] = v
    for k, i in enumerate(covered):
        arr[i] = lut[pix[k]]
    out = sitk.GetImageFromArray(arr)
    out.CopyInformation(grid)
    return out, labels


# --- RTSTRUCT --------------------------------------------------------------------------------


def file_modality(path: str | Path) -> str:
    """The Modality of a DICOM file ("SEG", "RTSTRUCT", "CT", ...), or "" when unreadable."""
    import pydicom

    try:
        ds = pydicom.dcmread(str(path), stop_before_pixels=True, specific_tags=["Modality"])
    except Exception:  # noqa: BLE001 - any unreadable file is "not a DICOM object we know"
        return ""
    return str(ds.get("Modality", "")).strip().upper()


@dataclass
class RtRoi:
    number: int
    name: str
    contours: int = 0      # closed planar contours filled
    skipped: int = 0       # points, open contours: not areas


def _fill_polygon(shape_yx: tuple[int, int], xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """Pixels whose centres lie inside the polygon (even-odd rule), in index coordinates
    where pixel (i, j) has its centre at x = i, y = j. Scanline: one row at a time."""
    out = np.zeros(shape_yx, bool)
    x0, y0 = xs, ys
    x1, y1 = np.roll(xs, -1), np.roll(ys, -1)
    lo = max(int(np.ceil(ys.min())), 0)
    hi = min(int(np.floor(ys.max())), shape_yx[0] - 1)
    for row in range(lo, hi + 1):
        y = float(row)
        cross = (y0 <= y) != (y1 <= y)  # edges that span this row (half-open: no double count)
        if not cross.any():
            continue
        xa = x0[cross] + (y - y0[cross]) * (x1[cross] - x0[cross]) / (y1[cross] - y0[cross])
        xa.sort()
        for a, b in zip(xa[0::2], xa[1::2], strict=False):
            i0 = max(int(np.ceil(a)), 0)
            i1 = min(int(np.ceil(b)) - 1, shape_yx[1] - 1)  # centres in [a, b)
            if i1 >= i0:
                out[row, i0:i1 + 1] = True
    return out


def read_rtstruct(rt_path: str | Path, series_folder: str | Path,
                  series_uid: str | None = None, values: dict[str, int] | None = None
                  ) -> tuple[sitk.Image, list[RtRoi], list[str]]:
    """An RT Structure Set as a label image on the grid of its series.

    Each closed planar contour is filled in its slice; contours of one ROI in the same slice
    combine by the even-odd rule, so a contour inside another is a hole. ROI `i` gets the
    value `values[name]` (else its position, from 1). Where ROIs overlap, the later one wins:
    a mask holds one label per voxel. Returns the image, the ROIs and notes worth telling."""
    import pydicom

    ds = pydicom.dcmread(str(rt_path))
    if str(ds.get("Modality", "")).upper() != "RTSTRUCT":
        raise ValueError(f"{Path(rt_path).name} is not an RT Structure Set")
    series = pick_series(series_folder, series_uid)
    grid = read_series(series_folder, series.uid)
    first = pydicom.dcmread(series.files[0], stop_before_pixels=True)
    sop_uids = {str(pydicom.dcmread(f, stop_before_pixels=True).SOPInstanceUID)
                for f in series.files}
    ref_series, ref_sops, ref_for = set(), set(), set()
    for fr in ds.get("ReferencedFrameOfReferenceSequence", []):
        ref_for.add(str(fr.get("FrameOfReferenceUID", "")))
        for st in fr.get("RTReferencedStudySequence", []):
            for se in st.get("RTReferencedSeriesSequence", []):
                ref_series.add(str(se.SeriesInstanceUID))
    for rc in ds.get("ROIContourSequence", []):
        for c in rc.get("ContourSequence", []):
            for im in c.get("ContourImageSequence", []):
                ref_sops.add(str(im.ReferencedSOPInstanceUID))
    if not (series.uid in ref_series or ref_sops & sop_uids
            or (not ref_series and not ref_sops
                and str(first.get("FrameOfReferenceUID", "")) in ref_for)):
        raise ValueError("this RT Structure Set does not reference the chosen series")

    names = {int(r.ROINumber): str(r.get("ROIName", f"ROI {r.ROINumber}"))
             for r in ds.get("StructureSetROISequence", [])}
    arr = np.zeros(sitk.GetArrayViewFromImage(grid).shape, np.uint16)  # z, y, x
    nz = arr.shape[0]
    rois: list[RtRoi] = []
    notes: list[str] = []
    off_grid = 0
    for pos, rc in enumerate(ds.get("ROIContourSequence", []), 1):
        number = int(rc.ReferencedROINumber)
        roi = RtRoi(number, names.get(number, f"ROI {number}"))
        value = (values or {}).get(roi.name, pos)
        layer = np.zeros(arr.shape, bool)
        for c in rc.get("ContourSequence", []):
            if str(c.get("ContourGeometricType", "")).upper() != "CLOSED_PLANAR":
                roi.skipped += 1
                continue
            pts = np.asarray(c.ContourData, float).reshape(-1, 3)
            idx = np.array([grid.TransformPhysicalPointToContinuousIndex(tuple(p))
                            for p in pts])
            k = int(round(float(idx[:, 2].mean())))
            if np.abs(idx[:, 2] - k).max() > 0.25 or not 0 <= k < nz:
                off_grid += 1  # not in a slice of this series (or outside it)
                continue
            layer[k] ^= _fill_polygon(arr.shape[1:], idx[:, 0], idx[:, 1])
            roi.contours += 1
        overlap = int((layer & (arr > 0)).sum())
        if overlap:
            notes.append(f"{roi.name} overlaps earlier structures in {overlap} voxels; "
                         "it wins there")
        arr[layer] = value
        if roi.skipped:
            notes.append(f"{roi.name}: {roi.skipped} point or open contours skipped "
                         "(only closed contours are areas)")
        rois.append(roi)
    if off_grid:
        notes.append(f"{off_grid} contours not in a slice of the series were skipped")
    out = sitk.GetImageFromArray(arr)
    out.CopyInformation(grid)
    return out, rois, notes


# --- pseudonymisation ------------------------------------------------------------------------

# Free text that may name people or places, which dicognito leaves as is: emptied.
FREE_TEXT = ("PatientComments", "ImageComments", "AdditionalPatientHistory", "StudyComments",
             "RequestedProcedureComments", "InterpretationText", "DerivationDescription",
             "PatientState", "MedicalAlerts", "Allergies", "EthnicGroup", "PatientAddress",
             "CountryOfResidence", "RegionOfResidence", "InstitutionalDepartmentName",
             "ReasonForStudy", "RequestingPhysician", "PerformedProcedureStepDescription")


@dataclass
class Pseudonymised:
    files: list[Path]
    original_patient_id: str
    burned_in: int = 0     # instances that declare text burned into the pixels


def pseudonymise_series(series_folder: str | Path, out: str | Path, pseudonym: str,
                        seed: str, series_uid: str | None = None) -> Pseudonymised:
    """Copy a series with patient identifiers removed or replaced (dicognito, then more):

    - patient name and ID become `pseudonym`; other names, IDs, addresses and equipment
      identifiers are replaced; dates and times shift by a fixed offset from `seed`;
    - every UID is replaced consistently for a given `seed`, so references between objects
      (series, study, a SEG on the series) still hold;
    - private tags and free-text fields that may hold names (FREE_TEXT) are removed.

    Pixel data is copied unchanged: text burned into the image is not found. Instances that
    declare Burned In Annotation are counted so the caller can warn."""
    import pydicom
    from dicognito.anonymizer import Anonymizer

    series = pick_series(series_folder, series_uid)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    anon = Anonymizer(seed=seed)
    files, original, burned = [], "", 0
    for i, f in enumerate(series.files, 1):
        ds = pydicom.dcmread(f)
        original = original or str(ds.get("PatientID", ""))
        if str(ds.get("BurnedInAnnotation", "")).upper() == "YES":
            burned += 1
        ds.remove_private_tags()
        anon.anonymize(ds)
        for key in FREE_TEXT:
            if key in ds:
                delattr(ds, key)
        ds.PatientName, ds.PatientID = pseudonym, pseudonym
        target = out / f"IM{i:04d}.dcm"
        ds.save_as(target, enforce_file_format=True)
        files.append(target)
    return Pseudonymised(files, original, burned)


def _version() -> str:
    from mivt_core import __version__

    return __version__


def _lab(hex_color: str) -> tuple[float, float, float]:
    """sRGB hex to CIELab (D65), as DICOM display colours are stored."""
    rgb = np.array([int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)])
    rgb = np.where(rgb > 0.04045, ((rgb + 0.055) / 1.055) ** 2.4, rgb / 12.92)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722],
                  [0.0193, 0.1192, 0.9505]])
    xyz = m @ rgb / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return (float(116 * f[1] - 16), float(500 * (f[0] - f[1])), float(200 * (f[1] - f[2])))
