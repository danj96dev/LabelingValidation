"""M0 known-answer tests: phantom geometry and subprocess execution."""

import math

import pytest
import SimpleITK as sitk
from mivt_core.metrics import dice
from mivt_core.phantoms import analytic_dice_offset_spheres, sphere_mask
from mivt_core.worker import run_offset_sphere_dice


def test_sphere_volume_matches_analytic():
    r = 20.0
    m = sphere_mask(size=(64, 64, 64), spacing=(0.75, 0.75, 0.75), radius_mm=r)
    stats = sitk.StatisticsImageFilter()
    stats.Execute(m)
    voxel_vol = 0.75**3
    assert stats.GetSum() * voxel_vol == pytest.approx(4 / 3 * math.pi * r**3, rel=0.01)


@pytest.mark.parametrize("offset", [0.0, 4.0, 12.0, 40.0])
def test_dice_offset_spheres_matches_analytic(offset):
    size, sp, r, c = (96, 96, 96), (0.5, 0.5, 0.5), 10.0, 24.0
    a = sphere_mask(size, sp, (c, c, c), r)
    b = sphere_mask(size, sp, (c + offset, c, c), r)
    assert dice(a, b) == pytest.approx(analytic_dice_offset_spheres(r, offset), abs=0.02)


def test_dice_both_empty_is_one():
    e = sitk.Image(8, 8, 8, sitk.sitkUInt8)
    assert dice(e, e) == 1.0


def test_job_runs_in_spawned_subprocess():
    r = run_offset_sphere_dice()
    assert r["pid"] != r["parent_pid"]
    assert r["dice"] == pytest.approx(r["analytic"], abs=0.02)
