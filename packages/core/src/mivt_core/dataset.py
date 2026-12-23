"""Datasets on disk: a folder of cases, each with image / prediction / reference files.

No pixel data is read here, so this stays cheap enough to run on every open.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

NAMES = {
    "image": ("image", "img", "ct", "mri", "volume"),
    "prediction": ("prediction", "pred", "seg", "segmentation", "label", "mask"),
    "reference": ("reference", "ref", "gt", "ground_truth", "groundtruth", "truth"),
}


def is_nifti(p: Path) -> bool:
    return p.name.lower().endswith((".nii", ".nii.gz"))


def stem(p: Path) -> str:
    n = p.name.lower()
    return n[:-7] if n.endswith(".nii.gz") else n[:-4]


@dataclass
class CaseRef:
    id: str
    folder: Path
    image: Path | None
    prediction: Path | None
    reference: Path | None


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
    files = [p for p in folder.iterdir() if p.is_file() and is_nifti(p)]
    found: dict[str, Path] = {}
    for role, names in NAMES.items():
        for p in files:
            if stem(p) in names and role not in found:
                found[role] = p
    if "image" not in found and (dcm := _dicom_image(folder)) is not None:
        found["image"] = dcm
    if "prediction" not in found and (need_prediction or "image" not in found):
        return None
    return CaseRef(id=folder.name, folder=folder, image=found.get("image"),
                   prediction=found.get("prediction"), reference=found.get("reference"))


def discover(folder: str | Path, need_prediction: bool = True
             ) -> tuple[list[CaseRef], Path | None]:
    """A folder is either one case, or a dataset of case subfolders (sorted by name).

    A case folder holds NIfTI files named image / prediction / reference (common synonyms
    accepted). The image may instead be a DICOM series (see `_dicom_image`); masks stay
    NIfTI. A `profile.toml` in the dataset folder is used for verification. With
    `need_prediction=False` (projects, viewing), a case with only an image counts too: it
    is a case still to be labelled.
    """
    root = Path(folder)
    profile = root / "profile.toml"
    profile = profile if profile.exists() else None
    single = case_in(root, need_prediction)
    if single:
        return [single], profile
    cases = [c for d in sorted(p for p in root.iterdir() if p.is_dir())
             if (c := case_in(d, need_prediction))]
    return cases, profile
