"""L6 in the desktop: drawing, selecting, editing and tagging objects; one undo history with
mask edits; saving; Review mode shows objects read-only."""

import numpy as np
import pytest
from test_editing_ui import window

from mivt_core.objects import read_objects
from mivt_core.phantoms import demo_2d
from mivt_core.project import Project


@pytest.fixture
def proj(tmp_path):
    demo_2d(tmp_path / "data", n_cases=6)
    for f in (tmp_path / "data").rglob("*.objects.json"):  # start without objects
        f.unlink()
    p = Project.create(tmp_path / "proj", tmp_path / "data")
    p.import_predictions("ann")
    p.set_tag("quality", ["good", "blurry"])
    p.set_tag("grade", ["1", "2", "3"], scope="object")
    return p


def mm(d, x, y):
    return d.to_mm((x, y, 0))


@pytest.mark.req("OBJ-7")
def test_draw_edit_tag_and_save_objects(proj, qtbot):
    win = window(qtbot, proj.folder, _ask_leave=lambda q: "discard")
    d = win.current.data
    view = win.slice_views[2]
    ed = win.objects
    win.set_ui_mode("label")
    win.label_panel.set_active(1)

    # a box: drag from pixel (10, 12) to (30, 20); corners snap to pixel edges
    win.set_tool("box")
    view.objPressed.emit(2, mm(d, 10, 12))
    view.objDragged.emit(2, mm(d, 30, 20))
    view.objReleased.emit(2, mm(d, 30, 20))
    (box,) = d.objects.objects
    assert box.kind == "box" and box.label == 1 and box.axis == 2
    lo, hi = box.lo, box.hi
    assert np.allclose(lo[:2], np.array(mm(d, 9.5, 11.5)[:2]))
    assert np.allclose(hi[:2], np.array(mm(d, 30.5, 20.5)[:2]))
    assert ed.selected == box.id
    assert any(it.get("bold") for it in view._obj_items)        # drawn, selected
    assert win.edit.dirty and "1" in win.objects_panel.count.text()
    # a click without a drag draws nothing
    view.objPressed.emit(2, mm(d, 50, 50))
    view.objReleased.emit(2, mm(d, 50, 50))
    assert len(d.objects.objects) == 1

    # a point and a polygon with the second label
    win.label_panel.set_active(2)
    win.set_tool("point")
    view.objPressed.emit(2, mm(d, 40.3, 41.6))
    pt = d.objects.objects[-1]
    assert pt.kind == "point" and np.allclose(pt.points[0][:2], mm(d, 40, 42)[:2])
    win.set_tool("polygon")
    for x, y in ((60, 10), (80, 10), (80, 30)):
        view.objPressed.emit(2, mm(d, x, y))
    assert ed.draft is not None and win.act_finish.isEnabled()
    view.objPressed.emit(2, mm(d, 60, 10))               # the first point closes it
    poly = d.objects.objects[-1]
    assert poly.kind == "polygon" and len(poly.points) == 3 and ed.draft is None
    win.set_tool("polyline")
    for x, y in ((5, 60), (15, 70), (25, 60)):
        view.objPressed.emit(2, mm(d, x, y))
    win.objects.backspace()                              # drop the last point
    view.objFinished.emit(2)
    line = d.objects.objects[-1]
    assert line.kind == "polyline" and len(line.points) == 2
    assert [o.id for o in d.objects.objects] == ["1", "2", "3", "4"]

    # the pointer: pick the box by its edge, drag it 5 pixels right, reshape a corner
    win.set_tool("pointer")
    assert ed.hit(2, mm(d, 20, 11.6), 1.0)
    view.objPressed.emit(2, mm(d, 20, 11.6))
    assert ed.selected == "1"
    view.objDragged.emit(2, mm(d, 25, 11.6))
    view.objReleased.emit(2, mm(d, 25, 11.6))
    moved = d.objects.by_id("1")
    assert np.allclose(moved.lo[:2], np.array(mm(d, 14.5, 11.5)[:2]))
    corner = ed.corners(moved)[2]                         # the far corner: a handle
    view.objPressed.emit(2, corner)
    view.objDragged.emit(2, mm(d, 40, 30))
    view.objReleased.emit(2, mm(d, 40, 30))
    assert np.allclose(d.objects.by_id("1").hi[:2], np.array(mm(d, 40.5, 30.5)[:2]))
    # a number key relabels the selected object (pointer tool)
    win._digit(2)
    assert d.objects.by_id("1").label == win.label_panel.rows[1].value

    # tags: the case's, and the selected object's
    combos = win.objects_panel.combos
    assert set(combos) == {("case", "quality"), ("object", "grade")}
    combos[("object", "grade")].setCurrentText("3")
    combos[("case", "quality")].setCurrentText("blurry")
    assert d.objects.by_id("1").tags == {"grade": "3"} and d.objects.tags == {"quality": "blurry"}

    # one history with mask edits: paint, delete the box, then undo both in order
    from test_editing_ui import paint_line

    win.set_tool("brush")
    paint_line(win)
    painted = int((d.prediction == win.label_panel.active).sum())
    win.set_tool("pointer")
    ed.select("1", jump=False)
    win._delete_key()
    assert d.objects.by_id("1") is None
    win.undo()
    assert d.objects.by_id("1") is not None
    win.undo()                                            # the stroke
    assert int((d.prediction == win.label_panel.active).sum()) < painted
    win.redo()

    # save: mask and objects together, as one version
    assert win.save_edits()
    c = win.project.case(d.ref.id)
    v = c.latest
    assert v.objects == f"{v.id}.objects.json"
    saved = read_objects(win.project.case_dir(c.id) / v.objects)
    assert saved == d.objects and saved.tags == {"quality": "blurry"}

    # objects only: the mask file is copied, not rewritten
    win.set_tool("point")
    view.objPressed.emit(2, mm(d, 3, 3))
    assert not win.edit.mask_dirty
    assert win.save_edits()
    v2 = win.project.case(c.id).latest
    assert v2.sha256 == v.sha256 and len(win.project.objects(c.id).objects) == 5
    win.set_ui_mode("review")
    win.compare_versions(v.id)
    assert "objects 4 → 5" in win.review.compare_note.text()
    win.end_compare()

    # Review mode: objects drawn, selectable, never edited
    win.objects.press(2, mm(d, 3, 3))
    assert ed.selected is not None and not ed.editable
    assert not win.objects.delete_selected()


@pytest.mark.req("OBJ-7")
def test_objects_live_in_their_slice(tmp_path, qtbot):
    from mivt_core.phantoms import demo_dataset

    demo_dataset(tmp_path / "data", n_cases=2)
    p = Project.create(tmp_path / "proj", tmp_path / "data")
    p.import_predictions("ann")
    win = window(qtbot, p.folder, _ask_leave=lambda q: "discard")
    d = win.current.data
    win.set_ui_mode("label")
    win.set_tool("box")
    x, y, z = (n // 2 for n in d.shape_xyz)
    cor = win.slice_views[1]
    a, b = d.to_mm((x - 5, y, z - 4)), d.to_mm((x + 5, y, z + 4))
    cor.objPressed.emit(1, a)
    cor.objDragged.emit(1, b)
    cor.objReleased.emit(1, b)
    (o,) = d.objects.objects
    assert o.axis == 1 and o.points[0][1] == pytest.approx(d.to_mm((x, y, z))[1])
    assert len(win.slice_views[1]._obj_items) == 1
    assert not win.slice_views[2]._obj_items and not win.slice_views[0]._obj_items
    win.step_slice(1, 3)                                  # another coronal slice: gone
    assert not win.slice_views[1]._obj_items
    win.step_slice(1, -3)
    assert len(win.slice_views[1]._obj_items) == 1


@pytest.mark.req("OBJ-7", "OBJ-4")
def test_desktop_verifies_objects(tmp_path, qtbot):
    demo_2d(tmp_path / "data", n_cases=6)
    p = Project.create(tmp_path / "proj", tmp_path / "data")
    p.import_predictions("ann")
    win = window(qtbot, p.folder, _ask_leave=lambda q: "discard")
    i = next(i for i, c in enumerate(win.cases) if c.id == "xray_004")
    win.go_to(i)
    qtbot.waitUntil(lambda: win.current.data.ref.id == "xray_004", timeout=20000)
    d = win.current.data
    assert len(d.objects.objects) == 2 and d.ref_objects is not None   # the heart is missing
    win._refresh_inspector()
    assert win.inspector.objects_box.isVisibleTo(win.inspector)       # counts before verifying
    win.verify_current()
    qtbot.waitUntil(lambda: "xray_004" in win.results, timeout=60000)
    res = win.results["xray_004"]
    assert "objects.missed" in {f["check"] for f in res["findings"]}
    t = win.inspector.objects
    rows = {t.item(r, 0).text(): t.item(r, 2).text() for r in range(t.rowCount())}
    assert rows == {"heart": "0/1", "landmark": "2/2"}
    # Review mode draws the reference objects too
    from mivt_desktop import theme

    assert any(it["color"] == theme.REF_OUTLINE for it in win.slice_views[2]._obj_items)
