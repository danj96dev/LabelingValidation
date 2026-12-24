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

## Verdict

`fail` if there is at least one finding with severity `error`, otherwise `pass`. Warnings never fail a case.
