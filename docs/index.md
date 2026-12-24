# mivt

A native desktop workstation for **labeling medical images and verifying the labels**. Verification is built;
labeling is in development (see [status](#status)). It runs fully offline and can optionally send jobs to a
self-hosted or commercial processing server.

!!! note "Placeholder name"
    `mivt` (medical imaging verification toolkit) is a working name. Renaming means changing the package
    names under `packages/` and `build/nuitka/build.py`.

!!! warning "Intended use"
    Research and engineering: labeling training and test data, and quality checks of segmentations.
    **Not for diagnostic use.**

## Status

| Milestone | Scope | State |
|---|---|---|
| M0 | Packaging spike: PySide6 + VTK + Nuitka on Windows and Linux | Windows passed; Linux not yet tested (CI disabled) |
| M1 | Core verification engine and `mivt verify` CLI | done: [usage](usage/verify.md), [metric spec](reference/metrics.md) |
| M2 | Job runner, local provider, HTML reports | done: [jobs](reference/jobs.md), [report](usage/verify.md#html-report) |
| M3 | Desktop vertical slice | done: [desktop app](usage/desktop.md) |
| M4 | Release hardening: version, SBOM + license gate, notices, traceability | done on Windows: [release checks](build.md#release-checks), [trace matrix](reference/trace.md); Linux build not yet run |
| M5 | Minimal remote backend (FastAPI) | done: [remote processing](usage/remote.md) |

Labeling for medical images in general is milestones L0–L9; see the [labeling plan](architecture/labeling-plan.md)
and [ADR 0003](decisions/0003-labeling-and-general-images.md).

| Milestone | Scope | State |
|---|---|---|
| L0 | Plan and design direction | done: [plan](architecture/labeling-plan.md#design) |
| L1 | Projects, versions, review states | done: [projects and review](usage/projects.md), [format](reference/project-format.md) |
| L2 | Mask editing (3D) | done: [Label a dataset](usage/labeling.md) |
| L3 | Productive mask tools | done: [Label faster](usage/labeling.md#5-label-faster), [compare versions](usage/labeling.md#8-compare-versions) |
| L4 | General 2D images | done: [2D images](usage/images-2d.md): PNG, JPEG, TIFF, BMP and single DICOM images, colour, results in pixels without a pixel spacing |
| L5 | DICOM | done: [DICOM](usage/dicom.md): series (and choosing one), SEG export and import, RTSTRUCT import, pseudonymised export |
| L6 | Objects and tags | done: [Boxes, points and tags](usage/objects.md): boxes, points, polygons, polylines, tags, their verification, COCO and CSV |
| L7 | Assisted labeling | done: [Pre-label with a model](usage/prelabel.md): ONNX models on this computer, pre-labels as versions to correct, how much correction they needed |

Masks are painted in the app's Label mode and saved as versions: brush, eraser, fill, fill between slices,
region growing, a 3D brush, threshold painting and label clean-up, with undo. Two versions of a case can be
compared. 2D images (radiographs, photos) open, verify and label in one large view, in pixels when they have no
pixel spacing. Boxes, points, polygons, polylines and tags are drawn in the same mode, verified against reference
objects and exchanged as COCO. A segmentation model (ONNX) can pre-label a batch, so annotators correct instead
of starting from nothing.

## Where to read next

- [Getting started](getting-started.md): set up, run, test.
- [A review session, step by step](usage/walkthrough.md): how the app is used in practice, with screenshots.
- [Label a dataset](usage/labeling.md): the tools of Label mode, step by step.
- [Worked example: a chest CT](usage/chest-ct.md): lungs, airway and a landmark on a real public scan.
- [Boxes, points and tags](usage/objects.md): object annotations, their verification, COCO.
- [Labeling projects and review](usage/projects.md): versions, submit / needs fix / accept, CSV export.
- [DICOM](usage/dicom.md): DICOM series as images, DICOM SEG export and import.
- [Verify a segmentation](usage/verify.md): the CLI, with a runnable demo.
- [Review cases in the desktop app](usage/desktop.md): the workstation and its shortcuts.
- [Remote processing](usage/remote.md): run a server, connect to it, and what is sent.
- [Architecture overview](architecture/overview.md): the one-page picture.
- [Build & release](build.md): Nuitka builds, smoke tests and release checks.
