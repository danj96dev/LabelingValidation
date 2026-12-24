---
version: 1
slug: "label-mode"
primary_target: "packages/desktop/src/mivt_desktop/main_window.py"
related_targets: ["packages/desktop/src/mivt_desktop/panels.py", "packages/desktop/src/mivt_desktop/theme.py", "packages/desktop/src/mivt_desktop"]
status: "confirmed 2026-12-23; L1 review parts, L2 Label mode and L3 tools built"
---

# Surface: Label mode (labeling and review inside the main window)

Scope: the Label and Review modes of the existing main window (milestones L1–L3 in docs/architecture/labeling-plan.md).
Mode: Operate. Platform: native desktop (PySide6 + VTK, Qt widgets); the Impeccable "web" platform default does not apply.
Build path: code-led. World: the existing Graphite console (DESIGN.md); this is an extension, not a redesign.
Chosen sketch: label-mode.sketch.html in this folder (decision round 2026-12-23, option "Tool rail and inspector";
the other options were "Work strip" and "Label column"). FORM: dealt structure, seed:f864ef4f36167bc9.

## Discovery answers (2026-12-23)

- Main job: correcting pre-labels and labeling from scratch, equally.
- Label count: varies widely, 2 to 100+. The picker needs search and grouping as well as number keys.
- Review roles: both, per team. Self-review and a separate reviewer are both supported.

## Brief

1. **Job and audience.** Annotators label or correct cases for hours at a time on 1440–1920 px office monitors.
   Reviewers (sometimes the same person) accept a case or send it back. Both move through a queue of tens to
   hundreds of cases and use the keyboard for nearly everything.
2. **Outcome and proof.** A case goes from unlabeled to accepted without leaving the window: paint or correct the
   labels, submit, then review and accept or send back with a comment that points to a slice. Proof is the queue:
   every case shows its review state, double-coded (○ unlabeled, ◐ in progress, ◆ submitted, ▲ needs fix,
   ✓ accepted), with counts per state underneath.
3. **Selected direction.** The familiar annotation-tool layout, set in Graphite.
   - Left to right: the case queue (about 224 px) with a state symbol per case, then a 40 px tool rail, then the image
     views (four for 3D, one for 2D), then a right inspector (about 296 px).
   - The rail is an icon column grouped by seams: paint (Brush B, Erase E, Fill F, Polygon P), then assisted
     (Threshold T, Grow G, Interpolate I), then objects (Box X, Point .). Each icon shows its key letter.
   - The inspector stacks four sections in this order: LABELS (search, number keys, swatch, eye, lock), the active
     tool's options (for the brush: size, 2D/3D, paint over), REVIEW (state, last note with a jump to the slice,
     Comment, then Submit, Resubmit or Accept / Needs fix), and HISTORY (versions with author, action and time).
   - The Label | Review segmented control sits in the top bar. Review mode hides the tool rail and the tool section;
     the queue, the views and the rest of the inspector stay where they are, so nothing moves when you switch.
   - Signature move: the active label is shown as a 3 px bar in its own colour on its LABELS row, and the brush
     cursor ring in the views uses the same colour.
4. **Scope and boundaries.** Production widgets for L1–L3: tool rail, inspector sections, queue state column,
   mode switch, review actions and comments, version list. The look of Verify mode, the overlay modes, the overview
   ruler and the location pill all stay as they are. Anti-goals: no floating docks, no module panels, no
   ribbon toolbars, no second window for labels.
5. **States and ranges.**
   - Labels: 1 to 100+ in groups. Show the first groups and fold the rest; search answers within one keystroke.
     Keys 1–9 pick labels, Alt+1–9 pick within the current group, and / focuses the search.
   - States to design: an empty project (no labels defined yet), a locked label, a hidden label, a label with no
     voxels, a read-only case (accepted, or open on another machine), autosave and recovery, unsaved changes when
     moving to another case, a long review thread, and 2D images (one view, no Plane control).
6. **Interaction and layout.**
   - Keyboard first: tools, brush size ([ and ]), label, undo/redo, save, submit and next case all have keys. Every
     tool shows its key.
   - The views never re-lay out when the tool, label or mode changes.
   - At 1440 px the views lose the most width in this layout. The queue folds to a 48 px strip of state symbols
     (Ctrl+\), and the inspector sections can collapse.
7. **Constraints and open decisions.**
   - All colours come from theme.Tokens, including Daylight. Label colours stay colour-blind safe and are never the
     only signal.
   - Icons are drawn as Qt paths, not image files (no new assets).
   - Open, and not for the builder to invent: the comment model (threads or a flat list), what "submit" locks, and
     whether reviewers can paint while in Review mode.

## Resolved after confirmation (2026-12-23)

- Comments: flat list per case; the panel shows the newest note. (A full timeline was planned with the L3
  comparison view; it was not needed for comparing and stays open.)
- Submit does not lock: a new version makes the case in progress again.
- Reviewers do not paint in Review mode; they switch to Label mode.
- Deviation: submitted is a filled blue disc, not ◆ (a solid diamond already means fail in the verdict column).
- Built in L1 (review only, no Label mode yet): queue review column and counts, REVIEW and HISTORY sections
  under the existing inspector, note dialog. Recorded in DESIGN.md.
- Built in L2: Label | Review switch, tool rail (pointer A, brush B, eraser E, fill F, undo, redo, save), label
  panel (keys, active bar, eye, lock, search, add label) and brush options, brush ring in the label colour, edit
  state in the status bar. Deviations: only built tools on the rail; no group folding yet; the pointer tool uses
  A (not in the brief) and Shift+drag moves the crosshair with any tool. Recorded in DESIGN.md.
- Built in L3: grow tool (G) on the rail, *Fill between slices* (I) as a one-shot button under the tools,
  tool options for tolerance, 3D (D), intensity range with Sample (Shift+I); label clean-up from a right-click
  menu on the label list; CHANGES section (version comparison) in the review column, replacing HISTORY while
  it is open, with the views on the agreement overlay. Deviations: threshold is a brush/fill option, not a
  separate tool; no "timeline" of notes and versions yet (History plus the newest note cover it so far); the
  edit state moved to the right of the status bar so temporary messages cannot cover it. Recorded in
  DESIGN.md.
