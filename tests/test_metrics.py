"""Known-answer and property tests for docs/reference/metrics.md. Test names cite spec IDs."""

import math

import numpy as np
import pytest
import SimpleITK as sitk
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.extra.numpy import arrays

from mivt_core.metrics import boundary, compare, components, surface_distances
from mivt_core.phantoms import analytic_dice_offset_spheres, sphere_mask


def _arr(img):
    return sitk.GetArrayFromImage(img) > 0


# --- MET-VOL ---------------------------------------------------------------------------------

@pytest.mark.req("MET-1")
def test_met_vol_cube_exact(cube):
    m = compare(cube > 0, np.zeros_like(cube, bool), (0.5, 1.0, 2.0), 1.0)
    assert m["volume_diff_ml"] == pytest.approx(1000 * 0.5 * 1.0 * 2.0 / 1000)


@pytest.mark.req("MET-1")
def test_met_vol_sphere_analytic():
    r = 20.0
    m = sphere_mask(size=(64, 64, 64), spacing=(0.75, 0.75, 0.75), radius_mm=r)
    vol = _arr(m).sum() * 0.75**3
    assert vol == pytest.approx(4 / 3 * math.pi * r**3, rel=0.01)


# --- MET-DICE / MET-JAC ------------------------------------------------------------------------

@pytest.mark.req("MET-2")
@pytest.mark.parametrize("offset", [0.0, 4.0, 12.0, 40.0])
def test_met_dice_offset_spheres_analytic(offset):
    size, sp, r, c = (96, 96, 96), (0.5, 0.5, 0.5), 10.0, 24.0
    a = _arr(sphere_mask(size, sp, (c, c, c), r))
    b = _arr(sphere_mask(size, sp, (c + offset, c, c), r))
    m = compare(a, b, sp, 1.0)
    assert m["dice"] == pytest.approx(analytic_dice_offset_spheres(r, offset), abs=0.02)
    assert m["jaccard"] == pytest.approx(m["dice"] / (2 - m["dice"]))


# --- MET-HD (exact on shifted cubes; catches x/y/z spacing mix-ups) ---------------------------

@pytest.mark.req("MET-3")
@pytest.mark.parametrize("axis,spacing_index", [(2, 0), (1, 1), (0, 2)])  # array axis z,y,x
def test_met_hd_shifted_cube_exact(cube, axis, spacing_index):
    spacing = (0.7, 1.3, 2.0)
    shifted = np.roll(cube, 3, axis=axis)
    m = compare(cube > 0, shifted > 0, spacing, 1.0)
    assert m["hd_mm"] == pytest.approx(3 * spacing[spacing_index])


@pytest.mark.req("MET-3")
def test_met_hd_concentric_spheres():
    sp = (0.5, 0.5, 0.5)
    a = _arr(sphere_mask((80, 80, 80), sp, (20, 20, 20), 10.0))
    b = _arr(sphere_mask((80, 80, 80), sp, (20, 20, 20), 14.0))
    m = compare(a, b, sp, 1.0)
    voxel_diag = math.sqrt(3) * 0.5
    assert m["hd_mm"] == pytest.approx(4.0, abs=voxel_diag)
    assert m["hd95_mm"] <= m["hd_mm"]
    assert m["assd_mm"] == pytest.approx(4.0, abs=voxel_diag)


@pytest.mark.req("MET-3")
def test_met_hd95_ignores_small_outlier(cube):
    pred = cube.copy()
    pred[0, 0, 0] = 1  # one far-away voxel
    m = compare(pred > 0, cube > 0, (1, 1, 1), 1.0)
    assert m["hd_mm"] > 8
    assert m["hd95_mm"] == 0.0


# --- MET-NSD -----------------------------------------------------------------------------------

@pytest.mark.req("MET-4")
def test_met_nsd_tolerance_bounds(cube):
    shifted = np.roll(cube, 2, axis=2)
    assert compare(cube > 0, shifted > 0, (1, 1, 1), 2.0)["nsd"] == 1.0
    assert compare(cube > 0, shifted > 0, (1, 1, 1), 0.5)["nsd"] < 1.0


# --- MET-EMPTY ---------------------------------------------------------------------------------

@pytest.mark.req("MET-5")
def test_met_empty_both():
    z = np.zeros((5, 5, 5), bool)
    m = compare(z, z, (1, 1, 1), 1.0)
    assert (m["dice"], m["jaccard"], m["hd_mm"], m["nsd"]) == (1.0, 1.0, 0.0, 1.0)


@pytest.mark.req("MET-5")
def test_met_empty_one(cube):
    m = compare(cube > 0, np.zeros_like(cube, bool), (1, 1, 1), 1.0)
    assert (m["dice"], m["hd_mm"], m["hd95_mm"], m["assd_mm"], m["nsd"]) == (0, None, None, None, 0)
    assert m["volume_diff_rel"] is None


# --- MET-SURF / components ---------------------------------------------------------------------

@pytest.mark.req("MET-7")
def test_met_surf_boundary_of_cube(cube):
    assert boundary(cube > 0).sum() == 10**3 - 8**3


@pytest.mark.req("MET-7")
def test_met_surf_touching_array_edge_is_boundary():
    full = np.ones((4, 4, 4), bool)
    assert boundary(full).sum() == 4**3 - 2**3


@pytest.mark.req("MET-7")
def test_components_diagonal_touch_is_one():
    a = np.zeros((3, 3, 3), bool)
    a[0, 0, 0] = a[1, 1, 1] = True
    assert components(a) == 1


# --- Properties --------------------------------------------------------------------------------

masks = arrays(bool, (6, 6, 6))
spacings = st.tuples(*[st.floats(0.2, 3.0)] * 3)


@pytest.mark.req("MET-6")
@settings(max_examples=60, deadline=None)
@given(masks, masks, spacings)
def test_prop_symmetric_and_bounded(a, b, sp):
    ab, ba = compare(a, b, sp, 1.0), compare(b, a, sp, 1.0)
    assert 0.0 <= ab["dice"] <= 1.0
    for k in ("dice", "jaccard", "hd_mm", "hd95_mm", "assd_mm", "nsd"):
        assert ab[k] == pytest.approx(ba[k]) if ab[k] is not None else ba[k] is None


@pytest.mark.req("MET-6")
@settings(max_examples=40, deadline=None)
@given(masks, spacings)
def test_prop_identity(a, sp):
    m = compare(a, a, sp, 1.0)
    assert m["dice"] == 1.0 and m["nsd"] == 1.0
    assert m["hd_mm"] == 0.0


@pytest.mark.req("MET-6")
@settings(max_examples=40, deadline=None)
@given(masks, masks, spacings, st.tuples(*[st.integers(0, 4)] * 3))
def test_prop_translation_invariant(a, b, sp, shift):
    pa, pb = np.pad(a, 4), np.pad(b, 4)
    sa, sb = np.roll(pa, shift, (0, 1, 2)), np.roll(pb, shift, (0, 1, 2))
    m1, m2 = compare(pa, pb, sp, 1.0), compare(sa, sb, sp, 1.0)
    for k in ("dice", "hd_mm", "assd_mm", "nsd"):
        assert m1[k] == pytest.approx(m2[k]) if m1[k] is not None else m2[k] is None


@pytest.mark.req("MET-7")
def test_surface_distances_directed_sizes(cube):
    d_ab, d_ba = surface_distances(cube > 0, np.roll(cube, 1, 0) > 0, (1, 1, 1))
    assert d_ab.size == d_ba.size == boundary(cube > 0).sum()
