"""Mask editing (L2): tool rules, undo, the saved grid, and edit speed on a large volume."""

import time

import numpy as np
import pytest
import SimpleITK as sitk

from mivt_core import labelops as L
from mivt_core.project import Project, ProjectError

SP = (1.0, 1.0, 1.0)


def vol(shape=(5, 40, 40)):
    return np.zeros(shape, np.uint16)


@pytest.mark.req("EDT-1")
def test_paint_rules():
    a = vol()
    a[2, 10:20, 10:20] = 2                     # another label
    c = L.stroke(a, [(2, 15, 15)], 2, 21, SP, 1)
    assert c is not None
    assert (a[2, 10:20, 10:20] == 2).all()     # never painted over by default
    assert (a[2, 15, 25] == 1) and (a[1] == 0).all()  # only the current slice
    L.stroke(a, [(2, 15, 15)], 2, 21, SP, 1, overwrite=True, locked={2})
    assert (a[2, 10:20, 10:20] == 2).all()     # locked labels survive paint over
    L.stroke(a, [(2, 15, 15)], 2, 21, SP, 1, overwrite=True)
    assert (a[2, 10:20, 10:20] == 1).all()

    b = vol()
    b[2, 0:40, 0:20], b[2, 0:40, 20:40] = 1, 3
    L.stroke(b, [(2, 20, 20)], 2, 11, SP, 1, erase=True)
    assert (b[2, :, 20:40] == 3).all() and (b[2, 20, 15:20] == 0).all()  # erases its own only
    L.stroke(b, [(2, 20, 20)], 2, 11, SP, 1, erase=True, overwrite=True, locked={3})
    assert (b[2, :, 20:40] == 3).all()
    L.stroke(b, [(2, 20, 20)], 2, 11, SP, 1, erase=True, overwrite=True)
    assert b[2, 20, 22] == 0

    before = b.copy()
    assert L.stroke(b, [(2, 5, 5)], 2, 9, SP, 1, locked={1}) is None  # locked active label
    assert L.fill(b, (2, 5, 5), 2, 1, locked={1}) is None
    assert (b == before).all()


@pytest.mark.req("EDT-2")
def test_brush_shape_and_continuous_strokes():
    a = vol()
    L.stroke(a, [(2, 20, 20)], 2, 1, SP, 1)
    assert a.sum() == 1                        # size 1 is one voxel
    a[:] = 0
    L.stroke(a, [(2, 20, 5), (2, 20, 35)], 2, 3, SP, 1)  # one fast move, 30 voxels apart
    assert (a[2, 20, 5:36] == 1).all()         # no gaps
    # round in millimetres on anisotropic pixels: x spacing 0.5, y spacing 1.0
    a[:] = 0
    L.stroke(a, [(2, 20, 20)], 2, 11, (0.5, 1.0, 3.0), 1)
    ys, xs = np.nonzero(a[2])
    assert (xs.max() - xs.min() + 1) == pytest.approx(11, abs=1)
    assert (ys.max() - ys.min() + 1) == pytest.approx(6, abs=1)
    # sagittal and coronal slices
    a[:] = 0
    L.stroke(a, [(2, 20, 20)], 0, 3, SP, 1)
    assert set(np.nonzero(a)[2]) == {20}
    a[:] = 0
    L.stroke(a, [(2, 20, 20)], 1, 3, SP, 1)
    assert set(np.nonzero(a)[1]) == {20}


@pytest.mark.req("EDT-3")
def test_fill_stays_inside_an_outline_and_a_slice():
    a = vol()
    rr = np.arange(40)
    yy, xx = np.meshgrid(rr, rr, indexing="ij")
    ring = (np.abs(np.hypot(yy - 20, xx - 20) - 10) < 0.8)  # a thin 8-connected circle
    a[2][ring] = 1
    c = L.fill(a, (2, 20, 20), 2, 1)
    assert c is not None
    inside = np.hypot(yy - 20, xx - 20) < 9
    assert (a[2][inside] == 1).all()
    assert (a[2][np.hypot(yy - 20, xx - 20) > 12] == 0).all()   # did not leak out
    assert (a[1] == 0).all() and (a[3] == 0).all()
    assert L.fill(a, (2, 20, 20), 2, 1) is None                   # already the label
    a[2, 0:3, 0:3] = 4
    assert L.fill(a, (2, 1, 1), 2, 1) is None                     # other label: not by default
    L.fill(a, (2, 1, 1), 2, 1, overwrite=True)
    assert (a[2, 0:3, 0:3] == 1).all()


@pytest.mark.req("EDT-4")
def test_undo_redo_is_exact_and_small():
    a = vol((60, 200, 200))
    a[30, 50:150, 50:150] = 2
    start = a.copy()
    h = L.History()
    parts = [L.stroke(a, [(30, 100, x)], 2, 9, SP, 1, overwrite=True) for x in range(40, 160, 6)]
    h.push(L.combine([p for p in parts if p], a))
    h.push(L.fill(a, (30, 5, 5), 2, 3))
    after = a.copy()
    assert h.nbytes < a.nbytes / 20            # proportional to the edit, not the volume
    h.undo(a)
    h.undo(a)
    assert (a == start).all()
    h.redo(a)
    h.redo(a)
    assert (a == after).all()
    h.undo(a)
    h.push(L.stroke(a, [(30, 10, 10)], 2, 3, SP, 1))
    assert not h.redo_stack                    # a new edit ends the redo chain
    d = h.undo_stack[-1].label_deltas()
    assert d[1] > 0 and d[0] == -d[1]


@pytest.mark.req("EDT-4")
def test_edit_speed_on_a_large_volume():
    """512 x 512 x 400: one brush move (the work done per mouse event) stays well under a
    frame, and its undo record covers the brush, not the volume."""
    a = np.zeros((400, 512, 512), np.uint16)
    a[200, 100:400, 100:400] = 2
    times = []
    for k in range(30):
        t0 = time.perf_counter()
        c = L.stroke(a, [(200, 250, 100 + 8 * k), (200, 252, 108 + 8 * k)], 2, 31, SP, 1)
        times.append(time.perf_counter() - t0)
        assert c is None or c.before.size < 40 * 40
    assert np.median(times) < 0.010
    t0 = time.perf_counter()
    L.fill(a, (200, 10, 10), 2, 3)
    assert time.perf_counter() - t0 < 0.25


@pytest.mark.req("EDT-5")
@pytest.mark.parametrize("orientation", ["LPS", "RAS", "oblique"])
def test_edited_mask_is_saved_on_the_source_grid(tmp_path, orientation):
    """The desktop edits an LPS copy. Saving puts each voxel back at the same physical place,
    on exactly the source grid, so the project accepts the version."""
    from conftest import write_mask
    from mivt_desktop import data as D

    arr = np.zeros((12, 16, 20), np.uint8)
    arr[6, 4:8, 5:12] = 1
    if orientation == "RAS":
        direction = (-1, 0, 0, 0, -1, 0, 0, 0, 1)
    elif orientation == "oblique":
        c, s = np.cos(0.3), np.sin(0.3)
        direction = (c, -s, 0, s, c, 0, 0, 0, 1)
    else:
        direction = None
    case = tmp_path / "data" / "case_001"
    case.mkdir(parents=True)
    write_mask(case / "image.nii.gz", arr * 100, spacing=(0.7, 0.9, 2.5), direction=direction,
               origin=(10.0, -5.0, 3.0))
    write_mask(case / "prediction.nii.gz", arr, spacing=(0.7, 0.9, 2.5), direction=direction,
               origin=(10.0, -5.0, 3.0))
    proj = Project.create(tmp_path / "proj", tmp_path / "data")
    proj.import_predictions("ann")
    d = D.load_case(proj.display_ref("case_001"))

    # paint one voxel at a known physical point, in display space
    src = sitk.ReadImage(str(case / "image.nii.gz"))
    target_idx = (15, 10, 9)                               # x, y, z in the source
    p = src.TransformIndexToPhysicalPoint(target_idx)
    # the display copy is the source reoriented to LPS; oblique images show on the nearest
    # axes, so look the point up in the reoriented image (exact for every orientation)
    x, y, z = sitk.DICOMOrient(src, "LPS").TransformPhysicalPointToIndex(p)
    if orientation != "oblique":
        assert d.to_index(p) == (x, y, z)
    d.prediction[z, y, x] = 7
    out = D.mask_image(d)
    assert out.GetSize() == src.GetSize()
    assert out.GetDirection() == src.GetDirection() and out.GetOrigin() == src.GetOrigin()
    back = sitk.GetArrayFromImage(out)
    assert back[target_idx[2], target_idx[1], target_idx[0]] == 7
    assert ((back == 1) == (arr == 1)).all()              # nothing else moved

    path = tmp_path / "edit.nii.gz"
    sitk.WriteImage(out, str(path))
    v = proj.save_version("case_001", path, "ann", "mivt-edit")
    assert v.id == "v0002"


@pytest.mark.req("EDT-6")
def test_labels_can_be_added_to_the_schema(tmp_path):
    from conftest import write_mask

    case = tmp_path / "data" / "case_001"
    case.mkdir(parents=True)
    write_mask(case / "image.nii.gz", np.zeros((4, 4, 4)))
    p = Project.create(tmp_path / "proj", tmp_path / "data")
    assert p.add_label("liver") == 1
    assert p.add_label("tumour", group="lesions") == 2
    with pytest.raises(ProjectError):
        p.add_label("Liver")
    with pytest.raises(ProjectError):
        p.add_label("x", value=200)
    again = Project.open(tmp_path / "proj")
    assert {v: lab.name for v, lab in again.config.labels.items()} == {1: "liver", 2: "tumour"}
    assert again.config.labels[2].group == "lesions"
