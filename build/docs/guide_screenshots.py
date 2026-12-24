"""Regenerate the screenshots of the usage guides.

Usage:  uv run python build/docs/guide_screenshots.py
            [walkthrough|review|dicom|label|images|objects|prelabel|chest-ct|all]

walkthrough: docs/usage/walkthrough.md (docs/assets/guide/*.png)
review:      docs/usage/projects.md (docs/assets/guide/projects/*.png)
dicom:       docs/usage/dicom.md (docs/assets/guide/dicom/*.png), synthetic DICOM only
label:       docs/usage/labeling.md (docs/assets/guide/label/*.png), synthetic DICOM only
images:      docs/usage/images-2d.md (docs/assets/guide/images/*.png), synthetic 2D images
objects:     docs/usage/objects.md (docs/assets/guide/objects/*.png), synthetic 2D images
prelabel:    docs/usage/prelabel.md (docs/assets/guide/prelabel/*.png), synthetic CT and
             the built-in demo model
chest-ct:    docs/usage/chest-ct.md (docs/assets/guide/chest-ct/*.png), a real public chest CT
             (NLST, CC BY 4.0) from sample_data/ct-lung-screening-nlst-series. sample_data/ is
             not in the repository: without it this flow is skipped. The app never shows patient
             identifiers, and the captures show no local paths.

Drives the real desktop app through a review session on a fresh synthetic dataset (dark theme,
1440x900, local processing) and writes docs/assets/guide/*.png. Captures never read the screen
(see `capture`), so other windows cannot appear in them.

The report screenshot (13-report.png) is taken from the printed HTML path with a headless browser,
cropped above the Inputs table, which shows local file paths:
  msedge --headless=new --window-size=1100,940 --screenshot=docs/assets/guide/13-report.png <html>
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

from mivt_core.phantoms import demo_2d, demo_dataset
from mivt_desktop import theme
from mivt_desktop.main_window import MainWindow
from mivt_desktop.remote_ui import Location, LocationDialog, ask_transfer

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "assets" / "guide"
AXIAL, CORONAL = 2, 1


def capture(win, app=None) -> QPixmap:
    """The window as it looks, without reading the screen: Qt draws its widgets offscreen,
    each VTK view is read back from its own render buffer, and an open dialog is drawn on top.
    Other windows (a browser, mail, ...) can never end up in a capture, even when they cover
    the app."""
    from vtkmodules.util.numpy_support import vtk_to_numpy
    from vtkmodules.vtkRenderingCore import vtkWindowToImageFilter

    pm = win.grab()
    dpr = pm.devicePixelRatio()
    painter = QPainter(pm)
    views = [*win.slice_views.values(), win.surface]
    for v in views:
        if not v.isVisible():
            continue
        rw = v.GetRenderWindow()
        rw.Render()
        f = vtkWindowToImageFilter()
        f.SetInput(rw)
        f.SetInputBufferTypeToRGB()
        f.ReadFrontBufferOff()
        f.Update()
        out = f.GetOutput()
        w, h, _ = out.GetDimensions()
        arr = vtk_to_numpy(out.GetPointData().GetScalars()).reshape(h, w, 3)[::-1].copy()
        img = QImage(arr.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()
        img.setDevicePixelRatio(dpr)
        painter.drawImage(v.mapTo(win, QPoint(0, 0)), img)
    dialog = app.activeModalWidget() if app is not None else None
    if dialog is not None and dialog is not win:
        top_left = dialog.mapToGlobal(QPoint(0, 0)) - win.mapToGlobal(QPoint(0, 0))
        painter.drawPixmap(top_left, dialog.grab())
    painter.end()
    return pm


class Session:
    def __init__(self, app: QApplication, win: MainWindow, data: Path):
        self.app, self.win, self.data = app, win, data
        self.steps = iter(self.script())
        self.wait_for = None
        self.deadline = 0.0

    # --- capture helpers -----------------------------------------------------------------
    def shot(self, name: str, widget=None, pad: int = 0, height: int | None = None,
             start=None) -> None:
        """Capture the window from the screen; crop to `widget` if given, from the top of
        `start` (a child of it) if given."""
        w = self.win
        w.raise_()
        w.activateWindow()
        QApplication.processEvents()
        w._render_all()
        QApplication.processEvents()
        pm = capture(w, self.app)
        if widget is not None:
            top_left = widget.mapTo(w, widget.rect().topLeft())
            r = QRect(top_left, widget.size()).adjusted(-pad, -pad, pad, pad)
            if start is not None:
                r.setTop(start.mapTo(w, start.rect().topLeft()).y() - 8)
            if height:
                r.setHeight(height)
            dpr = pm.devicePixelRatio()
            pm = pm.copy(QRect(int(r.x() * dpr), int(r.y() * dpr),
                               int(r.width() * dpr), int(r.height() * dpr)))
        pm.save(str(OUT / f"{name}.png"))
        print(f"  {name}.png")

    def cell(self, axis: int):
        """A slice view together with its overview strip."""
        return self.win.slice_views[axis].parentWidget()

    def zoom(self, axis: int, scale_mm: float) -> None:
        """Center a slice view on the crosshair and show `scale_mm` of half-height."""
        v = self.win.slice_views[axis]
        cam = v.renderer.GetActiveCamera()
        p = np.array(v._position, float)
        fp, pos = np.array(cam.GetFocalPoint()), np.array(cam.GetPosition())
        dop = (fp - pos) / np.linalg.norm(fp - pos)
        off = (p - fp) - np.dot(p - fp, dop) * dop
        cam.SetFocalPoint(*(fp + off))
        cam.SetPosition(*(pos + off))
        cam.SetParallelScale(scale_mm)
        v.set_position(v._position)
        v.render()

    def modal(self, name: str) -> None:
        d = self.app.activeModalWidget()  # a dialog's own grab: drawn offscreen
        d.grab().save(str(OUT / f"{name}.png"))
        print(f"  {name}.png")
        d.reject()

    def note(self, name: str | None, text: str) -> None:
        """Type into the open note dialog, capture it, then confirm it."""
        d = self.app.activeModalWidget()
        d.text.setPlainText(text)
        QApplication.processEvents()
        if name:
            d.grab().save(str(OUT / f"{name}.png"))
            print(f"  {name}.png")
        d.accept()

    def as_user(self, name: str) -> None:
        self.win.author = name
        self.win.st_author.setText(f"as {name}")

    # --- waiting ---------------------------------------------------------------------------
    def until(self, cond, timeout: float = 120):
        self.wait_for, self.deadline = cond, time.time() + timeout

    def case_shown(self, case_id: str):
        return lambda: self.win.current is not None and self.win.current.data.ref.id == case_id

    def tick(self):
        if self.wait_for is not None:
            if not self.wait_for():
                if time.time() > self.deadline:
                    print("timed out", file=sys.stderr)
                    self.app.exit(1)
                    return
                QTimer.singleShot(100, self.tick)
                return
            self.wait_for = None
            QTimer.singleShot(400, self.tick)  # let views settle after loading
            return
        try:
            delay = next(self.steps)  # a step may yield how long to wait after it (ms)
        except StopIteration:
            self.finish()
            return
        QTimer.singleShot(int(delay) if isinstance(delay, (int, float)) else 150, self.tick)

    def finish(self):
        self.win.close()
        self.app.exit(0)

    # --- the session -----------------------------------------------------------------------
    def script(self):
        w = self.win
        self.shot("01-start")
        yield

        w.open_folder(self.data)
        self.until(self.case_shown("case_001"))
        yield
        self.shot("02-opened")
        yield

        w.verify_all()
        self.until(lambda: len(w.results) == len(w.cases))
        yield
        self.shot("03-queue", w.queue, height=250)
        yield

        w.go_to(1)  # case_002: the predicted sphere is shifted
        self.until(self.case_shown("case_002"))
        yield
        self.shot("04-fail")
        self.shot("04b-inspector", w.inspector, height=300)
        self.shot("04c-coronal-strip", self.cell(CORONAL))
        yield

        w.step_finding(1)
        yield
        self.shot("05-finding")
        self.zoom(AXIAL, 22)
        yield
        self.shot("05b-axial-agreement", self.cell(AXIAL))
        w.set_mode("outlines")
        yield
        self.shot("06a-axial-outlines", self.cell(AXIAL))
        w.set_mode("labels")
        yield
        self.shot("06b-axial-labels", self.cell(AXIAL))
        w.set_mode("agreement")
        w.reset_views()  # zoom carries over between cases on the same grid
        yield

        w.go_to(2)  # case_003: a stray fragment
        self.until(self.case_shown("case_003"))
        yield
        w.step_finding(1)
        yield
        self.shot("07-fragment")
        labels = w.inspector.labels  # hide the sphere: the box and its fragment stand out
        labels.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
        yield
        self.shot("09-hidden-label")
        labels.item(0, 0).setCheckState(Qt.CheckState.Checked)
        yield

        w.go_to(3)  # case_004: the box label is missing from the prediction
        self.until(self.case_shown("case_004"))
        yield
        w.set_position((83.2, 24.8, 42.0))  # centre of the reference box (mm)
        yield
        self.shot("08-missing")
        yield

        w.toggle_theme()
        yield
        self.shot("10-light")
        w.toggle_theme()
        yield

        loc = Location("remote", "https://mivt.example.org", "x" * 24)
        QTimer.singleShot(400, lambda: self.modal("11-location"))
        LocationDialog(loc, w).exec()
        yield
        ref = w.cases[0]
        files = [Path(p) for p in (ref.prediction, ref.image, ref.reference, w.profile_path)]
        QTimer.singleShot(400, lambda: self.modal("12-consent"))
        ask_transfer(w, loc.url, files)
        yield

        html = w._render_report(w.results["case_002"])
        (self.data.parent / "report-case_002.html").write_text(html, encoding="utf-8")
        yield


class ReviewSession(Session):
    """A labeling project: submit, needs fix, a corrected version, resubmit, accept."""

    def script(self):
        w = self.win
        self.as_user("annotator")
        w.open_folder(self.data)
        self.until(self.case_shown("case_001"))
        yield
        w.go_to(1)  # case_002: the imported prediction is shifted
        self.until(self.case_shown("case_002"))
        yield
        self.shot("p01-project")
        self.shot("p02-queue", w.queue, height=330)
        yield

        QTimer.singleShot(400, lambda: self.note("p03-submit-dialog",
                                                 "Checked all slices; ready for review."))
        w.review_action("submit")
        yield
        self.shot("p04-submitted", w.review)
        yield

        self.as_user("reviewer")
        w.set_position((52.0, 44.0, 42.0))
        QTimer.singleShot(400, lambda: self.note(
            "p05-needs-fix-dialog",
            "The sphere is shifted about 4 mm: its left edge is missed (red band) "
            "and it spills over on the right (amber)."))
        w.review_action("needs_fix")
        yield
        self.shot("p06-needs-fix")
        self.shot("p06b-needs-fix-panel", w.review)
        yield

        # The annotator corrects the mask (here: in an external editor) and adds it as v0002.
        self.as_user("annotator")
        case = w.project.case("case_002")
        w.project.save_version("case_002", case.ref.reference, "annotator", "external",
                               note="corrected in an external editor")
        w.reload_project()
        yield
        self.shot("p07-history", w.review)
        QTimer.singleShot(400, lambda: self.note(None, "Moved the sphere; left edge fixed."))
        w.review_action("submit")
        yield

        self.as_user("reviewer")
        w.go_to(0)
        self.until(self.case_shown("case_001"))
        yield
        w.next_to_review()  # Ctrl+J: the first submitted case after case_001
        self.until(self.case_shown("case_002"))
        yield
        QTimer.singleShot(400, lambda: self.note(None, ""))
        w.review_action("accept")
        yield
        self.shot("p08-accepted")
        self.shot("p08b-accepted-panel", w.review)
        yield


class DicomSession(Session):
    """A project over synthetic DICOM series: open, see the source, add a SEG as a version."""

    def script(self):
        w = self.win
        self.as_user("annotator")
        w.open_folder(self.data)
        self.until(self.case_shown("case_001"))
        yield
        w.go_to(1)
        self.until(self.case_shown("case_002"))
        yield
        self.shot("d01-dicom-case")
        sb = w.statusBar()
        self.shot("d02-status", sb, height=sb.height())
        yield
        # a corrected mask arrives as DICOM SEG (written here from the reference)
        from mivt_core.dicom import SegLabel, write_seg

        case = w.project.case("case_002")
        seg = self.data.parent / "case_002-corrected-seg.dcm"
        write_seg(case.ref.reference, case.ref.image, seg,
                  [SegLabel(1, "sphere"), SegLabel(2, "box")], creator="Annotator^A")
        w.project.save_version("case_002", seg, "annotator", "dicom-seg")
        w.reload_project()
        self.until(lambda: w.current is not None and w.current.data.ref.id == "case_002"
                   and w.current.data.ref.prediction.name.startswith("v0002"))
        yield
        self.shot("d03-seg-version")
        self.shot("d04-history", w.review)
        yield
        # case_004 has a thin and a thick series: choose the thick one
        w.go_to(3)
        self.until(self.case_shown("case_004"))
        yield
        QTimer.singleShot(400, lambda: self.modal("d05-series"))
        w.choose_series()
        yield
        from mivt_core.dicom import list_series

        thick = next(s for s in list_series(w.cases[3].image) if s.description == "thick slices")
        w.choose_series(thick.uid)
        self.until(lambda: w.current is not None and w.current.data.image.shape[0] < 30)
        yield
        sb = w.statusBar()
        self.shot("d06-series-status", sb, height=sb.height())
        yield
        # contours from a planning system: an RT Structure Set added as a version of case_003
        w.project.save_version("case_003", self.data.parent / "case_003-rtstruct.dcm",
                               "annotator", "dicom-rtstruct")
        w.reload_project()
        w.go_to(2)
        self.until(lambda: w.current is not None and w.current.data.ref.id == "case_003"
                   and w.current.data.ref.prediction.name.startswith("v0002"))
        yield
        self.shot("d07-rtstruct-history", w.review)
        yield
        QTimer.singleShot(400, self.export_dialog)
        w.export_dicom()
        yield

    def export_dialog(self) -> None:
        """The export dialog, with a neutral folder (the real one is a temp path)."""
        d = self.app.activeModalWidget()
        d.folder.setText("D:/exports/ct-labeling-dicom")
        QApplication.processEvents()
        d.grab().save(str(OUT / "d08-export.png"))
        print("  d08-export.png")
        d.reject()


class LabelSession(Session):
    """Label a DICOM batch from scratch: add labels, outline and fill a structure, save,
    submit."""

    def __init__(self, app, win, data, guide: np.ndarray):
        super().__init__(app, win, data)
        self.guide = guide  # where the synthetic sphere is (display space z, y, x)

    def type_into_dialog(self, name: str | None, text: str) -> None:
        d = self.app.activeModalWidget()
        d.setTextValue(text)
        QApplication.processEvents()
        if name:
            d.grab().save(str(OUT / f"{name}.png"))
            print(f"  {name}.png")
        d.accept()

    def outline_and_fill(self, z: int) -> None:
        """Brush a ring around the sphere's cross-section in slice z, then fill it."""
        w = self.win
        d = w.current.data
        ys, xs = np.nonzero(self.guide[z] == 1)
        if not len(xs):
            return
        cy, cx = ys.mean(), xs.mean()
        r = np.sqrt(len(xs) / np.pi)
        pts = [d.to_mm((cx + r * np.cos(a), cy + r * np.sin(a), z))
               for a in np.linspace(0, 2 * np.pi, 48)]
        w._stroke_start(AXIAL, pts[0])
        for p in pts[1:]:
            w._stroke_move(AXIAL, p)
        w._stroke_end(AXIAL)
        w._fill(AXIAL, d.to_mm((cx, cy, z)))

    def script(self):
        w = self.win
        self.as_user("annotator")
        w.open_folder(self.data)
        self.until(self.case_shown("case_001"))
        yield
        self.shot("l01-unlabeled")
        yield
        w.set_ui_mode("label")
        yield
        self.shot("l02-label-mode")
        self.shot("l02b-no-labels", w.label_panel, height=150)
        yield
        QTimer.singleShot(400, lambda: self.type_into_dialog("l03-add-label", "sphere"))
        w.add_label()
        yield
        QTimer.singleShot(400, lambda: self.type_into_dialog(None, "box"))
        w.add_label()
        yield
        w._digit(1)
        zs = [z for z in range(self.guide.shape[0]) if (self.guide[z] == 1).any()]
        mid = zs[len(zs) // 2]
        d = w.current.data
        ys, xs = np.nonzero(self.guide[mid] == 1)
        centre = d.to_mm((xs.mean(), ys.mean(), mid))
        w.set_position(centre)
        w.label_panel.size_slider.setValue(3)
        yield
        # the outline only, first: a brush stroke around the structure
        r = np.sqrt(len(xs) / np.pi)
        pts = [d.to_mm((xs.mean() + r * np.cos(a), ys.mean() + r * np.sin(a), mid))
               for a in np.linspace(0, 2 * np.pi, 48)]
        w._stroke_start(AXIAL, pts[0])
        for p in pts[1:]:
            w._stroke_move(AXIAL, p)
        w._stroke_end(AXIAL)
        self.zoom(AXIAL, 40)
        w.slice_views[AXIAL]._move_ring(pts[10])
        yield
        self.shot("l04-outline", self.cell(AXIAL))
        self.shot("l04b-rail", w.rail, height=340)
        self.shot("l04c-brush-options", w.label_panel)
        yield
        w.set_tool("fill")
        w._fill(AXIAL, centre)
        yield
        self.shot("l05-filled", self.cell(AXIAL))
        yield
        # a few key slices only, then fill between them
        w.set_tool("brush")
        keys = sorted({zs[0], zs[len(zs) // 4], zs[3 * len(zs) // 4], zs[-1]} - {mid})
        for z in keys:
            self.outline_and_fill(z)
        w.reset_views()
        w.set_position(centre)
        self.zoom(CORONAL, 45)
        yield
        self.shot("l10-key-slices", self.cell(CORONAL))
        yield
        w.active_axis = AXIAL
        w.interpolate()
        self.until(lambda: 1 in w.current.surfaces)
        yield
        self.zoom(CORONAL, 45)
        yield
        self.shot("l11-filled-between", self.cell(CORONAL))
        yield
        # the box: one click with Grow, in 3D
        w._digit(2)
        w.set_tool("grow")
        if not w.three_d:
            w._toggle_three_d()
        bz, by, bx = (np.array(np.nonzero(self.guide == 2)).mean(axis=1)).round().astype(int)
        box_centre = d.to_mm((bx, by, bz))
        w.set_position(box_centre)
        w._click_tool(AXIAL, box_centre)
        w.reset_views()
        w.set_position(centre)
        self.until(lambda: 2 in w.current.surfaces)
        yield
        self.shot("l06-painted")
        self.shot("l12-grow-options", w.label_panel, start=w.label_panel.tool_header)
        sb = w.statusBar()
        self.shot("l07-unsaved", sb, height=sb.height())
        yield
        w.set_tool("brush")
        w.set_position(centre)
        w.sample_range()
        yield
        self.shot("l13-range-options", w.label_panel, start=w.label_panel.tool_header)
        w._toggle_range()
        yield
        w.save_edits()
        yield
        self.shot("l08-saved", w.review)
        yield
        QTimer.singleShot(400, lambda: self.note(None, "Sphere and box labelled."))
        w.review_action("submit")
        yield
        self.shot("l09-submitted", w.queue, height=200)
        yield
        # a correction: the sphere enlarged on one side with the 3D brush, saved as v0002
        w._digit(1)
        w.set_tool("brush")
        w.label_panel.size_slider.setValue(15)
        r = np.sqrt(len(xs) / np.pi)
        edge = d.to_mm((xs.mean() + r, ys.mean(), mid))
        w._stroke_start(AXIAL, edge)
        w._stroke_move(AXIAL, d.to_mm((xs.mean() + r, ys.mean() + r / 2, mid)))
        w._stroke_end(AXIAL)
        w.save_edits()
        yield
        w.set_ui_mode("review")
        yield
        w.review.btn_compare.click()
        w.set_position(edge)
        yield
        self.shot("l14-compare")
        self.shot("l14b-compare-panel", w.review)
        yield
        w.end_compare()
        yield


class ImagesSession(Session):
    """2D images: a radiograph and a colour photo in one project; verify in pixels, then
    relabel a lesion with Grow and save it as a PNG version."""

    def script(self):
        w = self.win
        self.as_user("annotator")
        w.open_folder(self.data)
        self.until(self.case_shown("skin_001"))
        yield
        w.verify_all()
        self.until(lambda: len(w.results) == len(w.cases))
        yield
        w.go_to(next(i for i, c in enumerate(w.cases) if c.id == "xray_002"))
        self.until(self.case_shown("xray_002"))
        yield
        self.shot("i01-radiograph")
        self.shot("i02-inspector", w.inspector, height=230)
        sb = w.statusBar()
        self.shot("i03-status", sb, height=sb.height())
        yield
        w.go_to(next(i for i, c in enumerate(w.cases) if c.id == "skin_001"))
        self.until(self.case_shown("skin_001"))
        yield
        self.shot("i04-photo")
        yield
        # relabel the lesion: clear the shifted mask, then one click with Grow
        w.set_ui_mode("label")
        yield
        w.label_op("clear", 4, 0)
        w._digit(next(i for i, r in enumerate(w.label_panel.rows) if r.value == 4) + 1)
        w.set_tool("grow")
        w.label_panel.tol_slider.setValue(14)
        d = w.current.data
        ref = d.reference[0] == 4
        ys, xs = np.nonzero(ref)
        centre = d.to_mm((xs.mean(), ys.mean(), 0))
        w._click_tool(AXIAL, centre)
        w.set_position(centre)
        yield
        self.shot("i05-grown")
        self.shot("i06-label-panel", w.label_panel, height=260)
        yield
        w.save_edits()
        yield
        self.shot("i07-saved", w.review)
        yield


class ObjectsSession(Session):
    """Objects and tags on 2D images: verify predicted boxes and landmarks against the
    reference, then draw, edit and tag objects in Label mode and save them."""

    def script(self):
        w = self.win
        self.as_user("annotator")
        w.open_folder(self.data)
        self.until(self.case_shown("skin_001"))
        yield
        w.verify_all()
        self.until(lambda: len(w.results) == len(w.cases))
        yield
        w.go_to(next(i for i, c in enumerate(w.cases) if c.id == "xray_002"))
        self.until(self.case_shown("xray_002"))
        yield
        d = w.current.data
        # zoom on the shifted lung: the predicted landmark beside the reference one
        lm = next(o for o in d.ref_objects.objects if o.kind == "point")
        w.set_position(lm.points[0])
        self.zoom(AXIAL, 70)
        yield
        self.shot("o01-review", w.slice_views[AXIAL].parentWidget())
        self.shot("o02-findings", w.inspector, height=560)
        yield
        w.reset_views()
        # Label mode on the skin photo: a box around the lesion, a tag, a polygon
        w.go_to(next(i for i, c in enumerate(w.cases) if c.id == "skin_002"))
        self.until(self.case_shown("skin_002"))
        yield
        w.set_ui_mode("label")
        d = w.current.data
        w.label_panel.set_active(4)
        view = w.slice_views[AXIAL]
        for o in list(d.objects.objects):  # start from an empty case: draw it by hand
            w.objects.select(o.id, jump=False)
            w.objects.delete_selected()
        ys, xs = np.nonzero(d.reference[0] == 4)
        w.set_tool("box")
        a, b = d.to_mm((xs.min(), ys.min(), 0)), d.to_mm((xs.max(), ys.max(), 0))
        view.objPressed.emit(AXIAL, a)
        mid = d.to_mm(((xs.min() + xs.max()) * 0.6, (ys.min() + ys.max()) * 0.6, 0))
        view.objDragged.emit(AXIAL, mid)
        yield
        self.shot("o03-drawing-box")
        view.objDragged.emit(AXIAL, b)
        view.objReleased.emit(AXIAL, b)
        yield
        w.set_tool("pointer")
        box = d.objects.objects[-1]
        w.objects.select(box.id, jump=False)
        w.objects_panel.combos[("case", "quality")].setCurrentText("good")
        w.objects_panel.combos[("object", "grade")].setCurrentText("2")
        yield
        self.shot("o04-box-selected")
        self.shot("o05-panel", w.objects_panel)
        yield
        w.set_tool("polygon")
        cx, cy = xs.mean(), ys.mean()
        rx, ry = (xs.max() - xs.min()) / 2, (ys.max() - ys.min()) / 2
        for t in np.linspace(0, 2 * np.pi, 9)[:-1][:6]:
            view.objPressed.emit(AXIAL, d.to_mm((cx + rx * np.cos(t), cy + ry * np.sin(t), 0)))
        w.objects.hover(d.to_mm((cx + rx * np.cos(5.6), cy + ry * np.sin(5.6), 0)))
        yield
        self.shot("o06-polygon", view.parentWidget())
        w.objects.finish()
        yield
        w.save_edits()
        yield
        self.shot("o07-saved", w.review)
        yield


CHEST_CT = ROOT / "sample_data" / "ct-lung-screening-nlst-series"
CHEST_CT_PROFILE = """\
schema_version = "1"
name = "chest-ct"

[labels.1]
name = "right lung"
volume_ml = [500, 4500]
max_components = 1

[labels.2]
name = "left lung"
volume_ml = [500, 4000]
max_components = 1

[labels.3]
name = "airway"
volume_ml = [5, 200]
max_components = 1

[labels.4]
name = "carina"
required = false
"""
# where to click, as image indices (x, y, z) of the LPS volume: found by looking at the scan
TRACHEA, RIGHT_LUNG, LEFT_LUNG = (253, 250, 135), (100, 256, 75), (400, 256, 75)


def carina_index(airway: np.ndarray) -> tuple[float, float, float]:
    """The carina, where the trachea splits: the lowest axial slice (array z, y, x) in which
    the airway is still one piece, going down from the top. Returns (x, y, z) indices."""
    import SimpleITK as sitk

    zs = np.nonzero(airway.any(axis=(1, 2)))[0]
    last = int(zs.max())
    for z in range(int(zs.max()), int(zs.min()) - 1, -1):
        cc = sitk.GetArrayFromImage(sitk.ConnectedComponent(
            sitk.GetImageFromArray(airway[z].astype(np.uint8))))
        sizes = np.bincount(cc.ravel())[1:]
        if (sizes > 20).sum() >= 2:
            break
        last = z
    ys, xs = np.nonzero(airway[last])
    return float(xs.mean()), float(ys.mean()), float(last)


def seed_chest_ct(root: Path) -> Path:
    """A project over one real chest CT series: the data folder holds the series as a case
    and a profile with the label schema; a case tag for image quality."""
    import shutil

    from mivt_core.project import Project

    data = root / "chest-ct"
    shutil.copytree(CHEST_CT, data / "nlst_001" / "ct", ignore=shutil.ignore_patterns("*.txt"))
    (data / "profile.toml").write_text(CHEST_CT_PROFILE, encoding="utf-8")
    proj = Project.create(root / "chest-ct-labels", data)
    proj.set_tag("quality", ["good", "motion", "noise"])
    return proj.folder


class ChestCtSession(Session):
    """docs/usage/chest-ct.md: label the lungs and airway of a real chest CT, mark the carina,
    tag the case, save, verify against the profile, submit."""

    def script(self):
        w = self.win
        self.as_user("annotator")
        w.open_folder(self.data)
        self.until(self.case_shown("nlst_001"))
        yield
        self.shot("ct01-opened")
        yield
        w.set_wl_preset("Lung")
        yield
        self.shot("ct02-lung-window")
        sb = w.statusBar()
        self.shot("ct03-status", sb, height=sb.height())
        yield
        w.set_ui_mode("label")
        yield
        self.shot("ct04-label-panel", w.label_panel, height=170)
        d = w.current.data
        trachea = d.to_mm(TRACHEA)
        # the airway first: Grow in 3D with a small tolerance from the trachea
        w.label_panel.set_active(3)
        w.set_tool("grow")
        if not w.three_d:
            w._toggle_three_d()
        w.label_panel.tol_slider.setValue(4)
        w.set_position(trachea)
        w._click_tool(AXIAL, trachea)
        self.until(lambda: 3 in w.current.surfaces)
        yield
        self.shot("ct05-grow-options", w.label_panel, start=w.label_panel.tool_header)
        cx, cy, cz = carina_index(d.prediction == 3)
        w.set_position(d.to_mm((cx, cy, (cz + TRACHEA[2]) / 2)))
        self.zoom(CORONAL, 75)
        yield
        self.shot("ct06-airway", self.cell(CORONAL))
        yield
        # then each lung: the airway is already labelled, so the lungs cannot grow into it
        w.label_panel.tol_slider.setValue(7)
        for value, idx in ((1, RIGHT_LUNG), (2, LEFT_LUNG)):
            w.label_panel.set_active(value)
            p = d.to_mm(idx)
            w.set_position(p)
            w._click_tool(AXIAL, p)
        self.until(lambda: {1, 2} <= set(w.current.surfaces))
        yield
        w.set_position(d.to_mm(RIGHT_LUNG))
        self.zoom(AXIAL, 60)
        yield
        self.shot("ct07a-holes", self.cell(AXIAL))
        # vessels stay unlabelled: fill the holes of each lung, slice by slice (Shift+H)
        w.active_axis = AXIAL
        for value in (1, 2):
            w.label_panel.set_active(value)
            w._active_op("fill_holes")
        yield
        self.shot("ct07b-filled", self.cell(AXIAL))
        w.reset_views()
        w.set_position(d.to_mm(RIGHT_LUNG))
        yield 1500
        self.shot("ct07-lungs")
        yield
        # the carina as a point object, and the case tag
        carina = d.to_mm((cx, cy, cz))
        w.label_panel.set_active(4)
        w.set_tool("point")
        w.set_position(carina)
        view = w.slice_views[CORONAL]
        view.objPressed.emit(CORONAL, carina)
        view.objReleased.emit(CORONAL, carina)
        w.set_tool("pointer")
        w.objects_panel.combos[("case", "quality")].setCurrentText("good")
        self.zoom(CORONAL, 60)
        yield
        self.shot("ct08-carina", self.cell(CORONAL))
        self.shot("ct09-objects-panel", w.objects_panel)
        yield
        w.save_edits()
        yield
        w.set_ui_mode("review")
        w.verify_current()
        self.until(lambda: "nlst_001" in w.results)
        yield
        for f in w.results["nlst_001"].get("findings", []):
            print("   finding:", f.get("severity"), f.get("check"), f.get("message"))
        self.shot("ct10-verified", w.inspector, height=520)
        yield
        QTimer.singleShot(400, lambda: self.note(None, "Lungs, airway and carina labelled."))
        w.review_action("submit")
        yield
        self.shot("ct11-submitted", w.review)
        yield


class PrelabelSession(Session):
    """Pre-labels (L7): a project of unlabelled cases, the demo model run over all of them in
    the background, then each pre-label in the queue and history, ready to correct."""

    def script(self):
        w = self.win
        self.as_user("annotator")
        w.open_folder(self.data)
        self.until(self.case_shown("case_001"))
        yield
        w.set_ui_mode("label")
        yield
        self.shot("p01-unlabelled")
        yield
        QTimer.singleShot(400, lambda: self.modal("p02-scope"))
        w.prelabel_dialog(str(self.model))
        yield
        todo = [c.id for c in w.project.cases if not c.versions]
        w.prelabel(str(self.model), todo)
        sb = w.statusBar()
        self.until(lambda: "Pre-labelling case_002" in sb.currentMessage())
        yield 0
        self.shot("p03-progress", sb, height=sb.height())
        self.until(lambda: w._prelabel is None and w.current is not None
                   and w.current.data.ref.prediction is not None)
        yield
        w.go_to(1)
        self.until(self.case_shown("case_002"))
        yield
        self.shot("p04-prelabelled")
        self.shot("p05-history", w.review)
        yield

    @property
    def model(self) -> Path:
        return self.data.parent / "models" / "demo-threshold"


def seed_objects_project(root: Path) -> Path:
    from mivt_core.project import Project

    data = root / "images"
    demo_2d(data, n_cases=6)
    proj = Project.create(root / "image-objects", data)
    proj.set_tag("quality", ["good", "blurry", "artifact"])
    proj.set_tag("grade", ["1", "2", "3"], scope="object")
    proj.import_predictions("annotator")
    return proj.folder


def seed_prelabel_project(root: Path) -> Path:
    """Unlabelled synthetic CT cases in a project, and the demo model next to it."""
    from mivt_core.phantoms import write_demo_model
    from mivt_core.project import Project

    data = root / "scans"
    demo_dataset(data, n_cases=6, images_only=True)
    proj = Project.create(root / "ct-prelabel", data)
    write_demo_model(root / "models" / "demo-threshold")
    return proj.folder


def seed_images_project(root: Path) -> Path:
    from mivt_core.project import Project

    data = root / "images"
    demo_2d(data, n_cases=6)
    proj = Project.create(root / "image-labels", data)
    proj.import_predictions("annotator")
    return proj.folder


def seed_label_project(root: Path) -> tuple[Path, np.ndarray]:
    """An images-only DICOM batch in a project with no labels yet, plus a guide mask that
    says where the synthetic sphere of case_001 is (to paint it like an annotator would)."""
    import SimpleITK as sitk

    from mivt_core.project import Project

    data = root / "ct-new"
    demo_dataset(data, n_cases=4, dicom=True, images_only=True)
    ref_dir = root / "answer"  # same seed: the same cases, with their masks
    demo_dataset(ref_dir, n_cases=1)
    guide = sitk.GetArrayFromImage(
        sitk.DICOMOrient(sitk.ReadImage(str(ref_dir / "case_001" / "reference.nii.gz")), "LPS"))
    proj = Project.create(root / "ct-labels", data)
    return proj.folder, guide


def seed_dicom_project(root: Path) -> Path:
    """Four DICOM cases with predictions. case_004 has no prediction yet and a second,
    thick-slice series; an RT Structure Set for case_003 waits next to the project."""
    import pydicom
    import SimpleITK as sitk

    from mivt_core.dicom import read_series
    from mivt_core.phantoms import write_dicom_series, write_rtstruct
    from mivt_core.project import Project

    data = root / "ct-batch"
    demo_dataset(data, n_cases=4, dicom=True)
    (data / "case_004" / "prediction.nii.gz").unlink()
    thin = read_series(data / "case_004" / "image")
    first = sorted((data / "case_004" / "image").iterdir())[0]
    study = str(pydicom.dcmread(first, stop_before_pixels=True).StudyInstanceUID)
    write_dicom_series(thin[:, :, ::5], root / "thick", description="thick slices",
                       series_number=2, study_uid=study, patient_id="MIVT-DEMO-004")
    for f in (root / "thick").iterdir():
        f.rename(data / "case_004" / "image" / f"S2_{f.name}")
    series3 = data / "case_003" / "image"
    ref = sitk.GetArrayFromImage(sitk.ReadImage(str(data / "case_003" / "reference.nii.gz")))
    grid = read_series(series3)
    rois = []
    for value, name in ((1, "Sphere"), (2, "Box")):
        contours = []
        for k in range(ref.shape[0]):
            ys, xs = np.nonzero(ref[k] == value)
            if not len(xs):
                continue
            if value == 2:
                pts = [(xs.min() - .5, ys.min() - .5), (xs.max() + .5, ys.min() - .5),
                       (xs.max() + .5, ys.max() + .5), (xs.min() - .5, ys.max() + .5)]
            else:
                r = np.sqrt(len(xs) / np.pi)
                t = np.linspace(0, 2 * np.pi, 48, endpoint=False)
                pts = list(zip(xs.mean() + r * np.cos(t), ys.mean() + r * np.sin(t),
                               strict=True))
            contours.append([grid.TransformContinuousIndexToPhysicalPoint(
                (float(x), float(y), float(k))) for x, y in pts])
        rois.append((name, contours))
    write_rtstruct(series3, root / "case_003-rtstruct.dcm", rois)
    proj = Project.create(root / "ct-labeling", data)
    proj.import_predictions("annotator")
    return proj.folder


def seed_project(root: Path) -> Path:
    """A project mid-way: most cases imported, some reviewed, two not started."""
    from mivt_core.project import Project

    data = root / "demo-batch"
    demo_dataset(data, n_cases=8)
    for c in ("case_007", "case_008"):  # image only: still to be labelled
        for f in ("prediction.nii.gz", "reference.nii.gz"):
            (data / c / f).unlink()
    proj = Project.create(root / "demo-labeling", data)
    proj.import_predictions("annotator")
    proj.submit("case_001", "annotator")
    proj.accept("case_001", "reviewer")
    proj.submit("case_003", "annotator")
    proj.submit("case_004", "annotator")
    proj.needs_fix("case_004", "reviewer", "The box label is missing.")
    proj.submit("case_005", "annotator")
    return proj.folder


def run(kind: str) -> int:
    root = Path(tempfile.mkdtemp(prefix="mivt-guide-"))
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("mivt")
    theme.apply(app, theme.GRAPHITE)
    win = MainWindow(theme.GRAPHITE, Location())
    win.resize(1440, 900)
    win.move(40, 40)
    win.show()
    global OUT
    if kind == "review":
        OUT = ROOT / "docs" / "assets" / "guide" / "projects"
        OUT.mkdir(parents=True, exist_ok=True)
        s = ReviewSession(app, win, seed_project(root))
    elif kind == "label":
        OUT = ROOT / "docs" / "assets" / "guide" / "label"
        OUT.mkdir(parents=True, exist_ok=True)
        folder, guide = seed_label_project(root)
        s = LabelSession(app, win, folder, guide)
    elif kind == "images":
        OUT = ROOT / "docs" / "assets" / "guide" / "images"
        OUT.mkdir(parents=True, exist_ok=True)
        s = ImagesSession(app, win, seed_images_project(root))
    elif kind == "objects":
        OUT = ROOT / "docs" / "assets" / "guide" / "objects"
        OUT.mkdir(parents=True, exist_ok=True)
        s = ObjectsSession(app, win, seed_objects_project(root))
    elif kind == "prelabel":
        OUT = ROOT / "docs" / "assets" / "guide" / "prelabel"
        OUT.mkdir(parents=True, exist_ok=True)
        s = PrelabelSession(app, win, seed_prelabel_project(root))
    elif kind == "chest-ct":
        OUT = ROOT / "docs" / "assets" / "guide" / "chest-ct"
        OUT.mkdir(parents=True, exist_ok=True)
        s = ChestCtSession(app, win, seed_chest_ct(root))
    elif kind == "dicom":
        OUT = ROOT / "docs" / "assets" / "guide" / "dicom"
        OUT.mkdir(parents=True, exist_ok=True)
        s = DicomSession(app, win, seed_dicom_project(root))
    else:
        OUT = ROOT / "docs" / "assets" / "guide"
        OUT.mkdir(parents=True, exist_ok=True)
        data = root / "review-batch"
        demo_dataset(data, n_cases=8)
        s = Session(app, win, data)
    QTimer.singleShot(800, s.tick)
    rc = app.exec()
    if kind == "walkthrough":
        print(f"report HTML: {root / 'report-case_002.html'}")
    return rc


def main() -> int:
    kind = sys.argv[1] if len(sys.argv) > 1 else "all"
    kinds = (["walkthrough", "review", "dicom", "label", "images", "objects", "prelabel"]
             if kind == "all"
             else [kind])
    if kind == "all" and CHEST_CT.is_dir():
        kinds.append("chest-ct")
    if "chest-ct" in kinds and not CHEST_CT.is_dir():
        print(f"chest-ct: {CHEST_CT.relative_to(ROOT)} not found, skipped", file=sys.stderr)
        kinds.remove("chest-ct")
    return max(run(k) for k in kinds)


if __name__ == "__main__":
    raise SystemExit(main())
