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
from mivt_core.io import ImageInfo, Loaded, as_volume, image_info, is_nifti, load, read_mask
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
    Space,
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
    ("hd_max_px", "hd_px", "max"),
    ("hd95_max_px", "hd95_px", "max"),
    ("assd_max_px", "assd_px", "max"),
    ("volume_diff_rel_max", "volume_diff_rel", "absmax"),
]
_DISTANCES = ("hd", "hd95", "assd")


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


def _load_checked(path, role, profile: Profile, findings: list[Finding]
                  ) -> tuple[Loaded, ImageInfo]:
    """Load, check and return the input as a volume (2D images become one slice)."""
    loaded = load(path, role)
    if role != "image":
        try:
            loaded.image, note = read_mask(path, loaded.image)
        except ValueError as exc:
            raise ValueError(f"{role}: {exc}") from exc
        if note:
            findings.append(Finding(check="mask.binary_255", severity="info",
                                    message=f"{role}: {note}"))
    info = image_info(path, loaded.image)
    findings += orientation_findings(loaded.image, role, profile.geometry, dims=info.dims)
    if is_nifti(path) and loaded.image.GetDimension() == 3:
        findings += reader_crosscheck(path, loaded.image, role, profile.geometry)
    loaded.image = as_volume(loaded.image)
    return loaded, info


def _stats(arr: np.ndarray, label: int, spacing, space: Space) -> LabelStats:
    m = arr == label
    n = int(m.sum())
    size = {}
    if space.dims == 3:
        size["volume_ml"] = n * voxel_volume_ml(spacing)
    elif space.spacing_known:
        size["area_mm2"] = n * float(spacing[0] * spacing[1])
    return LabelStats(voxels=n, components=components(m) if n else 0, bbox_index=bbox_index(m),
                      **size)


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
    # A size range applies when the result has that kind of size (volume, area or pixels).
    for rng, value, check, what in (
            (spec.volume_ml, stats.volume_ml, "labels.volume_range", "volume {:.2f} mL"),
            (spec.area_mm2, stats.area_mm2, "labels.area_range", "area {:.1f} mm²"),
            (spec.area_px, stats.voxels if stats.volume_ml is None and stats.area_mm2 is None
             else None, "labels.area_range", "area {:.0f} px")):
        if rng is None or value is None:
            continue
        lo, hi = rng
        if not lo <= value <= hi:
            findings.append(Finding(check=check, severity="error", label=label,
                                    message=f"{spec.name}: {what.format(value)} "
                                            f"outside [{lo}, {hi}]",
                                    value=value, limit=f"[{lo}, {hi}]"))
    if spec.max_components is not None and stats.components > spec.max_components:
        loc = _smallest_component_mm(img, arr == label) if img is not None else None
        findings.append(Finding(check="labels.components", severity="error", label=label,
                                message=f"{spec.name}: {stats.components} connected components "
                                        f"(max {spec.max_components})",
                                value=stats.components, limit=spec.max_components,
                                location_mm=loc))


def _threshold_checks(label: int, name: str, m: ComparisonMetrics, t: Thresholds,
                      findings: list[Finding], space: Space):
    unit = "mm" if space.spacing_known else "px"
    for field, metric, kind in _RULES:
        limit = getattr(t, field)
        if limit is None:
            continue
        if metric.endswith(("_mm", "_px")) and not metric.endswith(unit):
            findings.append(Finding(
                check=f"compare.{metric}", severity="info", label=label, limit=limit,
                message=f"{name}: {field} not checked: lengths in this image are in {unit}"))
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

    pred, info = _load_checked(prediction, "prediction", profile, findings)
    inputs = [pred.ref]
    pred_arr = sitk.GetArrayFromImage(pred.image)
    present = _mask_checks(pred.image, pred_arr, "prediction", profile, findings)

    if image is not None:
        img, info = _load_checked(image, "image", profile, findings)  # the image decides units
        inputs.insert(0, img.ref)
        findings += same_grid(img.image, pred.image, "image", "prediction", profile.geometry)
    space = Space(dims=info.dims, spacing_known=info.spacing_known)
    # Without a pixel spacing, every length is in pixels: compute on a unit grid.
    spacing = pred.image.GetSpacing() if space.spacing_known else (1.0, 1.0, 1.0)

    ref_arr = None
    if reference is not None:
        ref, _ = _load_checked(reference, "reference", profile, findings)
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
        p_stats = _stats(pred_arr, label, spacing, space)
        _label_checks(label, p_stats, profile, findings, pred.image, pred_arr)
        lr = LabelResult(label=label, name=name, prediction=p_stats)
        if ref_arr is not None:
            lr.reference = _stats(ref_arr, label, spacing, space)
            tol = profile.nsd_tolerance_mm if space.spacing_known else profile.nsd_tolerance_px
            m = compare(pred_arr == label, ref_arr == label, spacing, tol)
            hd_index = m.pop("hd_index")
            m["hd_location_mm"] = _to_mm(pred.image, hd_index) if hd_index else None
            if space.dims == 2:
                m["volume_diff_ml"] = None
            if not space.spacing_known:  # pixels: move every length to its *_px field
                for k in _DISTANCES:
                    m[f"{k}_px"] = m.pop(f"{k}_mm")
                m["nsd_tolerance_px"] = m.pop("nsd_tolerance_mm")
            lr.comparison = ComparisonMetrics(**m)
            _threshold_checks(label, name, lr.comparison, profile.thresholds_for(label), findings,
                              space)
        results.append(lr)

    counts = {s: sum(f.severity == s for f in findings) for s in ("info", "warning", "error")}
    return VerificationResult(
        verdict="fail" if counts["error"] else "pass",
        space=space,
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
