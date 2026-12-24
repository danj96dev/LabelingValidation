# Review cases in the desktop app

For a guided tour with screenshots, see [a review session, step by step](walkthrough.md). Opening a project folder
adds review states, decisions and version history: see [labeling projects and review](projects.md).

The desktop app is a review station for one dataset at a time. It shows the case queue on the left, four views in the
middle (axial, sagittal, coronal and 3D) and the inspector on the right. A 2D image gets one large view instead
([2D images](images-2d.md)).

![The workstation on a failing case, the crosshair on its worst boundary point](../assets/guide/05-finding.png)

## Open a dataset

```sh
uv run mivt demo-data demo-ds --cases 8     # synthetic cases with known defects
uv run python -m mivt_desktop demo-ds        # or File ▸ Open folder… (Ctrl+O)
```

The app accepts one case folder, a folder whose subfolders are cases, or a flat folder of 2D images with their masks
in `masks/` ([2D images](images-2d.md#folder-layout)). Each case contains:

| File | Names accepted | Required |
|---|---|---|
| Prediction | `prediction`, `pred`, `seg`, `segmentation`, `label`, `mask` | no; without one the case is shown for viewing, and verification skips it |
| Reference | `reference`, `ref`, `gt`, `ground_truth`, `groundtruth`, `truth` | no; Dice and distances need it |
| Image | `image`, `img`, `ct`, `mri`, `volume`, or a DICOM series | no; the overlay is drawn on the mask alone |

Masks are NIfTI (`.nii` or `.nii.gz`), or PNG, TIFF or BMP label images for 2D images. The image can be NIfTI, a
2D image file (PNG, JPEG, TIFF, BMP) or a DICOM series: DICOM files in the case folder itself, or in a subfolder
named `image`, `ct`, `mri`, `dicom` or `series` (see [DICOM](dicom.md)). A case
needs an image or a prediction. If a `profile.toml` sits in the dataset folder, it sets the
label names and thresholds ([profile reference](../reference/profile.md)). Without one, metrics are computed but no thresholds apply.

Volumes are shown in LPS, in radiological convention (patient right on screen left). An oblique volume is shown on its
nearest axes and its views carry an "oblique" badge. Measurements always use the true geometry.

## Review a case

1. Step through cases with **J / K**. The next and previous cases load in the background, so stepping is instant.
   Window/level, zoom and crosshair carry over between cases on the same grid.
2. Press **V** to verify the case, or **Shift+V** to queue every case. Jobs run in a separate local worker
   process. **Esc** cancels them; nothing is retried automatically.
3. Read the verdict and the findings in the inspector. Click a finding, or press **N**, to jump the crosshair
   to where it occurs: the worst boundary point for distance findings, the smallest stray component for
   connectivity findings. The 3D view marks the same point with a blue cursor.
4. Click **Open report** under the verdict (**Ctrl+R**) to view the [HTML report](verify.md#html-report). It is written to a
   temporary folder, never next to your data. **Ctrl+E** saves it where you choose, and *Verify ▸ Export result JSON…*
   saves the raw result.

### Overlay modes

| Mode | Key | Shows |
|---|---|---|
| Agreement | 1 | Agreement in label colour; **missed** voxels (in the reference only) red, hatched one way; **extra** voxels (in the prediction only) amber, hatched the other way |
| Outlines | 2 | The prediction's boundary in its label colour, the reference's boundary in white |
| Labels | 3 | The prediction only, in label colours |

Without a reference, every mode shows the labels.

### The overview strip

The thin strip beside each slice view represents the whole volume along that view's axis. It marks the slices
where the segmentation is present (grey band), slices with missed voxels (red, full width) and slices with extra
voxels (amber, right half). A blue caret shows the current slice. Click or drag on the strip to go to a slice.

## Shortcuts

Press **F1** in the app for this list.

| Keys | Action |
|---|---|
| J / K, PgDn / PgUp | next / previous case |
| ↑ / ↓ (Shift ×5) | slice in the active view |
| N / Shift+N | next / previous finding |
| V / Shift+V | verify case / all cases |
| Esc | stop comparing versions, otherwise cancel jobs |
| Ctrl+R / Ctrl+E | open / export the HTML report |
| 1 2 3 | agreement / outlines / labels |
| O, [ ] | overlay on/off, opacity |
| C, R, W | crosshair, reset views, reset window/level |
| Shift+W | next CT window: lung, soft tissue, bone, brain (also *View ▸ CT window* or a click on the W/L readout; CT images only) |
| T | light / dark theme |
| L | Label mode (projects only): paint and correct masks, see [Label a dataset](labeling.md#keys-in-label-mode) |
| Ctrl+Enter, Ctrl+Shift+A, Ctrl+Shift+F, Ctrl+M | submit, accept, needs fix, comment (projects, see [review](projects.md#keys)) |
| Ctrl+J | next case to review (projects) |

In Label mode the number keys pick labels and **[ ]** change the brush size (with Grow: the tolerance).

| Mouse | Action |
|---|---|
| Left click / drag | move the crosshair (in Label mode: paint with the current tool; Shift+drag moves the crosshair) |
| Right drag | window / level |
| Wheel | slice |
| Ctrl+wheel | zoom |
| Middle drag | pan |
| Double-click | reset the view |

## Processing location

The **Local** pill in the top bar means the work runs on this computer and no data leaves it. Click it to choose a
[mivt server](remote.md) instead. The pill then turns amber and reads **Remote · host**, and the app asks before it
sends any file. The app never falls back silently from one to the other.
