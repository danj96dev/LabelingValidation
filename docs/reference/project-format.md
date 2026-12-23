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
      v0001.seg.nii.gz       the mask of each version
      v0002.seg.nii.gz
  reviews.jsonl              decisions and comments for all cases
```

Cases come from the data folder (one subfolder per case, the same layout as a
[verification dataset](../usage/desktop.md)). A case needs an image or a prediction. The case id is its folder
name.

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
group = "Abdomen"                     # optional, for the label picker (L2)
color = "#D96FA6"                     # optional, overrides the default palette (L2)

[labels.2]
name = "lesion"
required = false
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
| `labels.<value>.color` | palette | `#RRGGBB` |
| `labels.<value>.required` | `true` | whether every case must contain the label |

`mivt project init` fills `labels` from the profile.

## history.jsonl

One JSON object per line, appended when a version is saved:

```json
{"id": "v0002", "parent": "v0001", "author": "annotator", "time": "2026-12-23T14:21:05+00:00",
 "tool": "external", "sha256": "6a24649c…", "file": "v0002.seg.nii.gz", "note": "moved the sphere"}
```

| Field | Meaning |
|---|---|
| `id` | `v` and a four-digit number, counting up from `v0001` |
| `parent` | the version this one replaces, or `null` |
| `author` | who saved it |
| `time` | UTC, ISO 8601 |
| `tool` | what made it: `import:prediction`, `external`, or a tool name |
| `sha256` | hash of the mask file. A changed file no longer matches |
| `file` | the mask, next to the log |
| `note` | free text |

Version files are never overwritten. A DICOM SEG added as a version is converted to NIfTI on the case's series
first (`tool` is then `dicom-seg`). The mask must be on the case's grid: the same size, spacing, origin and
direction as the case's image (or its prediction, if it has no image).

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
