"""Desktop entry point. M0 spike: slice view + 3D view + background subprocess job + smoke test."""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import platform
import sys
import threading
import time
from pathlib import Path

T0 = time.perf_counter()

from PySide6.QtCore import QObject, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QLabel,
    QMainWindow,
    QSlider,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from mivt_desktop import __version__  # noqa: E402


class JobRunner(QObject):
    """Runs a blocking callable on a Python thread; result is delivered as a queued Qt signal."""

    finished = Signal(dict)
    failed = Signal(str)

    def start(self, fn, *args):
        def target():
            try:
                self.finished.emit(fn(*args))
            except Exception as exc:  # noqa: BLE001 - surfaced to UI
                self.failed.emit(repr(exc))

        threading.Thread(target=target, daemon=True).start()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        from mivt_core.phantoms import intensity_from_mask, sphere_mask
        from mivt_desktop.viewers import SliceView, SurfaceView
        from mivt_desktop.vtk_bridge import sitk_to_vtk

        self.setWindowTitle(f"mivt {__version__} — M0 spike")
        self.resize(1280, 720)

        mask = sphere_mask(size=(128, 128, 96), spacing=(0.8, 0.8, 1.2), radius_mm=35)
        self.image = sitk_to_vtk(intensity_from_mask(mask))
        self.mask = sitk_to_vtk(mask)

        self.slice_view = SliceView()
        self.surface_view = SurfaceView()
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, 1000)
        slider.setValue(500)
        slider.valueChanged.connect(
            lambda v: self.slice_view.set_slice_fraction(v / 1000, self.image)
        )
        left = QWidget()
        lay = QVBoxLayout(left)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.slice_view, 1)
        lay.addWidget(slider)

        split = QSplitter()
        split.addWidget(left)
        split.addWidget(self.surface_view)
        self.setCentralWidget(split)
        self.status = QLabel("Ready — processing: local")
        self.statusBar().addWidget(self.status)

        self.runner = JobRunner()
        self.runner.finished.connect(self._on_job)
        self.runner.failed.connect(lambda e: self.status.setText(f"Job failed: {e}"))
        self.job_result: dict | None = None

    def closeEvent(self, event):  # noqa: N802 - Qt override
        # Release VTK GL contexts before Qt destroys the native windows.
        for view in (self.slice_view, self.surface_view):
            view.Finalize()
        super().closeEvent(event)

    def init_views(self):
        self.slice_view.Initialize()
        self.surface_view.Initialize()
        self.slice_view.set_data(self.image, self.mask)
        self.surface_view.set_mask(self.mask)

    def start_job(self):
        from mivt_core.worker import run_demo_verification

        self.status.setText("Verifying demo case in worker subprocess (local)...")
        self.runner.start(run_demo_verification)

    def _on_job(self, r: dict):
        self.job_result = r
        self.status.setText(
            f"Local job done: verdict {r['verdict']}, sphere Dice {r['dice']:.4f} "
            f"(analytic {r['analytic']:.4f}), worker pid {r['pid']}"
        )


def _screenshot(view, path: Path):
    from vtkmodules.vtkIOImage import vtkPNGWriter
    from vtkmodules.vtkRenderingCore import vtkWindowToImageFilter

    view.GetRenderWindow().Render()
    grab = vtkWindowToImageFilter()
    grab.SetInput(view.GetRenderWindow())
    grab.ReadFrontBufferOff()
    grab.Update()
    writer = vtkPNGWriter()
    writer.SetFileName(str(path))
    writer.SetInputConnection(grab.GetOutputPort())
    writer.Write()
    return path.stat().st_size


def _library_check() -> dict:
    """Import and exercise each native stack component so a broken bundle fails loudly."""
    import nibabel
    import numpy as np
    import PySide6
    import scipy
    import scipy.ndimage
    import SimpleITK as sitk
    from vtkmodules.vtkCommonCore import vtkVersion

    edt = scipy.ndimage.distance_transform_edt(np.pad(np.zeros((8, 8, 8)), 1, constant_values=1))
    nib_img = nibabel.Nifti1Image(np.zeros((4, 4, 4), np.uint8), np.eye(4))
    return {
        "numpy": np.__version__,
        "scipy": scipy.__version__,
        "SimpleITK": sitk.Version.VersionString(),
        "nibabel": nibabel.__version__,
        "vtk": vtkVersion.GetVTKVersion(),
        "PySide6": PySide6.__version__,
        "scipy_edt_max": float(edt.max()),
        "nibabel_shape": list(nib_img.shape),
    }


def run_smoke_test(app: QApplication, win: MainWindow, out: Path) -> None:
    """Render both views, run a subprocess job, write smoke.json, exit 0 on success."""
    out.mkdir(parents=True, exist_ok=True)
    report: dict = {
        "version": __version__,
        "platform": platform.platform(),
        "python": sys.version,
        "compiled": "__compiled__" in globals(),
        "startup_to_window_s": round(time.perf_counter() - T0, 3),
    }
    deadline = time.perf_counter() + 120

    def step_render():
        try:
            report["libs"] = _library_check()
        except Exception as exc:  # noqa: BLE001
            report["libs"] = {"error": repr(exc)}
        win.init_views()
        report["slice_png_bytes"] = _screenshot(win.slice_view, out / "slice.png")
        report["surface_png_bytes"] = _screenshot(win.surface_view, out / "surface.png")
        t = time.perf_counter()
        win.runner.finished.connect(lambda r: finish(r, time.perf_counter() - t))
        win.runner.failed.connect(lambda e: finish({"error": e}, 0))
        win.start_job()
        QTimer.singleShot(1000, watchdog)

    def watchdog():
        if win.job_result is None and time.perf_counter() > deadline:
            finish({"error": "timeout"}, 0)
        elif win.job_result is None:
            QTimer.singleShot(1000, watchdog)

    def finish(r: dict, job_s: float):
        if "ok" in report:  # first outcome wins (result vs watchdog)
            return
        report["job"] = r
        report["job_s"] = round(job_s, 3)
        from mivt_core.worker import selfcheck_ok

        ok = (
            "error" not in r
            and "error" not in report["libs"]
            and selfcheck_ok(r)
            and report["slice_png_bytes"] > 1000
            and report["surface_png_bytes"] > 1000
        )
        report["ok"] = ok
        (out / "smoke.json").write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2))
        win.close()
        app.exit(0 if ok else 1)

    QTimer.singleShot(0, step_render)


def main(argv: list[str] | None = None) -> int:
    mp.freeze_support()
    parser = argparse.ArgumentParser(prog="mivt-desktop")
    parser.add_argument("--smoke-test", action="store_true", help="self-test and exit")
    parser.add_argument("--out", type=Path, default=Path("smoke-out"))
    args = parser.parse_args(argv)

    app = QApplication(sys.argv[:1])
    win = MainWindow()
    win.show()
    if args.smoke_test:
        run_smoke_test(app, win, args.out)
    else:
        QTimer.singleShot(0, lambda: (win.init_views(), win.start_job()))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
