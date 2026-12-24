# Label a dataset

This guide starts from a folder of DICOM series with no masks. It ends with labeled cases that are
saved as versions and submitted for review. NIfTI images work the same way.

Labeling happens in a **project**: a folder next to your data that keeps every saved mask as a version
and records the review decisions. Your data folder is only read, never changed. Projects are explained in
[Labeling projects and review](projects.md).

!!! note "What Label mode does"
    - Brush, eraser and fill, in any of the three slice views, and a 3D ball brush.
    - **Fill between slices**: paint a few slices, the app fills the rest.
    - **Grow**: one click fills a structure of similar intensity, in a slice or in 3D.
    - An intensity range that limits the brush, eraser and fill (threshold painting).
    - Clean-up: keep the largest piece, remove small pieces, fill holes, merge or clear a label.
    - An active label, locked and hidden labels, and an optional "paint over other labels".
    - Undo and redo, saving as a new version, autosave to a recovery file, and verification of the new
      version.
    - Comparing two versions of a case.

    Boxes, points and polygons are in [Boxes, points and tags](objects.md), 2D images in
    [2D images](images-2d.md). Model pre-labels come later: see the
    [labeling plan](../architecture/labeling-plan.md). For a worked example on a real scan, see
    [a chest CT](chest-ct.md).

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
| Grow | G | Click a structure: connected voxels of similar intensity get the label (see [step 5](#5-label-faster)) |

Below the tools, **Fill between slices** (**I**) fills the slices between the ones you painted (see
[step 5](#5-label-faster)).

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

**↑** and **↓** step through slices. You don't have to paint every slice: step 5 shows how to fill the
slices in between.

### Rules that protect your work

- **Painting never replaces another label**, unless you turn on *Paint over other labels* (**Shift+O**)
  in the tool options. Without it the brush only fills background and voxels that already have the
  active label.
- **The eraser clears only the active label.** With paint over on (*Erase other labels too*), it clears
  any label that is not locked.
- **Locked labels never change**, whatever the tool or option.
- **Fill** fills the connected area that has the same value as the voxel you click. It is meant for the
  inside of an outline. If the outline has a gap, the fill leaks out: **Ctrl+Z** undoes it.

**Ctrl+Z** undoes and **Ctrl+Y** redoes, one stroke, fill or other operation at a time. Undo memory grows
with the size of your edits, not with the size of the volume.

## 5. Label faster

The two clips show the fast way to label the demo case, with the keys as captions. First the sphere: outline and
fill it on a few slices, then fill between them (**I**). Then the box: one click with Grow in 3D, and save:

![Clip: Label mode, brush outline, fill, four more slices, then I fills the slices between](../assets/guide/clips/c02-paint.webp)

![Clip: label 2, Grow (G) in 3D (D), one click in the box, Ctrl+S saves a version](../assets/guide/clips/c03-grow.webp)

### Fill between slices

Outline and fill the structure on a few slices only: the first, the last, and wherever its shape changes.
Here the sphere is painted on five of its slices, seen in the coronal view:

![Five painted slices](../assets/guide/label/l10-key-slices.png)

Press **I**, or the button below the tools on the rail. The empty slices between painted ones are filled,
the shape changing smoothly from one painted slice to the next:

![The slices in between, filled](../assets/guide/label/l11-filled-between.png)

- It works along the view you last painted in: paint in the axial view to fill between axial slices.
- Only slices where the active label has **no voxels at all** are filled. Painted slices are kept as they
  are. To redo a slice, clear it with the eraser and press **I** again.
- The paint rule applies: other labels are kept unless *Paint over other labels* is on.
- It is one step: **Ctrl+Z** undoes all of it.
- Check the result slice by slice. Where the shape changes a lot between two painted slices, paint one more
  slice there and press **I** again.

### Grow a structure with one click

Choose **Grow** (**G**) and click inside a structure that stands out from its surroundings. Every connected
voxel whose intensity is close to the clicked one gets the active label:

![The box grown in 3D with one click; the sphere filled between slices](../assets/guide/label/l06-painted.png)

![Grow options](../assets/guide/label/l12-grow-options.png)

- **Tolerance** sets how close is close enough, as a share of the window/level width (shown as ± in image
  units). **[** and **]** change it. If the region leaks into a neighbour, press **Ctrl+Z**, lower the
  tolerance and click again.
- **Grow in 3D** (**D**) grows across slices; off, it fills only the slice you click.
- Growing never passes through another label unless *Paint over other labels* is on, and never through a
  locked label. You can paint a short barrier with the brush to stop a leak.
- A region that would cover more than half of the image is refused: that is almost always a leak.

### 3D brush

**D** also turns the brush and eraser into a **ball** that paints across slices, with the same size as
the ring. It is quick for rough shapes and for corrections that span several slices.

### Paint only a range of intensities

Turn on *Only intensities in range* (**Shift+I**) in the brush, eraser or fill options. Voxels outside the
range never change, so you can paint loosely over the edge of a bright structure and only the structure is
labeled.

![Brush options with an intensity range](../assets/guide/label/l13-range-options.png)

Type the range, or put the crosshair on the structure (**Shift+click**) and click **Sample**: the range
becomes the intensities around the crosshair.

### Clean up a label

Right-click a label in the list, or use the *Label* menu for the active label:

| Command | What it does |
|---|---|
| Keep the largest piece | Erases every piece of the label except the largest (pieces touching at a corner count as one, as in verification) |
| Remove small pieces… | Erases the pieces smaller than a size you give, in mL |
| Fill holes (Shift+H) | In each slice of the active view, adds the voxels the label encloses: vessels inside a grown lung, say ([example](chest-ct.md#4-grow-each-lung)). Other labels are kept unless painting over them is on |
| Merge into | Turns every voxel of the label into another label |
| Clear in this case | Erases the label in this case. The label stays in the schema |

Each is one undo step. Locked labels are never changed.

## 6. Save as a version

The status bar shows that there are unsaved changes (bottom right), and the save button on the rail turns
amber:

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

## 7. Submit for review

Press **Ctrl+Enter** to submit, with an optional note for the reviewer. The case shows as *submitted* (●)
in the queue:

![Submitted](../assets/guide/label/l09-submitted.png)

The reviewer works in Review mode: [review a submission](projects.md#3-review-needs-fix). To fix a case
sent back with *needs fix*, open it, switch to Label mode, correct it, save and resubmit.

## 8. Compare versions

To see what changed between two versions, for example after a correction, go to Review mode. Under
**History**, the version before the latest is selected: click **Compare v0001 with v0002**, or
double-click any older version. *Review ▸ Compare with previous version* does the same.

![Clip: the sphere widened with the 3D brush, saved as v0002, then compared with v0001 and Esc](../assets/guide/clips/c06-compare.webp)

![Comparing two versions](../assets/guide/label/l14-compare.png)

- The views switch to the agreement overlay. **Amber hatching** marks voxels added in the newer version,
  **red hatching** voxels removed since the older one. The strips beside the views mark the slices that
  changed.
- **Changes** lists every label with its volume before and after and the Dice between the two versions
  (1.000 = unchanged). Hover a row for the added and removed volume.

![The Changes table](../assets/guide/label/l14b-compare-panel.png)

**Esc** or *Stop comparing* goes back. Moving to another case or switching to Label mode stops comparing
as well. On the command line:

```sh
mivt project compare ct-labels case_001            # the latest version and the one before
mivt project compare ct-labels case_001 v0001 v0003
```

## Keys in Label mode

| Key | Action |
|---|---|
| L | Label mode / Review mode |
| A, B, E, F, G | pointer, brush, eraser, fill, grow |
| X, ., P, Shift+P | box, point, polygon, polyline ([objects](objects.md)) |
| Enter, Backspace | close a polygon or end a polyline, remove its last point |
| Delete | remove the selected object |
| 1–9, / | choose a label, find a label |
| [ ] | brush size (Grow: tolerance) |
| I | fill between slices |
| D | 3D: ball brush, grow across slices |
| Shift+I | only intensities in range |
| Shift+H | fill holes of the active label, slice by slice |
| Shift+W, W | next CT window (lung, soft tissue, bone, brain), full range |
| Shift+O | paint over other labels |
| Shift+drag | move the crosshair |
| Ctrl+Z, Ctrl+Y | undo, redo |
| Ctrl+S | save as a new version |
| Ctrl+Enter | submit for review |
| J / K | next / previous case (asks first if there are unsaved edits) |
| Esc | stop drawing an object, clear the selection, stop pre-labelling after the current case, stop comparing versions |

In Review mode, **1 2 3** switch the overlay mode and **[ ]** change the overlay opacity, as before.
