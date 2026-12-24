# Labeling projects and review

A **project** tracks the labeling of a dataset: every saved mask becomes a numbered version, and annotators and
reviewers record their decisions (submit, needs fix, accept) next to it. The queue then shows where every case
stands, and a CSV export gives the overview for a team lead or a client.

!!! note "What is in this release"
    Projects, versions, review decisions and the CSV export (milestone L1 of the
    [labeling plan](../architecture/labeling-plan.md)). New versions come from painting in the app's Label mode
    ([Label a dataset](labeling.md)), from the predictions, or from masks made in another tool
    (`mivt project add-version`).

The screenshots come from a synthetic demo project. You can make the same one:

```sh
uv run mivt demo-data demo-batch --cases 8
uv run mivt project init demo-labeling --data demo-batch --import-predictions
uv run python -m mivt_desktop        # then File > Open folder > demo-labeling
```

A reviewer's pass in short (14 s, loops). **Ctrl+J** goes to the next submitted case. *Needs fix* sends it back
with a note, and *Accept* closes it:

![Clip: Ctrl+J, Needs fix with a note, Ctrl+J, Accept](../assets/guide/clips/c04-review.webp)

## Review states

Every case is in one of five states. The queue shows them as symbols that fill up as work advances, so they read
without colour as well:

| Symbol | State | Meaning | Next step |
|---|---|---|---|
| ○ | Unlabeled | no version yet | label it (or import a prediction) |
| ◐ | In progress | there is a version that is not submitted | **Submit** |
| ● | Submitted | waiting for a reviewer | **Accept** or **Needs fix** |
| ▲ | Needs fix | the reviewer sent it back with a note | fix it, then **Resubmit** |
| ✓ | Accepted | done | **Reopen** if it has to change |

The state is never stored. It is worked out from the version history and the review log, so it cannot disagree
with them. Two rules follow from that:

- **Saving a new version makes the case *in progress* again**, even after it was submitted or accepted. Whatever
  was reviewed is no longer the latest mask, so it has to be submitted again.
- **Comments never change the state.**

## 1. Create a project

A project is a folder that mivt owns. It points at your data folder and **never writes into it**. Put it next to
the data, not inside it:

```text
studies/
  liver-batch-03/            the data: one subfolder per case (image, prediction, reference)
  liver-batch-03-labels/     the project
```

**In the desktop app:** open the data folder, then choose *File ▸ New project from this dataset…*
(**Ctrl+Shift+N**). Pick an empty folder for the project. If the cases have predictions, the app asks whether to
use them as the first version:

- **Yes:** each prediction becomes `v0001`, and annotators correct it. This is the usual start when a model
  pre-labels the data.
- **No:** cases start unlabeled.

**From the command line:**

```sh
mivt project init liver-batch-03-labels --data liver-batch-03 --import-predictions
```

The label names come from the data folder's `profile.toml`. Cases that have only an image (no prediction) are
part of the project too. They start unlabeled.

Open the project folder with *File ▸ Open folder…* (**Ctrl+O**). The app recognises it as a project:

![A project open in the desktop: the queue shows review states, the right column review and history](../assets/guide/projects/p01-project.png)

- **The queue** gets a review column before the verdict column. The counts per state are under the list.
- **The right column** adds **Review** (the state, the latest note, the actions) and **History** (every version)
  under the verdict, labels and findings.
- **The status bar** shows the name recorded with your work ("as annotator" here). Set it in
  *File ▸ Your name…*. The default is your user name.

![The queue with review states](../assets/guide/projects/p02-queue.png){ width="250" }

## 2. Submit a case

When a case is ready, press **Ctrl+Enter** (*Review ▸ Submit for review*). A note for the reviewer is optional.

![The submit dialog](../assets/guide/projects/p03-submit-dialog.png){ width="440" }

The case turns **● Submitted**. The Review section now offers the reviewer's actions:

![A submitted case](../assets/guide/projects/p04-submitted.png){ width="340" }

## 3. Review: needs fix

Reviewers jump to the next submitted case with **Ctrl+J**. If something is wrong, put the crosshair on it and
press **Ctrl+Shift+F** (*Needs fix…*). The note is required. With *Attach the crosshair position* checked, it also
records where the problem is:

![The needs-fix dialog](../assets/guide/projects/p05-needs-fix-dialog.png){ width="440" }

![A case sent back: ▲ in the queue, the note in the Review section](../assets/guide/projects/p06-needs-fix.png)

The annotator sees the note, who wrote it and on which version. **→ go to …** moves the crosshair to the recorded
position:

![The note with its position link](../assets/guide/projects/p06b-needs-fix-panel.png){ width="340" }

!!! tip "Verification and review work together"
    A reviewer can verify a case (**V**) before deciding. With a reference mask, the findings and the overview
    strip point to the problems; the needs-fix note then says what to do about them.

## 4. Fix and resubmit

The annotator opens the case, presses **L** for Label mode, corrects the mask with the brush, eraser or fill,
and saves with **Ctrl+S**. Saving creates `v0002`. [Label a dataset](labeling.md) shows the tools.

A mask corrected in another tool can be added as a version too:

```sh
mivt project add-version liver-batch-03-labels case_002 corrected.nii.gz --tool itk-snap --note "moved the sphere"
```

A DICOM SEG works too, for a case whose image is a DICOM series ([DICOM](dicom.md)); it is converted onto the
series. In the app, *File ▸ Add version from file…* does the same. A mask on a different grid from the case (size,
spacing, origin or direction) is refused. Press **F5**
(*File ▸ Reload project*) in the app to pick up versions and decisions made elsewhere. The case is *in progress*
again and the history lists both versions:

![History with two versions](../assets/guide/projects/p07-history.png){ width="340" }

*Compare v0001 with v0002* shows what changed, label by label and in the views:
[compare versions](labeling.md#8-compare-versions).

Then **Resubmit** (**Ctrl+Enter**).

## 5. Accept

The reviewer accepts with **Ctrl+Shift+A**. A note is optional:

![An accepted case](../assets/guide/projects/p08-accepted.png)

An accepted case can still change. **Reopen…** (with a reason) or a newly saved version makes it *in progress*
again, and the history keeps everything.

## Who may review

By default, anyone may decide on any submission, including their own. That suits a single annotator who checks
their own work. For teams with separate reviewers, switch self-review off in `mivt-project.toml`:

```toml
[review]
self_review = false
```

The app and the CLI then refuse an accept or needs-fix from the person who submitted.

## Export the status

*Review ▸ Export review CSV…* or:

```sh
mivt project export liver-batch-03-labels --csv status.csv
```

There is one row per case:

| Column | Content |
|---|---|
| `case` | case id (the folder name) |
| `state` | `unlabeled`, `in_progress`, `submitted`, `needs_fix` or `accepted` |
| `versions` | number of versions |
| `latest_version`, `latest_author`, `latest_time` | the newest version |
| `last_decision`, `decided_by`, `decided_at` | the newest submit, accept, needs fix or reopen |
| `comments` | number of comments |
| `last_note` | the newest note or comment |
| `objects` | number of objects in the newest version ([objects](objects.md)) |
| `tag:<name>` | the case tags of the newest version, one column per case tag |
| `prelabel_model`, `prelabel_dice_min` | the model of the first [pre-label](prelabel.md), and the lowest per-label Dice between it and the newest version |

Times are UTC (ISO 8601). The app shows them in local time.

## Command reference

```text
mivt project init FOLDER --data DATA [--name N] [--profile P] [--import-predictions]
mivt project status FOLDER
mivt project import-predictions FOLDER
mivt project add-version FOLDER CASE MASK [--tool T] [--note TEXT]
mivt project submit|accept FOLDER CASE [--note TEXT]
mivt project needs-fix|reopen|comment FOLDER CASE --note TEXT
mivt project export FOLDER --csv OUT
mivt project export-seg FOLDER --out DIR [--accepted]      # DICOM cases only
```

Every subcommand takes `--author NAME`. The default is the `MIVT_AUTHOR` environment variable, or your user
name. A refused request (wrong state, missing note, wrong grid) prints the reason and exits with code 2.

## Keys

| Key | Action |
|---|---|
| Ctrl+Enter | submit (or resubmit) |
| Ctrl+Shift+A | accept |
| Ctrl+Shift+F | needs fix |
| Ctrl+M | comment |
| Ctrl+J | next submitted case |
| F5 | reload the project |
| Ctrl+Shift+N | new project from the open dataset |

The project's files are described in the [project format reference](../reference/project-format.md).
