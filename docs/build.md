# Build & release

Desktop builds are **Nuitka standalone folders** (see [ADR 0001](decisions/0001-native-stack.md)).

## Build

```sh
uv sync --all-groups
uv run --group build python build/nuitka/build.py --clean
```

Output: `build/out/app.dist/` containing `mivt.exe` (Windows) or `mivt` (Linux), plus `compilation-report.xml`.
All flags live in `build/nuitka/build.py` and nowhere else.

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
load Qt (see `build/nuitka/mivt.py`). Run `mivt selfcheck` on every compiled build.

!!! tip "Why this matters"
    The first M0 build compiled cleanly but failed at runtime: an over-eager `--nofollow-import-to=*.testing`
    removed `numpy.testing`, which SciPy imports. Only the smoke test caught it.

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

Largest contributors: VTK DLLs 244 MB (all of `vtk.libs` is bundled, even modules we don't import),
SimpleITK 110 MB (one monolithic `.pyd`), SciPy 50 MB plus two OpenBLAS copies (NumPy and SciPy each ship one, ~20 MB
each). Trimming `vtk.libs` to the modules we use is an M4 task.

## Rules

- Do not use onefile mode: the LGPL requires Qt to stay replaceable, and onefile starts more slowly.
- Every heavy optional stack (torch, matplotlib, …) is excluded in `NOFOLLOW` unless an ADR says otherwise.
- Do not expect Nuitka to speed up NumPy/ITK/VTK code; profile before optimizing.
- License notices ship in `app.dist/licenses/`. An SBOM gate replaces the manual list in M4.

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
