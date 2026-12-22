# Metric specification

**Spec version 1.** It is implemented in `mivt_core/metrics.py` (`METRIC_SPEC_VERSION`) and recorded in every result's
provenance. Changing any definition below requires a new spec version. Tests cite the IDs (`MET-*`).

## Conventions

- *P* = prediction voxels and *R* = reference voxels for one label. \|·\| is the voxel count.
- Both masks must be on the **same voxel grid** (`geometry.*` checks). Nothing is ever resampled.
- Distances are Euclidean in **mm**, using voxel spacing. Arithmetic is float64.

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

The suite was checked by mutation: swapping the spacing order, or breaking the empty-mask rule, makes these tests fail.
