# Verify a segmentation

```sh
mivt verify PREDICTION [--image IMAGE] [--reference REFERENCE] [--profile PROFILE.toml]
            [--out result.json] [--report report.html] [--json] [--inline] [-v]
mivt report result.json [-o report.html] [--no-snapshots]
```

| Input | Effect |
|---|---|
| `PREDICTION` only | single-mask checks: label map, volumes, components, orientation, header cross-check |
| `--image` | also checks that the mask is on the image's voxel grid. A file (NIfTI, NRRD, MHA, PNG, JPEG, TIFF, BMP), or a folder holding a DICOM series ([DICOM](dicom.md)). For 2D images see [2D images](images-2d.md) |
| `--reference` | also computes the [comparison metrics](../reference/metrics.md) per label and applies thresholds |
| `--profile` | the [rules](../reference/profile.md); without it, metrics are reported but no thresholds are applied |

**Exit codes:** `0` pass, `1` fail, `2` usage or input error. Usable directly in CI.

Verification runs as a [job](../reference/jobs.md) in a separate worker process, the same way it runs in the desktop
app. `--inline` runs it in the CLI's own process, which is useful for debugging and profiling. With `-v`, a failed
job prints the worker's log, including the traceback.

## Try it

```sh
uv run mivt demo-data demo/
uv run mivt verify demo/prediction.nii.gz --image demo/image.nii.gz \
    --reference demo/reference.nii.gz --profile demo/profile.toml --out demo/result.json
```

```text
verdict: FAIL  (1 error, 0 warnings)
  [1] sphere               33.49 mL  dice 0.9249  hd95 1.79 mm  nsd 0.545
  [2] box                   9.63 mL  dice 0.9984  hd95 0.00 mm  nsd 0.994
  ERROR   labels.components: box: 2 connected components (max 1)
```

The demo prediction has two planted defects. The sphere is shifted by 2 mm, and its Dice matches the analytic 0.9251.
The box has a small detached fragment: HD95 ignores it, but `max_components` catches it.

## HTML report

`--report report.html`, or `mivt report result.json` afterwards, writes one self-contained file with no external assets
and no scripts. It contains:

- the verdict, a per-label metrics table with failing values in red, and the findings with their locations
- when objects were verified, an Objects table (matched, precision, recall, fit per label and kind) and a Tags table
- one axial snapshot per label, taken at the slice with the most disagreement, in the desktop app's colours (missed
  voxels in red, extra in amber, each hatched on its own diagonal). Snapshots need the input files still on disk.
- the inputs with SHA-256 hashes, the profile and its hash, and provenance: operation, metric spec, tool, library
  versions and timestamps
- the intended-use statement and the known limitations

## Result file

`result.json` follows schema version 3 (`mivt_core/schemas.py`):

| Field | Contents |
|---|---|
| `verdict`, `counts` | pass/fail and the number of findings per severity |
| `space` | `dims` (2 or 3) and `spacing_known`: whether lengths are mm or pixels ([2D images](images-2d.md#pixels-and-millimetres)) |
| `findings[]` | `check` id, `severity`, `message`, and optional `label`, `value`, `limit` |
| `labels[]` | per label: prediction and reference stats (voxels, `volume_ml` or `area_mm2`, components, bounding box) and `comparison` metrics (`*_mm`, or `*_px` without a pixel spacing) |
| `objects[]` | per label and kind of [object](objects.md): counts, matched, `precision`, `recall`, `mean_iou` or `mean_distance` (empty without object files) |
| `tags[]` | per tag: the predicted and reference value (case tags) or how many matched pairs agree (object tags) |
| `provenance` | SHA-256 of every input (with `series_uid` when a DICOM series other than the largest was read), profile and profile hash, metric spec version, tool and library versions, platform, timestamps, limitations |

Two runs on the same inputs produce identical results apart from timestamps; a test enforces this. Version 2 added
`space` and the 2D fields, version 3 `objects` and `tags`. Results of versions 1 and 2 still load.

Objects are verified when you pass their files: `--objects prediction.objects.json` and
`--reference-objects reference.objects.json` (see [Boxes, points and tags](objects.md#verify)).

## Check ids

| Id | Severity | Meaning |
|---|---|---|
| `geometry.size` / `.spacing` / `.origin` / `.direction` | error | inputs are not on the same voxel grid; comparison is skipped (`compare.skipped`) |
| `geometry.reader_disagreement` | error | SimpleITK and NiBabel place the volume differently: ambiguous header |
| `geometry.qform_sform_conflict` | warning | NIfTI qform and sform disagree |
| `geometry.anisotropy`, `geometry.oblique` | warning | surface metrics less reliable / oblique volume |
| `mask.dtype` | error | mask is not an integer image |
| `mask.binary_255` | info | a 2D mask saved as 0/255 was read as label 1 |
| `labels.unexpected` / `labels.missing` | error | label map violations |
| `labels.volume_range` / `labels.area_range` / `labels.components` | error | profile limits |
| `compare.<metric>` | error | threshold failed, or metric undefined |
| `compare.<metric>` | info | a limit in mm on an image without pixel spacing (or in px on one with), not applied |
| `objects.missed` / `objects.extra` | error (warning when `recall_min` / `precision_min` is set) | a reference object with no match / a predicted object that matches nothing, with its location |
| `objects.precision` / `.recall` / `.iou` | error | below the profile's object limits |
| `tags.mismatch` | error | a case tag differs, or a matched pair disagrees on an object tag |
