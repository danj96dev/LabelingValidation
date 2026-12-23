"""Regenerate the screenshots of docs/usage/walkthrough.md.

Usage:  uv run python build/docs/guide_screenshots.py

Drives the real desktop app through a review session on a fresh synthetic dataset (dark theme,
1440x900, local processing) and writes docs/assets/guide/*.png. The window must be visible on
screen while it runs: the native VTK views are captured from the screen.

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
from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtWidgets import QApplication

from mivt_core.phantoms import demo_dataset
from mivt_desktop import theme
from mivt_desktop.main_window import MainWindow
from mivt_desktop.remote_ui import Location, LocationDialog, ask_transfer

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "assets" / "guide"
AXIAL, CORONAL = 2, 1


class Session:
    def __init__(self, app: QApplication, win: MainWindow, data: Path):
        self.app, self.win, self.data = app, win, data
        self.steps = iter(self.script())
        self.wait_for = None
        self.deadline = 0.0

    # --- capture helpers -----------------------------------------------------------------
    def shot(self, name: str, widget=None, pad: int = 0, height: int | None = None) -> None:
        """Capture the window from the screen; crop to `widget` if given."""
        w = self.win
        w.raise_()
        w.activateWindow()
        QApplication.processEvents()
        w._render_all()
        QApplication.processEvents()
        pm = w.screen().grabWindow(w.winId())
        if widget is not None:
            top_left = widget.mapTo(w, widget.rect().topLeft())
            r = QRect(top_left, widget.size()).adjusted(-pad, -pad, pad, pad)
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
        d = self.app.activeModalWidget()
        d.grab().save(str(OUT / f"{name}.png"))
        print(f"  {name}.png")
        d.reject()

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
            next(self.steps)
        except StopIteration:
            self.win.close()
            self.app.exit(0)
            return
        QTimer.singleShot(150, self.tick)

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


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix="mivt-guide-")) / "review-batch"
    demo_dataset(data, n_cases=8)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("mivt")
    theme.apply(app, theme.GRAPHITE)
    win = MainWindow(theme.GRAPHITE, Location())
    win.resize(1440, 900)
    win.move(40, 40)
    win.show()
    s = Session(app, win, data)
    QTimer.singleShot(800, s.tick)
    rc = app.exec()
    print(f"report HTML: {data.parent / 'report-case_002.html'}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
