---
version: 1
slug: "packages-desktop-src-mivt-desktop-app-py"
primary_target: "packages/desktop/src/mivt_desktop/app.py"
related_targets: ["packages/desktop/src/mivt_desktop"]
---

# Surface: mivt desktop workstation (main window)

Scope: the single main window of the native PySide6 + VTK app (M3), covering case queue, slice/3D views, verification run, results.
Mode: Operate. Platform: desktop (Windows/Linux). Build path: code-led.
Audience and job: see PRODUCT.md. Annotators/reviewers stepping through cases fast; engineers secondary.
User answers this session: first look = slices + overlay (verify on demand); comparison display = switchable (agreement / outlines / labels); feels wrong = too much chrome. Steer: "cleaner and modern, more utility like iterating through scans quickly; not a full 3D Slicer; labeling and validation, not a gigantic app."
Chosen sketch: .impeccable/mocks/decision/r1-console.html (Graphite console challenger, catalog digital-design-canon-dark-first-developer-console).
Constraints: VTK render windows stay in the central area (never floating docks); UI thread never blocks; keyboard reachable; never hue-only state.
Open decisions: label editing tools (labeling) are not in M3; dataset manifest format beyond folder-per-case.

## Direction contract

THESIS: A review console where the case data owns the screen and the chrome is just hairlines. Refuses the category default of a grey medical-viewer cockpit full of module panels and icon toolbars.

OWN-WORLD: A graphite ground (#0D1117), panel #151A22, elevated #1B212B, 1px seams #262C36, text #E6EDF3, muted #8B949E. Syntax-derived accents used for state only: blue for the primary action and focus, green for pass, amber for warnings and false positives, purple for numbers, red for errors and destructive actions. Tracked small-caps panel headers, tabular monospace for every measurement and hash, and a single system sans for everything else. No cards, no shadows, no rounded chips. A light variant keeps the same structure with daylight tokens.

STORY: The reviewer opens a dataset folder and the first case loads into three slice views and a 3D view with the overlay already on. They step cases with J/K, scrub slices, and press V to verify. The verdict and numbered findings appear in place, and clicking a finding jumps every view to it. Nothing re-lays out while they work.

FIRST VIEWPORT: Top bar 40px: product mark, case n/N with Prev/Next (J/K), case id, overlay mode segmented control, W/L readout, Verify (primary, blue), Cancel, then far right the processing location pill (Local). Left panel 280px: CASES queue table (id, verdict shape, Dice min). Centre: 2x2 views (Axial, Sagittal, Coronal, 3D) separated by 1px seams on near-black wells, with orientation letters and slice index in muted mono. Right panel 320px: VERDICT, LABELS (prediction | label | reference, Dice, HD95), FINDINGS (F1...). Status bar 24px.

SIGNATURE MOVE: The overview ruler. Each slice view carries a 10px vertical strip on its right edge, like a code editor's scrollbar with error marks. It has one tick per slice where prediction and reference disagree (red for missed, amber for extra), a muted band for label extent, and a blue caret for the current slice. Click or drag it to jump. Disagreement is also hatched in the overlay itself, so it never depends on hue alone.

FORM: Challenger fused (digital-design-canon-dark-first-developer-console), round 1 of the direction roll; seed:58fe9a67b15384b1.

FINISH: "unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance"
