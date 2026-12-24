# mivt

A native desktop workstation for **verifying medical image segmentations**: step through cases, check geometry and
labels, compare against a reference (Dice, HD95, NSD, …), and write a self-contained HTML report. It runs fully
offline. Optionally, it can send jobs to a self-hosted mivt server, and only after you agree.

**Labeling:** paint and correct masks in the app: brush, eraser, fill, fill between slices, region growing, 3D brush, threshold painting, clean-up, undo, and version comparison ([Label a dataset](docs/usage/labeling.md)).
**Labeling projects** keep every mask as a version and record review decisions (submit, needs fix, accept); see
[projects and review](docs/usage/projects.md). **DICOM** series open as images, and masks go in and out as DICOM
SEG, RT Structure Sets come in, and projects export pseudonymised series plus SEG for sharing; see
[DICOM](docs/usage/dicom.md). **2D images** (PNG, JPEG, TIFF, X-rays, colour photos) open in one view,
with sizes and distances in pixels when there is no pixel spacing; see [2D images](docs/usage/images-2d.md).
**Objects and tags:** boxes, points, polygons and polylines, case and object tags, verified against reference objects
and exchanged as COCO; see [Boxes, points and tags](docs/usage/objects.md).
**Pre-labels:** a segmentation model exported to ONNX runs on this computer and saves its result as each case's
first version, to correct; see [Pre-label with a model](docs/usage/prelabel.md).
**In development:** multi-user work and server-side models. See the [labeling plan](docs/architecture/labeling-plan.md).

> Research and engineering QA only. **Not for diagnostic use.** `mivt` is a working name.

```sh
uv sync
uv run mivt demo-data --cases 8 demo/mivt-demo      # synthetic cases with planted defects
uv run mivt demo-data --2d demo/mivt-2d             # synthetic radiographs and photos
uv run python -m mivt_desktop demo/mivt-demo        # open them in the desktop app
uv run mivt verify demo/mivt-demo/case_002/prediction.nii.gz \
    --reference demo/mivt-demo/case_002/reference.nii.gz \
    --profile demo/mivt-demo/profile.toml --report report.html     # verdict FAIL, exit 1
```

Stack: Python 3.12, PySide6 + VTK (desktop), SimpleITK/NumPy/SciPy (core), FastAPI (server), Nuitka standalone
builds. Docs: `uv run --group docs zensical serve`, or read `docs/` directly, starting with
[docs/index.md](docs/index.md). For how the app is used day to day, see
[the walkthrough](docs/usage/walkthrough.md); for labeling a real scan, the
[chest CT example](docs/usage/chest-ct.md).

| Package | Role |
|---|---|
| `packages/core` (`mivt_core`) | verification engine, jobs, providers, CLI. No Qt. |
| `packages/desktop` (`mivt_desktop`) | the workstation |
| `packages/server` (`mivt_server`) | remote processing server |
