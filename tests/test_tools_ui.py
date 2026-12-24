"""L3 tools in the desktop: grow, fill between slices, the 3D brush, intensity range, label
clean-up, and comparing two versions of a case."""

import numpy as np
import pytest
from test_editing_ui import window

from mivt_core.phantoms import demo_dataset
from mivt_core.project import Project
from mivt_desktop import data as D


@pytest.fixture
def proj(tmp_path):
    demo_dataset(tmp_path / "data", n_cases=2)
    p = Project.create(tmp_path / "proj", tmp_path / "data")
    p.import_predictions("ann")
    p.add_label("lesion")          # a label with no voxels yet
    return p


def dab(win, xyz, axis=2):
    p = win.current.data.to_mm(xyz)
    win._stroke_start(axis, p)
    win._stroke_end(axis)


@pytest.mark.req("EDT-10", "EDT-12", "EDT-14", "EDT-11")
def test_grow_interpolate_ball_and_range(proj, qtbot):
    win = window(qtbot, proj.folder, _ask_leave=lambda q: "discard")
    win.set_ui_mode("label")
    d = win.current.data
    x, y, z = (n // 2 for n in d.shape_xyz)
    lesion = max(proj.config.labels)
    win.label_panel.set_active(lesion)
    start = d.prediction.copy()

    # fill between slices: two axial dabs six slices apart, then I
    win.set_tool("brush")
    win.active_axis = 2
    dab(win, (8, 8, z - 3))
    dab(win, (8, 8, z + 3))
    win.interpolate()
    filled = [k for k in range(z - 3, z + 4) if (d.prediction[k, 8, 8] == lesion)]
    assert filled == list(range(z - 3, z + 4))
    assert len(win.edit.history.undo_stack) == 3          # one step for the fill
    win.undo()
    assert not (d.prediction[z, 8, 8] == lesion)

    # the 3D brush paints across slices
    win._toggle_three_d()
    assert win.three_d
    before = d.prediction.copy()
    dab(win, (10, 10, z))
    slices = set(np.nonzero(d.prediction != before)[0])
    assert len(slices) > 1
    win._toggle_three_d()

    # grow in the slice from a background corner
    win.set_tool("grow")
    before = d.prediction.copy()
    win._click_tool(2, d.to_mm((3, 3, z + 6)))
    changed = np.nonzero(d.prediction != before)
    assert changed[0].size and set(changed[0]) == {z + 6}
    assert set(np.unique(d.prediction[changed])) == {lesion}
    assert "Grown" in win.statusBar().currentMessage()

    # intensity range: sampled at the crosshair, then the brush only paints inside it
    win.set_tool("brush")
    win.set_position(d.to_mm((3, 3, z + 8)))
    win.sample_range()
    lo, hi = win.label_panel.window()
    assert lo <= d.image[z + 8, 3, 3] <= hi
    before = d.prediction.copy()
    dab(win, (6, 6, z + 8))
    painted = d.prediction != before
    assert painted.any() and ((d.image[painted] >= lo) & (d.image[painted] <= hi)).all()
    win._toggle_range()
    assert win.label_panel.window() is None
    assert (d.prediction != start).any()
    win.close()


@pytest.mark.req("EDT-13")
def test_label_cleanup_from_the_app(proj, qtbot):
    win = window(qtbot, proj.folder, _pick_target=lambda value: 1,
                 _ask_min_ml=lambda value: 1e-6, _ask_leave=lambda q: "discard")
    win.set_ui_mode("label")
    d = win.current.data
    x, y, z = (n // 2 for n in d.shape_xyz)
    win.label_panel.set_active(2)
    n2 = int((d.prediction == 2).sum())
    win.brush = 1
    dab(win, (2, 2, z))                                    # a one-voxel speck of label 2
    assert int((d.prediction == 2).sum()) == n2 + 1
    win.label_op("keep_largest", 2, 0)
    assert int((d.prediction == 2).sum()) == n2
    win.label_panel._clicked(0, 4)                         # lock label 1: merging into it fails
    win.label_op("merge", 2, 1)
    assert int((d.prediction == 2).sum()) == n2
    win.label_panel._clicked(0, 4)
    n1 = int((d.prediction == 1).sum())
    win._active_op("merge")                                # asks for the target: label 1
    assert not (d.prediction == 2).any() and int((d.prediction == 1).sum()) == n1 + n2
    win.undo()
    win.label_op("clear", 2, 0)
    assert not (d.prediction == 2).any()
    win.close()


@pytest.mark.req("EDT-15")
def test_compare_versions(proj, qtbot):
    win = window(qtbot, proj.folder, _ask_leave=lambda q: "discard")
    win.set_ui_mode("label")
    d = win.current.data
    x, y, z = (n // 2 for n in d.shape_xyz)
    win.label_panel.set_active(2)
    win.brush = 7
    dab(win, (8, 8, z))
    assert win.save_edits()
    original_ref = d.reference

    win.set_ui_mode("review")
    assert win.review.compare_link.isVisibleTo(win)        # v0001 selected under v0002
    assert "v0001 with v0002" in win.review.btn_compare.text()
    win.review.btn_compare.click()
    assert win._compare is not None and win.review.compare_box.isVisibleTo(win)
    assert win.mode == "agreement"
    agree = d.overlays["agreement"]
    assert agree[z, 8, 8] in (D.CODE_EXTRA, D.CODE_EXTRA_STRIPE)  # added since v0001
    rows = win.review.compare_table.rowCount()
    assert rows >= 2
    label2 = [win.review.compare_table.item(r, 3).text() for r in range(rows)
              if win.review.compare_table.item(r, 0).text() == win.label_name(2)]
    assert label2 and float(label2[0]) < 1.0

    win._escape()                                          # Esc ends the comparison
    assert win._compare is None and not win.review.compare_box.isVisibleTo(win)
    assert d.reference is original_ref

    # leaving the case while comparing puts the case back as it was
    win.compare_previous()
    assert win._compare is not None
    win.go_to(1)
    assert win._compare is None and d.reference is original_ref
    win.close()
