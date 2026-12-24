# Labeling plan

**Status:** accepted 2026-12-23 ([ADR 0003](../decisions/0003-labeling-and-general-images.md)). This page is the
working plan for turning mivt from a verification tool into a **labeling and verification** tool for medical images in
general. It spans many sessions: update the [status table](#status) at the end of each one.

## Why

Teams that need verification usually also need labels. Most of them first have to create or fix training data, and
"we only check labels" is a hard sell to a team that has none yet. What mivt can offer that plain labeling tools
can't: every label is verifiable against explicit rules, every edit is traceable, and label quality is measured with
the same metrics used to judge models.

**The loop the product is built around:**

```mermaid
flowchart LR
  I[Images] --> P[Pre-label<br/>model or import]
  I --> D[Draw from scratch]
  P --> E[Correct]
  D --> E
  E --> V[Verify<br/>profile rules]
  V -- findings --> E
  V --> R[Review decision<br/>accept / needs fix]
  R -- needs fix --> E
  R --> X[Export<br/>versioned, with provenance]
```

## Scope

### In scope

| Area | What |
|---|---|
| Image kinds | 3D volumes (CT, MRI, PET), 2D greyscale (X-ray, ultrasound frames, mammography), 2D colour (dermatology, fundus, endoscopy frames), multi-frame 2D as a stack (cine, video, later) |
| Formats in | NIfTI, NRRD, MHA, DICOM (single files and series), PNG, JPEG, TIFF |
| Formats out | NIfTI and NRRD masks, DICOM SEG, PNG masks (2D), COCO JSON (2D boxes and polygons), CSV (tags, review state) |
| Annotation types | label masks (primary), bounding boxes, points/landmarks, polygons and polylines, classification tags per case or per object |
| Mask tools | brush, eraser, fill, polygon fill, threshold-limited brush, region growing, interpolation between slices, island removal, relabel/merge, undo/redo |
| Assistance | model pre-labels as a job (local or on a server), then interactive click-to-segment (separate decision, see [ADR 0002](../decisions/0002-optional-torch.md)) |
| Workflow | review states, comments, versions with author and history, inter-annotator agreement, later assignment and consensus through the server |
| Verification | everything that exists today, extended to 2D, colour images and non-mask annotations |

### Out of scope (until decided otherwise)

- **Whole-slide pathology** (gigapixel, pyramidal, tiled). It needs a tiled viewer and a different annotation scale.
  It is a separate track ([L9](#milestones)), evaluated after the rest.
- **Diagnosis or clinical decisions.** The tool stays research and engineering only: it labels training and test data
  and checks segmentation quality.
- **Training models.** mivt runs models (pre-labels) but does not train them.
- **Hosted multi-tenant SaaS.** The server stays self-hostable, one organization per server.

## Architecture

The existing rules stay: no Qt in `mivt_core`, algorithms don't know where they run, no silent upload, provenance on
everything. Labeling adds the following.

### 1. Image model: from "3D scalar volume" to a general image

`mivt_core.io` loads everything into one `ImageInfo` description:

| Field | Values |
|---|---|
| `dims` | 2 or 3 (a 2D image is handled internally as a one-slice volume, so metrics and tools share code) |
| `components` | 1 (greyscale) or 3/4 (RGB/RGBA, display only; masks are always scalar) |
| `frames` | 1, or N for multi-frame 2D (cine, video), treated like slices |
| `spacing_known` | false for PNG/JPEG and many photos: distances are then reported **in pixels, never in mm**, and the report says so |
| `orientation` | LPS for medical formats; "image" (row/column) for photos |

The desktop picks a layout from this: four views for 3D, one large view (with a thumbnail strip for frames) for 2D.

### 2. Project and annotation store

A **project** is a folder the app owns next to the data. It never modifies source files:

```
my-project/
  mivt-project.toml          # label schema, annotation types, profile, image sources (paths or globs)
  annotations/
    <case-id>/
      history.jsonl          # one line per version: id, parent, author, time, tool, sha256, note
      v0003.seg.nii.gz       # mask versions (or .seg.png for 2D)
      v0003.objects.json     # boxes, points, polygons, tags (in image or LPS coordinates)
  reviews.jsonl              # review decisions and comments, append-only
```

- The **label schema** (id, name, colour, allowed annotation types, required yes/no) replaces the profile's label
  map. Profiles keep the thresholds.
- **Saving creates a new version.** Nothing is overwritten, every version records who made it, when, with which tools
  and from which parent, and any two versions can be compared with the verification metrics. That comparison is
  the change review, and between two annotators it is inter-annotator agreement.
- Append-only logs and plain files keep the store diffable, offline and friendly to version control. A server-backed
  store (L8) implements the same interface.
- Existing verification datasets (`image` + `prediction` + `reference` per folder) open as before. A prediction can be
  promoted to the starting version of an annotation.

### 3. Editing

- **Interactive state lives in the desktop process.** A stroke changes a NumPy label array in place and marks only the
  touched region of the VTK image as modified. A 512×512×400 volume has to edit without visible lag.
- **Undo** records the bounding box of each operation together with the old values, so memory stays proportional to the
  edit, not to the volume.
- **Algorithms are pure functions in `mivt_core.labelops`** (interpolation, region growing, island removal,
  relabelling), testable and usable from the CLI and the server. Heavy ones run as jobs. A new import contract keeps
  `labelops` free of Qt and of jobs.
- **Rules:** editing applies only to the active label. Overwriting other labels is optional and off by default. Labels can be
  locked.

### 4. Assistance

- **Pre-labels** are an operation (`segmentation.predict`) behind the existing `ProcessingProvider`: local ONNX, or a
  GPU server. The model id and version go into the version history. Consent rules for remote are unchanged.
- **Interactive tools** (click-to-segment) need low latency, so they run locally. They depend on deciding ADR 0002
  (torch packaging), possibly with ONNX Runtime as a smaller first step.

### 5. Desktop

- The workspace gains a **Label** mode next to **Review**. Both use the same layout, queue and views. Label mode adds
  the tool palette, the active label and tool options, and the history. Design options come from Impeccable (see
  [design](#design)).
- The queue shows a **review state** per case (unlabeled, in progress, submitted, needs fix, accepted) next to the
  verdict.
- **Keyboard-first** stays the rule: tools, brush size, active label, undo, save and next case all have keys.

### 6. Formats and libraries

| Need | Library | License |
|---|---|---|
| DICOM read/write | pydicom | MIT |
| DICOM SEG | highdicom | MIT |
| Image files (PNG/JPEG/TIFF/BMP) | SimpleITK (already bundled); Pillow was not needed | Apache-2.0 |
| Slice interpolation, region growing | own shape-based interpolation (SciPy distance transforms); SimpleITK `ConnectedComponent` | BSD / Apache-2.0 |
| Model inference (later) | ONNX Runtime, or torch per ADR 0002 | MIT / BSD |
| Pathology (L9, if ever) | tiffslide or OpenSlide | BSD / LGPL-2.1 |

Every new dependency goes through the [license gate](../build.md#licenses-and-sbom).

## Milestones

Each milestone ends with something usable, tests that map to new requirement ids in `tests/requirements.toml`, docs,
and an updated walkthrough.

| # | Milestone | Delivers |
|---|---|---|
| L0 | Plan and design direction | this page, ADR 0003, PRODUCT.md, Impeccable design options for the Label workspace |
| L1 | Projects, versions, review states | project file and label schema; annotation store with versions and history; review decisions and comments; review state in the queue; CSV export |
| L2 | Mask editing (3D) | Label mode; brush, eraser, fill; active label, locking, overwrite rule; undo/redo; save as version; re-verify after edit |
| L3 | Productive mask tools | interpolation between slices, threshold-limited brush, region growing, island removal, relabel and merge, 3D brush; version comparison view |
| L4 | General 2D images | `ImageInfo`; single-view layout; colour display; PNG/JPEG/TIFF and 2D DICOM; pixel units without spacing; 2D metrics and reports |
| L5 | DICOM | series browser, DICOM SEG export and import, RTSTRUCT import, pseudonymised exports |
| L6 | Object annotations | boxes, points, polygons and polylines, tags; COCO and CSV export; verification for them (IoU, landmark distance, tag agreement) |
| L7 | Assisted labeling | pre-label job (ONNX locally or a server model); accept and correct flow; decide ADR 0002; click-to-segment |
| L8 | Team workflow | server-backed project store, assignment, consensus, inter-annotator agreement reports, per-user tokens |
| L9 | Pathology and video (evaluate) | spike: tiled whole-slide viewer and frame-based video labeling; go or no-go |

L1 to L3 make mivt a credible tool for correcting and labeling volumes. L4 and L6 broaden it to medical images in
general. L7 and L8 are what larger teams pay for.

## Design

The current design system ("Graphite console", `DESIGN.md` at the repository root) stays. Labeling adds new surfaces: the tool palette and tool options, the active label, the history and versions,
review decisions, and the 2D single-view layout. Options are generated with the Impeccable skill and recorded under
`.impeccable/`. The chosen direction gets added to DESIGN.md.

**Chosen 2026-12-23: "Tool rail and inspector".** Three layouts were compared on an Impeccable decision page: a work strip
under the views, a label column on the left, and a tool rail with a right inspector. The user chose the tool rail:
case queue, a 40 px tool rail, the views, then an inspector with Labels, Tool options, Review and History. Review mode
hides the rail and the tool options; nothing else moves. The brief, with the discovery answers, states and open
decisions, is in `.impeccable/surfaces/label-mode.md`, and the chosen sketch is next to it
(`label-mode.sketch.html`, open it in a browser).

### Decisions made in L1

- **Comments are a flat list per case**, in `reviews.jsonl` next to the decisions. The panel shows the newest
  note. A full timeline of a case (all notes and versions) was left out of L3 (see its decisions) until a need shows.
- **Submitting does not lock a case.** Saving a new version after a submit or an accept makes the case *in
  progress* again, so whatever is reviewed is always the latest version.
- **Reviewers do not paint in Review mode.** To change a mask, switch to Label mode (L2). Who may do what beyond
  self-review (roles, assignment) is L8.
- **Review state is derived, never stored.** It is computed from the version history and the review log.
- **The submitted mark is a filled disc, not ◆**, because a solid diamond already means "fail" in the verdict
  column.
- **Case discovery moved to `mivt_core.dataset`**, so the CLI and projects share it with the desktop. A project
  case may have only an image; it is then unlabeled.

### Decisions made in L2 (2026-12-23)

- **Labeling needs a project.** Label mode is off for a plain dataset, because saving creates versions. *File ▸
  New project from this dataset* is one step.
- **Edits happen on the display copy and are saved on the source grid.** The app shows every image turned to LPS.
  Saving turns the mask back and copies the source geometry exactly (tested for LPS, RAS and oblique images).
- **The brush is 2D, in the view you drag in.** The 3D brush moves to L3 with the other productive tools. Fill is
  2D as well (4-connected, so it does not leak through an outline drawn diagonally).
- **Undo is per case visit.** Moving to another case ends the undo history; saving does not.
- **Recovery stores the edited box only.** The file is `annotations/<case>/recovery.npz`. It does not depend on
  the undo history, which is trimmed past 512 MB.
- **Keys depend on the mode.** In Label mode **1–9** pick labels and **[ ]** size the brush; in Review mode they
  keep their meaning (overlay mode, opacity). **L** switches modes. **B**, **E** or **F** pressed in Review mode
  switch to Label mode with that tool.
- **Only built tools are on the rail.** The sketch showed threshold, grow, interpolate, box and point. Their
  buttons arrive with them (L3, L6) instead of sitting there disabled.
- **Label colours stay the palette's.** `labels.<n>.color` in the project file is stored but not used yet: the
  palette is chosen to stay apart for colour-blind users, and a custom colour can break that. To be decided with
  L3.
- **Group folding is not built.** Labels are sorted by group and the group name shows on each row; search (**/**)
  covers long lists. Folding groups waits until a customer needs 100+ labels.

### Decisions made in L3 (2026-12-23)

- **Interpolation is our own shape-based interpolation**, not SimpleITK's `MorphologicalContourInterpolator`,
  which the bundled SimpleITK build does not include. The signed distance maps of the two painted slices around
  each gap are blended linearly. It is simple, deterministic and fast (under 0.1 s for a 512×512 gap).
- **Only slices where the label is absent are filled.** A slice with any voxel of the label counts as
  painted, so a label that already covers every slice (a whole organ) gets nothing. That is the right rule
  for drawing a new structure; correcting part of a big one is done with the brush or Grow.
- **Interpolation follows the view last worked in** (the active view), not a separate axis setting.
- **Threshold is an option, not a tool.** *Only intensities in range* limits the brush, eraser and fill; a
  separate threshold tool would duplicate the brush. Grow has its own tolerance around the clicked intensity,
  as a share of the display window, so it suits any modality without typing numbers.
- **Grow uses face connectivity** (6 in 3D, 4 in 2D) to limit leaks, a 3×3×3 mean as the seed intensity, and
  refuses a region larger than half the image. It runs on the UI thread with a wait cursor: 3D growth of 18
  million voxels takes about 0.7 s (SimpleITK `ConnectedComponent`; a seeded flood fill took 3.3 s).
- **Island removal counts 26-connected pieces**, as verification counts components, so the two agree.
- **Label clean-up lives in the label list's right-click menu and the Label menu**, not on the rail: keep the
  largest piece, remove pieces below a size in mL, merge into another label, clear. Each is one undo step.
- **The 3D brush is a ball of the ring's radius in mm**, toggled with **D** (shared with Grow in 3D).
- **Version comparison reuses the agreement overlay.** The older version becomes the reference while
  comparing, so added voxels show as *extra* (amber) and removed ones as *missed* (red), with the overview
  strips. A CHANGES table gives per-label volume before and after, and Dice. `mivt project compare` prints the
  same. The case is restored when comparing stops (Esc, another case, Label mode).
- **No notes-and-versions timeline yet.** History plus the newest note were enough for comparing; a full
  timeline waits for a need.
- **Label colours: still the palette.** No customer has asked for custom colours, and the palette keeps labels
  apart for colour-blind users. `labels.<n>.color` stays stored and unused.
- **The edit state moved to the right of the status bar**, as a permanent widget: temporary messages hid it.

### Decisions made in L4 (2026-12-24)

- **A 2D image is a one-slice volume everywhere** (`io.as_volume`), as planned. Metrics, tools, overlays and
  versions share the 3D code. `ImageInfo` (`dims`, `components`, `spacing_known`, `invert`) carries what the grid
  does not say.
- **Metric spec version 2 (MET-2D).** A one-slice volume takes its boundary in the plane. Otherwise every pixel
  touched "outside" above and below, and surface metrics were wrong for 2D. 3D results do not change.
- **Pixel units are explicit fields, not relabelled mm.** Without a spacing, distances go in `hd_px`,
  `hd95_px` and `assd_px`, and the `*_mm` fields are `null`. Result schema version 2 adds `space`
  (`dims`, `spacing_known`). Profiles get `*_max_px` limits and `nsd_tolerance_px`. A limit in the unit that does
  not apply is skipped with an info finding, so one profile can serve a mixed dataset. Version 1 results still load.
- **Which files have a spacing:** NIfTI, NRRD, MHA and DICOM images with Pixel Spacing (else Imager Pixel Spacing)
  do. PNG, JPEG and BMP do not. TIFF counts as having none: its resolution tags are DPI for printing, not
  anatomy.
- **Flat folders of images are datasets.** 2D data usually comes as `images/` plus `masks/`, so a folder of
  images with `masks/` and `reference/` subfolders gives one case per image, named by the file name. Folder-per-case
  layouts keep working with `image.png` and so on.
- **0/255 masks are read as label 1**, with an info finding and a note in the status bar. They are the most
  common 2D mask format, and treating 255 as a label value would hide them (values over 199 are reserved for
  overlays). Colour masks are refused with a clear message rather than guessed at.
- **Colour is display only.** Tools and intensity ranges use BT.601 brightness, and masks stay scalar. Window and
  level apply to colour as contrast and brightness. The window resets when switching between colour and greyscale.
- **2D masks are saved as PNG** (`.seg.png`), so they open in any image tool. TIFF and BMP masks are converted on
  import. A single DICOM image is a one-slice series, so its masks stay NIfTI on the series grid, as for DICOM SEG.
- **One large view, no orientation letters, no 3D view** for 2D. 3D-only tools (3D brush, grow in 3D, fill between
  slices) are hidden or disabled.
- **Not done in L4:** multi-frame images (cine, video) with a frame strip, and TIFF resolution as spacing. Both
  wait for a customer dataset. Whole-slide pathology stays in L9.

### L6 design (2026-12-24)

Written before building, so the work can span sessions. Changes found while building are noted under the
decisions afterwards.

**Model** (`mivt_core.objects`). An object has an `id`, a `kind` (`box`, `point`, `polygon`, `polyline`), a
`label` from the schema, its `points` in LPS mm, an optional plane `axis` and `tags`.

- **Coordinates are physical (LPS mm), like finding locations.** They do not depend on how the image is stored,
  and the desktop shows everything in LPS. For a 2D image without spacing, mm are pixels, so a PNG's objects are
  in pixel coordinates.
- **Box:** two opposite corners, axis-aligned. A box drawn in a slice view is flat in that view's axis
  (`axis` set). For IoU it is one voxel thick, so 2D and 3D boxes use the same code.
- **Point:** one position, a landmark.
- **Polygon and polyline:** vertices in one slice plane (`axis` and the slice position shared by every vertex).
  A polygon is closed.
- **Tags** are defined in the project: `[tags.<name>] values = [...]`, with `scope = "case"` or `"object"`. A
  case's tags and every object's tags are stored with the version.

**Store.** A version may carry an object file next to its mask: `v0003.objects.json`, with `{schema_version,
objects, tags}`. `Version.objects` names it. Saving from the app writes both. A version that only changes
objects copies the mask unchanged. Importing objects for a case with no mask writes an empty mask on the image
grid, so every version still has a mask.

**Verification.** A case may hold `prediction.objects.json` and `reference.objects.json` (mivt format). In a
project, compare two versions. Per label and kind:

| Kind | Matching | Reported |
|---|---|---|
| box, polygon | greedy, highest IoU first, IoU ≥ `objects.match_iou` (default 0.5); polygon IoU by rasterising in its plane | predicted, reference, matched, precision, recall, mean IoU |
| point | greedy, nearest first, within `objects.point_tolerance_mm` (or `_px`) | the same, plus mean and max distance |
| polyline | not matched in L6: counts only | predicted and reference counts |
| tags | case tags: equal or not; object tags: compared on matched objects | agreement |

Each unmatched reference object is an `objects.missed` error and each unmatched prediction an `objects.extra`
error, with its location for the jump. Profile limits: `objects.precision_min`, `objects.recall_min`,
`objects.iou_min`. Tag disagreement is a `tags.mismatch` error. Result schema 3 adds `objects` and `tags`.

**Exchange.**

- **COCO** (2D images only): export boxes (`bbox`), polygons (`segmentation`) and points (`keypoints`, one per
  annotation), with label schema → categories and pixel coordinates (COCO's top-left pixel corner is 0,0). Import
  maps `file_name` to cases and category names to labels (new names are added to the schema). Each case gets one
  version, made with `import:coco`. RLE masks are skipped with a warning.
- **CSV:** one row per object (case, version, id, kind, label, bounding box, points as JSON, tags). The review
  CSV gains one column per case tag.

**Desktop.** Object tools join the rail in their own group, below the mask tools: Box (X), Point (.),
Polygon (P) and Polyline (Shift+P), as in the design brief. The pointer tool selects an object: drag it to move
it, drag a handle to reshape it, Delete removes it, and a number key while it is selected changes its label. An
OBJECTS list in the Label panel lists the case's objects (click to jump), and a TAGS section holds the case tags
and the selected object's tags. Object edits share the undo history with mask edits and are saved in the same
version. Review mode shows the objects read-only. Version comparison counts added, removed and changed objects.

### Decisions made while building L6 (2026-12-24)

- **Box edges are pixel edges.** A box covers every pixel from the one pressed to the one released, inclusive, so
  a one-click box is one pixel and COCO `bbox` widths are whole pixels. Points snap to pixel centres, polygon
  vertices do not.
- **Missed and extra severity.** Without `precision_min` / `recall_min` every object must match, so each missed or
  extra object is an error. Setting the limit makes single misses warnings and the limit decides the verdict.
- **A flat box is one voxel thick** for IoU, so boxes drawn in a slice of a volume compare sensibly.
- **Greedy matching**, best score first, as in common detection benchmarks; documented as not optimal for crowded
  objects.
- **One undo history.** Object changes are history entries next to mask changes (`ObjChange`); saving an
  objects-only change makes a version that shares the parent's mask bytes.
- **COCO import appends** to a case's latest objects instead of replacing them, so importing a second file (other
  categories) does not drop the first.
- **Objects in the demo.** The 2D demo has a box around each heart and lesion and a landmark per lung, with
  disagreements on three cases, so object verification shows up without setup. `import_predictions` brings
  prediction objects into a project.
- **Version comparison** shows object counts (`objects 3 → 4`), not a per-object diff.
- **File format:** one object per line, so diffs of a version's objects stay readable.

**Not in L6:** 3D boxes drawn across views, polygon fill into the mask (the mask's fill tool covers closed
outlines), polyline metrics, COCO RLE and keypoint skeletons.

### Lessons from a real chest CT (2026-12-24)

The [worked example](../usage/chest-ct.md) runs the tools on a public NLST screening CT instead of synthetic
data. It brought out three things, fixed the same day:

- **CT windows.** The default window spans the whole intensity range, which makes lungs unreadable.
  *View ▸ CT window* (Shift+W, or a click on the W/L readout) offers lung, soft tissue, bone and brain, for
  images in Hounsfield units (air at about −1000). Requirement UI-4.
- **Fill holes.** Grow leaves vessels out of a lung. *Fill holes* (Shift+H) adds what a label encloses in each
  slice of the active view, following the paint rule. Slice by slice, because in 3D vessels connect to the
  hilum and enclose nothing. Requirement EDT-16.
- **Volume formatting.** Organ volumes above 1000 mL were cut off in the inspector's fixed-width column.
  Sizes now drop decimals as they grow (0.52, 26.9, 1454 mL).

The recipe that works on real anatomy, documented in the guide: label the barrier first (the airway), then grow
what shares its intensity (the lungs); the paint rule stops growth at the barrier.

### L5 completion design (2026-12-24)

The rest of L5, after the chest CT example. Lean: what a team needs to bring DICOM data in and take labels out.

**Choosing a series.** A case folder with several series (two reconstruction kernels, a scout) opens the largest,
as now. *Case ▸ Choose series…* lists the series (modality, description, series number, images) and switches. In
a project the choice is stored in `mivt-project.toml` (`[series] <case> = "<series UID>"`) and refused once the
case has versions, because the masks are on the old series' grid. Without a project the choice lasts for the
session. `mivt project series FOLDER CASE [UID]` lists or sets it. The choice travels as a typed `series_uid` with
the image (case, job input, result input), never encoded in a path, and the result records it.

**RTSTRUCT import.** RT Structure Sets are planar contours in patient coordinates. Each contour is filled in its
slice of the referenced series (even-odd, so a contour inside another one is a hole), and each ROI becomes a
label: matched by name to the schema, new names added. `mivt dicom import-rtstruct` writes a NIfTI mask;
`mivt project import-rtstruct` and the desktop add it as a version (tool `dicom-rtstruct`). Contours on slices
the series does not have, or of other series, are refused with a message. No RTSTRUCT export: SEG is the
export format.

**Pseudonymised export.** `mivt project export-dicom OUT --pseudonymise` writes, per case, the series and the
latest mask as SEG with patient identifiers removed or replaced: names and IDs become the case id, dates
shift by a fixed number of days per project, UIDs are replaced consistently (so the SEG still references its
series), private tags and free-text fields that may hold names are dropped. A key file mapping case ids to the
original patient IDs is written only on request, outside `OUT`. Pixel data is not inspected: burned-in text is
the user's responsibility, and the docs say so. Without `--pseudonymise` the export keeps the source
attributes, as SEG export does now.

### Decisions made while finishing L5 (2026-12-24)

- **dicognito for de-identification** (MIT): it replaces names, IDs, UIDs, addresses and equipment, and shifts
  dates, with a seed for repeatable results. A hand-written list of attributes would miss some. mivt adds what
  it leaves alone: private tags, free text that may hold names, and patient name and ID set to the case id.
  `PatientIdentityRemoved` is set only when the source declares no burned-in text (dicognito's rule).
- **The seed is a project secret** (`pseudonym-seed.txt`), so a second export matches the first. It is never
  exported. The key file of original IDs is opt-in and refused inside the export folder.
- **Pseudonymised is the default in the desktop dialog**; the CLI needs `--pseudonymise` (explicit, as with
  `--allow-upload`).
- **RTSTRUCT values come from names.** The file is read first; labels are added to the schema only after it
  was read without error, so a refused file changes nothing.
- **The series choice is typed** (`series_uid` on case, job input and result input), not encoded in a path.
  Real data showed folders with a thin and a thick series; the result records which one was verified.
- **Real-scan check:** the pseudonymised export of the chest CT example takes about 7 s for 150 images, and
  its SEG reads back onto the pseudonymised series.

**Not in L5:** sending series to a server (L8), enhanced multi-frame images, RTSTRUCT export, a DICOM network
(C-STORE, DICOMweb).

### L7 design (2026-12-24)

**Runtime.** ONNX Runtime on the CPU, decided in [ADR 0002](../decisions/0002-optional-torch.md). No torch.

**A model is a folder:** `model.onnx` plus `model.toml`, the model card: id, version, name, licence, the
labels the model outputs (index → name), and how to feed it: orientation of the array axes (LPS or RAS),
resampling spacing, intensity normalisation (clip to a window and scale to 0–1, z-score, or none), 2D (slice by
slice) or 3D, patch size for sliding-window inference with overlap, and whether the output is per-class scores
(argmax taken by mivt, overlapping patches averaged) or a label map. mivt resamples the result back onto the
case's grid. The card is validated before anything runs.

**Pre-labelling** is the job operation `segmentation.predict` (image + model → mask). Projects run it per case:
`mivt project prelabel FOLDER --model DIR` labels every case without a version (or the cases named), each as
a version with tool `model:<id>@<version>`. Model label names map to the schema by name; new names are added.
In the desktop, *Label ▸ Pre-label with model…* does the same for the current case or every case without a
version, in the background, with progress and cancel.

**Accept and correct.** A pre-label is an ordinary first version: the annotator corrects it in Label mode,
saves and submits; review works as before. The review CSV gains `prelabel_model` and `prelabel_dice_min` (the
lowest per-label Dice between the model's version and the latest one), so a team sees how much correction a
model needs. HISTORY names the model.

**Demo model.** `mivt demo-data --model DIR` writes a tiny threshold "model" for the synthetic CT data, so the
flow can be tried and tested without a trained network. It is labelled as a demo everywhere.

**Not in this step:** click-to-segment (needs a model choice from the user), running models on a server (L8),
GPU execution providers.

### Decisions made while building L7 (2026-12-24)

- **ONNX Runtime in core, `onnx` for development only.** onnxruntime (MIT, about 51 MB) is a core dependency, so
  the CLI, the desktop and a future server share one inference path. The `onnx` package only builds test models
  and the demo model.
- **The demo model is embedded.** `mivt_core.demo_model` holds its card and ONNX bytes (base64, a few kB),
  generated by `build/models/demo_model.py`; a test checks it is current. It is a threshold plus a 3×3×3
  majority vote, named "not a trained model" in its card, so it shows up as such in HISTORY, notes and CSV.
- **The desktop runs pre-labels in-process,** on a background thread with its own `Project` instance, rather
  than through the job provider. Pre-labels refuse remote servers anyway (no upload of images in this version),
  and the background task can save each case as it finishes. The CLI's `mivt predict` and the registered
  `segmentation.predict` operation use the same `predict` function.
- **`Project.reload` re-reads `mivt-project.toml`.** A pre-label run in another process (or thread) may add
  labels to the schema; the window picks them up on reload.
- **Unsaved edits are settled before a run starts** (save, discard or cancel), and the queue refreshes during a
  run only while nothing is being edited, so a prompt never interrupts the run.
- **Label maps from overlapping patches:** the last patch wins; scores are averaged. Output values not in the
  card are dropped and reported in the result.
- **Click-to-segment is deferred** until the model choice (open question 3) is made: interactive models
  (SAM-style prompts) need a different card and a fast encoder cache.

### L8 goals: team work on a server (written 2026-12-24, for later)

Recorded at the user's request so the next sessions start from a written target. Nothing here is built yet, and
the milestone waits on open question 2 (do the first customers need it?).

**What exists today.** `mivt-server` (M5) runs verification jobs: one shared bearer token, a content-addressed
blob store, jobs with progress and cancel, and consent before any upload. Projects are folders. Several people
can share one through a network drive or git, but nothing stops two of them editing the same case, and the
author name is whatever each person typed.

**Goals.**

1. **People, not a shared token.** User accounts with their own tokens (revocable, hashed at rest) and roles:
   *annotator* (labels assigned cases), *reviewer* (accepts or sends back), *lead* (schema, assignment,
   exports), *admin* (users). The server sets the author of every version and decision from the token; the
   no-self-review rule is enforced on the server, not only in the app.
2. **A server-backed project store** behind the same interface as the folder project (`Project`): cases,
   versions, review log, schema, tags. Saving sends the version with its parent id; if someone else saved in
   between, the save is refused with a conflict and the app offers to compare and save on top (no silent
   overwrite). The folder format stays the export and backup format, so a project moves between a folder and a
   server losslessly.
3. **Assignment.** A lead assigns cases (or batches) to annotators and reviewers. The queue gains *Mine* and
   *Unassigned* filters. Opening a case for labeling takes a soft lock that expires, so two people do not paint
   the same case by accident; a lead can break it.
4. **Consensus and agreement.** A project can ask for N independent labels per case, hidden from each other
   until all are in. An agreement report gives per-label Dice / HD95 / object matching between annotators (the
   existing verification metrics, pair by pair), per case and per annotator. An adjudicator picks or merges
   (majority vote, optionally STAPLE) into the accepted version; all inputs stay in the history.
5. **Images on the server.** Either the server reads a data root it is given (the hospital's own storage), or
   images are uploaded once, content-addressed, after the same consent as today; DICOM series need a multi-file
   blob format. Pseudonymise before upload is offered and on by default.
6. **Models on the server.** `segmentation.predict` runs on the server (GPU when there is one) for pre-labels;
   the model card and version go into the history exactly as locally. Remote pre-labels follow the consent
   rules; click-to-segment stays local for latency.
7. **Accountability.** An append-only audit log (who opened, changed, decided, exported what, and when),
   exports per project, and a documented backup and restore.
8. **Self-hosted and free to run.** One server process plus a database file (SQLite first; PostgreSQL when
   needed), a container image and a plain install guide. No hosted service, no paid infrastructure; TLS as in
   M5.

**Not goals.** Two people painting the same mask at the same time (live collaboration), a hosted SaaS, a web
labeling client, single sign-on in the first step (OIDC later if customers ask).

**Proposed order**, each a usable step: L8a users, tokens and roles on the existing server; L8b the server
project store with conflict-safe saves, and folder ↔ server import and export; L8c assignment and locks; L8d
consensus and the agreement report; L8e images and models on the server (multi-file DICOM upload, server
pre-labels).

**Questions to settle first.** Whether customers will run a server at all (open question 2); where images live
(server data root or upload); SQLite or PostgreSQL; which GPUs (open question 3); whether audit and access logs
must meet a specific standard (for example ISO 27001 or HIPAA practices) for the first customers.

### Decisions made for DICOM (2026-12-23)

- **Done before L2 at the user's request.** The milestones stay in their order otherwise.
- **Masks stay NIfTI inside mivt.** DICOM SEG is the exchange format at the edges, so the annotation store,
  undo and verification need no DICOM code.
- **One reader.** SimpleITK (GDCM) reads series pixel data. pydicom and highdicom (MIT) handle SEG only.
- **Labelmap SEG with RLE.** Labelmap SEG fits multi-label masks. RLE is lossless and every reader supports it.
  Original label values travel as tracking ids (`mivt-label-<value>`).
- **No patient identifiers in the UI.** Only modality, description and image count are shown. Exported SEG
  files carry the source's patient attributes, as the standard requires; pseudonymised export is still L5 work.
- **Series are not sent to servers yet.** The refusal happens before any contact with the server. Upload of
  series needs a multi-file blob format; it belongs with L8.
- **Synthetic DICOM for tests and docs** (`mivt demo-data --dicom`). Real sample series stay out of tests. The
  one exception, at the user's request (2026-12-24), is the [chest CT example](../usage/chest-ct.md): a public
  CC BY series, attributed, kept out of the repository.

## Risks

| Risk | Mitigation |
|---|---|
| Scope grows into a general viewer ("a 3D Slicer") | Milestones end with usable slices; whole-slide pathology and video stay an evaluation; one annotation model (masks plus objects), not plugins |
| Editing lag on large volumes | region-only updates and benchmarks with a 512×512×400 volume in L2, before more tools |
| Lost or overwritten work | versions instead of saving in place, autosave to a recovery file, crash test in L2 |
| Wrong geometry when saving masks | masks copy the image's geometry exactly; a round-trip test through every writer; the existing orientation tests extend to written files |
| Pixel units confused with mm | `spacing_known=false` is shown in the UI, results and reports; tests check that no mm value is reported without spacing |
| Licensing of new dependencies | license gate; prefer MIT/BSD/Apache; LGPL only as dynamically loaded libraries |
| Product name `mivt` ("verification toolkit") no longer fits | open question below |

## Open questions

1. ~~Which image types do the first customers have?~~ Settled by building both: L3 (volumes) and L4 (2D) are
   done. Still open: whether multi-frame images (cine, video) or whole-slide pathology are needed.
2. Is multi-user work (L8) needed by the first customers, or is a shared folder plus version control enough at first?
3. Pre-labels: which models (customer-supplied ONNX, or our own)? And which server GPUs?
4. Product name: `mivt` says "verification". Rename before external use?
5. ~~DICOM de-identification~~ Built in L5 as pseudonymised export. Still open: whether customers need
   burned-in text removal (pixel OCR) or a certified de-identification profile.

## Status

Update this table at the end of every session.

| Milestone | State | Notes |
|---|---|---|
| L0 | done | plan, ADR 0003, PRODUCT.md; Label mode layout chosen (tool rail and inspector) and recorded in DESIGN.md (2026-12-23) |
| L1 | done | `mivt_core.project`, `mivt project` CLI, review states in the queue, Review and History panel, CSV export, [guide with screenshots](../usage/projects.md), [format](../reference/project-format.md); requirements PRJ-1..9, UI-3 (2026-12-23) |
| L2 | done | Label mode: tool rail (pointer, brush, eraser, fill), label list (keys, eye, lock, add label, search), paint-over rule, undo/redo, save as version on the source grid, re-verify, autosave and recovery, unsaved-edits prompt; `mivt_core.labelops`; [guide with screenshots](../usage/labeling.md); requirements EDT-1..9. One brush move on 512×512×400 takes well under 10 ms (2026-12-23) |
| L3 | done | fill between slices (I), Grow (G, 2D/3D, tolerance), 3D ball brush (D), intensity range for brush/eraser/fill (Shift+I, Sample), keep largest piece, remove small pieces, merge, clear; version comparison in the app (CHANGES, agreement overlay) and `mivt project compare`; [guide](../usage/labeling.md#5-label-faster); requirements EDT-10..15 (2026-12-23) |
| L4 | done | 2D images: PNG, JPEG, TIFF, BMP and single DICOM images; flat image folders with `masks/`; colour display; one large view; pixel units (result schema 2, metric spec 2, `*_px` limits); 0/255 masks; PNG versions; `mivt demo-data --2d`; [guide](../usage/images-2d.md); requirements IMG-1..7. Multi-frame images not done (2026-12-24) |
| L5 | done | DICOM series as case images (largest by default, *Choose series* and `mivt project series`), DICOM SEG export and import, RTSTRUCT import (`mivt dicom import-rtstruct`, add version), project export as series + SEG, pseudonymised with dicognito (`mivt project export-dicom --pseudonymise`, desktop dialog); [guide](../usage/dicom.md); requirements DCM-1..11. Not done: enhanced multi-frame, RTSTRUCT export, DICOM networking, series to a server (L8) (2026-12-24) |
| L6 | done | `mivt_core.objects`, `mivt_core.coco`; object tools on the rail (X . P Shift+P), editing with the pointer, OBJECTS and TAGS panel, shared undo, objects in versions and recovery; verification (IoU and distance matching, precision, recall, tag agreement; result schema 3, `[objects]` profile rules), inspector and report tables; `mivt verify --objects`, `mivt project tag`, `export --objects`, `export-coco`, `import-coco`; demo objects; [guide](../usage/objects.md); requirements OBJ-1..7 (2026-12-24) |
| L7 | done | ADR 0002 decided: ONNX Runtime; `mivt_core.predict` (model cards, sliding window, back onto the case's grid), `segmentation.predict` job (refused remotely), `mivt predict`, `mivt project prelabel`, `mivt demo-data --model`; *Label ▸ Pre-label with model…* in the background with Esc; CSV `prelabel_model`, `prelabel_dice_min`; [guide](../usage/prelabel.md); requirements AST-1..4. Click-to-segment deferred (open question 3) (2026-12-24) |
| L8 | not started | goals written: [L8 goals](#l8-goals-team-work-on-a-server-written-2026-12-24-for-later) (2026-12-24) |
| L9 | not started | |
