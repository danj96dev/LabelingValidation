"""Desktop entry point and the packaged-build smoke test."""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import platform
import sys
import tempfile
import time
from pathlib import Path

T0 = time.perf_counter()

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from mivt_desktop import __version__, theme  # noqa: E402

# Expected verdicts for the first three demo cases (see mivt_core.phantoms.demo_dataset).
SMOKE_EXPECT = {"case_001": "pass", "case_002": "fail", "case_003": "fail"}


def _library_check() -> dict:
    """Import and exercise each native stack component so a broken bundle fails loudly."""
    import nibabel
    import numpy as np
    import pydantic
    import PySide6
    import scipy
    import scipy.ndimage
    import SimpleITK as sitk
    from vtkmodules.vtkCommonCore import vtkVersion

    edt = scipy.ndimage.distance_transform_edt(np.pad(np.zeros((8, 8, 8)), 1, constant_values=1))
    nib_img = nibabel.Nifti1Image(np.zeros((4, 4, 4), np.uint8), np.eye(4))
    return {
        "numpy": np.__version__, "scipy": scipy.__version__,
        "SimpleITK": sitk.Version.VersionString(), "nibabel": nibabel.__version__,
        "vtk": vtkVersion.GetVTKVersion(), "PySide6": PySide6.__version__,
        "pydantic": pydantic.VERSION, "scipy_edt_max": float(edt.max()),
        "nibabel_shape": list(nib_img.shape),
    }


def _grab(win, path: Path) -> int:
    """Capture the window as shown on screen (includes the native VTK views)."""
    win.raise_()
    win.activateWindow()
    QApplication.processEvents()
    win._render_all()
    QApplication.processEvents()
    pm = win.screen().grabWindow(win.winId())
    pm.save(str(path))
    return path.stat().st_size


def run_smoke_test(app: QApplication, win, out: Path) -> None:
    from mivt_core.buildinfo import build_info
    from mivt_core.phantoms import demo_dataset

    out.mkdir(parents=True, exist_ok=True)
    report: dict = {"version": __version__, "build": build_info(),
                    "platform": platform.platform(), "python": sys.version.split()[0],
                    "compiled": "__compiled__" in globals()}
    try:
        report["libs"] = _library_check()
    except Exception as exc:  # noqa: BLE001
        report["libs"] = {"error": repr(exc)}
    tmp = Path(tempfile.mkdtemp(prefix="mivt-smoke-"))
    demo_dataset(tmp / "ds", n_cases=3)
    deadline = time.perf_counter() + 240
    state = {"phase": "load"}

    def finish(ok: bool, why: str = ""):
        if "ok" in report:
            return
        report["ok"] = ok
        if why:
            report["why"] = why
        (out / "smoke.json").write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2))
        win.close()
        app.exit(0 if ok else 1)

    def tick():
        if time.perf_counter() > deadline:
            return finish(False, f"timeout in phase {state['phase']}")
        if state["phase"] == "load" and win.current is not None:
            report["startup_to_case_s"] = round(time.perf_counter() - T0, 3)
            report["shot_case_bytes"] = _grab(win, out / "01-case.png")
            state["phase"], state["t"] = "verify", time.perf_counter()
            win.verify_all()
        elif state["phase"] == "verify" and len(win.results) == len(win.cases):
            report["verify_all_s"] = round(time.perf_counter() - state["t"], 3)
            report["verdicts"] = {k: v["verdict"] for k, v in win.results.items()}
            win.go_to(2)
            state["phase"] = "finding"
        elif state["phase"] == "finding" and win.current and win.current.data.ref.id == "case_003":
            win.step_finding(1)
            report["shot_finding_bytes"] = _grab(win, out / "02-finding.png")
            win.set_mode("outlines")
            report["shot_outlines_bytes"] = _grab(win, out / "03-outlines.png")
            win.toggle_theme()
            win.set_mode("agreement")
            report["shot_light_bytes"] = _grab(win, out / "04-light.png")
            html = win._render_report(win.results["case_003"])
            (out / "05-report.html").write_text(html, encoding="utf-8")
            report["report_bytes"] = len(html)
            report["report_snapshots"] = html.count("data:image/png;base64,")
            report["provider"] = win.results["case_003"]["provenance"]["provider"]
            ok = ("error" not in report["libs"] and report["verdicts"] == SMOKE_EXPECT
                  and all(report[k] > 5000 for k in report if k.startswith("shot_"))
                  and report["report_snapshots"] >= 1 and report["provider"] == "local")
            return finish(ok, "" if ok else "unexpected verdicts or blank captures")
        QTimer.singleShot(100, tick)

    win.open_folder(tmp / "ds")
    QTimer.singleShot(100, tick)


def main(argv: list[str] | None = None) -> int:
    mp.freeze_support()
    parser = argparse.ArgumentParser(prog="mivt-desktop")
    parser.add_argument("folder", nargs="?", help="dataset or case folder to open")
    parser.add_argument("--light", action="store_true", help="start in the light theme")
    parser.add_argument("--smoke-test", action="store_true", help="self-test and exit")
    parser.add_argument("--out", type=Path, default=Path("smoke-out"))
    args = parser.parse_args(argv)

    from mivt_desktop.main_window import MainWindow

    app = QApplication(sys.argv[:1])
    app.setApplicationName("mivt")
    tokens = theme.DAYLIGHT if args.light else theme.GRAPHITE
    theme.apply(app, tokens)
    from mivt_desktop.remote_ui import Location

    win = MainWindow(tokens, Location() if args.smoke_test else None)
    win.show()
    if args.smoke_test:
        run_smoke_test(app, win, args.out)
    elif args.folder:
        QTimer.singleShot(0, lambda: win.open_folder(args.folder))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
