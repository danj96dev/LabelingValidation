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
from mivt_core.io import (
    ImageInfo,
    Loaded,
    as_volume,
    image_info,
    is_nifti,
    load,
    read_mask,
    sha256_input,
)
from mivt_core.metrics import (
    LIMITATIONS,
    METRIC_SPEC_VERSION,
    bbox_index,
    compare,
    components,
    voxel_volume_ml,
)
from mivt_core.objects import ObjectSet, match, read_objects
from mivt_core.profile import Profile, Thresholds
from mivt_core.schemas import (
    ComparisonMetrics,
    FileRef,
    Finding,
    LabelResult,
    LabelStats,
    ObjectResult,
    Provenance,
    Space,
    TagResult,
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


def _load_checked(path, role, profile: Profile, findings: list[Finding],
                  series_uid: str | None = None) -> tuple[Loaded, ImageInfo]:
    """Load, check and return the input as a volume (2D images become one slice)."""
    loaded = load(path, role, series_uid)
    if role != "image":
        try:
            loaded.image, note = read_mask(path, loaded.image)
        except ValueError as exc:
            raise ValueError(f"{role}: {exc}") from exc
        if note:
            findings.append(Finding(check="mask.binary_255", severity="info",
                                    message=f"{role}: {note}"))
    info = image_info(path, loaded.image, series_uid)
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
                 findings: list[Finding], drawn: set[int] = frozenset()) -> set[int]:
    """`drawn`: labels the role has as objects; a required label drawn only as boxes or
    points is not missing."""
    if img.GetPixelID() not in _INT_TYPES:
        findings.append(Finding(check="mask.dtype", severity="error",
                                message=f"{role}: pixel type {img.GetPixelIDTypeAsString()} "
                                        "is not an integer label type"))
    present = {int(v) for v in np.unique(arr)} - {0}
    if profile.labels:
        for v in sorted((present | drawn) - set(profile.labels)):
            findings.append(Finding(check="labels.unexpected", severity="error", label=v,
                                    message=f"{role}: label {v} is not in the profile label map"))
        for v, spec in profile.labels.items():
            if spec.required and v not in present | drawn:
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


def _load_objects(path, role: str, inputs: list[FileRef]) -> ObjectSet:
    p = Path(path)
    sha, size = sha256_input(p)
    inputs.append(FileRef(role=role, path=str(p), sha256=sha, size_bytes=size))
    try:
        return read_objects(p)
    except ValueError as exc:
        raise ValueError(f"{role}: {p.name}: {str(exc).splitlines()[0]}") from exc


def _object_checks(po: ObjectSet, ro: ObjectSet | None, profile: Profile, space: Space,
                   spacing, findings: list[Finding]) -> tuple[list[ObjectResult],
                                                         list[TagResult]]:
    """Match objects per label and kind; every reference object should be found and every
    predicted one should be real, unless the profile allows a rate (recall_min,
    precision_min), which turns single misses into warnings."""
    rules = profile.objects
    tol = rules.point_tolerance_mm if space.spacing_known else rules.point_tolerance_px
    keys = {(o.label, o.kind) for o in po.objects}
    if ro is not None:
        keys |= {(o.label, o.kind) for o in ro.objects}
    results: list[ObjectResult] = []
    pair_tags: dict[str, list[int]] = {}
    for label, kind in sorted(keys):
        name = profile.label_name(label)
        p = [o for o in po.objects if (o.label, o.kind) == (label, kind)]
        if ro is None:
            results.append(ObjectResult(label=label, name=name, kind=kind, n_pred=len(p)))
            continue
        r = [o for o in ro.objects if (o.label, o.kind) == (label, kind)]
        if kind == "polyline":  # counts only in this version
            results.append(ObjectResult(label=label, name=name, kind=kind, n_pred=len(p),
                                        n_ref=len(r)))
            continue
        m = match(p, r, kind, spacing=spacing, match_iou=rules.match_iou,
                  point_tolerance=tol)
        k = len(m["pairs"])
        scores = [sc for _, _, sc in m["pairs"]]
        res = ObjectResult(label=label, name=name, kind=kind, n_pred=len(p), n_ref=len(r),
                           matched=k, precision=k / len(p) if p else None,
                           recall=k / len(r) if r else None)
        if kind == "point":
            res.mean_distance = float(np.mean(scores)) if scores else None
            res.max_distance = float(np.max(scores)) if scores else None
        else:
            res.mean_iou = float(np.mean(scores)) if scores else None
        results.append(res)
        unit = space.length_unit
        how = (f"within {tol:g} {unit}" if kind == "point"
               else f"with IoU >= {rules.match_iou:g}")
        for o in m["missed"]:
            findings.append(Finding(
                check="objects.missed", label=label, location_mm=list(o.center),
                severity="warning" if rules.recall_min is not None else "error",
                message=f"{name}: reference {kind} {o.id} has no predicted {kind} {how}"))
        for o in m["extra"]:
            findings.append(Finding(
                check="objects.extra", label=label, location_mm=list(o.center),
                severity="warning" if rules.precision_min is not None else "error",
                message=f"{name}: predicted {kind} {o.id} matches no reference {kind} {how}"))
        plural = {"box": "boxes", "point": "points", "polygon": "polygons"}[kind]
        for check, value, limit in (("objects.precision", res.precision, rules.precision_min),
                                    ("objects.recall", res.recall, rules.recall_min),
                                    ("objects.iou", res.mean_iou, rules.iou_min)):
            if limit is not None and value is not None and value < limit:
                what = check.split(".")[1]
                findings.append(Finding(check=check, severity="error", label=label,
                                        value=value, limit=limit,
                                        message=f"{name} {plural}: {what} {value:.3g} "
                                                f"fails >= {limit}"))
        for pobj, robj, _ in m["pairs"]:
            for tag in sorted(set(pobj.tags) | set(robj.tags)):
                agree = pobj.tags.get(tag) == robj.tags.get(tag)
                t = pair_tags.setdefault(tag, [0, 0])
                t[0] += agree
                t[1] += 1
                if not agree:
                    findings.append(Finding(
                        check="tags.mismatch", severity="error", label=label,
                        location_mm=list(robj.center),
                        value=pobj.tags.get(tag), limit=robj.tags.get(tag),
                        message=f"{name}: {kind} {pobj.id} has {tag} = "
                                f"{pobj.tags.get(tag) or '(none)'}, the reference "
                                f"{robj.tags.get(tag) or '(none)'}"))
    tags = [TagResult(name=t, scope="object", agree=a, total=n)
            for t, (a, n) in sorted(pair_tags.items())]
    case_names = sorted(set(po.tags) | (set(ro.tags) if ro is not None else set()))
    for t in case_names:
        pv = po.tags.get(t)
        if ro is None:
            tags.append(TagResult(name=t, scope="case", prediction=pv, agree=0, total=0))
            continue
        rv = ro.tags.get(t)
        tags.append(TagResult(name=t, scope="case", prediction=pv, reference=rv,
                              agree=int(pv == rv), total=1))
        if pv != rv:
            findings.append(Finding(check="tags.mismatch", severity="error", value=pv, limit=rv,
                                    message=f"case tag {t}: {pv or '(none)'}, the reference "
                                            f"{rv or '(none)'}"))
    return results, tags


def verify_case(prediction: str | Path, *, image: str | Path | None = None,
                reference: str | Path | None = None,
                profile: Profile | None = None,
                prediction_objects: str | Path | None = None,
                reference_objects: str | Path | None = None,
                image_series: str | None = None) -> VerificationResult:
    """Verify one segmentation, optionally against an image grid and a reference segmentation,
    and the objects and tags drawn on it (`*.objects.json`) against reference objects.
    `image_series` picks the DICOM series when the image is a folder with several."""
    profile = profile or Profile()
    started = datetime.now(UTC)
    findings: list[Finding] = []

    obj_inputs: list[FileRef] = []
    po = ro = None
    if prediction_objects is not None or reference_objects is not None:
        po = (_load_objects(prediction_objects, "prediction_objects", obj_inputs)
              if prediction_objects is not None else ObjectSet())
        if reference_objects is not None:
            ro = _load_objects(reference_objects, "reference_objects", obj_inputs)

    pred, info = _load_checked(prediction, "prediction", profile, findings)
    inputs = [pred.ref]
    pred_arr = sitk.GetArrayFromImage(pred.image)
    present = _mask_checks(pred.image, pred_arr, "prediction", profile, findings,
                           {o.label for o in po.objects} if po is not None else set())

    if image is not None:
        img, info = _load_checked(image, "image", profile, findings,  # the image decides units
                                  image_series)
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
        present |= _mask_checks(ref.image, ref_arr, "reference", profile, findings,
                                {o.label for o in ro.objects} if ro is not None else set())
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

    obj_results, tag_results = [], []
    if po is not None:
        inputs += obj_inputs
        # spacing along each physical (LPS) axis, which is how objects are stored
        d = np.abs(np.array(pred.image.GetDirection()).reshape(3, 3))
        phys = tuple(float(v) for v in d @ np.asarray(spacing, float))
        obj_results, tag_results = _object_checks(po, ro, profile, space, phys, findings)

    counts = {s: sum(f.severity == s for f in findings) for s in ("info", "warning", "error")}
    return VerificationResult(
        verdict="fail" if counts["error"] else "pass",
        space=space,
        counts=counts,
        findings=findings,
        labels=results,
        objects=obj_results,
        tags=tag_results,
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
