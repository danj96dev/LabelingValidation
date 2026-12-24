# Getting started

## Requirements

- [uv](https://docs.astral.sh/uv/) (it installs the Python version for you)
- Python **3.12**, pinned in `pyproject.toml`
- For builds: MSVC Build Tools on Windows; `gcc` and `patchelf` on Linux

## Setup

```sh
uv sync --all-groups        # creates .venv with Python 3.12 and every dependency group
```

| Group | Contents |
|---|---|
| *(default)* | runtime: `mivt-core`, `mivt-desktop` |
| `dev` | pytest, pytest-qt, ruff, import-linter |
| `build` | Nuitka |
| `docs` | Zensical |

## Everyday commands

```sh
uv run python -m mivt_desktop                 # launch the desktop app
uv run python -m mivt_desktop --smoke-test    # self-test, writes smoke-out/smoke.json
uv run mivt demo-data demo/                   # synthetic case with planted defects
uv run mivt demo-data batch/ --cases 8        # a dataset (add --dicom for DICOM series, --images-only to label)
uv run mivt demo-data images/ --2d            # 2D radiographs and colour photos
uv run mivt verify demo/prediction.nii.gz --reference demo/reference.nii.gz --profile demo/profile.toml
uv run mivt selfcheck                         # verify the demo case in a worker subprocess
MIVT_SERVER_TOKEN=... uv run mivt-server      # remote processing server on 127.0.0.1:8765

uv run pytest                                 # tests
uv run ruff check .                           # lint
uv run lint-imports                           # architecture boundaries

uv run --group docs zensical serve            # docs at http://localhost:8000
```

## Repository layout

```
packages/core/      mivt_core     processing, no Qt (enforced by import-linter)
packages/desktop/   mivt_desktop  PySide6 + VTK application
packages/server/    mivt_server   remote processing server (FastAPI)
tests/                            pytest suites
build/nuitka/                     reproducible build script
build/release/                    license gate, SBOM, requirement trace
build/docs/                       guide screenshots and clips (see Build & release)
docs/                             this site (Zensical)
```
