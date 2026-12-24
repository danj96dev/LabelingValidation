# Metric specification

**Spec version 2.** It is implemented in `mivt_core/metrics.py` (`METRIC_SPEC_VERSION`) and recorded in every result's
provenance. Changing any definition below requires a new spec version. Tests cite the IDs (`MET-*`).

## Conventions

- *P* = prediction voxels and *R* = reference voxels for one label. \|·\| is the voxel count.
- Both masks must be on the **same voxel grid** (`geometry.*` checks). Nothing is ever resampled.
- Distances are Euclidean in **mm**, using voxel spacing. Arithmetic is float64. For 2D images without a pixel
  spacing they are in pixels instead: see [MET-2D](#met-2d-2d-images-and-pixel-units).

## Definitions

| ID | Metric | Definition |
|---|---|---|
| MET-VOL | Volume | \|X\| × voxel volume, in mL |
| | `volume_diff_ml` | vol(P) − vol(R) |
| | `volume_diff_rel` | (vol(P) − vol(R)) / vol(R); `null` if R is empty |
| MET-DICE | Dice | 2\|P∩R\| / (\|P\| + \|R\|) |
| MET-JAC | Jaccard | \|P∩R\| / \|P∪R\| |
| MET-SURF | Boundary ∂X | voxels of X with at least one **face** neighbour (6-connectivity) outside X; the array edge counts as outside |
| | Directed distances | d(P→R): for each voxel in ∂P, the distance from its centre to the nearest voxel centre in ∂R; likewise d(R→P) |
| MET-HD | `hd_mm` | max( max d(P→R), max d(R→P) ) |
| MET-HD95 | `hd95_mm` | max( P95 d(P→R), P95 d(R→P) ), using NumPy's default linear-interpolation percentile |
| MET-ASSD | `assd_mm` | (Σ d(P→R) + Σ d(R→P)) / (\|∂P\| + \|∂R\|) |
| MET-NSD | `nsd` | ( #{d(P→R) ≤ τ} + #{d(R→P) ≤ τ} ) / (\|∂P\| + \|∂R\|), with τ = profile `nsd_tolerance_mm` |
| — | Components | connected components with full (26) connectivity |

!!! note "Why this HD95"
    "HD95" has several definitions in the literature. This one, the maximum of the two directed 95th percentiles, matches
    the common MONAI and DeepMind `surface-distance` behaviour. A pooled percentile over both sets gives different numbers.

## MET-2D: 2D images and pixel units

A 2D image (PNG, JPEG, a single DICOM image, a 2D NIfTI) is handled as a volume of one slice, so all
definitions above apply, with these changes:

| | 2D image |
|---|---|
| Boundary ∂X | only the four in-plane face neighbours count. Above and below the slice is not "outside", otherwise every pixel would be a boundary pixel |
| Size | area in mm² (`area_mm2`) when the pixel spacing is known, else the pixel count (`voxels`). `volume_ml` and `volume_diff_ml` are `null` |
| Distances without pixel spacing | computed on a unit grid, reported in pixels in `hd_px`, `hd95_px`, `assd_px`; the `*_mm` fields are `null` |
| NSD tolerance without pixel spacing | τ = profile `nsd_tolerance_px` (default 2), recorded as `nsd_tolerance_px` |

The result's `space` says which applies: `dims` (2 or 3) and `spacing_known`. A pixel spacing is known for NIfTI,
NRRD and MHA files, and for DICOM images with Pixel Spacing or Imager Pixel Spacing. It is never known for PNG,
JPEG, BMP and TIFF.

Version 2 of this specification added MET-2D. Results of 3D volumes are the same as in version 1. A one-slice volume
now has an in-plane boundary, where version 1 counted every pixel.

## Objects

Boxes, points and polygons ([Boxes, points and tags](../usage/objects.md)) are compared per label and kind.
They are positions in LPS mm, so these definitions do not depend on how the image is stored. For an image without
pixel spacing, mm are pixels.

| ID | Metric | Definition |
|---|---|---|
| OBJ-IOU-BOX | Box IoU | volume of the intersection / volume of the union of two axis-aligned boxes. A box that is thinner than one voxel along an axis (a box drawn in a slice) counts as one voxel thick there, centred on its plane |
| OBJ-IOU-POLY | Polygon IoU | area of the intersection / area of the union of two polygons in the same slice, sampled on a grid 4 times finer than the pixels (even-odd rule). Polygons in different slices: 0 |
| OBJ-DIST | Point distance | Euclidean distance in mm (px without spacing) |
| OBJ-MATCH | Matching | all pairs are scored; pairs are taken best first (highest IoU, shortest distance), each object at most once, while the score passes: IoU ≥ `match_iou`, or distance ≤ `point_tolerance_mm` (`_px`) |
| | `precision` | matched / predicted; `null` with no predicted objects |
| | `recall` | matched / reference; `null` with no reference objects |
| | `mean_iou` | mean IoU of the matched boxes or polygons |
| | `mean_distance`, `max_distance` | over the matched points |
| — | Polylines | counted (`n_pred`, `n_ref`), not matched |
| OBJ-TAGS | Tags | case tags: equal or not. Object tags: on matched pairs, how many agree |

Greedy matching is not an optimal assignment. With well separated objects both give the same pairs. With
crowded, overlapping objects an optimal assignment can match one more pair.

## MET-EMPTY: empty masks

| Case | Dice / Jaccard | HD, HD95, ASSD | NSD |
|---|---|---|---|
| P and R both empty | 1 | 0 | 1 |
| Exactly one empty | 0 | `null` (undefined) | 0 |

A threshold on an undefined metric is an **error** finding, never a silent pass.

## Known limitations

These are also written into every result as `provenance.limitations`.

- Surface distances are measured between boundary-voxel centres, not continuous surfaces. Expect errors up to about one
  voxel diagonal.
- NSD weights boundary voxels equally rather than by surface area, which biases it on anisotropic grids.

## Verification evidence

| Test | Shows |
|---|---|
| `test_met_hd_shifted_cube_exact` | HD is exact for shifted cubes on anisotropic grids, along each axis (catches x/y/z spacing mix-ups) |
| `test_met_dice_offset_spheres_analytic` | Dice matches the closed form for two offset spheres |
| `test_met_hd_concentric_spheres` | HD and ASSD ≈ \|r₁ − r₂\| within one voxel diagonal |
| `test_prop_*` | symmetry, bounds, identity and translation invariance on random masks (Hypothesis) |
| `test_geo_orientation_invariance` | results do not depend on storage orientation |
| `test_pixels_without_spacing` | 2D without spacing: HD of a square shifted by 3 px is exactly 3 px; no mm value is reported |
| `test_2d_boundary_and_known_spacing` | the 2D boundary is the outline; with a spacing, areas are in mm² and HD in mm |

The suite was checked by mutation: swapping the spacing order, or breaking the empty-mask rule, makes these tests fail.
