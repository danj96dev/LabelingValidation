"""L4 in the desktop: 2D images in one view, colour, pixel units, 2D labeling and PNG
versions."""

import numpy as np
import pytest
from test_editing_ui import window

from mivt_core.phantoms import demo_2d
from mivt_core.project import Project


@pytest.fixture
def proj(tmp_path):
    demo_2d(tmp_path / "data", n_cases=6)
    p = Project.create(tmp_path / "proj", tmp_path / "data")
    p.import_predictions("ann")
    return p


def show(qtbot, win, case_id):
    win.go_to(next(i for i, c in enumerate(win.cases) if c.id == case_id))
    qtbot.waitUntil(lambda: win.current.data.ref.id == case_id, timeout=20000)


@pytest.mark.req("IMG-7", "IMG-2", "IMG-3", "IMG-6")
def test_2d_images_in_the_desktop(proj, qtbot):
    win = window(qtbot, proj.folder, _ask_leave=lambda q: "discard")
    d = win.current.data                                  # skin_001: a colour JPEG
    assert d.ref.id == "skin_001" and d.dims == 2 and d.rgb is not None
    assert win.current.image_vtk.GetNumberOfScalarComponents() == 3
    assert win.window_level == (255.0, 127.5)
    # one large view: no sagittal, coronal or 3D view, no orientation letters
    assert win._cells[2].isVisible()
    assert not any(win._cells[k].isVisible() for k in (0, 1, -1))
    view = win.slice_views[2]
    assert view._texts["title"].GetInput() == "Image"
    assert view._texts["L"].GetInput().strip() == ""
    assert "px" in view._texts["index"].GetInput() and "mm" not in view._texts["index"].GetInput()
    assert "no pixel spacing" in win.st_image.text() and "colour" in win.st_image.text()
    win._hover(d.to_mm((10, 10, 0)))
    assert "px" in win.st_cursor.text() and "mm" not in win.st_cursor.text()
    assert "RGB" in win.st_cursor.text()

    # pixel units in the inspector and the label panel
    assert win.inspector.labels.horizontalHeaderItem(2).text() == "Pred px"
    win.set_ui_mode("label")
    assert win.label_panel.table.horizontalHeaderItem(2).text() == "px"
    win.set_tool("grow")
    assert not win.label_panel.three_d.isVisibleTo(win.label_panel)
    assert not win.rail.btn_interp.isEnabled()
    win.three_d = True                                   # even if set, 2D stays 2D
    assert not win._in_3d()

    # relabel the lesion: clear it, then grow from its centre (on the photo's brightness)
    win.label_op("clear", 4, 0)
    assert not (d.prediction == 4).any()
    win.label_panel.set_active(4)
    win.label_panel.tol_slider.setValue(14)
    ys, xs = np.nonzero(d.reference[0] == 4)
    win._click_tool(2, d.to_mm((xs.mean(), ys.mean(), 0)))
    grown = d.prediction == 4
    dice = 2 * (grown & (d.reference == 4)).sum() / (grown.sum() + (d.reference == 4).sum())
    assert dice > 0.97
    assert win.save_edits()
    c = win.project.case("skin_001")
    assert c.latest.file == "v0002.seg.png"
    # the saved PNG is the 2D image grid, label values unchanged
    import SimpleITK as sitk
    saved = sitk.ReadImage(str(win.project.version_path("skin_001")))
    assert saved.GetDimension() == 2 and saved.GetSize() == (d.shape_xyz[0], d.shape_xyz[1])
    assert (sitk.GetArrayFromImage(saved) == d.prediction[0]).all()

    # compare in pixels
    win.set_ui_mode("review")
    win.compare_versions("v0001")
    assert "px" in win.review.compare_note.text()
    win.end_compare()

    # a greyscale radiograph: its own window, still one view
    show(qtbot, win, "xray_002")
    d2 = win.current.data
    assert d2.rgb is None and win.window_level != (255.0, 127.5)
    assert not win._cells[0].isVisible()


@pytest.mark.req("IMG-7")
def test_volume_after_2d_gets_four_views(proj, qtbot, tmp_path):
    from mivt_core.phantoms import demo_dataset

    win = window(qtbot, proj.folder, _ask_leave=lambda q: "discard")
    assert not win._cells[0].isVisible()
    demo_dataset(tmp_path / "vol", n_cases=1)
    win.open_folder(tmp_path / "vol")
    qtbot.waitUntil(lambda: win.current is not None and win.current.data.dims == 3,
                    timeout=20000)
    assert all(win._cells[k].isVisible() for k in (0, 1, 2, -1))
    assert win.rulers[2].isVisible() and win.slice_views[2]._texts["title"].GetInput() == "Axial"
    assert win.window_level != (255.0, 127.5)
    win.set_ui_mode("label")
    assert win.rail.btn_interp.isEnabled()
