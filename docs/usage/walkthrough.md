# A review session, step by step

This is how a typical session goes: you receive a batch of model segmentations with reference masks, check every
case, find out what is wrong with the failing ones, and keep a report. The screenshots come from the synthetic demo
batch, so you can follow along:

```sh
uv run mivt demo-data review-batch --cases 8
uv run python -m mivt_desktop
```

All keys are listed under *Help ▸ Keyboard shortcuts* (**F1**). The [desktop reference](desktop.md) has the
details.

The session in short (14 s, loops): verify all, go to the next case, jump to the finding, switch the overlay. The
captions at the bottom show the keys pressed.

![Clip: Verify all, J to the failing case, N to its finding, then 2, 3 and 1 for the overlay modes](../assets/guide/clips/c01-verify.webp)

## 1. Open the batch

The app starts empty. Click **Open folder…** (**Ctrl+O**) and choose the batch folder, which holds one subfolder
per case. **Create demo dataset…** writes a 10-case synthetic batch, if you only want to look around.

![The app before a dataset is open](../assets/guide/01-start.png)

The first case opens right away:

![The first case, not yet verified](../assets/guide/02-opened.png)

- **Left:** the case queue. **J** / **K** step to the next and previous case. Neighbouring cases preload, so
  stepping is instant.
- **Middle:** axial, sagittal and coronal slices of the image with the masks on top, and a 3D view of the
  predicted surfaces. The thin strip beside each slice view is the [overview strip](#5-read-the-overview-strip).
- **Right:** the inspector, which shows the verdict, the labels and the findings.
- **Top bar:** case stepper, overlay modes, window/level readout, the verify buttons and the processing location.
  **Local** means nothing leaves this computer.
- **Status bar:** the [profile](../reference/profile.md) in use (from `profile.toml` in the batch folder) and its
  hash. The profile sets the label names and the pass/fail thresholds.

## 2. Verify everything at once

Press **Shift+V** (*Verify all*). The cases are verified in a background worker. You can keep looking at images
meanwhile, and **Esc** cancels. When it is done, the queue is your worklist:

![The queue after verifying: 3 pass, 5 fail](../assets/guide/03-queue.png)

A green ring means the case passed, a red diamond that it failed. *Dice min* is the worst label's Dice, a quick way to
see how bad a case is. The header sums it up: *8/8 run · 5 fail*.

!!! note "A pass means: within the profile's thresholds"
    `case_005` has a planted 2–4 mm shift but **passes**, because its Dice of 0.930 is above the profile's 0.9. The
    verdict is exactly as strict as the profile, so check the profile before trusting a pass rate.

## 3. Open a failing case

Press **J** to step to `case_002`. The inspector says why it failed:

![A failing case](../assets/guide/04-fail.png)

![The inspector: verdict, per-label metrics, findings](../assets/guide/04b-inspector.png)

The failing value is red in the labels table (sphere Dice 0.897). Each finding below it names the rule it broke.
Untick a label to hide it in every view.

## 4. Jump to the problem

Press **N** (or click the finding). The crosshair moves to where the problem is worst, in all three slice views at
once, and the 3D view marks the same point:

![After N: the crosshair sits on the worst boundary point](../assets/guide/05-finding.png)

Zoom in with **Ctrl+wheel** (pan with the middle button, double-click to reset). Then switch overlays with **1**,
**2** and **3** to see the error from different angles:

| Agreement (1) | Outlines (2) | Labels (3) |
|---|---|---|
| ![Agreement](../assets/guide/05b-axial-agreement.png){ width="220" } | ![Outlines](../assets/guide/06a-axial-outlines.png){ width="220" } | ![Labels](../assets/guide/06b-axial-labels.png){ width="220" } |
| **Red**, hatched: in the reference only (missed). **Amber**, hatched the other way: in the prediction only (extra). | The prediction's boundary in its label colour, the reference's in white. | The prediction alone. |

Here the amber crescent is on the screen's right and the red one on the left. The views are radiological (patient
right on screen left), so the prediction is shifted toward the **patient's left**. A shift shows up as a crescent
pair like this. A wrong label or a missing structure looks different, as the next cases show.

**O** toggles the overlay, and **[** / **]** change its opacity. Right-drag adjusts window/level; **W** resets it.

## 5. Read the overview strip

The strip beside each slice view covers the whole volume along that axis. Red marks are slices with missed voxels,
amber (right half) slices with extra voxels, and the grey band the slices where the label is present. The blue
caret is the current slice. Click or drag on the strip to go there.

![Coronal view of case_002 with its strip: errors on every slice of the sphere](../assets/guide/04c-coronal-strip.png)

A shift like this one marks every slice of the structure. A local defect marks only a few.

## 6. Other kinds of failure

**A stray fragment** (`case_003`). *box: 2 connected components (max 1)*. **N** jumps to the smallest stray piece.
Here that is a small amber block, well away from the box:

![A stray fragment: the crosshair is on it in every view](../assets/guide/07-fragment.png)

Untick *sphere* in the labels table to see only the box and its fragment in 3D:

![The sphere hidden: the box and the fragment (under the cursor) remain](../assets/guide/09-hidden-label.png)

**A missing structure** (`case_004`). The prediction has no box at all, so the whole reference box shows as missed
(red). Four findings follow from that one error. Distances are *undefined*, not zero, and the report says so
rather than hiding it:

![A missing label: the reference box is entirely red](../assets/guide/08-missing.png)

## 7. Keep a report

Click **Open report** under the verdict (**Ctrl+R**). It opens one self-contained HTML file in your browser, with the
verdict, metrics, findings with locations, and one snapshot per label (the slice where prediction and
reference disagree most):

![The HTML report for case_002 (top part)](../assets/guide/13-report.png)

Further down, the report lists the inputs with their SHA-256 hashes, the full profile and the provenance (software
versions, timings), so anyone can tell exactly what was checked. **Ctrl+E** saves the report where you choose. *Verify
▸ Export result JSON…* saves the raw result for scripts.

## 8. Light theme

**T** switches themes, for bright rooms or for screenshots. The image views stay dark in both, as is usual for
reading images.

![The light theme](../assets/guide/10-light.png)

## 9. Using a processing server

Only if your team runs a [mivt server](remote.md). Click the **Local** pill and enter the server's URL and token.
*OK* tests the connection first:

![Choosing where verification runs](../assets/guide/11-location.png)

The pill then turns amber and reads *Remote · host*. Before anything is sent, the app lists the files and the
destination. **Cancel** is the default: if you press Enter, nothing is sent.

![The consent dialog before any upload](../assets/guide/12-consent.png)

Results then name the server as their provider. Everything else, from findings to reports, works the same way.

---

*The screenshots are generated by `build/docs/guide_screenshots.py` from the running app. Run it again after UI
changes.*
