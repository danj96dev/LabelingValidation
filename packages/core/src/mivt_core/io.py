"""Loading and hashing. SimpleITK is the single canonical reader; physical space is LPS."""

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
    ref = FileRef(role=role, path=str(p), sha256=sha256_file(p), size_bytes=p.stat().st_size)
    return Loaded(image=sitk.ReadImage(str(p)), ref=ref)
