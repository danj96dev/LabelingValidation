# Architecture Review and MVP Plan

Status: accepted as the working plan, revision 2 (2026-12-22)
Scope: native desktop app (PySide6 + VTK, distributed with Nuitka), hybrid local/remote processing, segmentation-verification MVP.

> **Missing context.** The earlier business context, module definitions and quality/regulatory objectives were not in this
> repository when this review was written. The assumptions below (section 9) stand in for them. Replace them with the
> original documents when you have them.

---

!!! note "Scope extended"
    Since [ADR 0003](../decisions/0003-labeling-and-general-images.md) (2026-12-23), the product also covers labeling
    and medical images beyond 3D volumes. This review describes the verification MVP (M0–M5). The
    [labeling plan](labeling-plan.md) continues from here.

## 1. Verdict

The revised architecture is sound. Native Qt + VTK is a better fit than a browser-first stack for volumetric viewing and
3D meshes, and the provider abstraction is the right foundation for later commercial tiers. Before writing code, ten
technical issues need a decision, because each one changes interfaces or the build. They are resolved in section 2.
The most important changes to the original brief:

1. **De-risk packaging first.** A PySide6 + VTK + SciPy app compiled with Nuitka on two operating systems is the riskiest
   part of the plan. It is a week-1 spike, not item 10.
2. **One job contract for both providers.** Jobs are described by *content-addressed file references + versioned
   config*, never by in-memory arrays. That lets local and remote execution share one code path and makes
   reproducibility testable.
3. **Local jobs run in a worker subprocess, not in-process threads.** This gives reliable cancellation, crash isolation
   and no GIL contention with the UI. Viewer-side light work stays in-process.
4. **The CLI comes before the GUI.** `verify` as a command-line tool is the smallest real end-to-end product. It gives
   headless smoke tests for Nuitka builds and batch use for free.
5. **Fewer packages at first.** Start with three distributions in a uv workspace, with import boundaries enforced by tooling,
   instead of eight packages from day one.

---

## 2. Major technical issues and resolutions

### 2.1 Coordinate conventions (highest correctness risk)
NiBabel uses RAS+, while ITK/SimpleITK/DICOM use LPS+. `vtkImageData` only got a direction matrix in VTK 9.1, and many VTK
filters and reslice paths still ignore it. Mixing these silently mirrors anatomy or misaligns overlays.

**Decision**
- A single canonical loader: **SimpleITK** (NIfTI now, DICOM via GDCM later). The internal convention is **LPS physical
  space**, as SimpleITK returns it.
- NiBabel is used only as an *independent cross-check reader* in geometry validation and tests. If the two readers'
  affines disagree, that is itself a reportable finding. NIfTI qform/sform conflicts are a common real defect.
- Display: if the direction matrix is a signed permutation (axis-aligned), permute/flip to canonical orientation with
  no interpolation. Oblique volumes are resampled for display only, with a visible "resampled for display" badge.
  Metrics are never computed on display-resampled data.

### 2.2 Execution model: threads vs processes
Only processes can be killed. Pure-Python stages hold the GIL and stutter the UI. A native crash in a C extension
(VTK, ITK, ORT) inside the UI process takes down the user's session.

**Decision**
- **Light, interactive work** (loading for display, histogram, W/L stats): `QThreadPool` in the UI process.
- **Jobs** (verification, surface extraction, inference, audits): a worker subprocess started with the `spawn` method.
  It reads inputs from disk by reference and writes outputs to a job directory. Cancellation is cooperative first,
  then terminate after a grace period. Nuitka standalone supports `multiprocessing` spawn. This is checked in the M0 spike.
- A `--inline` debug flag runs the same job runner in a thread, for debugging and profiling.

### 2.3 Sync vs async provider API
Mixing asyncio with the Qt event loop (via qasync) adds a dependency and a class of bugs.

**Decision:** the provider API is **synchronous and blocking**, and is always called from a worker thread. Progress is a
pull iterator of events (`events(job_id, since=seq)`). Locally it reads a queue or file; remotely it reads SSE. A
small Qt bridge (`JobWatcher(QObject)`) consumes the iterator in a `QThread` and emits queued signals. The core
packages never import Qt.

### 2.4 Optional heavy AI dependencies in a frozen app
You cannot `pip install torch` into a Nuitka standalone build, and bundling CUDA torch adds 2–4 GB.
Bundling torch is feasible. Whether it belongs in a build variant or in a separate worker is decided by measurement:
see [ADR 0002](../decisions/0002-optional-torch.md).

**Decision**
- Base build: **no torch**. If inference reaches the base build, it uses **ONNX Runtime CPU** (small, MIT).
- Torch ships either as a separate build variant or as the worker pack described below (ADR 0002).
- GPU inference ships as a separate **worker pack**: a separately built executable that speaks the *same job protocol*.
  The simplest form is the FastAPI server itself, bound to `127.0.0.1`. The local provider sees it as another
  capability source. A "GPU pack", a "customer workstation server" and "our cloud" are then the same artifact with
  different deployment config.
- Model weights are content-addressed downloads with a manifest (hash, license, version), never baked into the app binary.

### 2.5 Licensing
- **PySide6 is LGPLv3.** It can be used in proprietary software if Qt stays dynamically linked and replaceable, Qt
  is not modified, and notices plus relinking instructions ship with the app. Nuitka **standalone** keeps Qt as
  separate shared libraries, which satisfies this. **Onefile** makes replacement harder. That is one more reason to stay
  standalone (antivirus false positives on onefile self-extractors are another). Use only LGPL Qt modules. Avoid
  GPL-only Qt add-ons (e.g. Qt Charts/Data Visualization were GPL/commercial in some Qt versions; check each module you
  import).
- Permissive and fine: VTK (BSD), SimpleITK/ITK (Apache-2.0), NiBabel (MIT), pydicom (MIT), trimesh (MIT), NumPy/SciPy
  (BSD), ONNX Runtime (MIT), PyTorch (BSD), Pydantic (MIT), FastAPI (MIT).
- **Avoid**: PyMeshLab (GPL), CGAL Python bindings (GPL/commercial), and PyQt6 unless you buy a commercial license.
- **Model weights are a separate license axis.** Several popular pretrained segmentation models have
  non-commercial weight licenses even when the code is Apache-licensed. Every model goes in the manifest with its license.
- Add a license gate to CI: SBOM (CycloneDX) plus an allow-list check. Nuitka does not hide or change license obligations.

### 2.6 Metric definitions are ambiguous by default
"HD95" alone has at least three common definitions, and empty-mask behavior is undefined in most libraries. For a
verification product, those definitions are part of the requirements.

**Decision:** a written metric specification ([metric specification](../reference/metrics.md)) with per-metric formulas, a fixed rule for empty
prediction/reference masks, the surface definition (boundary voxels on the 6- or 18-neighborhood, distances in mm
using spacing), and float64 throughout. Every metric gets known-answer tests against analytic phantoms (section 6).

### 2.7 VTK inside Qt docks
`QVTKRenderWindowInteractor` works with PySide6 (`vtkmodules.qt.PyQtImpl = "PySide6"`). Re-parenting a render
window, which happens when a dock floats or re-docks, can lose or recreate the OpenGL context on some drivers. Wayland
sessions also have quirks.

**Decision:** viewports live in the central area, in a fixed 2×2 or 1×3 layout, and are never in floating docks. Docks hold
controls, tables and logs. On Linux, default to `QT_QPA_PLATFORM=xcb` and make that configurable. One shared
`vtkImageData` per volume feeds all three slice views (`vtkImageResliceMapper` / `vtkImageSlice`) to avoid copies.

### 2.8 Python version
Python 3.14 is the only interpreter on this machine. Wheel coverage for VTK, SimpleITK, PySide6 and torch, plus
Nuitka support, lags the newest Python.

**Decision:** pin **Python 3.12** via `uv python install 3.12`, and lock all dependencies with `uv.lock`. Move to a newer
Python only after the packaging spike passes on it.

### 2.9 Remote data handling
**Decision (for when the server is built):**
- Content-addressed blobs: `PUT /v1/blobs/{sha256}` (chunked/resumable later). A job references blob hashes, so
  re-runs never re-upload, and the server verifies the hash on receipt.
- Medical images move only as files (NIfTI/DICOM bytes), never as JSON arrays.
- `POST /v1/jobs` requires an `Idempotency-Key`. A duplicate submit returns the existing job. Terminal job states are
  immutable. A retry is a new job with `supersedes: <job_id>`, and is always started by the user.
- **Upload authorization is enforced in the client's provider layer, not the UI.** `RemoteProvider.submit` refuses
  to transfer a blob unless it is given a `TransferAuthorization` from explicit user consent or organization policy. There is
  no automatic fallback between providers in either direction.

### 2.10 Regulatory posture
If verification output influences clinical decisions, the software may be regulated as a medical device (SaMD).

**Decision (assumed, confirm):** the MVP intended use is *engineering/research QA of segmentation outputs, not for
diagnostic use*, stated in the UI, reports and license. Engineering still follows IEC 62304-style practice from day one,
because adding it later is expensive:
- requirements to tests traceability (requirement IDs referenced in test docstrings, with a generated trace matrix),
- a SOUP list generated from the lockfile/SBOM,
- an ISO 14971-style hazard log for wrong-answer risks (orientation flips, wrong label mapping, metric definition
  drift),
- reproducible builds and versioned reports.

---

## 3. Revised structure

One repository, uv workspace, three distributions. Separation is enforced by **import-linter** contracts in CI rather
than by package count. Subpackages can be split into separate distributions later without changing imports.

```
<product>/                         # pick a distinctive name; avoid "MITK" (an existing medical toolkit)
  pyproject.toml                   # uv workspace root, ruff, pytest, import-linter contracts
  packages/
    core/                          # dist: <product>-core   (NO Qt, NO FastAPI)
      src/<product>_core/
        schemas/                   # Pydantic v2, versioned; JSON Schema export
        io/                        # SimpleITK loader, NiBabel cross-check, hashing, DataRef
        geometry/                  # geometry validation
        verification/              # checks, metrics, profiles
        reconstruction/            # marching cubes / surface nets, mesh stats (VTK/trimesh)
        reporting/                 # JSON + HTML reports, provenance
        jobs/                      # operation registry, job runner, worker entrypoint
        providers/                 # Provider protocol, LocalProvider, RemoteProvider (httpx, optional extra)
        cli.py                     # `<product> verify ...`, `<product> worker ...`, `<product> smoke-test`
    desktop/                       # dist: <product>-desktop (PySide6 + VTK)
      src/<product>_desktop/
        app.py  mainwindow.py
        viewers/                   # slice views, 3D view, overlay, crosshair sync
        workspaces/                # datasets, inspection, verification, reports, provider settings
        bridge/                    # JobWatcher (provider events -> Qt signals)
        resources/                 # icons, themes (.qss), licenses
    server/                        # dist: <product>-server (FastAPI) — built in M5
      src/<product>_server/
  tests/
    unit/  known_answer/  integration/  gui/  equivalence/
  data/synthetic/                  # generated phantoms (generator script checked in, outputs gitignored or LFS)
  docs/                            # this file, metrics.md, requirements.md, hazard-log.md, adr/
  build/
    nuitka/                        # build.py (shared flags), per-OS scripts, notices collection
  .github/workflows/               # lint, test, build-windows, build-linux, smoke-test
```

Import contracts:
- `core` may not import `PySide6`, `vtkmodules.qt`, `fastapi`.
- `core.verification` and `core.geometry` may not import `core.providers` (algorithms do not know where they run).
- `desktop` and `server` may import `core`. `desktop` and `server` never import each other.

---

## 4. Processing contract (sketch)

```python
# core/schemas — all models carry schema_version
class DataRef(BaseModel):          # a file identified by content
    sha256: str; size: int; media_type: str   # e.g. "application/x-nifti"
    local_path: str | None = None             # client-side hint only; never trusted remotely

class OperationDescriptor(BaseModel):
    id: str                        # "verification.compare_masks"
    version: str                   # algorithm semver
    title: str
    config_schema: dict            # JSON Schema -> desktop auto-generates a form for unknown remote ops
    inputs: dict[str, InputSpec]
    implementation: str            # identifies the implementation, so local and remote differences are visible

class JobRequest(BaseModel):
    schema_version: Literal["1"]
    operation: str; operation_version: str
    inputs: dict[str, DataRef]
    config: dict                   # validated against config_schema; canonical JSON hashed into provenance

class JobEvent(BaseModel):         # seq, kind (state|progress|log|warning), fraction, message, timestamp

class Provenance(BaseModel):
    provider: str                  # "local" | "remote:<server-id>"
    operation: str; operation_version: str; implementation: str
    input_hashes: dict[str, str]; dataset_version: str | None
    config_hash: str; config: dict
    environment: dict              # app version, OS, CPU/GPU, python, key library versions
    status: str; warnings: list[str]; limitations: list[str]
    started_at: datetime; finished_at: datetime

class ProcessingProvider(Protocol):
    def capabilities(self) -> list[OperationDescriptor]: ...
    def submit(self, req: JobRequest, *, idempotency_key: str,
               transfer: TransferAuthorization | None = None) -> str: ...   # -> job_id
    def status(self, job_id: str) -> JobStatus: ...
    def events(self, job_id: str, since: int = 0) -> Iterator[JobEvent]: ...
    def cancel(self, job_id: str) -> None: ...
    def result(self, job_id: str) -> JobResult: ...       # outputs as DataRefs + structured payload + Provenance
    def logs(self, job_id: str) -> str: ...
```

Job state machine: `queued → running → (succeeded | failed | cancelled)`. Terminal states are final.

---

## 5. MVP verification scope

**Verification profile** (versioned YAML, hashed into provenance): label map (id → name), expected labels,
per-label thresholds, tolerances.

Single-case checks (image + mask):
- geometry: size, spacing, origin and direction match within tolerance; SimpleITK vs NiBabel affine agreement;
  qform/sform consistency
- mask dtype is integer; label values ⊆ label map; expected labels present / unexpected labels absent
- per label: voxel count, physical volume (mL), connected components (fragment warning), bounding box
- volume within configured range per label
- warnings: strong anisotropy, non-axis-aligned direction

Comparison checks (prediction vs reference, per label):
- Dice, Jaccard, volume difference (absolute and relative), HD, HD95, ASSD, surface Dice / NSD at tolerance τ mm
- pass/fail per threshold, with the overall verdict derived only from explicitly configured thresholds

Outputs: `result.json` (schema-versioned, machine-readable) plus `report.html` (self-contained, with provenance block,
input hashes, config, per-label table and slice snapshots rendered offscreen). PDF is deferred; Qt's `QPdfWriter` can
produce it later without WebEngine.

---

## 6. Test strategy

- **Known-answer tests on analytic phantoms**: two spheres of radius r offset by d have a closed-form Dice. Concentric
  spheres r₁, r₂ give HD = |r₁ − r₂|. Cubes give exact volumes. Generated with configurable anisotropic spacing and
  non-identity direction matrices, so the orientation bugs from 2.1 are caught.
- **Property-based tests** (hypothesis): Dice is symmetric and lies in [0, 1], identical masks give Dice 1 and HD 0, and metrics
  are invariant to translating both masks.
- **Orientation tests**: the same phantom saved as RAS and LPS NIfTI must give identical metrics and display.
- **Golden reports**: `result.json` is compared field by field, ignoring timestamps and the environment.
- **GUI**: pytest-qt for the shell, the open-file flow and running and cancelling a job, with offscreen VTK.
- **Equivalence (M5)**: the same `JobRequest` run local and remote gives identical metric payloads (bitwise for
  deterministic CPU ops). Provenance differs only in provider/environment fields.
- **Build smoke test**: `<product> smoke-test` generates a phantom, loads it, renders offscreen, runs verification in
  a worker subprocess, writes a report and exits 0. It runs against the *compiled* binary on clean systems: a fresh
  Windows VM or Windows Sandbox, and a minimal Ubuntu container with Xvfb + Mesa.

---

## 7. Smallest end-to-end plan

Each milestone ends with something runnable. Estimates assume one engineer.

| # | Milestone | Done when | Est. |
|---|-----------|-----------|------|
| **M0** | **Packaging spike** | uv workspace on Python 3.12; a PySide6 window with one VTK slice view and one VTK 3D surface of a synthetic sphere; a `multiprocessing` spawn worker; **Nuitka standalone builds run on a clean Windows and a clean Linux system**; size and startup time recorded. Go/no-go on the stack. | 3–5 d |
| **M1** | **Core + CLI verify** | schemas, SimpleITK loader + NiBabel cross-check, geometry checks, metrics per `metrics.md`, profile file, phantom generator, known-answer + property tests. `verify --image --mask [--reference] --profile` writes `result.json`. | 1.5–2 wk |
| **M2** | **Jobs, provider, report** | operation registry, `LocalProvider` with subprocess worker, events, cancel, logs, provenance; HTML report; the CLI goes through the provider; `smoke-test` command. | 1 wk |
| **M3** | **Desktop vertical slice** | main window with docks and menus; open image + masks; axial/sagittal/coronal views with W/L, slice navigation, label overlay with opacity, synced crosshair; 3D surface view with per-label visibility; run verification with progress/cancel; results table; open report; light/dark theme; local/remote indicator (local only for now). | 2–3 wk |
| **M4** | **Release hardening** | CI builds for Windows and Linux (build Linux on the oldest supported distro baseline), clean-system smoke tests in CI, version metadata, SBOM + license allow-list gate + bundled notices (including LGPL relinking note), trace matrix generated from tests. | 1 wk |
| **M5** | **Minimal remote** *(only after M4 is green)* | FastAPI server reusing `core.jobs`; blob PUT with hash verification; jobs with idempotency keys; SSE events; static bearer-token auth (TLS via reverse proxy); `RemoteProvider`; explicit transfer-consent dialog; equivalence test suite. | 1.5 wk |

**Where the build differs from this plan** (as of M5):

- **CI is disabled** to avoid paid Actions minutes. M4's checks run locally instead (see
  [release checks](../build.md#release-checks)). As a result, **the Linux build has never run**: M0 and M4 are
  done on Windows only.
- **M5 started before M4 was green on Linux.** Windows was green.
- **Consent is stricter than 2.9:** `RemoteProvider.submit` needs a `TransferAuthorization` covering every input
  of every remote job, not only those whose blobs would be uploaded. Hashing can then happen off the UI thread, and
  the rule is easier to state.
- **The server keeps jobs in memory.** A restart forgets them, but uploaded blobs stay. Blob retention is manual.
- **The desktop has no docks:** a fixed layout (queue | four views | inspector) replaced the docks of M3, for
  speed of case stepping. See `DESIGN.md`.

**Explicitly deferred:** DICOM UI (the loader path exists in SimpleITK, but no series browser yet), inference of any kind,
mesh repair/processing beyond extraction and stats, multi-case dataset audit UI (the CLI can loop over cases),
PDF reports, auto provider recommendation, chunked/resumable uploads, multi-tenant hosting, licensing/payments,
onefile packaging, code signing (needed before any external Windows distribution because of SmartScreen, but not for M0–M4).

---

## 8. Commercial boundaries kept open (not built)

- `capabilities()` is the single place an edition or license could later filter or extend operations. Local
  verification stays fully functional in every edition.
- Remote operations are discovered at runtime from `OperationDescriptor.config_schema`, so new hosted models appear
  in the desktop without a client release.
- The server artifact is the same for our hosting, customer on-premises servers and the local GPU worker pack. Only
  deployment config differs.
- Usage metering later attaches to job records, which already exist.

---

## 9. Assumptions to confirm

1. Intended use for MVP: research/engineering QA, not diagnostic. (2.10)
2. PySide6 under LGPL, not a commercial Qt license. (2.5)
3. MVP inputs: NIfTI image + integer label masks. Multi-label in one file (not one file per structure).
4. Target OS baselines: Windows 10/11 x64; Linux x64 with glibc ≥ the oldest supported LTS you choose (proposal: Ubuntu 22.04).
5. Product/package name: placeholder until chosen.
6. Public demos use only synthetic or permissively licensed non-sensitive data.
