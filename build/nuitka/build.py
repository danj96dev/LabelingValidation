"""Reproducible Nuitka standalone build for the desktop app (Windows and Linux).

Usage:  uv run --group build python build/nuitka/build.py [--jobs N] [--clean]
Output: build/out/app.dist/   (run mivt[.exe] --smoke-test to verify)
        build/out/sbom.cdx.json
The build fails if the license gate (build/release/sbom.py) fails.
"""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build" / "out"
ENTRY = ROOT / "build" / "nuitka" / "mivt.py"
sys.path.insert(0, str(ROOT / "build" / "release"))
import sbom  # noqa: E402

sys.path.insert(0, str(ROOT / "build" / "nuitka"))
import prune  # noqa: E402

VERSION = sbom.project_version()  # single source: mivt_core.__version__

# Never ship these: test suites, dev tools, unused GUI toolkits, optional heavy stacks.
# Do NOT add "*.testing": scipy/nibabel import numpy.testing at runtime (caught by smoke test).
NOFOLLOW = [
    "*.tests", "pytest", "_pytest", "tkinter", "matplotlib", "IPython",
    "PyQt5", "PyQt6", "torch", "pydantic.v1", "nuitka", "setuptools", "pip",
    "rich", "pygments",  # optional pretty-printing in pydantic; only installed for dev tools
    "vtkmodules.all",  # imports every VTK module; we import the few we use directly
]


def vtk_modules() -> list[str]:
    """VTK extension modules the app loads. vtkmodules imports a module's dependencies by name at
    runtime, which Nuitka cannot see, so ask a real import which ones get loaded."""
    code = ("import sys, mivt_desktop.viewers, mivt_desktop.data; "
            "print(*sorted(m for m in sys.modules if m.startswith('vtkmodules.vtk')))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
                         check=True).stdout.split()
    if not out:
        raise SystemExit("could not determine the VTK modules to include")
    return out


def nuitka_args(jobs: int | None) -> list[str]:
    args = [
        sys.executable, "-m", "nuitka",
        "--mode=standalone",
        "--enable-plugin=pyside6",
        "--assume-yes-for-downloads",
        f"--output-dir={OUT}",
        "--output-filename=mivt",
        "--product-name=mivt",
        f"--product-version={VERSION}",
        f"--file-version={VERSION}",
        "--file-description=mivt medical imaging verification workstation",
        "--company-name=mivt (placeholder)",
        f"--report={OUT / 'compilation-report.xml'}",
        "--include-package=mivt_core",
        "--include-package=mivt_desktop",
        # pydicom picks its pixel decoders and encoders by module name at runtime
        "--include-package=pydicom",
        # ... and imports pydicom.examples on start, which reads its data folder (3 MB)
        "--include-package-data=pydicom",
        # highdicom checks SEG attributes against tables of the DICOM standard (22 MB of JSON);
        # dicognito reads its release notes for its version
        "--include-package-data=highdicom",
        "--include-package-data=dicognito",
        *[f"--nofollow-import-to={m}" for m in NOFOLLOW],
        *[f"--include-module={m}" for m in vtk_modules()],
    ]
    if sys.platform == "win32":
        # 'attach': no console window for GUI use, but prints when started from a terminal.
        args += ["--msvc=latest", "--windows-console-mode=attach"]
    if jobs:
        args.append(f"--jobs={jobs}")
    return [*args, str(ENTRY)]


def git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def build_info() -> dict:
    """Written next to the executable; read by mivt_core.buildinfo."""
    return {
        "version": VERSION,
        "build": "nuitka-standalone",
        "commit": git("rev-parse", "HEAD") or "unknown",
        "dirty": bool(git("status", "--porcelain", "--untracked-files=no")),
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "nuitka": subprocess.run([sys.executable, "-m", "nuitka", "--version"],
                                 capture_output=True, text=True).stdout.split("\n")[0].strip(),
    }


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--jobs", type=int)
    p.add_argument("--clean", action="store_true", help="delete build/out first")
    a = p.parse_args()
    if a.clean and OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True, exist_ok=True)
    rc = subprocess.call(nuitka_args(a.jobs), cwd=ROOT)
    if rc:
        return rc
    dist = OUT / "mivt.dist"
    final = OUT / "app.dist"
    if final.exists():
        shutil.rmtree(final)
    dist.rename(final)
    n, size = prune.prune(final)
    print(f"Pruned {n} unreferenced libraries ({size / 2**20:.0f} MB)")
    (final / "build-info.json").write_text(json.dumps(build_info(), indent=2), encoding="utf-8")
    if sbom.run(OUT / "compilation-report.xml", final, VERSION, sbom.HERE / "license-policy.toml"):
        return 1
    print(f"Built: {final}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
