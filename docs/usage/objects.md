# Boxes, points and tags

Masks say which pixels belong to a structure. Many datasets need less, or something else:

- **boxes** around findings, for detection models;
- **points** on landmarks, for keypoint models or measurements;
- **polygons** around a structure when a mask would be overkill;
- **polylines** along a line or a border, such as a catheter;
- **tags**: a class for the whole case (image quality, a diagnosis category) or for a single object (a grade).

mivt draws, verifies and exports these next to the masks. They live in the same project, in the same versions,
with the same undo, review and history.

The screenshots use synthetic 2D images: radiographs with a box around the heart and a landmark at the top of
each lung, and skin photos with a box around the lesion. You can make the same data:

```sh
uv run mivt demo-data images --2d
uv run mivt project init image-labels --data images --import-predictions
uv run mivt project tag image-labels quality good,blurry,artifact
uv run mivt project tag image-labels grade 1,2,3 --scope object
```

!!! note "Scope"
    Objects work on 2D images and on volumes. On a volume, an object lies in the slice it was drawn in: a box
    drawn in an axial slice is a flat rectangle in that slice. Boxes that span several slices, polygon fill into
    the mask, polyline metrics and COCO RLE masks are not supported yet.

## Files

Objects sit next to masks, in a file named after the mask with `.objects.json`:

```text
images/                         a flat folder of 2D images
  xray_001.png
  masks/
    xray_001.png                predicted mask
    xray_001.objects.json       predicted boxes, points, ... (optional)
  reference/
    xray_001.png
    xray_001.objects.json       reference objects (optional)

case_001/                       a folder per case
  image.nii.gz
  prediction.nii.gz
  prediction.objects.json
  reference.objects.json
```

One object per line:

```json
{"schema_version": "1",
 "objects": [
  {"id": "1", "kind": "box", "label": 3, "points": [[123.5, 160.5, 0.0], [198.5, 237.5, 0.0]], "axis": 2, "tags": {}},
  {"id": "2", "kind": "point", "label": 5, "points": [[86.0, 73.0, 0.0]], "axis": null, "tags": {}}
 ],
 "tags": {"quality": "good"}}
```

- `label` is a value from the label schema, as in masks.
- `points` are physical positions in LPS mm, the same space as finding locations. For an image without pixel
  spacing (PNG, JPEG), mm are pixels with (0, 0) at the centre of the top-left pixel.
- `axis` is the slice an object lies in (0 sagittal, 1 coronal, 2 axial, which is also the plane of a 2D image).
  Points have none.
- A box is two opposite corners. Boxes drawn in mivt cover whole pixels, so their corners sit on pixel edges.
- A polygon is closed: its last point joins its first. A polyline is open.
- `tags` on an object are object tags; `tags` at the top are the case tags.

In a project, each version that has objects stores them as `vNNNN.objects.json` beside its mask (see
[project format](../reference/project-format.md)). `import-predictions` brings the predicted objects in with
the predicted masks.

## Review

In Review mode, objects are drawn over the image: predicted objects in their label colour, reference objects in
white. After verification the inspector lists each label and kind with how many reference objects were found,
precision, recall and the fit (the mean IoU of matched boxes and polygons, or the mean distance of matched
points). Missed and extra objects are findings with a location; `N` steps to them as to any other finding.

Here the predicted right lung is shifted, and with it the landmark at its top: the white reference point has no
predicted point within 6 pixels, and the blue predicted point matches nothing.

![A predicted landmark (blue) beside the reference landmark (white)](../assets/guide/objects/o01-review.png)

![Objects in the inspector: the heart box matched, one landmark of two](../assets/guide/objects/o02-findings.png)

## Draw

In Label mode, the second group of the tool rail draws objects with the active label:

| Tool | Key | How |
|---|---|---|
| Box | `X` | Drag in a slice. The box covers every pixel from the one you press to the one you release. |
| Point | `.` | Click. The point sits on the centre of the pixel. |
| Polygon | `P` | Click the corners. A double click, `Enter` or a click on the first point closes it. |
| Polyline | `Shift+P` | Click the points. A double click or `Enter` ends it. |

While a polygon or polyline is being drawn, `Backspace` removes its last point and `Esc` drops it.

![Clip: a box around the lesion, its grade, the case quality, a polygon, Ctrl+S](../assets/guide/clips/c07-objects.webp)

![Dragging a box around the lesion](../assets/guide/objects/o03-drawing-box.png)

![A polygon being drawn: the last segment follows the pointer](../assets/guide/objects/o06-polygon.png)

## Edit and tag

With the **pointer** (`A`), a click on an object selects it. It is drawn bold, with handles at its corners.

- **Drag** the object to move it. Boxes and points move by whole pixels.
- **Drag a handle** to reshape it: a box corner, or a polygon or polyline vertex.
- **`Delete`** removes it.
- **A number key** gives it that label (the same keys pick the active label).
- `Esc` clears the selection. `Shift`+click always moves the crosshair, even over an object.

The **OBJECTS** list under the labels shows every object of the case. A click selects the object and moves the
views to it. **TAGS** below it shows the case tags, and the object tags of the selected object. Pick a value to
set it, or `–` to clear it.

![The selected box with its handles, and its tags](../assets/guide/objects/o04-box-selected.png)

![OBJECTS and TAGS](../assets/guide/objects/o05-panel.png)

Every object change is one step in the case's undo history, shared with mask edits: `Ctrl+Z` undoes the last
change, whether it was a brush stroke or a moved box. **Saving** (`Ctrl+S`) stores the mask and the objects as
the next version. When only objects changed, the mask file is copied unchanged.

![Saved as v0002](../assets/guide/objects/o07-saved.png)

## Tags

Tags are defined in the project, each with its values and its scope: `case` tags classify the whole image or
volume, `object` tags classify one object.

```sh
uv run mivt project tag image-labels quality good,blurry,artifact
uv run mivt project tag image-labels grade 1,2,3 --scope object
```

This writes to `mivt-project.toml`:

```toml
[tags.quality]
values = ["good", "blurry", "artifact"]
scope = "case"

[tags.grade]
values = ["1", "2", "3"]
scope = "object"
```

Running `tag` again with a tag's name replaces its values. Values already set on cases stay in their versions.
A save that uses a tag or a value the project does not define is refused.

## Verify

Objects are verified per label and kind against the reference objects, in the same run as the masks:

- **Boxes and polygons** match when their IoU is at least `match_iou` (default 0.5). Boxes drawn in one slice
  count as one pixel thick, so a box drawn in a slice and the same box in 3D compare the same way.
- **Points** match when they are within `point_tolerance_mm` (default 5 mm), or `point_tolerance_px`
  (default 10) for images without pixel spacing.
- The best pairs are matched first, and each object is used once.
- **Polylines** are counted, not matched.
- **Tags**: case tags must be equal, and object tags must agree on matched pairs.

| Check | When |
|---|---|
| `objects.missed` | a reference object has no match (error; a warning when `recall_min` is set) |
| `objects.extra` | a predicted object matches nothing (error; a warning when `precision_min` is set) |
| `objects.precision`, `objects.recall`, `objects.iou` | below the profile's `precision_min`, `recall_min` or `iou_min` |
| `tags.mismatch` | a case tag differs, or a matched pair disagrees on an object tag |

By default every object must match. A detector that is allowed to miss some findings sets a rate instead:

```toml
[objects]
match_iou = 0.5
recall_min = 0.9
precision_min = 0.8
```

See the [profile reference](../reference/profile.md#objects) and the
[metric specification](../reference/metrics.md#objects).

From the command line, `--objects` and `--reference-objects` add the object files:

```sh
uv run mivt verify images/masks/xray_002.png --image images/xray_002.png \
    --reference images/reference/xray_002.png --profile images/profile.toml \
    --objects images/masks/xray_002.objects.json \
    --reference-objects images/reference/xray_002.objects.json
```

```text
verdict: FAIL  (4 errors, 0 warnings)
2D image: no pixel spacing, lengths in pixels
  ...
  [3] heart               1 box  vs 1 reference, 1 matched  precision 1.000  recall 1.000  IoU 1.000
  [5] landmark            2 points  vs 2 reference, 1 matched  precision 0.500  recall 0.500  distance 0.00 px
  ERROR   compare.dice: right lung: dice 0.8525 fails >= 0.9
  ERROR   compare.hd95_px: right lung: hd95_px 9 fails <= 6.0
  ERROR   objects.missed: landmark: reference point 2 has no predicted point within 6 px
  ERROR   objects.extra: landmark: predicted point 2 matches no reference point within 6 px
```

The result JSON gains `objects` and `tags` (result schema 3, see [verify](verify.md)); the HTML report gains an
Objects table. In the desktop, a case's object files are found and verified with it.

## Export and import

**COCO.** Objects of 2D cases export to one COCO JSON file, and a COCO file imports into a project:

```sh
uv run mivt project export-coco image-labels labels-coco.json          # --accepted: accepted cases only
uv run mivt project import-coco image-labels detections-coco.json
```

| mivt | COCO |
|---|---|
| box | annotation with `bbox` |
| polygon | annotation with a polygon `segmentation`, its `bbox` and `area` |
| point | annotation with one keypoint; its category lists one keypoint, `point` |
| polyline | not exported (COCO has no open lines); the summary counts them |
| object tags, case tags | `attributes` of the annotation, of the image (as CVAT writes them) |

- COCO coordinates are pixels from the top-left corner of the top-left pixel. mivt converts through the image's
  geometry both ways, so images with a pixel spacing or an origin round-trip exactly.
- On import, images match cases by file name and categories match labels by name; a category with a new name is
  added to the label schema. Each case gets one new version (tool `import:coco`) and keeps its existing objects.
- RLE masks, unknown images and attributes that are not project tags are skipped and counted, never silently
  dropped.

**CSV.** `export` writes the review CSV (one row per case, now with an `objects` count and one `tag:<name>` column
per case tag) and, with `--objects`, one row per object:

```sh
uv run mivt project export image-labels --csv review.csv --objects objects.csv
```

```text
case,version,object,kind,label,label_name,points,x0_mm,y0_mm,z0_mm,x1_mm,y1_mm,z1_mm,tag:grade
skin_001,v0001,1,box,4,lesion,2,92.5,59.5,0.0,228.5,176.5,0.0,
xray_001,v0001,1,box,3,heart,2,123.5,160.5,0.0,198.5,237.5,0.0,
```

The columns `x0_mm` … `z1_mm` are each object's bounding box.
