# Architecture overview

The full reasoning is in the [architecture review](review.md). This page is the short version.

```mermaid
flowchart LR
  subgraph Desktop["mivt_desktop (PySide6 + VTK)"]
    UI[Window & viewports<br/>Review and Label mode] --> Bridge[VerifyService<br/>job events → Qt signals]
    UI --> Edit[EditSession<br/>undo · recovery file]
  end
  Edit --> Ops[mivt_core.labelops<br/>brush · fill · grow · interpolate]
  UI --> Proj[mivt_core.project<br/>versions · reviews]
  Bridge --> P{{ProcessingProvider}}
  P --> L[LocalProvider<br/>worker subprocess]
  P -. explicit consent .-> R[RemoteProvider<br/>HTTPS]
  R --> S[mivt_server<br/>FastAPI]
  L --> Core[mivt_core<br/>io · verification · reporting]
  S --> Core
```

## Rules

1. **`mivt_core` never imports Qt or FastAPI**, the algorithms (`verify`, `metrics`, `geometry`, `io`,
   `labelops`) never import `jobs`, `providers` or `remote`, and `mivt_desktop` and `mivt_server` never import
   each other.
   `lint-imports` enforces all three.
2. **Jobs reference files, never in-memory arrays**: a path plus an optional SHA-256, which the runner checks before
   it starts. Local and remote execution use one [contract](../reference/jobs.md), and that is what makes runs
   reproducible.
3. **Jobs run in a subprocess** (`spawn`). The UI thread only renders and handles input.
4. **No automatic upload and no automatic fallback** between local and remote. `RemoteProvider` refuses to send a
   file without a `TransferAuthorization` for it.
5. **Every result carries provenance**: provider, algorithm version, input hashes, config hash and environment.
6. **One loader (SimpleITK), one internal convention (LPS).** NiBabel is used only as a cross-check. A 2D
   image is a volume of one slice (`io.as_volume`), so 2D and 3D share the same code.
7. **Edits are interactive, algorithms are pure.** A brush stroke changes a NumPy label array in place on the UI
   thread. The operations themselves are pure functions in `labelops` that return what they changed, for undo.
8. **Projects are plain files that are never overwritten.** Each save is a new version file, and decisions
   append to a log ([project format](../reference/project-format.md)). The source data folder is never written
   to.

## Packages

| Package | Depends on | Role |
|---|---|---|
| `mivt_core` | NumPy, SciPy, SimpleITK, NiBabel, pydicom, highdicom | algorithms, schemas, projects, jobs, providers, CLI |
| `mivt_desktop` | `mivt_core`, PySide6-Essentials, VTK | GUI and rendering |
| `mivt_server` | `mivt_core`, FastAPI, uvicorn | [remote execution](../usage/remote.md) |

## Modules

| Module | Role |
|---|---|
| `mivt_core.io` | reading any input (files, DICOM folders), hashing, grids, `ImageInfo` (2D/3D, colour, units) |
| `mivt_core.dataset` | finding cases in a folder: case folders, flat folders of 2D images |
| `mivt_core.dicom` | DICOM series, single DICOM images, DICOM SEG export and import, RTSTRUCT import, pseudonymisation |
| `mivt_core.geometry`, `metrics`, `verify` | grid checks, the [metrics](../reference/metrics.md), one-case verification |
| `mivt_core.report` | the self-contained HTML report |
| `mivt_core.labelops` | editing operations: brush, fill, grow, interpolation, island removal, relabel |
| `mivt_core.project` | projects: label schema, tags, versions, review decisions, CSV export |
| `mivt_core.objects` | boxes, points, polygons, polylines and tags: the file format, IoU and matching |
| `mivt_core.coco` | COCO export and import, the objects CSV |
| `mivt_core.jobs`, `providers`, `remote`, `worker` | the job contract, local worker and remote server client |
| `mivt_core.phantoms` | synthetic data with known answers (tests, demos, docs) |
| `mivt_desktop.data` | cases loaded for display: LPS volumes, overlays, units |
| `mivt_desktop.editing` | the edit session: undo/redo, recovery file |
| `mivt_desktop.main_window`, `viewers`, `panels`, `label_ui`, `review_ui` | the window, the VTK views and the side panels |
| `mivt_desktop.objects_ui` | drawing and editing objects, the OBJECTS and TAGS panel |
| `mivt_desktop.dicom_ui` | choosing a series, exporting a project as DICOM |
