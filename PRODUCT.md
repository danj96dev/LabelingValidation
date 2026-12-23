# Product

<!-- impeccable:product-schema 1 -->

## Platform

desktop

Native desktop application for Windows and Linux (not web, not mobile). Qt widgets via PySide6, with VTK for 2D and 3D
rendering, distributed as a Nuitka standalone build. A browser client may come later through a shared backend API; it is
not in scope now.

## Users

Primary: **annotators** who create and correct labels on medical images (painting masks slice by slice, fixing model
pre-labels, placing boxes and landmarks), and **reviewers** who check labels case by case and accept them or send them
back. Both work mainly visually and for hours at a time: they scroll through slices, toggle overlays, compare versions and
judge where a label is wrong. They know the images and labels well, but they are not necessarily programmers,
statisticians or radiologists.

Secondary: ML and QA engineers and project leads, who set up projects (label schema, profiles, thresholds), run
pre-labeling models, track progress and export datasets. They use both the app and the CLI.

## Product Purpose

Label medical images and prove the labels are right. Annotators create or correct masks and object annotations on 3D
volumes and 2D images, with model pre-labels where available. Every save is a traceable version. Verification checks
labels and predictions against explicit, versioned rules and shows exactly where and how they are wrong; reviewers accept
or return cases. Success means labeling is fast, a defect is found and fixed quickly, and every label and verdict can be
traced to its inputs, author, tools, rules and software versions.

## Positioning

- Labeling with verification built in: not a general viewer, and not a labeling tool that cannot say whether a label is
  right. Every verdict comes from explicit, versioned rules (profiles), a written metric specification and full
  provenance (input hashes, versions, authors).
- One lean workstation with two modes (Label and Review) sharing the same case queue and views, rather than a large
  platform with plugins. See docs/architecture/labeling-plan.md and ADR 0003.
- Fully useful offline. Remote processing is optional and is never used without the user's explicit authorization.

## Operating Context

- Office desks with one or two standard monitors in normal lighting, during long review sessions.
- The main session unit is **one case at a time** inside a project or dataset: label or correct it, verify it, decide,
  then step to the next case. Batches of hundreds of cases are normal.
- Labeling sessions are long and precise: tool switching, brush size, active label and undo must be instant and on the
  keyboard; the image must stay large.
- Inputs: 3D volumes (NIfTI, NRRD, MHA, DICOM series) and 2D images (DICOM, PNG, JPEG, TIFF; greyscale or colour, with or
  without physical spacing). Outputs: versioned masks and object annotations, DICOM SEG, COCO/CSV, `result.json` and
  HTML reports.

## Capabilities and Constraints

- Built (M0–M5): open image and masks; axial, sagittal and coronal views with window/level, slice navigation, label
  overlays and synced crosshair; a 3D surface view with per-label visibility; verification with progress and cancel;
  results, findings and HTML reports; light and dark themes; local or remote processing with explicit consent.
- Planned (L1–L8, see the labeling plan): projects with label schemas and versions; review states and comments; mask
  tools (brush, eraser, fill, interpolation, region growing, island removal, undo); 2D and colour images with a
  single-view layout; DICOM and DICOM SEG; boxes, points, polygons and tags; model pre-labels; team workflow.
- The processing engine (`mivt_core`) has no UI code. Long jobs run in worker subprocesses, and the UI must never freeze.
- VTK render windows live in the central area, never in floating docks (re-parenting them can lose the GL context).
- Terminology: *prediction* (a model's mask), *reference* (ground truth), *annotation* (a person's labels on a case,
  saved as *versions*), *label* (an integer id with a name and colour in the *label schema*), *profile* (verification
  rules), *finding* (severity: info, warning or error), *verdict* (pass or fail), *review state* (unlabeled, in
  progress, submitted, needs fix, accepted).
- Intended use: research and engineering QA. **Not for diagnostic use.**
- Open: the product name (`mivt` is a placeholder and says "verification"), the first customers' image types, and
  whether multi-user work is needed early.

## Evidence on Hand

- A synthetic demo case with planted defects: `mivt demo-data <dir>`.
- No real patient data, testimonials or customer logos exist. Do not fabricate any.

## Product Principles

1. The image is the evidence: the case data dominates the screen, and the interface stays out of its way.
2. Every verdict is explainable: each failure points to a label, a location and a rule.
3. Fast review loops: keyboard-first navigation and no waiting on the UI thread.
4. Honest about uncertainty: show warnings, undefined metrics and limitations; never hide them.
5. Local by default; remote processing is always explicit.

## Accessibility & Inclusion

- Label colours must stay distinguishable for common colour-vision deficiencies. Never rely on hue alone for
  pass/fail; pair it with text or a shape.
- Every action must be reachable from the keyboard.
