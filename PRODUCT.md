# Product

<!-- impeccable:product-schema 1 -->

## Platform

desktop

Native desktop application for Windows and Linux (not web, not mobile). Qt widgets via PySide6, with VTK for 2D and 3D
rendering, distributed as a Nuitka standalone build. A browser client may come later through a shared backend API; it is
not in scope now.

## Users

Primary: **annotators and reviewers** who check segmentation labels case by case. They work mainly visually: they scroll
through slices, toggle overlays, compare prediction against reference and judge where a label is wrong. They know the
images and labels well, but they are not necessarily programmers, statisticians or radiologists.

Secondary: ML and QA engineers, who set up verification profiles (thresholds and label maps) and read the metrics and
result files. They mostly use the CLI (`mivt verify`).

## Product Purpose

Verify medical image segmentations reliably and reproducibly. A reviewer opens an image with its predicted mask and,
optionally, a reference mask. They see exactly where and how the masks disagree, on slices and in 3D, and get a
pass/fail verdict with specific findings judged against a versioned profile. Success means a reviewer can find and
understand a segmentation defect quickly, and that the verdict can be traced to exact inputs, rules and software versions.

## Positioning

- Verification first, not a general viewer or annotation tool. Every verdict comes from explicit, versioned rules
  (profiles), a written metric specification and full provenance (input hashes, versions).
- Fully useful offline. Remote processing is optional and is never used without the user's explicit authorization.

## Operating Context

- Office desks with one or two standard monitors in normal lighting, during long review sessions.
- The main session unit is **one case at a time**: image + prediction (+ reference) + profile, giving a verdict and findings.
- **Dataset triage** (run many cases, sort by worst, then drill in) comes later. The layout must leave room for it without a
  redesign.
- Inputs are NIfTI files (DICOM later). Outputs are `result.json` and, later, HTML reports.

## Capabilities and Constraints

- M3 scope: open image and masks; axial, sagittal and coronal views with window/level, slice navigation, label overlays and
  synced crosshair; a 3D surface view with per-label visibility; run verification with progress and cancel; a results
  table and findings list; light and dark themes; a visible indicator of local versus remote processing.
- The processing engine (`mivt_core`) has no UI code. Long jobs run in worker subprocesses, and the UI must never freeze.
- VTK render windows live in the central area, never in floating docks (re-parenting them can lose the GL context).
- Terminology: *prediction* (the mask under review), *reference* (ground truth), *profile*, *finding*
  (severity: info, warning or error), *verdict* (pass or fail), *label* (an integer id with a name).
- Intended use: research and engineering QA. **Not for diagnostic use.**
- Open: the product name (`mivt` is a placeholder) and the remote/provider UI beyond a status indicator.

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
