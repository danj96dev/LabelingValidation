# Build & release

Desktop builds are **Nuitka standalone folders** (see [ADR 0001](decisions/0001-native-stack.md)).

## Build

```sh
uv sync --all-groups
uv run --group build python build/nuitka/build.py --clean
```

Output: `build/out/app.dist/` containing `mivt.exe` (Windows) or `mivt` (Linux), plus
`build/out/compilation-report.xml` and `build/out/sbom.cdx.json`. All flags live in `build/nuitka/build.py`
and nowhere else. After compiling, the script:

1. prunes libraries nothing loads (`build/nuitka/prune.py`, see [size](#size));
2. writes `build-info.json` (version, commit, dirty flag, build time) next to the executable;
3. runs the [license gate](#licenses-and-sbom), which writes `licenses/` and fails the build on any
   problem.

| | Windows | Linux |
|---|---|---|
| Compiler | MSVC Build Tools (`--msvc=latest`) | gcc, `patchelf` |
| Build host | Windows 10/11 x64 | Ubuntu 22.04 (oldest supported glibc) |
| Extra runtime libs | none | `libxcb-cursor0`, `libxkbcommon-x11-0`, `libegl1`, `libgl1` |

## Verify: smoke test

Every build must pass its own self-test:

```sh
build/out/app.dist/mivt --smoke-test --out smoke-out
```

It imports and exercises every native component (NumPy, SciPy, SimpleITK, NiBabel, VTK, Qt), renders both
viewports offscreen to PNG, verifies the synthetic demo case in a **spawned worker subprocess** (expecting exactly
the planted defect and the analytic Dice), and writes `smoke.json`. Exit code 0 means pass.

The same executable is also the CLI: `mivt verify …`, `mivt demo-data …` and `mivt selfcheck` run headless and never
load Qt (see `build/nuitka/mivt.py`). Run `mivt selfcheck` on every compiled build. Besides the demo
verification it runs **format checks** (`formats` in its output): a DICOM series written and read back, a DICOM
SEG round trip, pseudonymisation, 2D images, and the demo model through ONNX Runtime. These cover the libraries
that load parts of themselves by name at runtime, which Nuitka cannot see.

!!! tip "Why this matters"
    The first M0 build compiled cleanly but failed at runtime: an over-eager `--nofollow-import-to=*.testing`
    removed `numpy.testing`, which SciPy imports. Only the smoke test caught it. The same happened with DICOM
    (2026-12-24): pydicom picks its pixel decoders by module name, so the build left them out, and every DICOM
    command failed with `No module named 'pydicom.pixels.decoders.gdcm'`. `build.py` now includes all of
    pydicom, and the format checks catch it.

## Clean-system testing

| OS | How |
|---|---|
| Linux | The (disabled) CI job `clean-linux` runs the build in a bare `ubuntu:22.04` container with no Python installed. Locally: the same with Docker. |
| Windows | Locally: run with Python removed from `PATH`. Proper clean test: a fresh Windows VM (Windows Sandbox needs Pro). CI runners have Python installed, so they are not clean. |

## M0 measurements

Windows 11, Python 3.12.16, Nuitka 4.4.4, MSVC 14.5, PySide6 6.12.1, VTK 9.7.3 (2026-12-22).

| Metric | Result |
|---|---|
| Smoke test, minimal env (no Python on `PATH`) | **pass** |
| Distribution size | 646 MB, 537 files (686 MB after M1 added pydantic) |
| Build time | ~20 min cold, ~8 min with warm C cache |
| Start to window (warm) | 0.91 s compiled vs 1.05 s from source |
| Smoke test wall time (warm) | 2.2 s compiled vs 2.7 s from source |
| Subprocess job round-trip | 0.4 s (same as source: the work is in NumPy/ITK) |
| Linux | build and clean-container test defined in CI, **not yet run** (CI is disabled, see below) |

## Size

M4 cut the build from 688 MB to **516 MB**:

- `vtkmodules.all` is excluded: it imported all ~150 VTK Python modules. The build instead asks a real
  import of the viewers which VTK modules get loaded (`vtk_modules()` in `build.py`) and includes those
  21, because `vtkmodules` loads a module's dependencies by name, which Nuitka cannot see.
- `prune.py` then reads the import tables of every binary and deletes the 156 `vtk.libs` DLLs nothing
  loads (125 MB). Windows only; Linux keeps the full folder until it has an ELF equivalent.
- `rich` and `pygments` (optional in pydantic, installed only for dev tools) are excluded.

The remaining large parts: SimpleITK 110 MB (one monolithic `.pyd`), `vtk.libs` ~120 MB, SciPy 50 MB and two
OpenBLAS copies (NumPy and SciPy each ship one, ~20 MB each).

!!! tip "Missing VTK module"
    `ImportError: Failed to load vtkX: No module named vtkmodules.vtkY` in a compiled build means a new
    VTK import is not reached from `mivt_desktop.viewers` or `mivt_desktop.data`. Import it there, or add
    that module to `vtk_modules()`.

The server (`packages/server`) is not part of this build. Run it from source with `uv run mivt-server` on the
processing machine (see [remote processing](usage/remote.md)). Only the client (`mivt_core.remote`, standard
library only) ships in the desktop build.

## Release checks

Run all of these on a clean checkout before handing a build to anyone. None needs CI or a paid service.

```sh
uv run ruff check . && uv run lint-imports
uv run python build/release/trace.py              # tests + docs/reference/trace.md
uv run --group docs zensical build --strict
uv run --group build python build/nuitka/build.py --clean   # includes the license gate
build/out/app.dist/mivt --smoke-test --out smoke-out
build/out/app.dist/mivt selfcheck
build/out/app.dist/mivt --version                  # must not say +dirty
```

### Version

The version lives in one place, `packages/core/src/mivt_core/__init__.py`; both `pyproject.toml` files
must match it (a test checks). The build stamps it into the Windows file properties and `build-info.json`.
`mivt --version`, the About dialog and every result's `provenance.environment.mivt` then show for example
`0.1.0 (50654cec74, built 2026-12-22)`. A source checkout shows `0.1.0 (source)`.

### Licenses and SBOM

`build/release/sbom.py` reads what Nuitka actually bundled (from the compilation report, not the
dependency tree), and checks each component against `build/release/license-policy.toml`:

- permissive licenses (MIT, BSD, Apache-2.0, …) are allowed for any component;
- weak copyleft is allowed only for the components named there: LGPL-3.0 for Qt, PySide6 and Shiboken6, and
  MPL-2.0 for onnxruntime (the Eigen library compiled into it);
- a component without an SPDX expression needs an entry under `[concluded]`, read from its license file;
- every top-level file in `app.dist` must belong to a component, so nothing unaccounted ships.

It writes `build/out/sbom.cdx.json` (CycloneDX 1.6, which also serves as the SOUP list) and
`app.dist/licenses/`: `THIRD_PARTY_NOTICES.md` with the LGPL relinking note, each component's license
files, and a copy of the SBOM. Run it alone with `uv run python build/release/sbom.py`. What each licence asks,
and why mivt can still be sold closed source: [Licences and selling](licensing.md).

!!! warning "Before external distribution"
    The relinking note keeps Qt replaceable (no onefile, no static linking). PySide6's small Python
    start-up modules are compiled into the executable, as `pyside6-deploy` does. Have the LGPL position
    reviewed before shipping outside the company.

### Traceability

Requirements live in `tests/requirements.toml`. Tests name the requirements they verify with
`@pytest.mark.req("MET-2")`; an unknown id fails collection. `build/release/trace.py` runs the suite and
writes the [trace matrix](reference/trace.md), and fails if a requirement has no passing test.

## Guide screenshots and clips

The usage guides are illustrated from the real app on synthetic data, never from real patient data:

```sh
uv run python build/docs/guide_screenshots.py [walkthrough|review|dicom|label|images|all]   # PNG
uv run python build/docs/guide_clips.py [verify|paint|grow|review|images|all]               # animated WebP
```

- Both drive the desktop app through scripted workflows at 1440×900 in the dark theme. Screenshots go to
  `docs/assets/guide/<flow>/`, clips to `docs/assets/guide/clips/`.
- **Nothing is read from the screen.** Qt draws the widgets offscreen, each VTK view is read back from its own
  render buffer, and open dialogs are drawn on top (`capture` in `guide_screenshots.py`). Other windows on the
  desktop can therefore never appear in a capture, even if they cover the app while it runs.
- Clips draw a pointer that glides to what is clicked, a ring for each click, and a caption for each key press.
  They are animated WebP (Pillow, already a dependency): 10 frames per second, 1200 px wide, looping, about
  0.3 to 2 MB each. Every clip has a screenshot next to it in the guide, so each step can still be read and
  searched.

## Rules

- Do not use onefile mode: the LGPL requires Qt to stay replaceable, and onefile starts more slowly.
- Every heavy optional stack (torch, matplotlib, …) is excluded in `NOFOLLOW` unless an ADR says otherwise.
- Do not expect Nuitka to speed up NumPy/ITK/VTK code; profile before optimizing.
- Never edit `app.dist/licenses/` by hand: change the policy or the dependency, then rebuild.
- `--nofollow-import-to=vtkmodules.all`: that module imports all 150 VTK modules. Import the VTK
  modules you need directly.

## CI

CI is **disabled** for now, so it costs no Actions minutes. The workflow lives in
`.github/workflows-disabled/ci.yml`, where GitHub ignores it. To run the same checks locally:

```sh
uv run ruff check . && uv run lint-imports && uv run pytest -q
uv run --group docs zensical build --strict
uv run python -m mivt_desktop --smoke-test --out smoke-out/ui
```

To re-enable it, move the file back to `.github/workflows/`. Before that, either make the repository public
(standard runners are free there) or check the account's included Actions minutes.
