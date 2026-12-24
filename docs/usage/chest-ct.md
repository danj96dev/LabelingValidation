# Worked example: a chest CT

This guide labels one real chest CT from start to finish: the right lung, the left lung and the airway, plus the
carina as a landmark. It then tags the case, saves the work as a version, checks it against the profile and
submits it for review. The three structures take five clicks and two key presses.

The scan is a public low-dose screening CT from the National Lung Screening Trial (details under
[Data and licence](#data-and-licence)). It has 150 slices of 512 × 512 pixels, 0.54 × 0.54 mm in plane and
2 mm apart.

![Clip: lung window, then Grow in 3D on the airway, the right lung and the left lung, fill holes, a point on the carina, save](../assets/guide/clips/c08-chest-ct.webp)

The other guides use synthetic data. Here a real scan shows what the tools do on real anatomy, including where
they stop.

## 1. Put the series in a data folder

A case is a folder, and the DICOM series goes in a subfolder of it. A `profile.toml` next to the cases holds the
label schema and the rules used to check the labels:

```text
chest-ct/
  profile.toml
  nlst_001/
    ct/
      instance-0001.dcm
      instance-0002.dcm …
```

```toml
schema_version = "1"
name = "chest-ct"

[labels.1]
name = "right lung"
volume_ml = [500, 4500]      # plausible adult range; outside it is an error
max_components = 1           # one piece

[labels.2]
name = "left lung"
volume_ml = [500, 4000]
max_components = 1

[labels.3]
name = "airway"
volume_ml = [5, 200]
max_components = 1

[labels.4]
name = "carina"              # a landmark: drawn as a point, not painted
required = false
```

Then create a project for the folder and give it a case tag for image quality:

```sh
uv run mivt project init chest-ct-labels --data chest-ct
uv run mivt project tag chest-ct-labels quality good,motion,noise
uv run python -m mivt_desktop chest-ct-labels
```

The data folder is only read. Everything you save goes into `chest-ct-labels/` ([project format](../reference/project-format.md)).

## 2. Open it and choose the lung window

The case opens in the four views. At first the display window spans every intensity in the scan, from air to
bone, so the lungs look flat and dark:

![The chest CT as it opens: full intensity range](../assets/guide/chest-ct/ct01-opened.png)

Press **Shift+W** for the lung window (W 1500, L −600). You can also click the W/L readout in the top bar, or
use *View ▸ CT window*. Pressing Shift+W again cycles through soft tissue (400 / 40), bone (1800 / 400) and
brain (80 / 40); **W** goes back to the full range. Right-drag in a view still adjusts the window freely.

![The lung window: vessels and airways stand out](../assets/guide/chest-ct/ct02-lung-window.png)

The status bar names the series: modality, series description and number of images. Patient identifiers are
never shown.

![The status bar: DICOM CT, the series description, 150 images](../assets/guide/chest-ct/ct03-status.png)

CT windows are offered only for images in Hounsfield units, which the app recognises by air at about −1000.
For an MR or a photo, the menu entries are greyed out.

## 3. Label the airway first

Press **L** for Label mode. The label list comes from the profile:

![The label list from the profile](../assets/guide/chest-ct/ct04-label-panel.png){ width="360" }

The airway and the lungs are both air, so they have almost the same intensity, and the lungs connect to the
trachea through the bronchi. If you grow a lung first, it runs up the bronchi into the trachea and down into
the other lung. Label the airway first instead. Painting does not overwrite other labels unless *Paint over
other labels* is on, so growth stops at the labelled airway.

1. Press **3** (airway), **G** (Grow) and **D** (in 3D, across slices).
2. Set the tolerance to **4 %**: ± 60 HU around the clicked intensity, a share of the 1500 HU lung window.
3. Click inside the trachea in the axial view, on a slice near the top of the scan.

![Grow options: tolerance 4 %, ± 60 HU, in 3D](../assets/guide/chest-ct/ct05-grow-options.png){ width="360" }

The trachea and both main bronchi fill in, about 27 mL:

![The airway in the coronal view: trachea and main bronchi](../assets/guide/chest-ct/ct06-airway.png){ width="400" }

The smaller bronchi inside the lungs have walls too thin to separate them from the lung at this resolution, so
they stay with the lungs. That is usual for this kind of airway label.

## 4. Grow each lung

1. Set the tolerance to **7 %** (± 105 HU).
2. Press **1** (right lung) and click in the right lung, on the image's left side, in the axial view.
3. Press **2** (left lung) and click in the left lung.

Each click fills one lung in 3D: 1454 mL and 1203 mL in the label list. The blood vessels inside the lungs
(about +40 HU) are far from the clicked intensity, so they stay unlabelled and leave holes:

![The grown right lung: vessels left out as holes](../assets/guide/chest-ct/ct07a-holes.png){ width="400" }

Most lung definitions include the vessels. Press **Shift+H** (*Label ▸ Fill holes of active label*, also in the
label's right-click menu) for each lung: in every slice of the active view, here axial, the voxels the label
encloses join it. Vessels at the hilum, where they leave the lung, are not enclosed and stay out.

![After Shift+H: the vessels inside the lung are part of it](../assets/guide/chest-ct/ct07b-filled.png){ width="400" }

The lungs are now 1619 mL and 1347 mL:

![Both lungs and the airway, in the slice views and in 3D](../assets/guide/chest-ct/ct07-lungs.png)

What to look at before going on:

- **The 3D view.** A leak shows up as a lobe of colour outside the lung: into the other lung, the chest wall
  or the abdomen. Press **Ctrl+Z** and grow again with a lower tolerance.
- **Fill holes follows the paint rule.** Voxels of another label (the airway inside the lung) are not taken
  unless *Paint over other labels* is on; locked labels never change.
- **The diaphragm.** The lung base is thin and curved. Step through the lowest slices (↓) and use the brush
  (B) or eraser (E) where the boundary is wrong.

## 5. Mark the carina and tag the case

The carina is where the trachea divides into the two main bronchi, a common landmark in chest CT. Here it
goes in as a point object, which keeps its exact position instead of painting voxels.

1. Press **4** (carina) and **.** (Point).
2. In the coronal view, step to the slice where the trachea splits and click the split.

![The carina as a point, at the split of the trachea](../assets/guide/chest-ct/ct08-carina.png){ width="400" }

Under OBJECTS the point is listed. Under TAGS, set *quality* to **good**:

![The point in OBJECTS, the quality tag](../assets/guide/chest-ct/ct09-objects-panel.png){ width="360" }

Points, boxes and polygons are described in [Boxes, points and tags](objects.md).

## 6. Save, check and submit

Press **Ctrl+S**. The mask, the point and the tag are saved together as version v0001. Then press **L** to go
back to Review mode and **V** to verify the new version against the profile:

![Verified: pass, the volumes in range, two warnings](../assets/guide/chest-ct/ct10-verified.png){ width="360" }

There is no reference mask, so there is no Dice or distance. Instead the profile's rules are checked: each
label is present, its volume is in range, and it is one piece. The two warnings say that the voxels are 3.7
times longer than wide (2 mm slices, 0.54 mm pixels), so surface distances would be less exact. They are a
property of the scan, not of the labels.

Press **Ctrl+Enter** to submit the case with a note. A reviewer then accepts it or sends it back
([projects and review](projects.md)):

![Submitted: the note, and v0001 in HISTORY](../assets/guide/chest-ct/ct11-submitted.png){ width="360" }

## 7. Take the labels elsewhere

Export the latest version of each case as DICOM SEG, to view it in a PACS or another DICOM viewer next to the
series:

```sh
uv run mivt project export-seg chest-ct-labels --out seg
# 1 DICOM SEG file(s) in seg
```

The same checks run on the command line, for example on a mask made by a model or a script (this one was
grown in a script without filling the holes):

```text
$ uv run mivt verify lungs.nii.gz --image chest-ct/nlst_001/ct --profile chest-ct/profile.toml --out res
verdict: PASS  (0 errors, 2 warnings)
  [1] right lung         1453.84 mL
  [2] left lung          1202.78 mL
  [3] airway               26.85 mL
  [4] carina                0.00 mL
  WARNING geometry.anisotropy: prediction: voxel anisotropy 3.68 exceeds 3.0 (surface metrics are less reliable)
  WARNING geometry.anisotropy: image: voxel anisotropy 3.68 exceeds 3.0 (surface metrics are less reliable)
```

Here the carina shows 0.00 mL because it is a point object in the app, and `lungs.nii.gz` has only the mask.
Pass the objects file with `--objects` to check it too ([Verify](verify.md)).

## What this example shows about the tools

- **Grow is fast on structures with a clear intensity edge**, like the lungs against the chest wall, and needs
  a barrier where two structures share an intensity, like the airway and the lungs. Labelling the barrier
  first is the general recipe.
- **Thresholds leave out what differs from the clicked intensity**, like vessels in the lung. *Fill holes*
  brings back what the label encloses; anything else needs the brush. Model pre-labels are planned
  ([labeling plan](../architecture/labeling-plan.md), L7).
- **The volume ranges in the profile catch gross errors**, like a leak into the other lung, a missing label or
  a second piece. They do not judge the boundary. For that, compare against a reference or have a reviewer
  look.

## Data and licence

The scan is one series from the National Lung Screening Trial, licensed
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/):

> National Lung Screening Trial Research Team. (2013). Data from the National Lung Screening Trial (NLST)
> [Data set]. The Cancer Imaging Archive. <https://doi.org/10.7937/TCIA.HMQ8-J677>

It was obtained through the NCI Imaging Data Commons as redistributed by Saga IT. The screenshots and the clip
are derived from it, under the same licence. The series itself is not part of this repository. To regenerate the
screenshots, put it in `sample_data/ct-lung-screening-nlst-series/` and run
`uv run python build/docs/guide_screenshots.py chest-ct` and `build/docs/guide_clips.py chest-ct`.

mivt is a research tool and not for diagnostic use. The labels here were made to show the tools, not to
describe this patient.
