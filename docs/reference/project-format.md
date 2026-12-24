# Project format

A project is plain files: TOML for the settings and JSON Lines for the logs. You can read it with any tool, diff
it, and keep it under version control. The code is `mivt_core.project`, and the workflow is described in
[Labeling projects and review](../usage/projects.md).

```text
my-project/
  mivt-project.toml          settings and label schema
  annotations/
    <case-id>/
      history.jsonl          one line per version
      v0001.seg.nii.gz       the mask of each version (v0001.seg.png for 2D image files)
      v0001.objects.json     boxes, points, polygons, polylines and case tags, when the version has any
      v0002.seg.nii.gz
      recovery.npz           unsaved edits from Label mode, only while there are some
  reviews.jsonl              decisions and comments for all cases
  pseudonym-seed.txt         the secret behind pseudonymised exports, after the first one (keep private)
```

Cases come from the data folder: one subfolder per case, the same layout as a
[verification dataset](../usage/desktop.md), or a flat folder of 2D images with masks in `masks/`
([2D images](../usage/images-2d.md#folder-layout)). A case needs an image or a prediction. The case id is its
folder name, or, in a flat folder, the image's file name without its extension.

Versions are NIfTI masks. For 2D image files (PNG, JPEG, TIFF, BMP) they are PNG label images on the image's pixel
grid. TIFF and BMP masks are converted to PNG when they are added.

## mivt-project.toml

```toml
schema_version = "1"
name = "liver-batch-03"
data = "../liver-batch-03"            # relative to this file, or absolute
profile = "../liver-batch-03/profile.toml"   # optional: verification thresholds

[review]
self_review = true                    # may the submitter accept their own case

[labels.1]
name = "liver"
group = "Abdomen"                     # optional: groups the label list in Label mode
color = "#D96FA6"                     # optional: reserved, not used yet (see below)

[labels.2]
name = "lesion"
required = false

[tags.quality]                        # optional: tags (see below)
values = ["good", "blurry", "artifact"]
scope = "case"

[series]                              # optional: a DICOM series other than the largest
"case_004" = "1.2.826.0.1.3680043.8.498.1234…"
```

| Key | Default | Meaning |
|---|---|---|
| `schema_version` | `"1"` | format version |
| `name` | folder name | shown in the window title and the CLI |
| `data` | | the data folder. It is stored relative to the project when possible, so the two can move together |
| `profile` | the data folder's `profile.toml` | verification profile (thresholds) |
| `review.self_review` | `true` | `false` refuses accept and needs-fix from the person who submitted |
| `labels.<value>.name` | | label name. It wins over the profile's name for the same value |
| `labels.<value>.group` | none | group in the label list |
| `labels.<value>.color` | palette | `#RRGGBB`. Stored but not used yet: the app draws every label in its colour-blind-safe palette |
| `labels.<value>.required` | `true` | whether every case must contain the label |
| `tags.<name>.values` | | the values the tag may take |
| `tags.<name>.scope` | `"case"` | `case`: one value per case. `object`: one value per object |
| `series.<case>` | | the Series Instance UID to read from the case's DICOM folder. Set with *Case ▸ Choose series…* or `mivt project series`, only before the case's first version ([DICOM](../usage/dicom.md#choose-a-series)) |

Tag names use letters, digits, `_` and `-`. `mivt project tag` defines a tag or replaces its values
([Boxes, points and tags](../usage/objects.md#tags)).

`mivt project init` fills `labels` from the profile. *Label ▸ Add label…* in the app appends a label with the next
free value (values already painted in a case are skipped) and rewrites the file. Label values run from 1 to 199.

## history.jsonl

One JSON object per line, appended when a version is saved:

```json
{"id": "v0002", "parent": "v0001", "author": "annotator", "time": "2026-12-23T14:21:05+00:00",
 "tool": "external", "sha256": "6a24649c…", "file": "v0002.seg.nii.gz", "note": "moved the sphere",
 "objects": "v0002.objects.json"}
```

| Field | Meaning |
|---|---|
| `id` | `v` and a four-digit number, counting up from `v0001` |
| `parent` | the version this one replaces, or `null` |
| `author` | who saved it |
| `time` | UTC, ISO 8601 |
| `tool` | what made it: `import:prediction`, `external`, `dicom-seg`, `mivt-edit` (painted in Label mode), `mivt-edit:recovered` (painted, restored after a crash), `model:<id>@<version>` (a [pre-label](../usage/prelabel.md)), or a tool name |
| `sha256` | hash of the mask file. A changed file no longer matches |
| `file` | the mask, next to the log |
| `note` | free text |
| `objects` | the objects file, or `null`. A version saved without new objects keeps its parent's file name: files are never overwritten, so sharing one is safe |

`tool` names where a version came from: `import:prediction`, `external` (a file), `dicom-seg`,
`dicom-rtstruct`, `mivt-edit` (Label mode), `mivt-edit:recovered`, `model:<id>@<version>` for a pre-label made
by a model, or `import:coco` for objects imported from COCO. A version that changes only objects copies the
mask of the version before it (the same `sha256`); a case's first objects without a mask get an empty mask on the
case's grid.

**`vNNNN.objects.json`** holds the version's objects and case tags, one object per line
(format in [Boxes, points and tags](../usage/objects.md#files)). Object labels must be in the label schema and
tags defined in `mivt-project.toml`, or the save is refused.

Version files are never overwritten. A DICOM SEG added as a version is converted to NIfTI on the case's series
first (`tool` is then `dicom-seg`). The mask must be on the case's grid: the same size, spacing, origin and
direction as the case's image (or its prediction, if it has no image).

## recovery.npz

While a case has unsaved edits in Label mode, the app writes them here a few seconds after each change. It is a
NumPy `.npz` file with two entries:

- `meta`: JSON with `base` (the version the edits start from, or `prediction` or `empty`), `shape` of the
  display volume, the edited box (`lo`, `hi`) and `time`;
- `block`: the label values inside that box (empty when only objects changed).

When objects or tags changed, `meta` also holds them (`objects`), and restoring puts them back.

Applying the block to the base rebuilds the edited mask exactly. Saving or discarding the edits deletes the file.
If the base is no longer the latest version, the app does not apply the edits. It renames the file to
`recovery-<base>.npz` and leaves it for you. The box and the block are in the app's display orientation (the
image turned to LPS), not in the orientation of the source file.

## reviews.jsonl

One JSON object per line, appended for every decision and comment:

```json
{"case": "case_002", "kind": "needs_fix", "version": "v0001", "author": "reviewer",
 "time": "2026-12-23T14:20:11+00:00", "text": "Left edge missed.", "location_mm": [52.0, 44.0, 42.0]}
```

| `kind` | Allowed when the case is | Note |
|---|---|---|
| `submit` | in progress, needs fix | optional |
| `accept` | submitted | optional |
| `needs_fix` | submitted | required |
| `reopen` | accepted | required |
| `comment` | any state | required |

`version` is the latest version when the event was recorded. `location_mm` is an optional position in LPS
millimetres.

## How the state is derived

```text
no versions                                  -> unlabeled
last submit/accept/needs_fix/reopen is
  missing, or about an older version         -> in progress
  reopen                                     -> in progress
  submit                                     -> submitted
  needs_fix                                  -> needs fix
  accept                                     -> accepted
```

## Robustness

- **Append only.** Each record is one line, written with a single append and flushed to disk.
- **A damaged line** (for example from a crash during a write) is skipped. The app shows a warning in the status
  bar, and the CLI prints it, and the rest of the project opens normally. The next record starts on a new line.
- **No locking yet.** Two people saving versions of the same case at the same moment, or two machines appending
  to `reviews.jsonl` on a network share at the same moment, can collide. A collision damages at most one line,
  which is then skipped. Until the server-backed store with locking (milestone L8), let one person work on a
  case at a time.
