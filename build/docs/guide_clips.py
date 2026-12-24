"""Record the short animated clips of the usage guides (animated WebP, no new dependency).

Usage:  uv run python build/docs/guide_clips.py
            [verify|paint|grow|compare|review|images|objects|prelabel|chest-ct|all]

Each clip drives the real desktop app through one workflow on synthetic data (chest-ct: on a
real public chest CT, see guide_screenshots.py), the way a person would: the pointer glides to
what it clicks, strokes are painted point by point, and each key press is shown as a caption
at the bottom. Frames are drawn offscreen (`guide_screenshots.capture`),
never read from the screen, so other windows cannot appear in a clip. Output:
docs/assets/guide/clips/*.webp.

The clips sit next to the screenshots in the guides: a clip shows the motion of a workflow,
the screenshots keep every detail readable and searchable.
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from guide_screenshots import (
    AXIAL,
    CHEST_CT,
    CORONAL,
    LEFT_LUNG,
    RIGHT_LUNG,
    TRACHEA,
    Session,
    capture,
    carina_index,
    seed_chest_ct,
    seed_images_project,
    seed_objects_project,
    seed_prelabel_project,
    seed_project,
)
from PIL import Image, ImageDraw, ImageFont
from PySide6.QtCore import QPoint, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from mivt_core.phantoms import demo_dataset
from mivt_desktop import theme
from mivt_desktop.main_window import MainWindow
from mivt_desktop.remote_ui import Location

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "assets" / "guide" / "clips"
FPS = 10
WIDTH = 1200          # output width in pixels (the window is 1440 wide)
SIGNAL = (121, 192, 255)


def _font(size: int, mono: bool = False):
    for name in (["consola.ttf", "CascadiaMono.ttf"] if mono else ["segoeui.ttf", "arial.ttf"]):
        try:
            return ImageFont.truetype(f"C:/Windows/Fonts/{name}", size)
        except OSError:
            continue
    return ImageFont.load_default()


class Recorder:
    """Grabs the window region from the screen at FPS, draws the pointer, click rings and key
    captions, and writes an animated WebP. Identical frames are merged into longer ones."""

    ARROW = [(0, 0), (0, 18), (4.5, 14), (7.5, 21), (10.5, 19.8), (7.5, 13), (13, 13)]

    def __init__(self, win: MainWindow, app: QApplication):
        self.win, self.app = win, app
        self.frames: list[Image.Image] = []
        self.durations: list[int] = []
        self.timer = QTimer()
        self.timer.timeout.connect(self._grab)
        self.pos = np.array([720.0, 450.0])
        self.target = self.pos.copy()
        self.glide_from, self.glide_t0, self.glide_ms = self.pos.copy(), 0.0, 1.0
        self.caption: tuple[str, str] | None = None
        self.caption_until = 0.0
        self.ring_until = 0.0
        self.font, self.mono = _font(17), _font(17, mono=True)
        self.base: Image.Image | None = None   # the last drawing of the app
        self.base_t, self.dirty = 0.0, True
        self.capture_ms: list[float] = []

    def mark(self):
        """The app changed: draw it again for the next frame."""
        self.dirty = True

    # --- control ---------------------------------------------------------------------------
    def start(self):
        self.frames, self.durations = [], []
        self.timer.start(1000 // FPS)

    def glide(self, point, ms: int):
        self.glide_from, self.target = self.pos.copy(), np.array(point, float)
        self.glide_t0, self.glide_ms = time.time(), max(ms, 1)

    def jump(self, point):
        self.pos = self.target = self.glide_from = np.array(point, float)

    def click_ring(self):
        self.ring_until = time.time() + 0.35

    def key(self, keys: str, what: str, seconds: float = 1.6):
        self.caption, self.caption_until = (keys, what), time.time() + seconds

    def stop(self, name: str):
        self.timer.stop()
        self._grab()
        self.durations[-1] += 1200  # hold the last frame before the loop restarts
        out = OUT / f"{name}.webp"
        self.frames[0].save(out, save_all=True, append_images=self.frames[1:],
                            duration=self.durations, loop=0, quality=82, method=6)
        secs = sum(self.durations) / 1000
        print(f"  {name}.webp  {len(self.frames)} frames, {secs:.1f} s, "
              f"{out.stat().st_size / 1e6:.2f} MB, app drawn in "
              f"{np.median(self.capture_ms):.0f} ms (median)")

    # --- frames ----------------------------------------------------------------------------
    def _grab(self):
        w = self.win
        t = time.time()
        k = min((t - self.glide_t0) * 1000 / self.glide_ms, 1.0)
        k = k * k * (3 - 2 * k)  # ease in and out
        self.pos = self.glide_from + (self.target - self.glide_from) * k
        if self.dirty or self.base is None or t - self.base_t > 0.5:
            # Drawing the app is slow (all widgets and views); the pointer is cheap. So the app
            # is redrawn after each script step and twice a second, the pointer every frame.
            pm = capture(w, self.app)  # never reads the screen: no other window can show up
            qi = pm.toImage().convertToFormat(QImage.Format.Format_RGB888)
            self.base = Image.frombuffer("RGB", (qi.width(), qi.height()), bytes(qi.constBits()),
                                         "raw", "RGB", qi.bytesPerLine(), 1).copy()
            self.base_t, self.dirty = time.time(), False
            self.capture_ms.append((self.base_t - t) * 1000)
        img = self.base.copy()
        s = img.width / w.width()
        d = ImageDraw.Draw(img)
        x, y = self.pos * s
        if t < self.ring_until:
            r = (18 - 10 * (self.ring_until - t) / 0.35) * s
            d.ellipse((x - r, y - r, x + r, y + r), outline=SIGNAL, width=int(2 * s))
        pts = [(x + px * s, y + py * s) for px, py in self.ARROW]
        d.polygon(pts, fill=(250, 250, 250), outline=(10, 12, 16))
        if self.caption and t < self.caption_until:
            keys, what = self.caption
            kw = d.textlength(keys, font=self.mono)
            ww = d.textlength(what, font=self.font)
            pad, gap = 14, 12
            bw, bh = pad * 2 + kw + gap + ww + 16, 40
            bx, by = (img.width - bw) / 2, img.height - bh - 46
            d.rounded_rectangle((bx, by, bx + bw, by + bh), 8, fill=(22, 27, 34),
                                outline=(48, 54, 61))
            d.rounded_rectangle((bx + pad - 6, by + 7, bx + pad + kw + 6, by + bh - 7), 5,
                                fill=(48, 54, 61))
            d.text((bx + pad, by + bh / 2), keys, font=self.mono, fill=(230, 237, 243),
                   anchor="lm")
            d.text((bx + pad + kw + gap + 8, by + bh / 2), what, font=self.font,
                   fill=(201, 209, 217), anchor="lm")
        img = img.resize((WIDTH, round(img.height * WIDTH / img.width)), Image.LANCZOS)
        if self.frames and img.tobytes() == self.frames[-1].tobytes():
            self.durations[-1] += 1000 // FPS
            return
        self.frames.append(img)
        self.durations.append(1000 // FPS)


class ClipSession(Session):
    """A scripted workflow with a visible pointer. Steps yield how long to wait (ms)."""

    name = "clip"

    def __init__(self, app, win, data):
        super().__init__(app, win, data)
        self.rec = Recorder(win, app)
        self.steps = self._marked(self.script())

    def finish(self):
        self.rec.stop(self.name)
        super().finish()

    def _marked(self, steps):
        for delay in steps:
            self.rec.mark()   # each step may change the app
            yield delay

    # --- where things are, in window coordinates -------------------------------------------
    def at(self, widget) -> QPoint:
        return widget.mapTo(self.win, widget.rect().center())

    def at_mm(self, axis: int, p_mm) -> QPoint:
        v = self.win.slice_views[axis]
        r = v.renderer
        r.SetWorldPoint(*p_mm, 1.0)
        r.WorldToDisplay()
        dx, dy, _ = r.GetDisplayPoint()
        dpr = v._dpr()
        return v.mapTo(self.win, QPoint(int(dx / dpr), int(v.height() - dy / dpr)))

    # --- gestures (use with `yield from`) ----------------------------------------------------
    def glide(self, point: QPoint, ms: int = 650):
        self.rec.glide((point.x(), point.y()), ms)
        yield ms + 120

    def click(self, widget, ms: int = 650):
        yield from self.glide(self.at(widget), ms)
        self.rec.click_ring()
        widget.click()
        yield 500

    def press(self, keys: str, what: str, fn=None, wait: int = 900):
        self.rec.key(keys, what)
        if fn is not None:
            fn()
        yield wait

    def stroke(self, axis: int, pts_mm, step_ms: int = 45):
        """A brush stroke through `pts_mm`, painted as the pointer moves."""
        w = self.win
        yield from self.glide(self.at_mm(axis, pts_mm[0]), 500)
        w._stroke_start(axis, pts_mm[0])
        for p in pts_mm[1:]:
            q = self.at_mm(axis, p)
            self.rec.jump((q.x(), q.y()))
            w._stroke_move(axis, p)
            w.slice_views[axis]._move_ring(p)
            w._render_slices()
            yield step_ms
        w._stroke_end(axis)
        yield 200

    def drag_mm(self, axis: int, a_mm, b_mm, steps: int = 12, step_ms: int = 45):
        """Press at `a_mm`, drag to `b_mm`, release: an object tool or the pointer."""
        view = self.win.slice_views[axis]
        yield from self.glide(self.at_mm(axis, a_mm), 500)
        self.rec.click_ring()
        view.objPressed.emit(axis, tuple(a_mm))
        a, b = np.array(a_mm, float), np.array(b_mm, float)
        for t in np.linspace(0, 1, steps + 1)[1:]:
            p = tuple(a + (b - a) * t)
            q = self.at_mm(axis, p)
            self.rec.jump((q.x(), q.y()))
            view.objDragged.emit(axis, p)
            yield step_ms
        view.objReleased.emit(axis, tuple(b))
        yield 300

    def tap_mm(self, axis: int, p_mm, ms: int = 450):
        """One click of an object tool (a point, a polygon corner)."""
        yield from self.glide(self.at_mm(axis, p_mm), ms)
        self.rec.click_ring()
        self.win.slice_views[axis].objPressed.emit(axis, tuple(p_mm))
        self.win.slice_views[axis].objReleased.emit(axis, tuple(p_mm))
        yield 250

    def click_mm(self, axis: int, p_mm, ms: int = 600):
        yield from self.glide(self.at_mm(axis, p_mm), ms)
        self.rec.click_ring()
        self.win._click_tool(axis, p_mm)
        yield 600


# ================================================================== clips


class VerifyClip(ClipSession):
    """walkthrough.md: verify a dataset and step to a failing case and its finding."""

    name = "c01-verify"

    def script(self):
        w = self.win
        w.open_folder(self.data)
        self.until(self.case_shown("case_001"))
        yield
        self.rec.start()
        yield 600
        yield from self.click(w.btn_all)
        self.until(lambda: len(w.results) == len(w.cases))
        yield
        yield 800
        yield from self.press("J", "next case", lambda: w.step_case(1), wait=300)
        self.until(self.case_shown("case_002"))
        yield
        yield 1200
        yield from self.glide(self.at(w.inspector), 700)
        yield from self.press("N", "next finding: jump to where it is", lambda: w.step_finding(1),
                              wait=1800)
        yield from self.press("2", "outlines", lambda: w.set_mode("outlines"), wait=1300)
        yield from self.press("3", "labels", lambda: w.set_mode("labels"), wait=1300)
        yield from self.press("1", "agreement: red missed, amber extra",
                              lambda: w.set_mode("agreement"), wait=1500)


def seed_paint_project(root: Path):
    """Images-only cases in a project with the labels sphere and box, plus the answer mask."""
    import SimpleITK as sitk

    from mivt_core.project import Project

    data = root / "ct-new"
    demo_dataset(data, n_cases=2, images_only=True)
    demo_dataset(root / "answer", n_cases=1)
    guide = sitk.GetArrayFromImage(sitk.DICOMOrient(
        sitk.ReadImage(str(root / "answer" / "case_001" / "reference.nii.gz")), "LPS"))
    proj = Project.create(root / "ct-labels", data)
    proj.add_label("sphere")
    proj.add_label("box")
    return proj.folder, guide


class PaintClip(ClipSession):
    """labeling.md: outline and fill on a few key slices, then fill between them (I)."""

    name = "c02-paint"

    def __init__(self, app, win, data, guide):
        super().__init__(app, win, data)
        self.guide = guide

    def outline(self, z: int, n: int = 28):
        d = self.win.current.data
        ys, xs = np.nonzero(self.guide[z] == 1)
        r = np.sqrt(len(xs) / np.pi)
        cx, cy = xs.mean(), ys.mean()
        pts = [d.to_mm((cx + r * np.cos(a), cy + r * np.sin(a), z))
               for a in np.linspace(0, 2 * np.pi, n)]
        return pts, d.to_mm((cx, cy, z))

    def script(self):
        w = self.win
        self.as_user("annotator")
        w.open_folder(self.data)
        self.until(self.case_shown("case_001"))
        yield
        zs = [z for z in range(self.guide.shape[0]) if (self.guide[z] == 1).any()]
        mid = zs[len(zs) // 2]
        _, centre = self.outline(mid)
        w.set_position(centre)
        self.zoom(AXIAL, 38)
        self.zoom(CORONAL, 45)
        self.rec.start()
        yield 700
        yield from self.press("L", "Label mode", lambda: w.set_ui_mode("label"))
        self.zoom(AXIAL, 38)
        yield from self.press("1", "label: sphere", lambda: w._digit(1), wait=600)
        yield from self.press("B", "brush", lambda: w.set_tool("brush"), wait=300)
        w.label_panel.size_slider.setValue(3)
        pts, c = self.outline(mid, 40)
        yield from self.stroke(AXIAL, pts)
        yield from self.press("F", "fill", lambda: w.set_tool("fill"), wait=300)
        yield from self.click_mm(AXIAL, c)
        for z in (zs[2], zs[len(zs) // 4], zs[3 * len(zs) // 4], zs[-3]):
            pts, c = self.outline(z, 22)
            yield from self.press("↑ ↓", "another slice", lambda c=c: w.set_position(c), wait=400)
            w.set_tool("brush")
            yield from self.stroke(AXIAL, pts, step_ms=25)
            w.set_tool("fill")
            yield from self.click_mm(AXIAL, c, ms=300)
        w.set_position(centre)
        yield from self.glide(self.at(w.slice_views[CORONAL]), 700)
        yield 900
        w.active_axis = AXIAL
        yield from self.press("I", "fill between slices", w.interpolate, wait=2200)


class GrowClip(PaintClip):
    """labeling.md: one click with Grow in 3D, then save as a version (Ctrl+S)."""

    name = "c03-grow"

    def script(self):
        w = self.win
        self.as_user("annotator")
        w.open_folder(self.data)
        self.until(self.case_shown("case_001"))
        yield
        w.set_ui_mode("label")
        bz, by, bx = np.array(np.nonzero(self.guide == 2)).mean(axis=1).round().astype(int)
        d = w.current.data
        box = d.to_mm((bx, by, bz))
        w.set_position(box)
        self.rec.start()
        yield 700
        yield from self.press("2", "label: box", lambda: w._digit(2), wait=600)
        yield from self.press("G", "Grow", lambda: w.set_tool("grow"), wait=600)
        yield from self.press("D", "in 3D, across slices",
                              lambda: None if w.three_d else w._toggle_three_d(), wait=600)
        yield from self.click_mm(AXIAL, box, ms=800)
        self.until(lambda: 2 in w.current.surfaces)
        yield
        yield from self.glide(self.at(w.surface), 800)
        yield 1200
        yield from self.press("Ctrl+S", "save as a new version", w.save_edits, wait=1200)
        yield from self.glide(self.at(w.review), 700)
        yield 1500


class ReviewClip(ClipSession):
    """projects.md: a reviewer sends one case back with a note and accepts another."""

    name = "c04-review"

    def type_note(self, text: str):
        d = self.app.activeModalWidget()
        for i in range(1, len(text) + 1, 2):
            d.text.setPlainText(text[:i])
            QApplication.processEvents()
            time.sleep(0.03)
        d.text.setPlainText(text)
        QTimer.singleShot(700, d.accept)

    def script(self):
        w = self.win
        self.as_user("reviewer")
        w.open_folder(self.data)
        self.until(self.case_shown("case_001"))
        yield
        self.rec.start()
        yield 700
        yield from self.press("Ctrl+J", "next case to review", w.next_to_review, wait=300)
        self.until(self.case_shown("case_003"))
        yield
        yield 1200
        yield from self.glide(self.at(w.review.btn["needs_fix"]), 700)
        self.rec.click_ring()
        QTimer.singleShot(500, lambda: self.type_note("The box is cut off at the top. Please "
                                                      "extend it by two slices."))
        w.review.btn["needs_fix"].click()
        yield 1500
        yield from self.press("Ctrl+J", "next case to review", w.next_to_review, wait=300)
        self.until(self.case_shown("case_005"))
        yield
        yield 1200
        yield from self.glide(self.at(w.review.btn["accept"]), 700)
        self.rec.click_ring()
        QTimer.singleShot(500, lambda: self.type_note("Looks good."))
        w.review.btn["accept"].click()
        yield 1500
        yield from self.glide(self.at(w.queue), 700)
        yield 1500


class ImagesClip(ClipSession):
    """images-2d.md: redraw a lesion on a colour photo with one click of Grow, then save."""

    name = "c05-images"

    def script(self):
        w = self.win
        self.as_user("annotator")
        w.open_folder(self.data)
        self.until(self.case_shown("skin_001"))
        yield
        d = w.current.data
        ys, xs = np.nonzero(d.reference[0] == 4)
        centre = d.to_mm((xs.mean(), ys.mean(), 0))
        self.rec.start()
        yield 800
        yield from self.press("L", "Label mode", lambda: w.set_ui_mode("label"), wait=900)
        row = next(i for i, r in enumerate(w.label_panel.rows) if r.value == 4)
        yield from self.glide(self.at(w.label_panel.table), 600)
        yield from self.press("Right-click", "Clear lesion",
                              lambda: w.label_op("clear", 4, 0), wait=900)
        yield from self.press(str(row + 1), "label: lesion", lambda: w._digit(row + 1), wait=500)
        w.label_panel.tol_slider.setValue(14)
        yield from self.press("G", "Grow", lambda: w.set_tool("grow"), wait=500)
        yield from self.click_mm(AXIAL, centre, ms=800)
        yield 1000
        yield from self.press("Ctrl+S", "save: v0002.seg.png", w.save_edits, wait=1500)


class ObjectsClip(ClipSession):
    """objects.md: a box around a lesion, its grade and the case's quality, a polygon around
    it, then Ctrl+S saves the objects as a version."""

    name = "c07-objects"

    def script(self):
        w = self.win
        self.as_user("annotator")
        w.open_folder(self.data)
        self.until(self.case_shown("skin_001"))
        yield
        w.go_to(next(i for i, c in enumerate(w.cases) if c.id == "skin_002"))
        self.until(self.case_shown("skin_002"))
        yield
        w.set_ui_mode("label")
        d = w.current.data
        for o in list(d.objects.objects):  # an empty case: everything is drawn in the clip
            w.objects.select(o.id, jump=False)
            w.objects.delete_selected()
        w.save_edits()
        yield
        ys, xs = np.nonzero(d.reference[0] == 4)
        row = next(i for i, r in enumerate(w.label_panel.rows) if r.value == 4)
        self.rec.start()
        yield 800
        yield from self.press(str(row + 1), "label: lesion", lambda: w._digit(row + 1), wait=500)
        yield from self.press("X", "Box", lambda: w.set_tool("box"), wait=500)
        a = d.to_mm((xs.min(), ys.min(), 0))
        b = d.to_mm((xs.max(), ys.max(), 0))
        yield from self.drag_mm(AXIAL, a, b)
        yield 700
        yield from self.press("A", "Pointer", lambda: w.set_tool("pointer"), wait=400)
        cb = w.objects_panel.combos[("object", "grade")]
        yield from self.glide(self.at(cb), 600)
        self.rec.click_ring()
        yield from self.press("", "grade: 2", lambda: cb.setCurrentText("2"), wait=700)
        cb = w.objects_panel.combos[("case", "quality")]
        yield from self.glide(self.at(cb), 500)
        self.rec.click_ring()
        yield from self.press("", "quality: good", lambda: cb.setCurrentText("good"), wait=700)
        yield from self.press("P", "Polygon", lambda: w.set_tool("polygon"), wait=500)
        cx, cy = xs.mean(), ys.mean()
        rx, ry = (xs.max() - xs.min()) / 2 * 0.95, (ys.max() - ys.min()) / 2 * 0.95
        for t in np.linspace(0, 2 * np.pi, 11)[:-1]:
            yield from self.tap_mm(AXIAL, d.to_mm((cx + rx * np.cos(t), cy + ry * np.sin(t), 0)),
                                   ms=280)
        yield from self.press("Enter", "close the polygon", w.objects.finish, wait=900)
        yield from self.press("Ctrl+S", "save: v0003 with 2 objects", w.save_edits, wait=1500)


class ChestCtClip(ClipSession):
    """chest-ct.md: lung window, airway and lungs with Grow in 3D, the carina as a point,
    save."""

    name = "c08-chest-ct"

    def script(self):
        w = self.win
        self.as_user("annotator")
        w.open_folder(self.data)
        self.until(self.case_shown("nlst_001"))
        yield
        d = w.current.data
        trachea = d.to_mm(TRACHEA)
        w.set_position(trachea)
        self.rec.start()
        yield 800
        yield from self.press("Shift+W", "lung window", lambda: w.set_wl_preset("Lung"),
                              wait=1100)
        yield from self.press("L", "Label mode", lambda: w.set_ui_mode("label"), wait=800)
        yield from self.press("3", "label: airway", lambda: w._digit(3), wait=600)
        yield from self.press("G", "Grow", lambda: w.set_tool("grow"), wait=500)
        yield from self.press("D", "in 3D, across slices",
                              lambda: None if w.three_d else w._toggle_three_d(), wait=600)
        yield from self.glide(self.at(w.label_panel.tol_slider), 600)
        w.label_panel.tol_slider.setValue(4)
        yield 500
        yield from self.click_mm(AXIAL, trachea, ms=800)
        self.until(lambda: 3 in w.current.surfaces)
        yield
        w.label_panel.tol_slider.setValue(7)
        for key, name, idx in (("1", "right lung", RIGHT_LUNG), ("2", "left lung", LEFT_LUNG)):
            p = d.to_mm(idx)
            yield from self.press(key, f"label: {name}", lambda k=int(key): w._digit(k),
                                  wait=500)
            w.set_position(p)
            yield 300
            yield from self.click_mm(AXIAL, p, ms=700)
            self.until(lambda k=int(key): k in w.current.surfaces)
            yield
        w.active_axis = AXIAL
        for key, name, value in (("1", "right lung", 1), ("2", "left lung", 2)):
            yield from self.press(key, f"label: {name}", lambda v=value: w._digit(v), wait=500)
            yield from self.press("Shift+H", "fill holes (vessels), slice by slice",
                                  lambda: w._active_op("fill_holes"), wait=900)
        yield from self.glide(self.at(w.surface), 800)
        yield 1500
        cx, cy, cz = carina_index(d.prediction == 3)
        carina = d.to_mm((cx, cy, cz))
        yield from self.press("4", "label: carina", lambda: w._digit(4), wait=500)
        yield from self.press(".", "Point", lambda: w.set_tool("point"), wait=500)
        w.set_position(carina)
        self.zoom(CORONAL, 60)
        yield 500
        yield from self.tap_mm(CORONAL, carina, ms=900)
        yield 900
        yield from self.press("Ctrl+S", "save as a new version", w.save_edits, wait=1200)
        yield from self.glide(self.at(w.review), 700)
        yield 1500


class PrelabelClip(ClipSession):
    """prelabel.md: run the demo model over every unlabelled case, then step through them."""

    name = "c09-prelabel"

    def choose_all(self):
        d = self.app.activeModalWidget()
        b = next(b for b in d.buttons() if b.text().startswith("All "))
        q = b.mapToGlobal(b.rect().center()) - self.win.mapToGlobal(QPoint(0, 0))
        self.rec.glide((q.x(), q.y()), 600)  # the dialog is its own window
        QTimer.singleShot(900, lambda: (self.rec.click_ring(), b.click()))

    def script(self):
        w = self.win
        self.as_user("annotator")
        w.open_folder(self.data)
        self.until(self.case_shown("case_001"))
        yield
        w.set_ui_mode("label")
        self.rec.start()
        yield 900
        model = str(self.data.parent / "models" / "demo-threshold")
        self.rec.key("Label menu", "Pre-label with model…", seconds=1.4)
        yield 900
        QTimer.singleShot(500, self.choose_all)
        w.prelabel_dialog(model)
        self.until(lambda: w._prelabel is None and w.current is not None
                   and w.current.data.ref.prediction is not None)
        yield
        yield 1200
        for i in (2, 3):
            yield from self.press("J", "next case", lambda: w.step_case(1), wait=300)
            self.until(self.case_shown(f"case_00{i}"))
            yield
            yield 1300
        yield from self.glide(self.at(w.review), 700)
        yield 1500


def seed_compare_project(root: Path):
    """Two cases whose predictions are imported as v0001."""
    from mivt_core.project import Project

    demo_dataset(root / "batch", n_cases=2)
    proj = Project.create(root / "labels", root / "batch")
    proj.import_predictions("annotator")
    return proj.folder


class CompareClip(ClipSession):
    """labeling.md: correct a mask with the 3D brush, save v0002, compare it with v0001."""

    name = "c06-compare"

    def script(self):
        w = self.win
        self.as_user("annotator")
        w.open_folder(self.data)
        self.until(self.case_shown("case_001"))
        yield
        d = w.current.data
        zs, ys, xs = np.nonzero(d.prediction == 1)
        z, cy, cx = int(np.median(zs)), ys.mean(), xs.mean()
        r = (xs.max() - xs.min()) / 2
        w.set_position(d.to_mm((cx, cy, z)))
        self.rec.start()
        yield 700
        yield from self.press("L", "Label mode", lambda: w.set_ui_mode("label"), wait=700)
        yield from self.press("1", "label: sphere", lambda: w._digit(1), wait=400)
        yield from self.press("B", "brush", lambda: w.set_tool("brush"), wait=400)
        yield from self.press("D", "3D ball across slices",
                              lambda: None if w.three_d else w._toggle_three_d(), wait=500)
        w.label_panel.size_slider.setValue(14)
        w.label_panel.overwrite.setChecked(False)
        pts = [d.to_mm((cx + r * np.cos(a), cy + r * np.sin(a), z))
               for a in np.linspace(-0.9, 0.9, 16)]
        yield from self.stroke(AXIAL, pts, step_ms=60)
        yield from self.press("Ctrl+S", "save as v0002", w.save_edits, wait=1000)
        yield from self.press("L", "back to Review mode", lambda: w.set_ui_mode("review"),
                              wait=900)
        yield from self.click(w.review.btn_compare)
        yield 2200
        yield from self.glide(self.at(w.review.compare_table), 700)
        yield 1800
        yield from self.press("Esc", "stop comparing", w.end_compare, wait=1200)


def run(kind: str) -> int:
    root = Path(tempfile.mkdtemp(prefix="mivt-clips-"))
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("mivt")
    theme.apply(app, theme.GRAPHITE)
    win = MainWindow(theme.GRAPHITE, Location())
    win.resize(1440, 900)
    win.move(40, 40)
    win.show()
    OUT.mkdir(parents=True, exist_ok=True)
    if kind == "verify":
        demo_dataset(root / "batch", n_cases=8)
        s = VerifyClip(app, win, root / "batch")
    elif kind in ("paint", "grow"):
        folder, guide = seed_paint_project(root)
        s = (PaintClip if kind == "paint" else GrowClip)(app, win, folder, guide)
    elif kind == "compare":
        s = CompareClip(app, win, seed_compare_project(root))
    elif kind == "review":
        s = ReviewClip(app, win, seed_project(root))
    elif kind == "objects":
        s = ObjectsClip(app, win, seed_objects_project(root))
    elif kind == "prelabel":
        s = PrelabelClip(app, win, seed_prelabel_project(root))
    elif kind == "chest-ct":
        s = ChestCtClip(app, win, seed_chest_ct(root))
    else:
        s = ImagesClip(app, win, seed_images_project(root))
    QTimer.singleShot(800, s.tick)
    return app.exec()


def main() -> int:
    kind = sys.argv[1] if len(sys.argv) > 1 else "all"
    kinds = (["verify", "paint", "grow", "compare", "review", "images", "objects",
              "prelabel"]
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
