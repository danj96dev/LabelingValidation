"""Label mode in the desktop (L2): paint, undo, save as a version, re-verify, recovery and
leaving with unsaved edits."""

import numpy as np
import pytest
import SimpleITK as sitk

from mivt_core.phantoms import demo_dataset
from mivt_core.project import Project


@pytest.fixture
def proj(tmp_path):
    demo_dataset(tmp_path / "data", n_cases=3)
    p = Project.create(tmp_path / "proj", tmp_path / "data")
    p.import_predictions("ann")
    return p


def window(qtbot, folder, **answers):
    from mivt_desktop import main_window as mw
    from mivt_desktop.remote_ui import Location

    win = mw.MainWindow(location=Location())
    win.author = "ann"
    for name, value in answers.items():  # canned answers for the questions the app asks
        setattr(win, name, value)
    qtbot.addWidget(win)
    win.resize(1440, 900)
    win.show()
    win.open_folder(folder)
    qtbot.waitUntil(lambda: win.current is not None, timeout=20000)
    return win


def paint_line(win, axis=2, length_mm=12.0):
    """A brush stroke on background near a corner of the middle slice (the phantom's organs
    sit in the centre, and the default rule never paints over another label)."""
    d = win.current.data
    x, y, z = (n // 2 for n in d.shape_xyz)
    corner = {2: (8, 8, z), 1: (8, y, 8), 0: (x, 8, 8)}[axis]
    p = d.to_mm(corner)
    win._stroke_start(axis, p)
    for k in range(1, 7):
        q = list(p)
        q[0] += length_mm * k / 6
        win._stroke_move(axis, tuple(q))
    win._stroke_end(axis)


@pytest.mark.req("EDT-7")
def test_paint_undo_save_and_reverify(proj, qtbot):
    win = window(qtbot, proj.folder)
    cid = win.current.data.ref.id
    win.verify_current()
    qtbot.waitUntil(lambda: cid in win.results, timeout=60000)

    win.set_ui_mode("label")
    assert win.rail.isVisibleTo(win) and win.label_panel.isVisibleTo(win)
    assert not win.seg_box.isVisibleTo(win) and win.mode == "labels"
    rows = [r.value for r in win.label_panel.rows]
    assert rows[:2] == [1, 2]                       # the schema, from the demo profile
    win._digit(2)                                   # number keys pick labels
    assert win.label_panel.active == 2

    d = win.current.data
    start = d.prediction.copy()
    paint_line(win)
    assert (d.prediction != start).any() and win.edit.dirty
    assert set(np.unique(d.prediction[d.prediction != start])) == {2}
    np.testing.assert_array_equal(d.overlays["labels"], np.where(d.prediction > 199, 0,
                                                                  d.prediction))
    assert win.rail.btn_undo.isEnabled() and win.rail.btn_save.isEnabled()
    painted = d.prediction.copy()
    win.undo()
    np.testing.assert_array_equal(d.prediction, start)
    win.redo()
    np.testing.assert_array_equal(d.prediction, painted)

    # a locked active label is not painted
    win.label_panel._clicked(1, 4)
    assert 2 in win.locked
    paint_line(win, axis=1)
    np.testing.assert_array_equal(d.prediction, painted)
    win.label_panel._clicked(1, 4)

    assert win.save_edits()
    c = Project.open(proj.folder).case(cid)
    assert [v.id for v in c.versions] == ["v0001", "v0002"]
    assert c.versions[-1].tool == "mivt-edit" and c.versions[-1].author == "ann"
    assert c.state == "in_progress" and not win.edit.dirty
    saved = sitk.ReadImage(str(Project.open(proj.folder).version_path(cid)))
    src = sitk.ReadImage(str(proj.case(cid).ref.image))
    assert saved.GetSize() == src.GetSize() and saved.GetDirection() == src.GetDirection()
    np.testing.assert_array_equal(sitk.GetArrayFromImage(sitk.DICOMOrient(saved, "LPS")),
                                  painted)
    # the earlier verification described the old mask: it runs again on the new version
    qtbot.waitUntil(lambda: cid in win.results, timeout=60000)
    assert win.cases[0].prediction.name == "v0002.seg.nii.gz"
    win.set_ui_mode("review")
    assert win.right_stack.currentWidget() is win.inspector and win.mode == "agreement"
    win.close()


@pytest.mark.req("EDT-7")
def test_mouse_paints_in_a_view(proj, qtbot):
    from PySide6.QtCore import QPoint, Qt

    win = window(qtbot, proj.folder)
    win.set_ui_mode("label")
    view = win.slice_views[2]
    d = win.current.data
    x, y, z = d.to_index(d.center_mm())
    lab = int(d.prediction[z, y, x])         # the view centre sits on an organ: erase it
    assert lab
    win.label_panel.set_active(lab)
    win.set_tool("eraser")
    start = d.prediction.copy()
    c = view.rect().center()
    qtbot.mousePress(view, Qt.MouseButton.LeftButton, pos=c)
    qtbot.mouseMove(view, QPoint(c.x() + 30, c.y()))
    qtbot.mouseRelease(view, Qt.MouseButton.LeftButton, pos=QPoint(c.x() + 30, c.y()))
    assert (d.prediction != start).any()
    changed = np.nonzero(d.prediction != start)
    assert len(set(changed[0])) == 1               # one axial slice
    before = win.position
    qtbot.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier,
                     pos=QPoint(c.x() - 40, c.y()))
    assert win.position != before                  # Shift+click moves the crosshair
    win._ask_leave = lambda q: "discard"
    win.close()


@pytest.mark.req("EDT-8")
def test_unsaved_edits_survive_a_crash(proj, qtbot):
    win = window(qtbot, proj.folder)
    cid = win.current.data.ref.id
    win.set_ui_mode("label")
    paint_line(win)
    edited = win.current.data.prediction.copy()
    win._write_recovery()
    rec = proj.recovery_path(cid)
    assert rec.is_file()
    assert "autosaved" in win.st_edit.text()
    win.edit = None          # the app dies: nothing is saved
    win.close()

    asked = []
    win2 = window(qtbot, proj.folder,
                  _ask_restore=lambda case_id, when: asked.append(case_id) or True)
    assert asked == [cid]
    assert win2.ui_mode == "label" and win2.edit.dirty
    np.testing.assert_array_equal(win2.current.data.prediction, edited)
    win2.undo()              # the restore is one undoable step
    assert not (win2.current.data.prediction == edited).all()
    win2.redo()
    assert win2.save_edits()
    assert not rec.exists()
    c = Project.open(proj.folder).case(cid)
    assert c.versions[-1].tool == "mivt-edit:recovered"
    win2.close()


@pytest.mark.req("EDT-9")
def test_leaving_with_unsaved_edits_asks(proj, qtbot):
    answers = []
    win = window(qtbot, proj.folder, _ask_leave=lambda q: answers.pop(0))
    cid = win.current.data.ref.id
    win.set_ui_mode("label")
    stored = win.current.data.prediction.copy()
    paint_line(win)
    win._write_recovery()

    answers.append("cancel")
    win.go_to(1)
    assert win.index == 0 and win.edit.dirty

    answers.append("discard")
    win.go_to(1)
    qtbot.waitUntil(lambda: win.current is not None and win.current.data.ref.id != cid,
                    timeout=20000)
    assert not proj.recovery_path(cid).exists()
    win.go_to(0)
    qtbot.waitUntil(lambda: win.current is not None and win.current.data.ref.id == cid,
                    timeout=20000)
    np.testing.assert_array_equal(win.current.data.prediction, stored)

    paint_line(win)
    answers.append("cancel")
    win.close()
    assert win.isVisible()                       # closing was cancelled
    answers.append("save")
    win.close()
    assert [v.id for v in Project.open(proj.folder).case(cid).versions] == ["v0001", "v0002"]


@pytest.mark.req("EDT-6")
def test_add_label_from_the_app(tmp_path, qtbot, monkeypatch):
    from mivt_desktop import main_window as mw

    demo_dataset(tmp_path / "data", n_cases=1)
    (tmp_path / "data" / "profile.toml").unlink()  # no schema to start from
    p = Project.create(tmp_path / "proj", tmp_path / "data")
    assert not p.config.labels
    win = window(qtbot, p.folder)
    win.set_ui_mode("label")
    monkeypatch.setattr(mw.QInputDialog, "getText", lambda *a, **k: ("lesion", True))
    win.add_label()
    assert win.label_panel.active == max(r.value for r in win.label_panel.rows)
    assert any(r.name == "lesion" for r in win.label_panel.rows)
    assert Project.open(p.folder).config.labels[win.label_panel.active].name == "lesion"
    win._ask_leave = lambda q: "discard"
    win.close()


@pytest.mark.req("UI-4")
def test_ct_window_presets(qtbot, proj, tmp_path):
    from mivt_core.phantoms import demo_2d

    win = window(qtbot, proj.folder, _ask_leave=lambda q: "discard")
    assert win.is_ct()  # the demo volumes are in HU: air at -1000
    win.set_wl_preset("Lung")
    assert win.window_level == (1500.0, -600.0)
    assert win.wl_label.text() == "W 1500  L -600"
    win.next_wl_preset()
    assert win.window_level == (400.0, 40.0)
    assert all(a.isEnabled() for a in win.wl_actions)
    win.reset_wl()
    lo, hi = win.current.data.intensity_range
    assert win.window_level == (hi - lo, (hi + lo) / 2)

    demo_2d(tmp_path / "xr", n_cases=2)  # a radiograph is not a CT
    win.open_folder(tmp_path / "xr")
    qtbot.waitUntil(lambda: win.current is not None and win.current.data.dims == 2,
                    timeout=20000)
    before = win.window_level
    assert not win.is_ct()
    assert not any(a.isEnabled() for a in win.wl_actions)
    win.set_wl_preset("Lung")
    assert win.window_level == before
