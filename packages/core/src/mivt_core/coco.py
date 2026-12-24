"""COCO JSON export and import for the objects of 2D cases, and an objects CSV.

COCO counts in pixels from the top-left corner of the top-left pixel, so the centre of
pixel (i, j) is (i + 0.5, j + 0.5); mivt stores physical LPS mm, where a pixel centre is
its index mapped through the image geometry. The conversion goes through the case image
in both directions. Only 2D cases take part: COCO has no slices.

Mapping:
  box       <-> annotation with `bbox` and no `segmentation`
  polygon   <-> annotation with a polygon `segmentation` (and its `bbox` and `area`)
  point     <-> annotation with one keypoint (`keypoints` [x, y, 2]); its category lists
                one keypoint name, "point"
  polyline  not exported (COCO has no open lines); the summary counts them
  object tags <-> annotation `attributes` (as written by CVAT); case tags <-> image
                `attributes`
RLE segmentations are skipped on import, with a count in the summary.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path

from mivt_core.io import is_2d_file, read_image
from mivt_core.objects import Obj, ObjectSet

COCO_TOOL = "import:coco"


@dataclass
class Summary:
    images: int = 0
    objects: int = 0
    skipped: dict[str, int] = field(default_factory=dict)
    new_labels: list[str] = field(default_factory=list)
    cases: list[str] = field(default_factory=list)

    def skip(self, why: str, n: int = 1) -> None:
        self.skipped[why] = self.skipped.get(why, 0) + n

    def lines(self) -> list[str]:
        out = [f"{self.objects} object(s) on {self.images} image(s)"]
        if self.new_labels:
            out.append("new labels: " + ", ".join(self.new_labels))
        out += [f"skipped {n}: {why}" for why, n in sorted(self.skipped.items())]
        return out


class _Grid:
    """Physical LPS mm <-> COCO pixel coordinates for one 2D image."""

    def __init__(self, path: Path):
        img = read_image(path)
        if img.GetDimension() == 3:
            img = img[:, :, 0]
        self.img = img
        self.width, self.height = img.GetSize()[:2]

    def to_px(self, p) -> tuple[float, float]:
        i, j = self.img.TransformPhysicalPointToContinuousIndex((float(p[0]), float(p[1])))
        return round(i + 0.5, 3), round(j + 0.5, 3)

    def to_mm(self, x: float, y: float) -> tuple[float, float, float]:
        px, py = self.img.TransformContinuousIndexToPhysicalPoint((x - 0.5, y - 0.5))
        return round(px, 4), round(py, 4), 0.0


def _is_2d_case(ref) -> bool:
    return ref.image is not None and Path(ref.image).is_file() and is_2d_file(ref.image)


def export_coco(project, out: str | Path, accepted_only: bool = False) -> Summary:
    """The latest objects of every 2D case as one COCO file. Image `file_name`s are relative
    to the project's data folder."""
    s = Summary()
    labels = project.config.labels
    has_points = set()
    images, anns = [], []
    for n, c in enumerate(project.cases, 1):
        if accepted_only and c.state != "accepted":
            continue
        if not _is_2d_case(c.ref):
            if c.latest and c.latest.objects:
                s.skip("objects on 3D cases (COCO is 2D)")
            continue
        objs = project.objects(c.id)
        g = _Grid(c.ref.image)
        try:
            name = Path(c.ref.image).relative_to(project.data_dir).as_posix()
        except ValueError:
            name = Path(c.ref.image).name
        image = {"id": n, "file_name": name, "width": g.width, "height": g.height}
        if objs.tags:
            image["attributes"] = dict(objs.tags)
        images.append(image)
        s.images += 1
        for o in objs.objects:
            if o.kind == "polyline":
                s.skip("polylines (COCO has no open lines)")
                continue
            px = [g.to_px(p) for p in o.points]
            xs, ys = [p[0] for p in px], [p[1] for p in px]
            a = {"id": len(anns) + 1, "image_id": n, "category_id": o.label, "iscrowd": 0}
            if o.kind == "point":
                # a point covers its pixel: the bbox is that pixel, so viewers can show it
                a.update(keypoints=[px[0][0], px[0][1], 2], num_keypoints=1,
                         bbox=[px[0][0] - 0.5, px[0][1] - 0.5, 1, 1], area=1)
                has_points.add(o.label)
            else:
                x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
                if o.kind == "box":  # box corners are positions, like COCO's
                    area = (x1 - x0) * (y1 - y0)
                else:
                    flat = [v for p in px for v in p]
                    area = abs(sum(xs[i] * ys[i - 1] - xs[i - 1] * ys[i]
                                   for i in range(len(xs)))) / 2
                    a["segmentation"] = [flat]
                a.update(bbox=[round(x0, 3), round(y0, 3), round(x1 - x0, 3),
                               round(y1 - y0, 3)], area=round(area, 3))
            if o.tags:
                a["attributes"] = dict(o.tags)
            a["mivt_id"] = o.id
            anns.append(a)
            s.objects += 1
        s.cases.append(c.id)
    used = sorted({a["category_id"] for a in anns} | set(labels))
    cats = []
    for v in used:
        cat = {"id": v, "name": labels[v].name if v in labels else f"label_{v}",
               "supercategory": (labels[v].group if v in labels else None) or ""}
        if v in has_points:
            cat.update(keypoints=["point"], skeleton=[])
        cats.append(cat)
    doc = {"info": {"description": project.config.name, "version": "1",
                    "contributor": "mivt"},
           "images": images, "annotations": anns, "categories": cats}
    Path(out).write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n",
                         encoding="utf-8")
    return s


def import_coco(project, path: str | Path, author: str) -> Summary:
    """Add the annotations of a COCO file to the matching 2D cases, as one new version per
    case (tool "import:coco"). Images match cases by file name; categories match labels by
    name, and unknown names are added to the schema. Objects already on a case are kept."""
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    s = Summary()
    by_name = {Path(c.ref.image).name.lower(): c for c in project.cases if _is_2d_case(c.ref)}
    names = {lab.name.lower(): v for v, lab in project.config.labels.items()}
    cat_label = {}
    for cat in doc.get("categories", []):
        v = names.get(str(cat["name"]).lower())
        if v is None:
            v = project.add_label(str(cat["name"]))
            names[str(cat["name"]).lower()] = v
            s.new_labels.append(str(cat["name"]))
        cat_label[cat["id"]] = v
    anns: dict[int, list[dict]] = {}
    for a in doc.get("annotations", []):
        anns.setdefault(a["image_id"], []).append(a)
    obj_tags = {n for n, t in project.config.tags.items() if t.scope == "object"}
    case_tags = {n for n, t in project.config.tags.items() if t.scope == "case"}

    def tags(attrs, allowed) -> dict[str, str]:
        out = {}
        for k, v in (attrs or {}).items():
            t = project.config.tags.get(k)
            if k in allowed and t is not None and str(v) in t.values:
                out[k] = str(v)
            else:
                s.skip(f"attribute {k} (not a project tag or value)")
        return out

    for image in doc.get("images", []):
        c = by_name.get(Path(str(image["file_name"])).name.lower())
        if c is None:
            s.skip("images with no case of that file name")
            continue
        g = _Grid(c.ref.image)
        current = project.objects(c.id)
        new = list(current.objects)
        nid = int(current.next_id())
        added = 0
        for a in anns.get(image["id"], []):
            label = cat_label.get(a["category_id"])
            if label is None:
                s.skip("annotations with an unknown category")
                continue
            t = tags(a.get("attributes"), obj_tags)
            made: list[Obj] = []
            seg = a.get("segmentation")
            if isinstance(seg, dict):
                s.skip("RLE masks (import them as masks instead)")
                continue
            if seg:
                for ring in seg:
                    pts = [g.to_mm(ring[i], ring[i + 1]) for i in range(0, len(ring) - 1, 2)]
                    if len(pts) >= 3:
                        made.append(Obj(id="0", kind="polygon", label=label, points=pts,
                                        axis=2, tags=t))
            elif a.get("keypoints"):
                k = a["keypoints"]
                for i in range(0, len(k) - 2, 3):
                    if k[i + 2] > 0:
                        made.append(Obj(id="0", kind="point", label=label,
                                        points=[g.to_mm(k[i], k[i + 1])], tags=t))
            elif a.get("bbox"):
                x, y, w, h = a["bbox"]
                made.append(Obj(id="0", kind="box", label=label, axis=2, tags=t,
                                points=[g.to_mm(x, y), g.to_mm(x + w, y + h)]))
            for o in made:
                new.append(o.model_copy(update={"id": str(nid)}))
                nid += 1
                added += 1
        ctags = {**current.tags, **tags(image.get("attributes"), case_tags)}
        if added or ctags != current.tags:
            project.save_objects(c.id, ObjectSet(objects=new, tags=ctags), author, COCO_TOOL,
                                 note=f"from {Path(path).name}")
            s.cases.append(c.id)
        s.images += 1
        s.objects += added
    return s


def export_objects_csv(project, out: str | Path) -> Path:
    """One row per object of every case's latest version: kind, label, bounding box in mm
    (the image's physical coordinates) and one column per object tag."""
    out = Path(out)
    obj_tags = [n for n, t in project.config.tags.items() if t.scope == "object"]
    labels = project.config.labels
    with open(out, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["case", "version", "object", "kind", "label", "label_name", "points",
                    "x0_mm", "y0_mm", "z0_mm", "x1_mm", "y1_mm", "z1_mm",
                    *(f"tag:{n}" for n in obj_tags)])
        for c in project.cases:
            if not (c.latest and c.latest.objects):
                continue
            for o in project.objects(c.id).objects:
                lo, hi = o.lo, o.hi
                w.writerow([c.id, c.latest.id, o.id, o.kind, o.label,
                            labels[o.label].name if o.label in labels else "", len(o.points),
                            *(round(float(v), 3) for v in lo), *(round(float(v), 3) for v in hi),
                            *(o.tags.get(n, "") for n in obj_tags)])
    return out
