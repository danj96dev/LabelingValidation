"""Productive mask tools (L3): fill between slices, threshold-limited painting, region growing,
island removal, relabel and merge, the 3D brush, and comparing two versions."""

import time

import numpy as np
import pytest

from mivt_core import labelops as L
from mivt_core.metrics import label_diff

SP = (1.0, 1.0, 1.0)
YY, XX = np.mgrid[:60, :60]


def disc(cy, cx, r):
    return (YY - cy) ** 2 + (XX - cx) ** 2 < r * r


@pytest.mark.req("EDT-10")
def test_interpolate_fills_gaps_only():
    a = np.zeros((40, 60, 60), np.uint16)
    a[5][disc(30, 30, 10)] = 2
    a[20][disc(30, 30, 10)] = 2
    a[30][disc(25, 35, 15)] = 2
    a[12, 28:32, 28:32] = 3                   # another label inside the shape
    painted = {k: a[k].copy() for k in (5, 20, 30)}
    c = L.interpolate(a, 2, 2)
    assert c is not None
    for k, s in painted.items():
        np.testing.assert_array_equal(a[k], s)            # painted slices stay
    assert all((a[k] == 2).any() for k in range(5, 31))   # every gap slice filled
    assert not (a[:5] == 2).any() and not (a[31:] == 2).any()
    # between two equal discs the fill is the same disc; between different discs it grows
    np.testing.assert_array_equal(a[10] == 2, disc(30, 30, 10))
    sizes = [int((a[k] == 2).sum()) for k in range(21, 30)]
    assert sizes == sorted(sizes)
    assert (a[12, 28:32, 28:32] == 3).all()               # other labels kept (paint rule)
    c.undo(a)
    assert sum((a[k] == 2).any() for k in range(40)) == 3
    # along another axis, and nothing to do with a single slice or locked label
    b = np.zeros((40, 60, 60), np.uint16)
    b[:, :, 10][10:20, 10:20] = 4
    assert L.interpolate(b, 4, 0) is None                 # one sagittal slice only
    b[:, :, 30][10:20, 10:20] = 4
    assert L.interpolate(b, 4, 0, locked={4}) is None
    assert L.interpolate(b, 4, 0) is not None and (b[15, 15, 10:31] == 4).all()


@pytest.mark.req("EDT-11")
def test_threshold_limited_brush_and_fill():
    img = np.zeros((5, 60, 60), np.float32)
    img[:, :, 30:] = 100                                  # bright right half
    a = np.zeros((5, 60, 60), np.uint16)
    L.stroke(a, [(2, 30, 30)], 2, 21, SP, 1, image=img, window=(50, 150))
    assert (a[2, 30, 31:40] == 1).all() and not a[2, :, :30].any()
    L.stroke(a, [(2, 30, 30)], 2, 21, SP, 1, erase=True, image=img, window=(-10, 10))
    assert (a[2, 30, 31:40] == 1).all()                   # eraser limited too: nothing bright
    b = np.zeros((5, 60, 60), np.uint16)
    b[2, 10, :] = b[2, 50, :] = 2                         # two lines: fill between them...
    c = L.fill(b, (2, 30, 45), 2, 1, image=img, window=(50, 150))
    assert c is not None and (b[2, 11:50, 30:] == 1).all() and not (b[2, :, :30] == 1).any()
    assert L.fill(b, (2, 30, 10), 2, 1, image=img, window=(50, 150)) is None  # dark seed


@pytest.mark.req("EDT-12")
def test_region_growing():
    rng = np.random.default_rng(0)
    img = rng.normal(0, 3, (20, 40, 40)).astype(np.float32)
    img[5:15, 10:30, 10:30] += 100
    a = np.zeros((20, 40, 40), np.uint16)
    a[10, 10:30, 10:12] = 7                               # another label inside the structure
    c = L.grow(a, img, (10, 20, 20), 1, 20)
    assert c is not None and int((a == 1).sum()) == 10 * 20 * 20 - 40
    assert (a[10, 10:30, 10:12] == 7).all()
    assert not (a[:5] == 1).any()
    b = np.zeros_like(a)
    L.grow(b, img, (10, 20, 20), 1, 20, plane_axis=2)
    assert int((b == 1).sum()) == 400 and not (b[9] == 1).any()
    assert L.grow(np.zeros_like(a), img, (10, 20, 20), 1, 1000, max_voxels=1000) is None
    assert L.grow(np.zeros_like(a), img, (10, 20, 20), 1, 20, locked={1}) is None


@pytest.mark.req("EDT-12")
def test_region_growing_speed():
    big = np.zeros((400, 512, 512), np.uint16)
    img = np.random.default_rng(1).normal(0, 1, big.shape).astype(np.float32)
    img[100:300, 100:400, 100:400] += 50
    t = time.perf_counter()
    c = L.grow(big, img, (200, 250, 250), 1, 10)
    assert time.perf_counter() - t < 2.5
    assert c.voxels == 200 * 300 * 300
    t = time.perf_counter()
    L.grow(big, img, (200, 250, 250), 2, 10, plane_axis=2, overwrite=True)
    assert time.perf_counter() - t < 0.1


@pytest.mark.req("EDT-13")
def test_islands_relabel_and_merge():
    a = np.zeros((20, 40, 40), np.uint16)
    a[2:8, 2:8, 2:8] = 1                                  # 216 voxels
    a[15, 30, 30] = 1
    a[15:17, 35:37, 35:37] = 1                            # 8 voxels
    a[10, 10, 10] = a[11, 11, 11] = 2                     # diagonal touch: one piece (26-conn)
    assert L.remove_islands(a, 2, keep_largest=True) is None
    c = L.remove_islands(a, 1, min_voxels=5)
    assert int((a == 1).sum()) == 224 and a[15, 30, 30] == 0
    c.undo(a)
    L.remove_islands(a, 1, keep_largest=True)
    assert int((a == 1).sum()) == 216
    assert L.remove_islands(a, 1, keep_largest=True, locked={1}) is None
    assert L.relabel(a, 1, 3, locked={3}) is None
    c = L.relabel(a, 1, 2)                                # merge 1 into 2
    assert not (a == 1).any() and int((a == 2).sum()) == 218
    c.undo(a)
    L.relabel(a, 2, 0)                                    # clear
    assert set(np.unique(a)) == {0, 1}


@pytest.mark.req("EDT-14")
def test_ball_brush_is_round_in_mm():
    a = np.zeros((30, 60, 60), np.uint16)
    sp = (1.0, 1.0, 2.0)                                  # 2 mm slices
    L.stroke(a, [(15, 30, 30)], 2, 13, sp, 1, ball=True)  # radius 6.5 mm
    zs = [k for k in range(30) if (a[k] == 1).any()]
    assert zs == list(range(12, 19))                      # ±3 slices = ±6 mm
    assert int((a[15] == 1).sum()) > int((a[18] == 1).sum()) > 0
    b = np.zeros((30, 60, 60), np.uint16)
    L.stroke(b, [(15, 30, 30)], 0, 13, sp, 1, ball=True)  # dragged in the sagittal view
    np.testing.assert_array_equal(a, b)


@pytest.mark.req("EDT-15")
def test_label_diff_between_versions():
    old = np.zeros((10, 20, 20), np.uint16)
    old[2:6, 2:6, 2:6] = 1                                # 64
    old[7:9, 10:12, 10:12] = 3                            # 8, removed later
    new = old.copy()
    new[old == 3] = 0
    new[2:6, 2:6, 6:8] = 1                                # 32 added
    new[0, 0, 0] = 2                                      # new label
    rows = {r["label"]: r for r in label_diff(old, new, 0.001)}
    assert set(rows) == {1, 2, 3}
    assert rows[1]["added"] == pytest.approx(0.032) and rows[1]["removed"] == 0
    assert rows[1]["dice"] == pytest.approx(2 * 64 / (64 + 96))
    assert rows[3]["new"] == 0 and rows[3]["dice"] == 0
    assert rows[2]["old"] == 0
    assert label_diff(old, old, 0.001)[0]["dice"] == 1.0
    with pytest.raises(ValueError):
        label_diff(old, new[:5], 0.001)


@pytest.mark.req("EDT-15")
def test_compare_versions_cli(tmp_path, capsys):
    import SimpleITK as sitk

    from mivt_core.cli import main as cli
    from mivt_core.phantoms import demo_dataset
    from mivt_core.project import Project

    demo_dataset(tmp_path / "d", n_cases=1)
    p = Project.create(tmp_path / "p", tmp_path / "d")
    p.import_predictions("ann")
    cid = p.cases[0].id
    img = sitk.ReadImage(str(p.version_path(cid)))
    arr = sitk.GetArrayFromImage(img)
    arr[arr == 2] = 0                                      # the second version drops label 2
    out = sitk.GetImageFromArray(arr)
    out.CopyInformation(img)
    sitk.WriteImage(out, str(tmp_path / "v2.nii.gz"))
    p.save_version(cid, tmp_path / "v2.nii.gz", "ann", "external")
    assert cli(["project", "compare", str(tmp_path / "p"), cid]) == 0
    text = capsys.readouterr().out
    assert "v0001 -> v0002" in text
    line2 = next(ln for ln in text.splitlines() if ln.strip().startswith("[2]"))
    assert line2.split()[-1] == "0.0000"
    assert cli(["project", "compare", str(tmp_path / "p"), cid, "v0001", "v0007"]) == 2


@pytest.mark.req("EDT-16")
def test_fill_holes_per_slice():
    lab = np.zeros((5, 60, 60), np.uint8)
    ring = disc(30, 30, 20) & ~disc(30, 30, 6)       # a hole in the middle
    notch = disc(30, 30, 20) & ~disc(30, 50, 8)      # a bay open to the outside
    for z in range(5):
        lab[z][ring] = 1
    lab[2][disc(30, 30, 20)] = 1
    lab[2][~notch & disc(30, 30, 20)] = 0
    lab[1][disc(30, 30, 3)] = 2                      # another label inside the hole
    before = lab.copy()
    c = L.fill_holes(lab, 1, plane_axis=2)           # axial: array axis 0
    assert c is not None
    for z in (0, 3, 4):                              # first and last slices count too
        assert (lab[z][disc(30, 30, 20)] == 1).all()
    assert (lab[1][disc(30, 30, 3)] == 2).all()      # kept: paint over is off
    assert ((lab[1] == 1) == (disc(30, 30, 20) & ~disc(30, 30, 3))).all()
    assert (lab[2] == before[2]).all()               # the open bay is not a hole
    c.undo(lab)
    assert (lab == before).all()

    L.fill_holes(lab, 1, plane_axis=2, overwrite=True)
    assert (lab[1][disc(30, 30, 3)] == 1).all()
    assert L.fill_holes(lab, 1, plane_axis=2) is None   # nothing left to fill
    assert L.fill_holes(before.copy(), 1, plane_axis=2, locked={1}) is None
    # sagittal planes: the ring's hole is open at the first and last slice, but the bay in
    # slice 2 is closed by slices 1 and 3, so only the bay fills
    sag = before.copy()
    L.fill_holes(sag, 1, plane_axis=0)
    changed = np.argwhere(sag != before)
    assert len(changed) and set(changed[:, 0]) == {2}
    assert (disc(30, 50, 8)[changed[:, 1], changed[:, 2]]).all()  # inside the bay only
