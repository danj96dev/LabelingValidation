# 2D images

mivt also works on 2D medical images: radiographs, photos (dermatology, wounds, endoscopy stills), and slide or
microscope snapshots. They open, verify and label like volumes, with three differences:

- **One large view** instead of four. A photo has no patient orientation, so there are no L/R/A/P letters and
  no 3D view.
- **Colour** images are shown in colour. Tools that look at intensity (grow, intensity range) use their brightness.
- **Pixels instead of millimetres** when the file has no pixel spacing, which is the case for PNG and JPEG.
  Sizes and distances are then reported in pixels everywhere, never in mm.

!!! note "What is supported"
    Supported:

    - PNG, JPEG, TIFF and BMP images, greyscale (8 or 16 bit) or colour;
    - single DICOM images (X-ray and the like): pixel spacing from the header, and MONOCHROME1 images shown inverted;
    - masks as PNG, TIFF or BMP label images, including the common 0/255 "binary" masks;
    - case folders and flat folders of images (below).

    Not yet supported: multi-frame images (cine, video), very large slides (whole-slide pathology), and TIFF
    resolution tags as pixel spacing.

    Boxes, points, polygons and tags, with COCO export and import, are described in
    [Boxes, points and tags](objects.md). The demo data has some: a box around each heart and lesion and a
    landmark at the top of each lung, drawn over the images below.

The screenshots use synthetic images: chest-like radiographs and skin photos. You can make the same data:

```sh
uv run mivt demo-data images --2d
uv run mivt project init image-labels --data images --import-predictions
```

## Folder layout

2D datasets usually come as one folder of images, with the masks in a second folder. mivt opens that as it is:

```text
images/
  profile.toml              optional: labels and limits
  xray_001.png              one case per image, named by the file name
  xray_002.png
  skin_001.jpg
  masks/                    predictions with the same names (also: labels, predictions, segmentations)
    xray_001.png
    skin_001.png
  reference/                reference masks, if any (also: references, gt, ground_truth)
    xray_001.png
```

Folder-per-case datasets work as for volumes, with `image.png` (or `.jpg`, `.tif`, …), `prediction.png` and
`reference.png` in each case folder. A single DICOM image goes in its case folder like a series.

- **Masks** are greyscale label images: 0 is background and 1, 2, 3, … are labels. PNG, TIFF and BMP are accepted.
  JPEG is not, because it changes pixel values when it compresses.
- **0/255 masks** (a single structure saved as black and white) are read as label 1. The status bar and the
  verification result say so.
- **Colour masks** (each label painted in a colour) are refused: convert them to label values first.
- Images without masks are cases to label from scratch, as with volumes.

## Review

A 2D case opens in one view. The status bar says what the image is: format, colour, size in pixels, and whether
it has a pixel spacing.

![A radiograph with a shifted lung: one view, results in pixels](../assets/guide/images/i01-radiograph.png)

![The status bar: PNG, 288 × 320 px, no pixel spacing](../assets/guide/images/i03-status.png)

Everything else works as for volumes. Verification compares the prediction with the reference, the agreement
overlay shows missed pixels (red hatching) and extra pixels (amber hatching), and findings jump to where they are.
The **inspector** shows sizes and distances in pixels for PNG and JPEG images:

![Sizes and HD95 in pixels](../assets/guide/images/i02-inspector.png)

Colour images are shown as they are. Window and level (drag with the right mouse button; `W` resets them) work
as contrast and brightness:

![A colour photo with a lesion label](../assets/guide/images/i04-photo.png)

## Label

Label mode works on 2D images with the same tools: brush, eraser, fill, grow, the intensity range and label
clean-up. Tools that need slices are off: the 3D brush, growing in 3D and fill between slices.

Here the imported lesion mask was off by a few pixels. It was cleared (right-click the label ▸ *Clear*) and drawn
again with one click of **Grow** (`G`) in the lesion, then saved:

![Clip: Label mode, clear the lesion, Grow, one click, Ctrl+S](../assets/guide/clips/c05-images.webp)

![One click with Grow fills the lesion](../assets/guide/images/i05-grown.png)

The label list shows each label's size in pixels, or in mm² when the image has a pixel spacing:

![Label sizes in pixels](../assets/guide/images/i06-label-panel.png)

**Saving** (`Ctrl+S`) stores the mask as the next version of the case, a PNG on the image's pixel grid
(`v0002.seg.png`). Versions can be compared, submitted and reviewed as described in
[Labeling projects](projects.md).

![The corrected mask saved as version v0002](../assets/guide/images/i07-saved.png)

## Pixels and millimetres

| Image | Pixel spacing | Sizes | Distances |
|---|---|---|---|
| PNG, JPEG, BMP | none | px | px |
| TIFF | none (resolution tags are not read) | px | px |
| DICOM image with Pixel Spacing | from the header | mm² | mm |
| DICOM image with only Imager Pixel Spacing | at the detector, so it includes geometric magnification | mm² | mm |
| 2D NIfTI, NRRD, MHA | from the header | mm² | mm |

When there is no spacing:

- results carry `space.spacing_known = false`, and the distances are in `hd_px`, `hd95_px` and `assd_px`. The mm
  fields are empty. See the [metric specification](../reference/metrics.md#met-2d-2d-images-and-pixel-units).
- profile limits in mm (`hd95_max_mm`, …) are not applied, and an info finding says so. Limits in pixels
  (`hd95_max_px`, …) are applied. See the [profile reference](../reference/profile.md).
- the NSD tolerance is `nsd_tolerance_px` (default 2 pixels).

From the command line:

```sh
uv run mivt verify images/masks/xray_002.png --image images/xray_002.png \
    --reference images/reference/xray_002.png --profile images/profile.toml
```

```text
verdict: FAIL  (2 errors, 0 warnings)
2D image: no pixel spacing, lengths in pixels
  [1] right lung        11138.00 px  dice 0.8525  hd95 9.00 px  nsd 0.036
  ...
  ERROR   compare.dice: right lung: dice 0.8525 fails >= 0.9
  ERROR   compare.hd95_px: right lung: hd95_px 9 fails <= 6.0
```
