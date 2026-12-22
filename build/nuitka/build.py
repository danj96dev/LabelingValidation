"""Reproducible Nuitka standalone build for the desktop app (Windows and Linux).

Usage:  uv run --group build python build/nuitka/build.py [--jobs N]
Output: build/out/app.dist/   (run mivt[.exe] --smoke-test to verify)
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build" / "out"
ENTRY = ROOT / "build" / "nuitka" / "mivt.py"
VERSION = "0.1.0"

# Never ship these: test suites, dev tools, unused GUI toolkits, optional heavy stacks.
# Do NOT add "*.testing": scipy/nibabel import numpy.testing at runtime (caught by smoke test).
NOFOLLOW = [
    "*.tests", "pytest", "_pytest", "tkinter", "matplotlib", "IPython",
    "PyQt5", "PyQt6", "torch", "pydantic.v1", "nuitka", "setuptools", "pip",
]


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
        *[f"--nofollow-import-to={m}" for m in NOFOLLOW],
    ]
    if sys.platform == "win32":
        # 'attach': no console window for GUI use, but prints when started from a terminal.
        args += ["--msvc=latest", "--windows-console-mode=attach"]
    if jobs:
        args.append(f"--jobs={jobs}")
    return [*args, str(ENTRY)]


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
    licenses = final / "licenses"
    licenses.mkdir(exist_ok=True)
    shutil.copy(ROOT / "build" / "THIRD_PARTY_NOTICES.md", licenses)
    print(f"Built: {final}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
