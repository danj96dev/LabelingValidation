"""Geometry validation: orientation invariance, grid mismatch, reader cross-check (GEO-*)."""

import nibabel as nib
import numpy as np
import pytest

from conftest import write_mask
from mivt_core.profile import Profile
from mivt_core.verify import verify_case

FLIP_XY = (-1.0, 0, 0, 0, -1.0, 0, 0, 0, 1.0)


def _checks(result):
    return {f.check for f in result.findings}


def _metrics(result, label=1):
    c = next(lr for lr in result.labels if lr.label == label).comparison
    # HD location is one of possibly many tied worst voxels; tie-breaking follows storage order.
    return c.model_dump(exclude={"hd_location_mm"})


@pytest.mark.req("GEO-1")
def test_geo_orientation_invariance(tmp_path, cube):
    """Metrics do not depend on storage orientation (identity vs x/y-flipped direction)."""
    pred = np.roll(cube, 2, axis=2)
    sp = (0.8, 1.1, 1.5)
    plain = verify_case(write_mask(tmp_path / "p.nii.gz", pred, sp),
                        reference=write_mask(tmp_path / "r.nii.gz", cube, sp))

    n = cube.shape[2]
    origin = ((n - 1) * sp[0], (n - 1) * sp[1], 0.0)  # keeps every voxel at the same LPS point
    flipped = verify_case(
        write_mask(tmp_path / "pf.nii.gz", pred[:, ::-1, ::-1], sp, FLIP_XY, origin),
        reference=write_mask(tmp_path / "rf.nii.gz", cube[:, ::-1, ::-1], sp, FLIP_XY, origin))

    assert plain.verdict == flipped.verdict == "pass"
    assert _metrics(plain) == _metrics(flipped)


@pytest.mark.req("GEO-2")
def test_geo_grid_mismatch_blocks_comparison(tmp_path, cube):
    r = verify_case(write_mask(tmp_path / "p.nii.gz", cube, (1, 1, 1)),
                    reference=write_mask(tmp_path / "r.nii.gz", cube, (1, 1, 1.01)))
    assert {"geometry.spacing", "compare.skipped"} <= _checks(r)
    assert r.verdict == "fail"
    assert all(lr.comparison is None for lr in r.labels)


@pytest.mark.req("GEO-2")
def test_geo_direction_mismatch(tmp_path, cube):
    r = verify_case(write_mask(tmp_path / "p.nii.gz", cube),
                    reference=write_mask(tmp_path / "r.nii.gz", cube, direction=FLIP_XY))
    assert "geometry.direction" in _checks(r)


@pytest.mark.req("GEO-2")
def test_geo_size_mismatch(tmp_path, cube):
    r = verify_case(write_mask(tmp_path / "p.nii.gz", cube),
                    reference=write_mask(tmp_path / "r.nii.gz", cube[:-1]))
    assert "geometry.size" in _checks(r)


@pytest.mark.req("GEO-3")
def test_geo_anisotropy_warning(tmp_path, cube):
    r = verify_case(write_mask(tmp_path / "p.nii.gz", cube, (0.5, 0.5, 5.0)))
    assert "geometry.anisotropy" in _checks(r)
    assert r.verdict == "pass"  # warnings never fail


@pytest.mark.req("GEO-4")
def test_geo_reader_crosscheck_passes_on_clean_file(tmp_path, cube):
    r = verify_case(write_mask(tmp_path / "p.nii.gz", cube, (0.7, 0.9, 1.3), FLIP_XY))
    assert not {"geometry.reader_disagreement", "geometry.qform_sform_conflict"} & _checks(r)


@pytest.mark.req("GEO-4")
def test_geo_qform_sform_conflict_detected(tmp_path, cube):
    img = nib.Nifti1Image(cube.transpose(2, 1, 0), np.eye(4))  # nibabel order is x, y, z
    q = np.eye(4)
    q[0, 3] = 25.0  # qform shifted 25 mm from sform
    img.set_qform(q, code=1)
    img.set_sform(np.eye(4), code=1)
    path = tmp_path / "conflict.nii.gz"
    nib.save(img, path)
    checks = _checks(verify_case(path, profile=Profile()))
    assert "geometry.qform_sform_conflict" in checks
