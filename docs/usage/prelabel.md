# Pre-label with a model

Painting every structure from scratch is slow. When a segmentation model exists for your data, mivt runs it on
each case and saves the result as the case's first version. The annotator then corrects it instead of starting
from an empty mask, and the review works as before.

![Clip: Label ▸ Pre-label with model…, all six unlabelled cases, the queue fills, then J through the cases](../assets/guide/clips/c09-prelabel.webp)

Models run **on this computer**, on the CPU, with [ONNX Runtime](https://onnxruntime.ai) (the choice is
recorded in [ADR 0002](../decisions/0002-optional-torch.md)). Nothing is uploaded. Any model exported to ONNX
works, whichever framework trained it, as long as a model card says how to feed it.

!!! warning "Not for diagnostic use"
    A pre-label is a starting point for an annotator. It is saved, shown and exported like any other version,
    and is labelled with the model that made it everywhere.

The screenshots use synthetic CT cases and a **demo model**, built into mivt so the flow can be tried without a
trained network. It thresholds the image and takes a majority vote: good enough for the phantom, useless on
real scans. You can make the same data:

```sh
mivt demo-data scans --cases 6 --images-only
mivt demo-data models/demo-threshold --model
mivt project init ct-prelabel --data scans
```

## 1. A model is a folder

```text
models/liver-v3/
  model.onnx        the network, exported to ONNX
  model.toml        the model card: what it outputs and how to feed it
```

The card of the demo model:

```toml
schema_version = "1"
id = "mivt-demo-threshold"
version = "1"
name = "Demo threshold (not a trained model)"
description = "Thresholds the CT phantom of mivt demo-data, with a majority vote. A demo."
license = "same as mivt"
dims = 3
orientation = "LPS"
output = "labels"

[labels]
1 = "sphere"
2 = "box"
```

A card for a typical trained CT model, with every field mivt reads:

```toml
schema_version = "1"
id = "liver"                    # letters, digits, . _ -
version = "3"
name = "Liver and tumour, portal venous CT"
description = "Trained on ... ; validated on ..."
license = "proprietary, licensed to ..."
task = "segmentation"
file = "model.onnx"             # the default
dims = 3                        # 3: volumes; 2: one slice at a time (and 2D images)
orientation = "RAS"             # axis order the model was trained on: LPS or RAS
spacing = [0.8, 0.8, 2.5]       # resample to this spacing (x, y, z mm) first; leave out to keep the image's
patch = [64, 160, 160]          # sliding window (z, y, x); leave out to feed the whole image
overlap = 0.25                  # how much windows overlap, 0 to below 1
output = "scores"               # scores: one channel per class (argmax by mivt); labels: a label map

[intensity]
mode = "window"                 # none, window (clip to [lo, hi], scale to 0..1) or zscore
window = [-200, 300]

[labels]                        # output value -> label name; 0 is background
1 = "liver"
2 = "liver tumour"
```

mivt checks the card before anything runs and refuses a card with a missing or unknown field, a patch of the
wrong length, or label values outside 1–199.

**What the model receives.** A float32 array shaped `(1, 1, z, y, x)` (`(1, 1, y, x)` for `dims = 2`). mivt
reads the image, turns a colour image into grey, inverts MONOCHROME1 radiographs, reorients to `orientation`,
resamples to `spacing` and normalises intensities as the card says. For `output = "scores"` the model returns
`(1, classes, ...)` and mivt takes the argmax, averaging scores where windows overlap. The label map goes back
onto the case's own grid (nearest neighbour), so it saves as a version like any mask. Output values not in
`[labels]` are dropped and reported.

## 2. Run it on a project

Open the project, then choose *Label ▸ Pre-label with model…* and the model folder. mivt reads the card and asks
which cases to run:

![The scope question: the model's name, version and labels; all cases without a version, or this case](../assets/guide/prelabel/p02-scope.png)

- **All cases without a version** is the usual choice at the start of a batch. Cases already labelled are left
  alone.
- **This case** runs the model on the case on screen, even if it has versions: the pre-label becomes a new
  version on top.

The run happens in the background. The status bar shows the case and how far the model is, and **Esc** stops
after the case in hand. You can keep looking at cases meanwhile.

![The status bar during a run: case 6 of 6, 90 %, Esc stops](../assets/guide/prelabel/p03-progress.png)

Each finished case appears in the queue as *in progress* with its new version. The model's label names are
matched to the project's labels **by name**. A name the project does not have yet is added to the schema, with the next free
value.

| Before | After |
|---|---|
| ![Six unlabelled cases in Label mode, no labels yet](../assets/guide/prelabel/p01-unlabelled.png) | ![case_002 pre-labelled: sphere and box in the label list, v0001 made with model:mivt-demo-threshold@1](../assets/guide/prelabel/p04-prelabelled.png) |

The window remembers the last model folder.

## 3. Correct and submit

A pre-label is an ordinary first version. Correct it with the [Label mode tools](labeling.md#4-paint), save
(**Ctrl+S**) and submit (**Ctrl+Enter**). HISTORY names the model that made the first version, as
`model:<id>@<version>`:

![HISTORY: v0001 by annotator, made with model:mivt-demo-threshold@1](../assets/guide/prelabel/p05-history.png)

The version's note says which model ran and how many voxels each label got, for example
`pre-label by Demo threshold (not a trained model): sphere 33603, box 8408`.

## 4. How much did the model need correcting?

The review CSV (*Review ▸ Export review CSV…* or `mivt project export`) has two more columns for pre-labelled
cases:

| Column | Content |
|---|---|
| `prelabel_model` | the model of the case's first model version, as `id@version` |
| `prelabel_dice_min` | the lowest per-label Dice between that pre-label and the latest version: `1.0000` when nobody changed it, lower the more was corrected |

Sorted by `prelabel_dice_min`, it shows which cases the model got wrong, and whether a new model version
needs less correction than the old one.

## Command line

```sh
mivt project prelabel ct-prelabel --model models/demo-threshold
```

```text
case_001: v0001  pre-label by Demo threshold (not a trained model): sphere 33603, box 8408
case_002: v0001  pre-label by Demo threshold (not a trained model): sphere 39298, box 8406
...
```

By default it runs on every case without a version. Name cases with `--case` (repeatable) to run on those, even
if they have versions. A model on a single image, without a project:

```sh
mivt predict scans/case_001/image.nii.gz --model models/demo-threshold --out case_001-prelabel.nii.gz
```

```text
Demo threshold (not a trained model) (mivt-demo-threshold@1), 0.17 s -> case_001-prelabel.nii.gz
  sphere               33603 voxels
  box                  8408 voxels
```

`--series-uid` chooses a series of a DICOM folder, as for [verify](verify.md).

```text
mivt project prelabel FOLDER --model DIR [--case ID ...] [--author NAME]
mivt predict IMAGE --model DIR --out MASK [--series-uid UID]
mivt demo-data OUT --model                      # the demo model
```

## Limits in this version

- Models run on the CPU of this computer. A server connection does not run them: `segmentation.predict` is
  refused by remote servers, so nothing leaves the machine. Running models on a server, and GPUs, come with
  multi-user work (L8).
- One input channel: multi-sequence MRI models (T1 + T2 + FLAIR) are not supported yet.
- Click-to-segment (a click or box prompts the model on the spot) is not built yet. It depends on the choice of
  model.
