"""Geometry validation: grid agreement, orientation sanity, independent reader cross-check."""

from __future__ import annotations

from pathlib import Path

import nibabel as nib
import numpy as np
import SimpleITK as sitk

from mivt_core.profile import GeometryTolerance
from mivt_core.schemas import Finding

_LPS_TO_RAS = np.diag([-1.0, -1.0, 1.0])


def affine_lps(img: sitk.Image) -> np.ndarray:
    """4x4 index (i, j, k) -> LPS mm, as SimpleITK interprets the image."""
    d = np.array(img.GetDirection()).reshape(3, 3)
    a = np.eye(4)
    a[:3, :3] = d @ np.diag(img.GetSpacing())
    a[:3, 3] = img.GetOrigin()
    return a


def affine_ras(img: sitk.Image) -> np.ndarray:
    a = affine_lps(img)
    a[:3, :] = _LPS_TO_RAS @ a[:3, :]
    return a


def same_grid(a: sitk.Image, b: sitk.Image, role_a: str, role_b: str,
              tol: GeometryTolerance) -> list[Finding]:
    """Errors if `b` is not on exactly the same voxel grid as `a` (no resampling is ever done)."""
    pair = f"{role_b} vs {role_a}"
    if a.GetSize() != b.GetSize():
        return [Finding(check="geometry.size", severity="error",
                        message=f"{pair}: size {b.GetSize()} != {a.GetSize()}",
                        value=str(b.GetSize()), limit=str(a.GetSize()))]
    out = []
    checks = [
        ("geometry.spacing", a.GetSpacing(), b.GetSpacing(), tol.spacing_mm, "spacing"),
        ("geometry.origin", a.GetOrigin(), b.GetOrigin(), tol.origin_mm, "origin"),
        ("geometry.direction", a.GetDirection(), b.GetDirection(), tol.direction, "direction"),
    ]
    for check, va, vb, limit, what in checks:
        diff = float(np.max(np.abs(np.subtract(va, vb))))
        if diff > limit:
            out.append(Finding(check=check, severity="error",
                               message=f"{pair}: {what} differs by {diff:.3g} (tolerance {limit})",
                               value=diff, limit=limit))
    return out


def orientation_findings(img: sitk.Image, role: str, tol: GeometryTolerance,
                         dims: int = 3) -> list[Finding]:
    """Anisotropy and oblique checks. A 2D image (or one-slice volume) has no meaningful
    spacing across the slice, so only the in-plane spacing counts."""
    out = []
    sp = img.GetSpacing()[:2] if dims == 2 else img.GetSpacing()
    ratio = max(sp) / min(sp)
    if ratio > tol.max_anisotropy:
        out.append(Finding(check="geometry.anisotropy", severity="warning",
                           message=f"{role}: voxel anisotropy {ratio:.2f} exceeds "
                                   f"{tol.max_anisotropy} (surface metrics are less reliable)",
                           value=ratio, limit=tol.max_anisotropy))
    n = img.GetDimension()
    d = np.abs(np.array(img.GetDirection()).reshape(n, n))
    if np.max(np.abs(d - np.round(d))) > 1e-3:
        out.append(Finding(check="geometry.oblique", severity="warning",
                           message=f"{role}: direction matrix is not axis-aligned (oblique)"))
    return out


def reader_crosscheck(path: str | Path, img: sitk.Image, role: str,
                      tol: GeometryTolerance) -> list[Finding]:
    """Compare SimpleITK's interpretation with NiBabel's. Disagreement means ambiguous geometry."""
    hdr_img = nib.load(str(path))
    out = []
    corner_diff = _corner_distance(affine_ras(img), hdr_img.affine, img.GetSize())
    if corner_diff > tol.affine_crosscheck_mm:
        out.append(Finding(check="geometry.reader_disagreement", severity="error",
                           message=f"{role}: SimpleITK and NiBabel place the volume up to "
                                   f"{corner_diff:.3g} mm apart; header geometry is ambiguous",
                           value=corner_diff, limit=tol.affine_crosscheck_mm))
    header = hdr_img.header
    q, qcode = header.get_qform(coded=True)
    s, scode = header.get_sform(coded=True)
    if qcode and scode and q is not None and s is not None:
        qs_diff = _corner_distance(q, s, img.GetSize())
        if qs_diff > tol.affine_crosscheck_mm:
            out.append(Finding(check="geometry.qform_sform_conflict", severity="warning",
                               message=f"{role}: qform and sform differ by up to {qs_diff:.3g} mm",
                               value=qs_diff, limit=tol.affine_crosscheck_mm))
    return out


def _corner_distance(a: np.ndarray, b: np.ndarray, size: tuple[int, int, int]) -> float:
    """Max distance (mm) between where two affines put the 8 corners of the voxel grid."""
    corners = np.array([[i, j, k, 1.0] for i in (0, size[0] - 1)
                        for j in (0, size[1] - 1) for k in (0, size[2] - 1)]).T
    return float(np.max(np.linalg.norm((a @ corners - b @ corners)[:3], axis=0)))
