---
name: mivt
description: A graphite review console for verifying medical image segmentations, where the case data owns the screen and the chrome is hairlines.
colors:
  graphite-ground: "#0D1117"
  graphite-panel: "#151A22"
  graphite-elevated: "#1B212B"
  graphite-seam: "#262C36"
  image-well: "#06080B"
  graphite-text: "#E6EDF3"
  graphite-muted: "#8B949E"
  signal-blue: "#79C0FF"
  pass-green: "#56D364"
  caution-amber: "#E3B341"
  fault-red: "#F47067"
  on-accent-dark: "#0D1117"
  daylight-ground: "#F6F8FA"
  daylight-panel: "#FFFFFF"
  daylight-elevated: "#EEF1F4"
  daylight-seam: "#D0D7DE"
  daylight-text: "#1F2328"
  daylight-muted: "#59636E"
  daylight-blue: "#0969DA"
  daylight-green: "#1A7F37"
  daylight-amber: "#9A6700"
  daylight-red: "#CF222E"
  on-accent-light: "#FFFFFF"
  overlay-missed: "#F47067"
  overlay-extra: "#E3B341"
  overlay-ref-outline: "#E6EDF3"
  label-orchid: "#B27CE0"
  label-rose: "#D96FA6"
  label-cyan: "#4FC3D9"
  label-olive: "#9DB04A"
  label-periwinkle: "#7E8CE0"
  label-azure: "#4C9BE8"
  label-jade: "#3FBF8A"
  label-marigold: "#E8A33D"
typography:
  verdict:
    fontFamily: "system UI sans (Qt application font; Segoe UI on Windows)"
    fontSize: "15pt"
    fontWeight: 600
  empty-title:
    fontFamily: "system UI sans (Qt application font; Segoe UI on Windows)"
    fontSize: "13pt"
    fontWeight: 600
  body:
    fontFamily: "system UI sans (Qt application font; Segoe UI on Windows)"
    fontSize: "9.5pt"
    fontWeight: 400
  panel-header:
    fontFamily: "system UI sans (Qt application font; Segoe UI on Windows)"
    fontSize: "8pt"
    fontWeight: 600
    letterSpacing: "0.12em"
  mono:
    fontFamily: "system fixed font (Cascadia Mono, Consolas, DejaVu Sans Mono)"
    fontSize: "9pt"
    fontWeight: 400
  mono-small:
    fontFamily: "system fixed font (Cascadia Mono, Consolas, DejaVu Sans Mono)"
    fontSize: "8.5pt"
    fontWeight: 400
  in-view:
    fontFamily: "Cascadia Mono, Consolas, DejaVu Sans Mono, Courier (VTK text actor)"
    fontSize: "12px"
    fontWeight: 400
rounded:
  none: "0px"
  indicator: "2px"
  control: "3px"
  scroll: "4px"
spacing:
  hairline: "1px"
  xs: "4px"
  sm: "8px"
  md: "12px"
components:
  top-bar:
    backgroundColor: "{colors.graphite-panel}"
    height: "40px"
    padding: "0 12px"
  button:
    backgroundColor: "transparent"
    textColor: "{colors.graphite-text}"
    rounded: "{rounded.control}"
    padding: "4px 10px"
  button-hover:
    backgroundColor: "{colors.graphite-elevated}"
  button-pressed:
    backgroundColor: "{colors.graphite-seam}"
  button-primary:
    backgroundColor: "{colors.signal-blue}"
    textColor: "{colors.on-accent-dark}"
    rounded: "{rounded.control}"
    padding: "4px 10px"
  button-primary-disabled:
    backgroundColor: "{colors.graphite-elevated}"
    textColor: "{colors.graphite-muted}"
  segment:
    backgroundColor: "transparent"
    textColor: "{colors.graphite-muted}"
    padding: "4px 10px"
  segment-checked:
    backgroundColor: "{colors.graphite-elevated}"
    textColor: "{colors.graphite-text}"
  location-pill:
    textColor: "{colors.pass-green}"
    rounded: "{rounded.control}"
    padding: "2px 8px"
    height: "22px"
  panel-header:
    textColor: "{colors.graphite-muted}"
    typography: "{typography.panel-header}"
    padding: "10px 12px 6px 12px"
  table-row:
    backgroundColor: "{colors.graphite-panel}"
    textColor: "{colors.graphite-text}"
    height: "26px"
    padding: "0 4px"
  table-row-selected:
    backgroundColor: "{colors.graphite-elevated}"
  checkbox-checked:
    backgroundColor: "{colors.signal-blue}"
    rounded: "{rounded.indicator}"
    size: "12px"
  progress-line:
    backgroundColor: "{colors.signal-blue}"
    height: "2px"
  overview-ruler:
    backgroundColor: "{colors.image-well}"
    width: "12px"
---

# Design System: mivt

## Overview

**Creative North Star: "The Graphite Console"**

A review console where the case data owns the screen and the chrome is just hairlines. Four near-black image wells sit in a 2x2 grid separated by 1px seams; around them, a single 40px top bar, a case queue, an inspector and a status bar, all flat panel surfaces. The interface borrows the grammar of a dark developer console (syntax-derived state accents, tracked caps panel headers, tabular monospace for every number) and refuses the category default: a grey medical-viewer cockpit of module panels and icon toolbars.

The build is native Qt (PySide6, Fusion style, one QSS stylesheet generated from `Tokens` in `packages/desktop/src/mivt_desktop/theme.py`) plus VTK render windows. Every colour in the widget UI comes from that file. Graphite is the default; Daylight keeps the same structure with light tokens, while the image wells and everything drawn on them stay graphite in both themes.

**Key Characteristics:**
- Flat tonal layering (ground, panel, elevated, seam); no shadows, no cards.
- Accents carry state only: blue = primary/focus, green = pass, amber = warning/extra, red = error/missed.
- Every state is double-coded: colour plus shape, pattern or word.
- Numbers, ids, hashes, slice indices and W/L in monospace; everything else in the system sans.
- The overview ruler beside each slice view is the signature component.

## Colors

A cool graphite neutral ladder with four syntax-highlighter accents that mean exactly one thing each.

### Primary
- **Signal Blue** (#79C0FF graphite, #0969DA daylight): the primary action (Verify, Open folder), keyboard focus borders, checked checkbox fill, the progress line, the crosshair, the ruler caret and the 3D cursor. Text on a filled blue control uses the on-accent token (#0D1117 / #FFFFFF).

### State accents
- **Pass Green** (#56D364 / #1A7F37): pass verdict word, pass ring in the queue, the Local processing pill.
- **Caution Amber** (#E3B341 / #9A6700): warning severity, verification error mark, the oblique-orientation badge.
- **Fault Red** (#F47067 / #CF222E): fail verdict word, fail diamond, error severity, Dice cells under threshold.

### Overlay roles (fixed across themes, drawn on the well)
- **Missed** (#F47067): reference-only voxels (false negatives).
- **Extra** (#E3B341): prediction-only voxels (false positives).
- **Reference Outline** (#E6EDF3): reference boundary in outline mode.

### Label palette
Eight label colours cycle by label id: Orchid #B27CE0, Rose #D96FA6, Cyan #4FC3D9, Olive #9DB04A, Periwinkle #7E8CE0, Azure #4C9BE8, Jade #3FBF8A, Marigold #E8A33D. Blue-ish and green-ish entries sit late so the first labels never read as focus or pass. The same colour drives the overlay fill, the outline, the 3D surface and the 14px square swatch in the labels table.

### Neutral
- **Ground** (#0D1117 / #F6F8FA): window background.
- **Panel** (#151A22 / #FFFFFF): top bar, side panels, tables, status bar, menus.
- **Elevated** (#1B212B / #EEF1F4): hover, selected rows, checked segment, tooltips.
- **Seam** (#262C36 / #D0D7DE): every 1px divider, splitter handle, control border, grid gap, scrollbar handle.
- **Image Well** (#06080B, both themes): VTK view background and the ruler strip.
- **Text** (#E6EDF3 / #1F2328) and **Muted** (#8B949E / #59636E): muted for headers, readouts, secondary metadata and unchecked segments.

### Named Rules
**The State-Only Accent Rule.** An accent colour appears only when it reports state or marks the one primary action; decoration never borrows blue, green, amber or red.

**The Well Is Always Graphite Rule.** The image well, its in-view text, crosshair, ruler and overlay roles use graphite values in both themes, because they sit on medical images, not on the chrome.

**The Never Hue Alone Rule.** Every state pairs colour with shape, pattern or text: verdict marks, severity marks, ruler tick geometry and overlay hatch direction all differ by form.

## Typography

**UI Font:** the platform system sans (Qt's application font, set to 9.5pt). **Mono Font:** the platform fixed font (`QFontDatabase.FixedFont`; VTK text loads Cascadia Mono, Consolas or DejaVu Sans Mono by file, falling back to Courier). No bundled webfonts.

### Hierarchy
- **Verdict** (600, 15pt): the single heading at the top of the inspector ("Pass", "Fail", "Not verified"), coloured by verdict.
- **Empty-state title** (600, 13pt): only in the no-dataset state.
- **Body** (400, 9.5pt): controls, table text, case title (600), metadata lines.
- **Panel Header** (600, 8pt, all caps, 112% letter spacing, muted): section labels CASES, LABELS, FINDINGS at the head of a panel region.
- **Mono** (400, 9pt): case counter, W/L readout, table numbers (Dice, volumes, HD95, row numbers).
- **Mono small** (400, 8.5pt): status-bar profile and cursor readouts, queue summary, empty-state key list.
- **In-view** (mono, 12px, muted #8B949E): view title, slice index and spacing, orientation letters on the well.

## Layout

One window, fixed regions, nothing re-lays out while reviewing.

- **Top bar**: 40px, panel background, 1px bottom seam, 12px side margins, 8px gaps. Left to right: bold `mivt` mark, inline menu bar (File, Case, View, Verify, Help), Prev/Next (30px wide), mono case counter `n / N`, case id; stretch; overlay segmented control, W/L readout, Verify, Verify all, Cancel, then the Local pill at far right.
- **Progress**: a 2px blue line directly under the top bar, visible only while jobs run (indeterminate).
- **Body**: horizontal splitter with 1px seam handles, non-collapsible. Case queue (min 220px, opens at 250px) | view grid (stretches) | inspector (min 320px, opens at 350px).
- **View grid**: 2x2 with 1px spacing on a seam background: Axial top-left, Sagittal top-right, Coronal bottom-left, 3D bottom-right. Each slice view carries a 12px overview ruler on its right edge; the 3D cell carries an empty ruler strip so the grid edge stays even. A **2D image** (photo, radiograph) gets one large view instead: the other three cells are hidden, and so is its ruler (one slice, nothing to overview). The layout follows the case on screen and comes back to 2x2 for a volume.
- **Status bar**: panel background, 1px top seam, muted text with 8px side padding: worker state, profile name and hash, live cursor readout, and the permanent "Research use only · not for diagnostic use".
- **Rhythm**: 1px seams, 4px control padding, 8px gaps, 12px panel insets. Table rows are 26px.

## Elevation & Depth

Flat. There are no shadows anywhere. Depth is tonal: ground below panel, elevated for hover, selection and checked states, 1px seams for every boundary, and the near-black well for image content.

**Shadow Vocabulary:** none.

## Shapes

Small, square-leaning corners: 3px on buttons, segmented-control ends and the Local pill; 2px on checkbox indicators; 4px on scrollbar handles; 0 on inner segment joins, panels, tables and views. Borders are 1px seam lines. State marks are drawn geometry (ring, diamond, cross, arc, triangle, dash), not glyphs. Icons are authored SVG on a 16px grid with one 1.5px round-capped stroke, rendered at 2x (`theme.icon`).

## Components

### Buttons
Quiet outlined controls. Transparent fill, text colour, 1px seam border, 3px radius, 4px 10px padding. Hover: elevated fill. Pressed: seam fill. Focus: blue border. Disabled: muted text, seam border.
- **Primary** (Verify, Open folder): blue fill, on-accent text, 600 weight; hover lightens the blue by 10%; disabled falls back to elevated fill and muted text. One primary per region.

### Segmented control (overlay mode)
Three joined tool buttons: Agreement, Outlines, Labels (keys 1, 2, 3). Outer ends 3px radius, inner joins square, shared borders. Unchecked: muted text. Checked: elevated fill, text colour.

### Location pill
"Local" in pass green, 1px seam border, 3px radius, 2px 8px padding, 22px high, at the far right of the top bar. It appears once; the status bar does not repeat it.

### Case queue
Panel header CASES with a mono summary ("3/3 run · 2 fail"), then a table: mono row number (muted), case id, verdict mark, mono Dice min. Verdict marks by shape: pass = green ring, fail = solid red diamond, error = amber cross, running = blue 270-degree arc, queued = blue 90-degree arc, not run = muted dash.

### Inspector
- **Verdict block**: the verdict word as the heading (no label above it), then a muted wrapped meta line ("1 error · 0 warnings · local · 0.2 s"). 12px padding, 1px rule below.
- **LABELS table**: visibility checkbox, 14px label swatch with name, then mono Pred mL, Ref mL, Dice, HD95 right-aligned. Dice under threshold turns red. Height fits its rows (no scroll).
- **FINDINGS table**: finding id (F1...), severity drawn as shape plus word (error = red diamond, warning = amber triangle, info = muted ring), and the wrapped finding text. Clicking a finding jumps every view to it. Empty state: muted "No findings yet."

### Review state (projects)
Five states, drawn as marks that fill up as work advances, so they read without colour: unlabeled = muted ring, in progress = ring with the left half filled (text colour), submitted = blue disc, needs fix = amber triangle, accepted = green check mark. Same 9px box as the verdict marks. The queue shows them in their own column before the verdict, with counts per state under the table (`✓ accepted 2   ● submitted 2 …`, wrapping only between states). The submitted disc replaces the ◆ in the Label mode sketch, because a solid diamond already means *fail*.

### Review and History (projects)
Under the inspector, separated by a rule. **REVIEW**: the state word in its colour (11pt, 600) with its mark, the deciding person and time right-aligned in muted text, then the newest note (wrapped), a muted attribution line ("reviewer, needs fix 14:20 on v0001") and a mono blue link "→ go to x, y, z mm" when the note has a position. Below it, the actions for the state only, full width: Comment plus the one primary action (Submit / Resubmit, or Needs fix + Accept with Accept primary, or Reopen). **HISTORY**: a table of versions, newest first and bold: mono id, author, what made it, mono local time. At most five rows show before it scrolls; empty state "No versions yet. The first save creates v0001."

### Note dialog
Panel-coloured dialog: a one-line prompt naming the case, a 96px plain-text field, and "Attach the crosshair position (x, y, z mm)" checked by default. The confirm button carries the action's name and is primary. It stays disabled until there is text whenever a note is required (needs fix, reopen, comment).

### Label mode (built in L2, L3 and L6; assisted tools join in L7)
Chosen 2026-12-23: **tool rail and inspector** (brief: `.impeccable/surfaces/label-mode.md`, sketch next to it). A Label | Review segmented control sits in the top bar, left of the overlay control, which Label mode hides (it always shows labels). Review mode hides the rail and swaps the label panel back for the verification inspector; the queue, the views, REVIEW and HISTORY stay put.

### Tool rail
40px column between the queue and the views, panel background, 1px seam on its right. 32px square buttons (`QToolButton#Tool`): transparent until hover (elevated), the checked tool elevated with a seam border. 16px stroke icons from `theme._ICONS` (pointer, brush, eraser, fill, grow), each with its key letter in 6.5pt semibold muted text in the bottom-right corner. A 24px seam rule, the one-shot *Fill between slices* button (interpolate icon: two solid lines with a dashed one between, key I), another rule, then undo and redo (disabled when empty), then save at the bottom: muted when clean, amber when there are unsaved edits. Only tools that exist get a button; operations that act on a whole label (keep largest piece, remove small pieces, fill holes, merge, clear) live in the label list's right-click menu and the Label menu, not on the rail.

### Label panel
Replaces the verification inspector in Label mode. **LABELS** header with an *Add label…* link right-aligned (projects). A search field appears above the list when there are more than nine labels. Table columns: Key (mono, muted, 1–9), Label (14px swatch, name, `· group` if any), mL (mono, right-aligned, muted dash when empty), eye, lock (14px icons, muted when in the default state). The active label's row carries a 3px bar in the label's colour on its left edge; the brush ring in the views uses the same colour (text colour for the eraser). Empty state: "No labels yet. Add the first label to start painting.", top-aligned. Below a rule, the tool's options under the tool's name as header: Size slider (2px seam groove, blue fill, 10px text-coloured handle) with `9 px · 7.2 mm` in mono (brush, eraser); Tolerance slider with `10% · ± 30` (grow); a 3D checkbox (*3D ball across slices* / *Grow in 3D, across slices*, key D); *Paint over other labels* (eraser: *Erase other labels too*); *Only intensities in range* with two mono spin boxes without buttons and a *Sample* link (brush, eraser, fill); and a muted hint with the keys. Only the options of the current tool are shown.

### Objects (L6)
Object tools form a second rail group after a seam rule: Box (X), Point (.), Polygon (P), Polyline (Shift+P), with stroke icons `box`, `point`, `polygon`, `polyline`. Objects are drawn as lines in their label's colour, never filled, so the image stays readable: 1.5px normally, 2.5px for the selected object and the one being drawn, with 6px square handles on the selected one. A point is a cross of four short arms plus a square ring, always bold, so it reads at any zoom. Boxes, polygons and polylines show only in the view and slice they were drawn in; points show in every view through their voxel. In Review mode reference objects are drawn first in `REF_OUTLINE` so the prediction stays on top. Below the label panel, **OBJECTS**: a table #, Object (kind and size, mono), Label (swatch, name), four rows high, muted "No objects. Draw one with Box (X), Point (.), Polygon (P) or Polyline (Shift+P)." when empty; and **TAGS**: one combo box per case tag, then the selected object's tags, with a muted dash for no value. The inspector gains an Objects table (Label, Kind, Match `1/2`, Prec, Recall, Fit) in Review mode, values below 1 in red, hidden when the case has no objects.

### DICOM dialogs
*Choose series* (Case menu): a one-line intro, then a table # (mono) · Modality · Description (stretches) · Slice (mono, right, `1.5 mm`) · Images (mono, right), largest first, the series in use selected; Enter or a double click accepts; *Use this series* is primary. When the case has versions a muted note says why the series can no longer change and the button is disabled. *Export project as DICOM* (Review menu): intro with the number of cases, a folder field with *Browse…*, *Remove patient identifiers (pseudonymise)* checked by default with a muted explanation of what it does and does not do (burned-in text) that hides when unchecked, *Accepted cases only*, and *Export* as primary. The safe choice is the default.

### Pre-label with model (L7)
*Label ▸ Pre-label with model…* (project only) asks for the model folder with the system folder dialog, then a plain question box: the model's name and `id@version` as the title line, one muted sentence (each pre-label is saved as a version, to correct like any other) and the model's labels; buttons *All N cases without a version* (default, disabled when there are none), *This case (case_002)*, *Cancel*. No dialog stays open while it runs: progress is a status bar message `Pre-labelling case_004 (4 of 6) · 62% · Esc stops`, and the queue rows turn *in progress* one by one as each version is saved. Failures are listed once at the end; a run that went through shows only a status message.

### Window / level readout
`W 1500  L -600` in mono, muted, in the top bar. It is also the way into the CT windows: a click opens the *View ▸ CT window* menu (lung, soft tissue, bone, brain, full range; Shift+W cycles), whose presets are disabled for images that are not in Hounsfield units. Choosing one changes no other state and shows no status message, so the status bar keeps the series.

### Edit state
A permanent status bar label on the right, before the cursor readout, so temporary messages never cover it: muted "No edits" / "Saved · v0003", amber "Unsaved · 12 edits · autosaved 14:02 · Ctrl+S saves" (`QLabel#EditState[dirty="true"]`). The rail's save button turns amber at the same moment.

### Version comparison
Under HISTORY, a link *Compare v0001 with v0002* for the selected older version (the one before the latest is selected by default; double-click a row does the same). While comparing, HISTORY gives its place to **CHANGES**: the header, the version pair in mono (`v0001 → v0002`) and a *Stop comparing (Esc)* link; a table Label (swatch, name) · Before · After (mL, mono) · Dice (3 decimals); one muted line "1 label changed · mL · amber = added in v0002, red = removed". The views switch to the agreement overlay with the older version as the reference, so added voxels use the extra (amber, hatched) codes and removed ones the missed (red, hatched) codes, and the overview strips mark the slices that changed. The 3D view re-fits when a label gets its first surface, keeping the viewing direction.

### Tables
Panel background, no outer border, 1px seam under each row, 26px rows, 0 4px cell padding. Headers: panel background, muted 600 text, 1px seam underline. Selected row: elevated fill, text colour unchanged.

### Checkboxes
12px square, 2px radius, 1px muted border, transparent. Hover: text-coloured border. Checked: blue fill with an on-accent SVG tick (written per theme to a temp file because QSS takes indicator images by path).

### Slice view
Near-black well, linear-interpolated image, nearest-neighbour overlay. In-view muted mono text: view name top-left, `z 50 / 60 · 1.50 mm` top-right, orientation letters at the edges (radiological convention), amber oblique badge bottom-left when needed. For a 2D image the title is `Image`, the top-right text is `288 × 320 px` (plus `0.14 mm/px` when the spacing is known), and there are no orientation letters: a photo has no patient axes. Colour images are drawn as RGB; window and level act as contrast and brightness. Readouts never show mm for an image without pixel spacing: the cursor reads `x 120 y 88 px`, sizes are `px`, distances `px`. Crosshair: opaque 1px signal blue (#79C0FF), lighting off, with an 8px gap either side of the point so the voxel under it stays visible. Keys always go to the window's shortcuts, never to VTK.

### 3D view
Same well. Prediction surfaces per label in the label colour (diffuse 0.85, specular 0.05), visibility following the labels table. The 3D cursor (a blue dot plus three 12mm axis ticks) is drawn on a second renderer layer that shares the camera, so surfaces never hide it.

### Overview ruler (signature)
A 12px strip on the right edge of each slice view, painted with graphite tokens in both themes: well fill, 1px seam on its left edge. One position per slice, highest index at the top. A muted band (22% alpha) marks label extent; missed slices get full-width red ticks (3px); extra slices get right-half amber ticks (3px), so the two differ by geometry; the current slice gets a 2px blue line with a small left-pointing caret. Click or drag to jump.

### Agreement overlay
Agreed voxels in their label colour at the overlay opacity (default 0.45). Missed voxels are red, extra voxels are amber, each hatched on a 4-voxel diagonal: missed on one diagonal (`x + y + z`), extra on the opposite one (`x - y + z`). Stripe voxels draw at opacity + 0.4; between-stripe voxels at 0.35x (missed) and 0.5x (extra). Outline mode draws prediction boundaries in label colours and the reference boundary in Reference Outline at 0.9.

## Do's and Don'ts

### Do:
- **Do** take every widget colour from `Tokens` in `theme.py`, and add a new token there before using a new colour.
- **Do** keep accents for state: blue (#79C0FF / #0969DA) for the one primary action and focus, green for pass, amber for warning and extra, red for error and missed.
- **Do** pair every state colour with a shape, pattern or word (ring/diamond/cross/arc/dash, full versus half ruler ticks, opposite hatch diagonals).
- **Do** set every measurement, id, count, hash and readout in the mono font.
- **Do** keep the image well (#06080B), its in-view text and the ruler graphite in both themes.
- **Do** separate regions with 1px seams (#262C36 / #D0D7DE) and tonal steps, never with shadows.
- **Do** keep VTK windows in the central grid and route keys to the window's shortcuts.

### Don't:
- **Don't** add shadows, cards, gradients or translucent chrome.
- **Don't** put a small caps label above a heading; tracked caps headers name panel regions (CASES, LABELS, FINDINGS) only.
- **Don't** use emoji or text glyphs as icons or state marks; draw the geometry or add an SVG on the 16px, 1.5px-stroke grid.
- **Don't** round controls beyond 3px or make fully rounded pill chips.
- **Don't** add a second toolbar row or a separate menu row; menus stay inline in the 40px top bar.
- **Don't** give a label an accent's job: label colours identify labels, never pass, fail or focus.
- **Don't** make the crosshair translucent or let it cover the voxel at the cursor.
