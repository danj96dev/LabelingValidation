"""Datasets on disk: a folder of cases, each with image / prediction / reference files.

No pixel data is read here, so this stays cheap enough to run on every open.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from mivt_core.io import IMAGE_2D_EXT, MASK_2D_EXT

NAMES = {
    "image": ("image", "img", "ct", "mri", "volume"),
    "prediction": ("prediction", "pred", "seg", "segmentation", "label", "mask"),
    "reference": ("reference", "ref", "gt", "ground_truth", "groundtruth", "truth"),
}


# 2D masks live in a subfolder of a flat image folder, named like this.
FLAT_DIRS = {
    "prediction": ("masks", "mask", "labels", "predictions", "prediction", "segmentations"),
    "reference": ("references", "reference", "gt", "ground_truth", "groundtruth", "truth"),
}


def is_nifti(p: Path) -> bool:
    return p.name.lower().endswith((".nii", ".nii.gz"))


def is_image_file(p: Path) -> bool:
    """A file that can hold a case image: NIfTI or a 2D image (PNG, JPEG, TIFF, BMP)."""
    return is_nifti(p) or p.suffix.lower() in IMAGE_2D_EXT


def is_mask_file(p: Path) -> bool:
    """A file that can hold a mask: NIfTI or a lossless 2D image (not JPEG)."""
    return is_nifti(p) or p.suffix.lower() in MASK_2D_EXT


def stem(p: Path) -> str:
    n = p.name.lower()
    return n[:-7] if n.endswith(".nii.gz") else n[: -len(p.suffix)] if p.suffix else n


@dataclass
class CaseRef:
    id: str
    folder: Path
    image: Path | None
    prediction: Path | None
    reference: Path | None
    prediction_objects: Path | None = None  # boxes, points, ... (`*.objects.json`)
    reference_objects: Path | None = None
    image_series: str | None = None  # the DICOM series to read, when not the largest


OBJECTS_EXT = ".objects.json"
DICOM_DIRS = (*NAMES["image"], "dicom", "series")


def _dicom_image(folder: Path) -> Path | None:
    """A DICOM series as the image: DICOM files in the case folder itself, or in a
    subfolder named image / ct / mri / dicom / series."""
    from mivt_core.dicom import is_series_folder

    if is_series_folder(folder):
        return folder
    for sub in sorted(p for p in folder.iterdir() if p.is_dir()):
        if sub.name.lower() in DICOM_DIRS and is_series_folder(sub):
            return sub
    return None


def case_in(folder: Path, need_prediction: bool = True) -> CaseRef | None:
    files = sorted(p for p in folder.iterdir() if p.is_file() and is_image_file(p))
    found: dict[str, Path] = {}
    for role, names in NAMES.items():
        for p in files:
            ok = is_image_file(p) if role == "image" else is_mask_file(p)
            if ok and stem(p) in names and role not in found:
                found[role] = p
    if "image" not in found and (dcm := _dicom_image(folder)) is not None:
        found["image"] = dcm
    if "prediction" not in found and (need_prediction or "image" not in found):
        return None
    objs = {role: next((folder / f"{n}{OBJECTS_EXT}" for n in NAMES[role]
                        if (folder / f"{n}{OBJECTS_EXT}").is_file()), None)
            for role in ("prediction", "reference")}
    return CaseRef(id=folder.name, folder=folder, image=found.get("image"),
                   prediction=found.get("prediction"), reference=found.get("reference"),
                   prediction_objects=objs["prediction"], reference_objects=objs["reference"])


def flat_cases(root: Path, need_prediction: bool = True) -> list[CaseRef]:
    """A folder of 2D images, one case per file (named by the file stem). Masks with the
    same stem sit in a subfolder `masks/` (or labels, predictions, ...), references in
    `reference/` (or gt, ...)."""
    images = sorted(p for p in root.iterdir()
                    if p.is_file() and p.suffix.lower() in IMAGE_2D_EXT)
    if not images:
        return []
    subs = {p.name.lower(): p for p in root.iterdir() if p.is_dir()}

    def masks(role: str, objects: bool = False) -> dict[str, Path]:
        folder = next((subs[n] for n in FLAT_DIRS[role] if n in subs), None)
        if folder is None:
            return {}
        if objects:
            return {p.name[: -len(OBJECTS_EXT)]: p for p in sorted(folder.iterdir())
                    if p.is_file() and p.name.lower().endswith(OBJECTS_EXT)}
        return {stem(p): p for p in sorted(folder.iterdir()) if p.is_file() and is_mask_file(p)}

    preds, refs = masks("prediction"), masks("reference")
    pobj, robj = masks("prediction", True), masks("reference", True)
    stems = [stem(p) for p in images]
    out = []
    for img, key in zip(images, stems, strict=True):
        pred = preds.get(key)
        if pred is None and need_prediction:
            continue
        # The id is the file name without its extension, unless two files share that.
        cid = img.name if stems.count(key) > 1 else img.name[: -len(img.suffix)]
        out.append(CaseRef(id=cid, folder=root, image=img, prediction=pred,
                           reference=refs.get(key), prediction_objects=pobj.get(key),
                           reference_objects=robj.get(key)))
    return out


def discover(folder: str | Path, need_prediction: bool = True
             ) -> tuple[list[CaseRef], Path | None]:
    """A folder is one case, a dataset of case subfolders (sorted by name), or a flat
    folder of 2D images (see `flat_cases`).

    A case folder holds files named image / prediction / reference (common synonyms
    accepted): NIfTI, or PNG/TIFF/BMP for 2D (the image may also be a JPEG). The image may
    instead be a DICOM series (see `_dicom_image`). A `profile.toml` in the dataset folder
    is used for verification. With `need_prediction=False` (projects, viewing), a case with
    only an image counts too: it is a case still to be labelled.
    """
    root = Path(folder)
    profile = root / "profile.toml"
    profile = profile if profile.exists() else None
    single = case_in(root, need_prediction)
    if single:
        return [single], profile
    cases = [c for d in sorted(p for p in root.iterdir() if p.is_dir())
             if (c := case_in(d, need_prediction))]
    if not cases:
        cases = flat_cases(root, need_prediction)
    return cases, profile
