# Label a dataset

This guide starts from a folder of DICOM series with no masks. It ends with labeled cases that are
saved as versions and submitted for review. NIfTI images work the same way.

Labeling happens in a **project**: a folder next to your data that keeps every saved mask as a version
and records the review decisions. Your data folder is only read, never changed. Projects are explained in
[Labeling projects and review](projects.md).

!!! note "What Label mode does today"
    Available now:

    - brush, eraser and fill, in any of the three slice views;
    - an active label, with locked and hidden labels and an optional "paint over other labels";
    - undo and redo;
    - saving as a new version, autosave to a recovery file, and verification of the new version.

    Coming in milestone L3: interpolation between slices, a threshold-limited brush, region growing and a 3D
    brush. Until then a structure is painted slice by slice. See the
    [labeling plan](../architecture/labeling-plan.md).

The screenshots use synthetic DICOM data. To follow along with the same data:

```sh
uv run mivt demo-data ct-new --cases 4 --dicom --images-only
uv run mivt project init ct-labels --data ct-new
uv run python -m mivt_desktop ct-labels
```

## 1. Make a project for your data

Arrange the data as one folder per case. The DICOM files go either in the case folder itself or in a
subfolder named `image`, `ct`, `mri`, `dicom` or `series`:

```text
my-dataset/
  case_001/image/IM0001.dcm …
  case_002/IM0001.dcm …
```

[DICOM](dicom.md#folder-layout) has the details: several series in one folder, and files without an
extension. Then create the project in a new, empty folder outside the data folder:

```sh
mivt project init my-labels --data my-dataset --name "Liver batch 3"
```

You can also do this in the app. Open the data folder, then choose *File ▸ New project from this dataset…*
(**Ctrl+Shift+N**).

The project's `mivt-project.toml` holds the label schema. You can write it there by hand, or take it from a
[profile](../reference/profile.md) with `--profile`. You can also add labels in the app, as in step 3.

## 2. Open it and switch to Label mode

Open the project folder with *File ▸ Open folder…* (**Ctrl+O**). Every case starts *unlabeled* (○ in the
queue). The status bar names the DICOM series: modality, description and number of images. It never shows
patient identifiers.

![A new project: four unlabeled DICOM cases](../assets/guide/label/l01-unlabeled.png)

Press **L**, or click **Label** in the top bar.

- The **tool rail** appears to the left of the views.
- The right column shows **Labels** and the options of the current tool. The verification panel stays in
  Review mode.
- The views do not move. Press **L** again to go back to Review mode.

![Label mode: the tool rail, the labels and the brush options](../assets/guide/label/l02-label-mode.png)

## 3. Add labels

A project without a label schema says so:

![No labels yet](../assets/guide/label/l02b-no-labels.png)

Click **Add label…** (or *Label ▸ Add label…*) and type a name. Each label gets the next free value, and
values that are already painted in the masks are skipped. The label goes into `mivt-project.toml`, so
everyone working on the project sees the same list.

![Adding a label](../assets/guide/label/l03-add-label.png)

The label list shows, for each label:

| Column | Meaning |
|---|---|
| Key | Press **1**–**9** to make the label active. With more than nine labels a search field appears: press **/**, type, then **Enter** |
| Label | Colour swatch and name. The active label has a bar in its own colour on the left of its row |
| mL | Volume painted so far; – means no voxels yet |
| eye | Show or hide the label in the views |
| lock | A locked label is never painted over or erased, by any tool |

## 4. Paint

Choose a label, then a tool from the rail. Each tool's key is shown in the corner of its button.

![The tool rail](../assets/guide/label/l04b-rail.png)

| Tool | Key | What it does |
|---|---|---|
| Pointer | A | Left click moves the crosshair, as in Review mode |
| Brush | B | Drag to paint the active label in the slice under the mouse |
| Eraser | E | Drag to clear the active label |
| Fill | F | Click inside a closed outline to fill it, in that slice only |

- The brush paints in the view you drag in: axial, sagittal or coronal.
- The ring around the mouse shows the brush size, in the active label's colour.
- **[** and **]** change the size. The options show the size in pixels and in millimetres. The brush stays
  round in millimetres, also on non-square pixels.
- **Shift+drag** moves the crosshair with any tool, so you never need to switch to the pointer to look
  around.
- Scrolling, zooming, panning and window/level work as in Review mode.

A quick way to label a compact structure is to trace its edge with a small brush, then fill the inside:

![The outline, traced with a 3 px brush](../assets/guide/label/l04-outline.png)

![Fill (F) completes the slice](../assets/guide/label/l05-filled.png)

Repeat this on each slice. **↑** and **↓** step through slices. The 3D view updates shortly after each
stroke, so you can see the shape grow and spot a missed slice:

![The structure painted on every slice](../assets/guide/label/l06-painted.png)

### Rules that protect your work

- **Painting never replaces another label**, unless you turn on *Paint over other labels* (**Shift+O**)
  in the tool options. Without it the brush only fills background and voxels that already have the
  active label.
- **The eraser clears only the active label.** With paint over on (*Erase other labels too*), it clears
  any label that is not locked.
- **Locked labels never change**, whatever the tool or option.
- **Fill** fills the connected area that has the same value as the voxel you click. It is meant for the
  inside of an outline. If the outline has a gap, the fill leaks out: **Ctrl+Z** undoes it.

**Ctrl+Z** undoes and **Ctrl+Y** redoes, one stroke or fill at a time. Undo memory grows with the size of
your edits, not with the size of the volume.

## 5. Save as a version

The status bar shows that there are unsaved changes, and the save button on the rail turns amber:

![Unsaved changes in the status bar](../assets/guide/label/l07-unsaved.png)

Press **Ctrl+S**, or the save button at the bottom of the rail. The mask is stored as the case's next
version (`v0001`, `v0002`, …) and listed in History as *edited*. Nothing is ever overwritten.

![The saved version in History](../assets/guide/label/l08-saved.png)

- The mask is written on **exactly the grid of the source image**: size, spacing, origin and direction,
  also for oblique series. The app shows the image turned to a standard orientation, and saving turns the
  mask back.
- If the case had been verified, verification runs again on the new version.
- Saving a case that was *submitted* or *accepted* puts it back *in progress*, so the reviewer always sees
  the latest mask.
- To hand the mask to other tools as DICOM SEG, use *File ▸ Export mask as DICOM SEG…* or
  `mivt project export-seg`. See [DICOM](dicom.md#export-a-mask-as-dicom-seg).

### If you move on without saving

When you move to another case, open another folder, reload or quit with unsaved edits, the app asks:
**Save**, **Discard** or **Cancel**. Submitting with unsaved edits asks first too.

### If the app closes unexpectedly

While you work, unsaved edits are written to a recovery file a few seconds after each change. The status
bar shows when that last happened. The file is `annotations/<case>/recovery.npz` in the project, and it
holds only the edited region.

When you open the case again, the app offers to restore the edits. After a restore you can undo them, or
save them; History then shows *edited (recovered)*. If someone else saved a newer version in the meantime,
the old edits are not applied: they are set aside as `recovery-<version>.npz` and the status bar says so.

## 6. Submit for review

Press **Ctrl+Enter** to submit, with an optional note for the reviewer. The case shows as *submitted* (●)
in the queue:

![Submitted](../assets/guide/label/l09-submitted.png)

The reviewer works in Review mode: [review a submission](projects.md#3-review-needs-fix). To fix a case
sent back with *needs fix*, open it, switch to Label mode, correct it, save and resubmit.

## Keys in Label mode

| Key | Action |
|---|---|
| L | Label mode / Review mode |
| A, B, E, F | pointer, brush, eraser, fill |
| 1–9, / | choose a label, find a label |
| [ ] | brush size |
| Shift+O | paint over other labels |
| Shift+drag | move the crosshair |
| Ctrl+Z, Ctrl+Y | undo, redo |
| Ctrl+S | save as a new version |
| Ctrl+Enter | submit for review |
| J / K | next / previous case (asks first if there are unsaved edits) |

In Review mode, **1 2 3** switch the overlay mode and **[ ]** change the overlay opacity, as before.
