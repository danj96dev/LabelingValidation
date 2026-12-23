"""Single-case segmentation verification: the engine behind `mivt verify`."""

from __future__ import annotations

import platform
import sys
from datetime import UTC, datetime
from pathlib import Path

import nibabel
import numpy as np
import scipy
import SimpleITK as sitk
from scipy import ndimage

from mivt_core import __version__
from mivt_core.geometry import orientation_findings, reader_crosscheck, same_grid
from mivt_core.io import Loaded, is_nifti, load
from mivt_core.metrics import (
    LIMITATIONS,
    METRIC_SPEC_VERSION,
    bbox_index,
    compare,
    components,
    voxel_volume_ml,
)
from mivt_core.profile import Profile, Thresholds
from mivt_core.schemas import (
    ComparisonMetrics,
    Finding,
    LabelResult,
    LabelStats,
    Provenance,
    VerificationResult,
)

_INT_TYPES = {sitk.sitkUInt8, sitk.sitkInt8, sitk.sitkUInt16, sitk.sitkInt16,
              sitk.sitkUInt32, sitk.sitkInt32, sitk.sitkUInt64, sitk.sitkInt64}

# (threshold field, metric field, kind) — kind "min" means metric must be >= limit.
_RULES = [
    ("dice_min", "dice", "min"),
    ("jaccard_min", "jaccard", "min"),
    ("nsd_min", "nsd", "min"),
    ("hd_max_mm", "hd_mm", "max"),
    ("hd95_max_mm", "hd95_mm", "max"),
    ("assd_max_mm", "assd_mm", "max"),
    ("volume_diff_rel_max", "volume_diff_rel", "absmax"),
]


def environment() -> dict[str, str]:
    import pydantic

    from mivt_core.buildinfo import version_string

    return {
        "mivt": version_string(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": sys.version.split()[0],
        "numpy": np.__version__,
        "scipy": scipy.__version__,
        "SimpleITK": sitk.Version.VersionString(),
        "nibabel": nibabel.__version__,
        "pydantic": pydantic.VERSION,
    }


def _load_checked(path, role, profile: Profile, findings: list[Finding]) -> Loaded:
    loaded = load(path, role)
    findings += orientation_findings(loaded.image, role, profile.geometry)
    if is_nifti(path):
        findings += reader_crosscheck(path, loaded.image, role, profile.geometry)
    return loaded


def _stats(arr: np.ndarray, label: int, spacing) -> LabelStats:
    m = arr == label
    n = int(m.sum())
    return LabelStats(voxels=n, volume_ml=n * voxel_volume_ml(spacing),
                      components=components(m) if n else 0, bbox_index=bbox_index(m))


def _mask_checks(img: sitk.Image, arr: np.ndarray, role: str, profile: Profile,
                 findings: list[Finding]) -> set[int]:
    if img.GetPixelID() not in _INT_TYPES:
        findings.append(Finding(check="mask.dtype", severity="error",
                                message=f"{role}: pixel type {img.GetPixelIDTypeAsString()} "
                                        "is not an integer label type"))
    present = {int(v) for v in np.unique(arr)} - {0}
    if profile.labels:
        for v in sorted(present - set(profile.labels)):
            findings.append(Finding(check="labels.unexpected", severity="error", label=v,
                                    message=f"{role}: label {v} is not in the profile label map"))
        for v, spec in profile.labels.items():
            if spec.required and v not in present:
                findings.append(Finding(check="labels.missing", severity="error", label=v,
                                        message=f"{role}: required label {v} ({spec.name}) "
                                                "is absent"))
    return present


def _to_mm(img: sitk.Image, zyx) -> list[float]:
    """Array index (z, y, x), possibly fractional, to a physical LPS point."""
    x, y, z = (float(v) for v in reversed(list(zyx)))
    return [round(v, 3) for v in img.TransformContinuousIndexToPhysicalPoint((x, y, z))]


def _smallest_component_mm(img: sitk.Image, mask: np.ndarray) -> list[float] | None:
    lab, n = ndimage.label(mask, structure=np.ones((3, 3, 3)))
    if n < 2:
        return None
    sizes = ndimage.sum_labels(mask, lab, index=range(1, n + 1))
    smallest = int(np.argmin(sizes)) + 1
    return _to_mm(img, ndimage.center_of_mass(lab == smallest))


def _label_checks(label: int, stats: LabelStats, profile: Profile, findings: list[Finding],
                  img: sitk.Image | None = None, arr: np.ndarray | None = None):
    spec = profile.labels.get(label)
    if spec is None or stats.voxels == 0:
        return
    if spec.volume_ml is not None:
        lo, hi = spec.volume_ml
        if not lo <= stats.volume_ml <= hi:
            findings.append(Finding(check="labels.volume_range", severity="error", label=label,
                                    message=f"{spec.name}: volume {stats.volume_ml:.2f} mL "
                                            f"outside [{lo}, {hi}]",
                                    value=stats.volume_ml, limit=f"[{lo}, {hi}]"))
    if spec.max_components is not None and stats.components > spec.max_components:
        loc = _smallest_component_mm(img, arr == label) if img is not None else None
        findings.append(Finding(check="labels.components", severity="error", label=label,
                                message=f"{spec.name}: {stats.components} connected components "
                                        f"(max {spec.max_components})",
                                value=stats.components, limit=spec.max_components,
                                location_mm=loc))


def _threshold_checks(label: int, name: str, m: ComparisonMetrics, t: Thresholds,
                      findings: list[Finding]):
    for field, metric, kind in _RULES:
        limit = getattr(t, field)
        if limit is None:
            continue
        value = getattr(m, metric)
        if value is None:
            findings.append(Finding(check=f"compare.{metric}", severity="error", label=label,
                                    message=f"{name}: {metric} is undefined (one mask empty)",
                                    limit=limit))
            continue
        ok = (value >= limit if kind == "min"
              else value <= limit if kind == "max" else abs(value) <= limit)
        if not ok:
            op = ">=" if kind == "min" else "<="
            shown = abs(value) if kind == "absmax" else value
            findings.append(Finding(check=f"compare.{metric}", severity="error", label=label,
                                    message=f"{name}: {metric} {shown:.4g} fails {op} {limit}",
                                    value=value, limit=limit, location_mm=m.hd_location_mm))


def verify_case(prediction: str | Path, *, image: str | Path | None = None,
                reference: str | Path | None = None,
                profile: Profile | None = None) -> VerificationResult:
    """Verify one segmentation, optionally against an image grid and a reference segmentation."""
    profile = profile or Profile()
    started = datetime.now(UTC)
    findings: list[Finding] = []

    pred = _load_checked(prediction, "prediction", profile, findings)
    inputs = [pred.ref]
    pred_arr = sitk.GetArrayFromImage(pred.image)
    spacing = pred.image.GetSpacing()
    present = _mask_checks(pred.image, pred_arr, "prediction", profile, findings)

    if image is not None:
        img = _load_checked(image, "image", profile, findings)
        inputs.insert(0, img.ref)
        findings += same_grid(img.image, pred.image, "image", "prediction", profile.geometry)

    ref_arr = None
    if reference is not None:
        ref = _load_checked(reference, "reference", profile, findings)
        inputs.append(ref.ref)
        grid = same_grid(ref.image, pred.image, "reference", "prediction", profile.geometry)
        findings += grid
        ref_arr = sitk.GetArrayFromImage(ref.image)
        present |= _mask_checks(ref.image, ref_arr, "reference", profile, findings)
        if grid:  # never compare masks on different grids
            findings.append(Finding(check="compare.skipped", severity="error",
                                    message="comparison skipped: prediction and reference grids "
                                            "differ"))
            ref_arr = None

    labels = sorted(present | set(profile.labels))
    results = []
    for label in labels:
        name = profile.label_name(label)
        p_stats = _stats(pred_arr, label, spacing)
        _label_checks(label, p_stats, profile, findings, pred.image, pred_arr)
        lr = LabelResult(label=label, name=name, prediction=p_stats)
        if ref_arr is not None:
            lr.reference = _stats(ref_arr, label, spacing)
            m = compare(pred_arr == label, ref_arr == label, spacing, profile.nsd_tolerance_mm)
            hd_index = m.pop("hd_index")
            m["hd_location_mm"] = _to_mm(pred.image, hd_index) if hd_index else None
            lr.comparison = ComparisonMetrics(**m)
            _threshold_checks(label, name, lr.comparison, profile.thresholds_for(label), findings)
        results.append(lr)

    counts = {s: sum(f.severity == s for f in findings) for s in ("info", "warning", "error")}
    return VerificationResult(
        verdict="fail" if counts["error"] else "pass",
        counts=counts,
        findings=findings,
        labels=results,
        provenance=Provenance(
            metric_spec_version=METRIC_SPEC_VERSION,
            tool_version=__version__,
            inputs=inputs,
            profile_sha256=profile.sha256(),
            profile=profile.model_dump(mode="json"),
            environment=environment(),
            limitations=LIMITATIONS,
            started_at=started,
            finished_at=datetime.now(UTC),
        ),
    )
