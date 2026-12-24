# Verification profile

A profile is a **TOML** file that defines the label map, thresholds and tolerances. Its canonical JSON form is hashed
(`provenance.profile_sha256`), so every result names the exact rules it was judged by. Unknown keys are rejected.

```toml
schema_version = "1"
name = "liver-ct-v3"
nsd_tolerance_mm = 1.0          # τ for NSD
nsd_tolerance_px = 2.0          # τ for NSD on 2D images without a pixel spacing

[geometry]                       # all optional; defaults shown
spacing_mm = 1e-4
origin_mm = 1e-3
direction = 1e-5
max_anisotropy = 3.0             # warning above this max/min spacing ratio
affine_crosscheck_mm = 1e-2      # SimpleITK vs NiBabel agreement

[defaults]                       # thresholds for every label; omit = not checked
dice_min = 0.90
hd95_max_mm = 3.0

[labels.1]
name = "liver"
required = true                  # default true: missing label is an error
volume_ml = [800, 2500]
max_components = 1
dice_min = 0.95                  # overrides [defaults]

[objects]                        # boxes, points, polygons; all optional, defaults shown
match_iou = 0.5
point_tolerance_mm = 5.0
point_tolerance_px = 10.0
```

## Thresholds

Allowed in `[defaults]` and in any `[labels.N]`. A label's own value overrides the default.

| Key | Fails when |
|---|---|
| `dice_min`, `jaccard_min`, `nsd_min` | metric < limit |
| `hd_max_mm`, `hd95_max_mm`, `assd_max_mm` | metric > limit |
| `hd_max_px`, `hd95_max_px`, `assd_max_px` | metric > limit, for 2D images without a pixel spacing (PNG, JPEG, …) |
| `volume_diff_rel_max` | \|relative volume (or area) difference\| > limit |

Limits in mm apply to images with a known spacing and limits in px to images without one. A limit in the other
unit is skipped, with an `info` finding that says so. One profile can therefore serve a dataset that mixes both.
See [2D images](../usage/images-2d.md#pixels-and-millimetres).

## Label map

Per label, besides the thresholds:

| Key | Meaning |
|---|---|
| `name` | shown in results and the app |
| `required` | default true: a missing label is an error |
| `volume_ml = [lo, hi]` | allowed volume (volumes) |
| `area_mm2 = [lo, hi]` | allowed area (2D images with a pixel spacing) |
| `area_px = [lo, hi]` | allowed area in pixels (2D images without one) |
| `max_components` | more connected pieces than this is an error |

- With `[labels.*]` present, labels in the data that are not in the map are **errors**, and so are missing labels with `required = true`.
- With no `[labels.*]`, labels are taken from the data and named `label_N`. Nothing is required.

## Objects

How [objects](../usage/objects.md) are matched and judged. Limits apply to each label and kind that has
reference objects.

| Key | Default | Meaning |
|---|---|---|
| `match_iou` | 0.5 | a box or polygon matches a reference one with at least this IoU |
| `point_tolerance_mm` | 5.0 | a point matches a reference point this close |
| `point_tolerance_px` | 10.0 | the same, for images without a pixel spacing |
| `precision_min` | none | error below it. When set, a single extra object is a warning, not an error |
| `recall_min` | none | error below it. When set, a single missed object is a warning, not an error |
| `iou_min` | none | error when the mean IoU of the matches is below it |

Without `precision_min` and `recall_min`, every object must match: each missed or extra object is an error.

A label used only by objects (a landmark, say) belongs in the label map like any other. A required label counts
as present when it is in the mask or among the objects.

## Verdict

`fail` if there is at least one finding with severity `error`, otherwise `pass`. Warnings never fail a case.
