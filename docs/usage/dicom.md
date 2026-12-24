# DICOM

mivt reads DICOM image series directly, and exchanges masks as **DICOM SEG** with PACS, viewers and other
labeling tools. Inside mivt, masks of DICOM series stay NIfTI, the same as for other volumes. SEG is the
format at the edges: imported when it arrives, exported when labels leave.

!!! note "What is supported"
    Supported:

    - single-frame image series (CT, MR, PET, …), including oblique orientations;
    - several series in one folder: the largest is used, and you can choose another;
    - DICOM SEG export and import (labelmap), in the desktop, the CLI and projects;
    - RT Structure Set (RTSTRUCT) import: contours become a mask;
    - exporting a project as series plus SEG, optionally pseudonymised for sharing;
    - single DICOM images (X-ray and the like) as [2D images](images-2d.md).

    Not supported: multi-frame images (ultrasound cine, enhanced multi-frame), RTSTRUCT export, and DICOM
    networking (C-STORE, DICOMweb). See the [labeling plan](../architecture/labeling-plan.md).

For a worked example on a real CT series, see [a chest CT](chest-ct.md).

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

### Choose a series

A folder can hold several series of the same study: a thin and a thick reconstruction, two kernels, a scout. The
largest is used. To use another, choose *Case ▸ Choose series…*:

![The series of a case folder, largest first](../assets/guide/dicom/d05-series.png){ width="560" }

The status bar names the series in use and how many the folder holds:

![The thick series in use, and 2 series in the folder](../assets/guide/dicom/d06-series-status.png)

In a project the choice is saved in `mivt-project.toml` (`[series]`), so verification, exports and the other
people on the project use the same series. The choice can change only until the case's first version: masks
are saved on the grid of the series they were drawn on. Without a project, the choice lasts until the app
closes. Verification results record the series they read (`series_uid` in the inputs).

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

### Import RT Structure Sets

Contours from a radiotherapy planning system or another contouring tool come as an RT Structure Set
(RTSTRUCT). Add one the same way, with *File ▸ Add version from file…*:

- Each closed contour is filled in its slice: a pixel belongs to the structure when its centre lies inside.
  A contour inside another one of the same structure is a hole.
- Structures become labels by name, ignoring case ("Sphere" matches the label `sphere`). A structure with a new
  name is added to the label schema.
- Where two structures overlap, the later one in the file wins, since a mask holds one label per voxel. The
  version note says where that happened.
- Point and open contours are not areas: they are skipped, and the note says so. So are contours that do not
  lie in a slice of the series.
- A structure set that references another series is refused.

![The history names RTSTRUCT as the source](../assets/guide/dicom/d07-rtstruct-history.png){ width="340" }

Contours are drawn on a continuous outline, masks on pixels, so an imported structure differs from the
planning system's own filling by up to half a pixel along the edge.

### Export a project for sharing

*Review ▸ Export project as DICOM…* writes every DICOM case with a version as its series and its latest mask as
SEG, one folder per case. This is the form most training pipelines and viewers read.

![Export, pseudonymised by default](../assets/guide/dicom/d08-export.png){ width="520" }

With *Remove patient identifiers* (on by default) the export is **pseudonymised**:

- The patient's name and ID become the case id.
- Other names, IDs, addresses, institution and device identifiers are replaced, using
  [dicognito](https://github.com/blairconrad/dicognito).
- Dates and times move back by the same number of days, between 2 and 24 months, for every case. Intervals
  between dates are kept.
- Every UID is replaced, consistently, so the SEG still references its series and the series still belong to
  their study.
- Private tags and free-text fields that may hold names (comments, history, reasons for the study) are
  removed.
- The same project always gives the same replacements. A secret in the project folder
  (`pseudonym-seed.txt`) makes this so; it never goes into an export, and anyone who has it together with
  the original files can link the two.

!!! warning "What pseudonymisation does not do"
    - **Pixels are not inspected.** Text burned into an image (names on a scanned form, a screenshot, some
      ultrasound and X-ray images) stays. The export reports cases whose files declare burned-in text. Check
      such images yourself.
    - Age, sex, size and weight are kept, because they are often needed for research. Faces can be rebuilt from
      head CT and MR. Whether an export counts as anonymous under your rules (GDPR, HIPAA) is a decision for
      your data protection officer, not for the tool.

On the command line, `--key FILE` also writes a CSV of case id and original patient ID, to link results
back later. Keep it private and away from the export: a key inside the export folder is refused.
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

# RTSTRUCT -> NIfTI mask on the series grid (prints the structures and any notes)
mivt dicom import-rtstruct plan-rtstruct.dcm --series ct-batch/case_003/image --out mask.nii.gz

# projects: add a SEG or RTSTRUCT as a version, export versions as SEG
mivt project add-version ct-labeling case_002 corrected-seg.dcm --tool dicom-seg
mivt project add-version ct-labeling case_003 plan-rtstruct.dcm
mivt project export-seg ct-labeling --out segs/ --accepted

# projects: list a case's series (* = in use), or choose one before the first version
mivt project series ct-labeling case_004
mivt project series ct-labeling case_004 1.2.826.0.1.3680043.8.498.1234…
mivt project series ct-labeling case_004 --largest

# projects: series + SEG per case, pseudonymised, with a private key file
mivt project export-dicom ct-labeling --out share/ --pseudonymise --key ~/private/key.csv
```

`--series-uid` picks a series other than the largest (also for `mivt verify --image`). Commands exit with code 2 on a refused request, for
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
- **RTSTRUCT import:** contour points (patient mm) are turned into image indices of the series and filled one
  row at a time. pydicom reads the file; no other library is involved.

## Limits

- **Remote processing:** DICOM series are not sent to a server. A remote verification with a DICOM image is
  refused before anything is sent. Verify locally, or convert the image to NIfTI.
- **Enhanced (multi-frame) images** and 2D images are not tested yet.
- **Export privacy:** a SEG exported on its own (*Export mask as DICOM SEG*) carries the source's patient
  attributes. For sharing, use *Export project as DICOM* with pseudonymisation.
- **RTSTRUCT** is imported only. Contours must lie in slices of the series. Oblique contours that cut across
  slices are skipped.
