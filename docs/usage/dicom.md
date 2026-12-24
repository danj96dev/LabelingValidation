# DICOM

mivt reads DICOM image series directly, and exchanges masks as **DICOM SEG** with PACS, viewers and other
labeling tools. Inside mivt, masks of DICOM series stay NIfTI, the same as for other volumes. SEG is the
format at the edges: imported when it arrives, exported when labels leave.

!!! note "What is supported"
    Supported:

    - single-frame image series (CT, MR, PET, …), including oblique orientations;
    - several series in one folder (the largest one is used);
    - DICOM SEG export and import (labelmap), in the desktop, the CLI and projects;
    - single DICOM images (X-ray and the like) as [2D images](images-2d.md).

    Not yet supported: choosing between series in the app, RTSTRUCT import, pseudonymised exports and multi-frame
    images (ultrasound cine, enhanced multi-frame). See the [labeling plan](../architecture/labeling-plan.md),
    milestone L5.

The screenshots use synthetic DICOM series. You can make the same data:

```sh
uv run mivt demo-data ct-batch --cases 4 --dicom
uv run mivt project init ct-labeling --data ct-batch --import-predictions
```

## Folder layout

A DICOM series takes the place of the `image` file of a case. Put the series' files in one of two places:

```text
ct-batch/
  profile.toml
  case_001/
    image/                  a subfolder named image, ct, mri, dicom or series …
      IM0001.dcm
      IM0002.dcm …
    prediction.nii.gz       masks stay NIfTI, on the series' grid
    reference.nii.gz
  case_002/
    IM0001.dcm …            … or the DICOM files directly in the case folder
    prediction.nii.gz
```

- Files count as DICOM if they end in `.dcm`, or have no extension and start with the DICOM preamble.
- **Several series in one folder:** the one with the most images is used. `mivt dicom info FOLDER` lists them
  all.
- **Image-only cases:** a folder of plain series (no masks yet) opens too. Each series folder becomes a case to
  view or to label in a project: see [Label a dataset](labeling.md). Zipped series must be extracted first.
- A single series folder can be opened directly with *File ▸ Open folder…*.

## In the desktop

A DICOM case looks like any other case. The status bar says where the image comes from: modality, series
description and number of images. Patient identifiers are never shown in the app.

![A project over DICOM series](../assets/guide/dicom/d01-dicom-case.png)

![The status bar names the series](../assets/guide/dicom/d02-status.png)

If a folder holds more than one series, the status bar adds "*n more series not shown*".

### Export a mask as DICOM SEG

*File ▸ Export mask as DICOM SEG…* (**Ctrl+Shift+E**) writes the mask on screen as a SEG that references the
case's series. In a project, that is the latest version; otherwise, the prediction.

- Label names come from the project's label schema, or from the profile.
- The SEG is **labelmap** type, compressed with RLE (lossless). A 512 × 512 × 150 CT mask is about 0.3 MB.
- The SEG carries the patient and study attributes of the source series, as the DICOM standard requires, so
  that PACS and viewers file it with its images. **Treat an exported SEG like the images themselves.**

### Add a DICOM SEG as a version

In a project, *File ▸ Add version from file…* takes a NIfTI mask or a DICOM SEG. A SEG is converted onto the
case's series and saved as the next version. A SEG that references a different series is refused.

![Case 2 now shows the corrected mask from the SEG](../assets/guide/dicom/d03-seg-version.png)

![The history names the SEG as the source](../assets/guide/dicom/d04-history.png){ width="340" }

## On the command line

```sh
# which series are in a folder (* = the one mivt uses)
mivt dicom info ct-batch/case_001/image

# NIfTI mask -> DICOM SEG (label names from a profile)
mivt dicom export-seg mask.nii.gz --series ct-batch/case_001/image --out case_001-seg.dcm \
    --profile ct-batch/profile.toml --creator "Doe^Jane"

# DICOM SEG -> NIfTI mask on the series grid
mivt dicom import-seg from-pacs-seg.dcm --series ct-batch/case_001/image --out mask.nii.gz

# verify against a DICOM image (the image is a folder)
mivt verify mask.nii.gz --image ct-batch/case_001/image --reference ref.nii.gz

# projects: add a SEG as a version, export versions as SEG
mivt project add-version ct-labeling case_002 corrected-seg.dcm --tool dicom-seg
mivt project export-seg ct-labeling --out segs/ --accepted
```

`--series-uid` picks a series other than the largest. Commands exit with code 2 on a refused request, for
example a mask that is not on the series grid, or a SEG of another series.

## How it works

- **Reading:** SimpleITK (GDCM) reads the series, the same reader as for every other format. Geometry
  (origin, spacing, direction) comes from the instances' positions and orientation, in LPS.
- **Hashing:** the provenance of a result records one SHA-256 for the series. It is built from every instance's
  name and hash, so changing one file changes it.
- **SEG export:** the mask must be on the series grid (the same check as for project versions). It is then
  resampled onto the series' own grid and written frame by frame against the source instances with
  [highdicom](https://highdicom.readthedocs.io). Label values may have gaps (1, 5, 7). SEG numbers its segments
  1…n, so each segment carries its original value as a tracking id (`mivt-label-5`), and an import restores
  it.
- **SEG import:** frames are matched to source instances by SOP Instance UID, so the order of files does not
  matter.

## Limits

- **Remote processing:** DICOM series are not sent to a server. A remote verification with a DICOM image is
  refused before anything is sent. Verify locally, or convert the image to NIfTI.
- **Enhanced (multi-frame) images** and 2D images are not tested yet.
- **Export privacy:** exported SEG files contain the source's patient attributes. Pseudonymised export is
  planned (L5).
