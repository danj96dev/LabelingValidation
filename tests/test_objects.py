"""L6 core: objects (boxes, points, polygons, polylines) and tags: the model, matching,
project storage and verification."""

import csv
import json

import numpy as np
import pytest
import SimpleITK as sitk

from mivt_core.cli import main
from mivt_core.dataset import discover
from mivt_core.objects import (
    Obj,
    ObjectSet,
    box_iou,
    match,
    polygon_area,
    polygon_iou,
    read_objects,
    write_objects,
)
from mivt_core.profile import ObjectRules, Profile
from mivt_core.project import Project, ProjectError
from mivt_core.verify import verify_case


def box(oid, x0, y0, x1, y1, label=1, **kw):
    return Obj(id=oid, kind="box", label=label, points=[(x0, y0, 0), (x1, y1, 0)], axis=2,
               **kw)


def pt(oid, x, y, label=1):
    return Obj(id=oid, kind="point", label=label, points=[(x, y, 0)])


def poly(oid, pts, label=1, kind="polygon"):
    return Obj(id=oid, kind=kind, label=label, points=[(x, y, 0) for x, y in pts], axis=2)


def write2d(path, arr):
    sitk.WriteImage(sitk.GetImageFromArray(arr), str(path))
    return path


@pytest.mark.req("OBJ-1")
def test_model_rules_and_file_roundtrip(tmp_path):
    with pytest.raises(ValueError, match="needs 2 points"):
        Obj(id="1", kind="box", label=1, points=[(0, 0, 0)])
    with pytest.raises(ValueError, match="give its axis"):
        Obj(id="1", kind="polygon", label=1, points=[(0, 0, 0), (1, 0, 0), (1, 1, 0)])
    with pytest.raises(ValueError, match="one slice"):
        Obj(id="1", kind="polyline", label=1, points=[(0, 0, 0), (1, 0, 1)], axis=2)
    with pytest.raises(ValueError, match="unique"):
        ObjectSet(objects=[pt("1", 0, 0), pt("1", 1, 1)])
    s = ObjectSet(objects=[box("1", 0, 0, 10, 5, tags={"grade": "2"}), pt("2", 3, 4),
                           poly("3", [(0, 0), (4, 0), (4, 3)])], tags={"quality": "good"})
    assert s.next_id() == "4"
    assert read_objects(write_objects(s, tmp_path / "a.objects.json")) == s
    assert not ObjectSet() and s


@pytest.mark.req("OBJ-2")
def test_iou_and_matching():
    a, b = box("a", 0, 0, 10, 10), box("b", 5, 0, 15, 10)
    assert box_iou(a, b) == pytest.approx(50 / 150)       # flat boxes: one pixel thick
    assert box_iou(a, a) == pytest.approx(1.0)
    sq = poly("p", [(0, 0), (10, 0), (10, 10), (0, 10)])
    half = poly("q", [(5, 0), (15, 0), (15, 10), (5, 10)])
    assert polygon_area(sq) == pytest.approx(100)
    assert polygon_iou(sq, half) == pytest.approx(1 / 3, abs=0.01)
    other_slice = Obj(id="r", kind="polygon", label=1, axis=2,
                      points=[(0, 0, 3), (10, 0, 3), (10, 10, 3)])
    assert polygon_iou(sq, other_slice) == 0

    # greedy: the best pair first, each object used once
    m = match([box("p1", 0, 0, 10, 10), box("p2", 50, 50, 60, 60)],
              [box("r1", 1, 0, 11, 10), box("r2", 100, 100, 110, 110)], "box")
    assert [(p.id, r.id) for p, r, _ in m["pairs"]] == [("p1", "r1")]
    assert [o.id for o in m["missed"]] == ["r2"] and [o.id for o in m["extra"]] == ["p2"]
    m = match([pt("p", 0, 0), pt("q", 20, 0)], [pt("r", 3, 4)], "point", point_tolerance=5)
    assert [(p.id, d) for p, _, d in m["pairs"]] == [("p", 5.0)]


@pytest.mark.req("OBJ-3")
def test_project_stores_objects_and_tags(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    write2d(data / "a.png", np.zeros((40, 50), np.uint8))
    write2d(data / "b.png", np.zeros((40, 50), np.uint8))
    p = Project.create(tmp_path / "proj", data)
    p.add_label("lesion")
    p.set_tag("quality", ["good", "blurry"])
    p.set_tag("grade", ["1", "2", "3"], scope="object")
    with pytest.raises(ProjectError, match="letters"):
        p.set_tag("bad name", ["x"])
    reopened = Project.open(tmp_path / "proj")
    assert reopened.config.tags["grade"].scope == "object"
    assert reopened.config.tags["quality"].values == ["good", "blurry"]

    objs = ObjectSet(objects=[box("1", 2, 2, 12, 9, tags={"grade": "2"})],
                     tags={"quality": "good"})
    v1 = p.save_objects("a", objs, "ann", "desktop")       # no mask yet: an empty one
    assert v1.file == "v0001.seg.png" and v1.objects == "v0001.objects.json"
    assert not sitk.GetArrayFromImage(sitk.ReadImage(str(p.version_path("a")))).any()
    assert p.objects("a") == objs
    # a mask-only save keeps the objects; an objects save keeps the mask
    v2 = p.save_version("a", p.version_path("a"), "ann", "desktop")
    assert v2.objects == "v0001.objects.json" and p.objects("a") == objs
    v3 = p.save_objects("a", ObjectSet(), "ann", "desktop")
    assert p.objects("a") == ObjectSet() and p.objects("a", "v0002") == objs
    assert v3.sha256 == v2.sha256
    assert p.display_ref("a").prediction_objects.name == "v0003.objects.json"

    for bad, why in ((ObjectSet(objects=[box("1", 0, 0, 1, 1, label=7)]), "not in the schema"),
                     (ObjectSet(tags={"quality": "great"}), "not a value"),
                     (ObjectSet(tags={"grade": "1"}), "no case tag"),
                     (ObjectSet(objects=[box("1", 0, 0, 1, 1, tags={"quality": "good"})]),
                      "no object tag")):
        with pytest.raises(ProjectError, match=why):
            p.save_objects("b", bad, "ann", "desktop")

    p.save_objects("b", ObjectSet(objects=[pt("1", 3, 3), pt("2", 9, 9)],
                                  tags={"quality": "blurry"}), "ann", "desktop")
    rows = list(csv.DictReader(open(p.export_csv(tmp_path / "s.csv"), encoding="utf-8")))
    assert [(r["case"], r["objects"], r["tag:quality"]) for r in rows] == [
        ("a", "0", ""), ("b", "2", "blurry")]


def _case(folder, pred_objs, ref_objs, mask_label=0):
    folder.mkdir(parents=True)
    img = np.zeros((60, 80), np.uint8)
    write2d(folder / "image.png", img)
    m = img.copy()
    m[10:20, 10:20] = mask_label
    write2d(folder / "prediction.png", m)
    write_objects(pred_objs, folder / "prediction.objects.json")
    write_objects(ref_objs, folder / "reference.objects.json")
    return folder


@pytest.mark.req("OBJ-4")
def test_verify_matches_objects_and_tags(tmp_path):
    ref = ObjectSet(objects=[box("1", 10, 10, 30, 30, tags={"grade": "2"}),
                             box("2", 50, 10, 70, 30), pt("3", 40, 50, label=2),
                             poly("4", [(0, 0), (5, 0), (5, 5)], kind="polyline")],
                    tags={"quality": "good"})
    pred = ObjectSet(objects=[box("1", 11, 10, 31, 30, tags={"grade": "3"}),
                              box("9", 10, 40, 20, 50), pt("5", 42, 50, label=2)],
                     tags={"quality": "good"})
    case = _case(tmp_path / "c1", pred, ref)
    r = verify_case(case / "prediction.png", image=case / "image.png",
                    prediction_objects=case / "prediction.objects.json",
                    reference_objects=case / "reference.objects.json")
    assert r.schema_version == "3" and r.verdict == "fail"
    boxes = next(o for o in r.objects if o.kind == "box")
    assert (boxes.n_pred, boxes.n_ref, boxes.matched) == (2, 2, 1)
    assert boxes.precision == 0.5 and boxes.recall == 0.5
    assert boxes.mean_iou == pytest.approx(19 * 20 / (2 * 400 - 19 * 20))
    points = next(o for o in r.objects if o.kind == "point")
    assert points.mean_distance == pytest.approx(2.0) and points.recall == 1
    line = next(o for o in r.objects if o.kind == "polyline")
    assert (line.n_pred, line.n_ref, line.matched) == (0, 1, None)
    checks = {(f.check, f.severity) for f in r.findings}
    assert {("objects.missed", "error"), ("objects.extra", "error"),
            ("tags.mismatch", "error")} <= checks
    missed = next(f for f in r.findings if f.check == "objects.missed")
    assert missed.location_mm == [60.0, 20.0, 0.0]          # the missed box's centre
    grade = next(t for t in r.tags if t.name == "grade")
    assert (grade.scope, grade.agree, grade.total) == ("object", 0, 1)
    quality = next(t for t in r.tags if t.name == "quality")
    assert (quality.agree, quality.total) == (1, 1)
    assert {f.check for f in r.findings if f.severity == "error"} == {
        "objects.missed", "objects.extra", "tags.mismatch"}
    assert sum(f.check == "tags.mismatch" for f in r.findings) == 1
    from mivt_core.report import render_html

    html = render_html(r, include_snapshots=False)
    assert "<h2>Objects</h2>" in html and "1 of 1 matched objects agree" not in html
    assert "0 of 1 matched objects agree" in html and '<td class="num">0.500</td>' in html

    # rates allowed: single misses become warnings, the limit decides
    prof = Profile(objects=ObjectRules(recall_min=0.5, precision_min=0.6))
    r = verify_case(case / "prediction.png", profile=prof,
                    prediction_objects=case / "prediction.objects.json",
                    reference_objects=case / "reference.objects.json")
    sev = {f.check: f.severity for f in r.findings}
    assert sev["objects.missed"] == "warning" and sev["objects.extra"] == "warning"
    assert sev["objects.precision"] == "error" and "objects.recall" not in sev
    assert [i.role for i in r.provenance.inputs] == ["prediction", "prediction_objects",
                                                     "reference_objects"]


@pytest.mark.req("OBJ-4")
def test_required_label_drawn_as_objects_is_not_missing(tmp_path):
    objs = ObjectSet(objects=[box("1", 10, 10, 30, 30, label=1)])
    case = _case(tmp_path / "c", objs, objs)
    from mivt_core.profile import LabelSpec

    prof = Profile(labels={1: LabelSpec(name="lesion"), 2: LabelSpec(name="other")})
    r = verify_case(case / "prediction.png", profile=prof,
                    prediction_objects=case / "prediction.objects.json")
    missing = [f.label for f in r.findings if f.check == "labels.missing"]
    assert missing == [2]
    assert r.objects[0].n_ref is None and r.objects[0].n_pred == 1


@pytest.mark.req("OBJ-5")
def test_dataset_discovery_and_cli(tmp_path, capsys):
    ref = ObjectSet(objects=[pt("1", 5, 5)])
    _case(tmp_path / "ds" / "c1", ref, ref)
    (c,), _ = discover(tmp_path / "ds")
    assert c.prediction_objects.name == "prediction.objects.json"
    assert c.reference_objects.name == "reference.objects.json"

    flat = tmp_path / "flat"
    (flat / "masks").mkdir(parents=True)
    write2d(flat / "x1.png", np.zeros((20, 20), np.uint8))
    write2d(flat / "masks" / "x1.png", np.zeros((20, 20), np.uint8))
    write_objects(ref, flat / "masks" / "x1.objects.json")
    (f,), _ = discover(flat)
    assert f.prediction_objects.name == "x1.objects.json" and f.reference_objects is None

    out = tmp_path / "r.json"
    code = main(["verify", str(c.prediction), "--objects", str(c.prediction_objects),
                 "--reference-objects", str(c.reference_objects), "--inline",
                 "--out", str(out)])
    assert code == 0
    assert "1 point  vs 1 reference, 1 matched" in capsys.readouterr().out
    assert json.loads(out.read_text())["objects"][0]["recall"] == 1.0


def _coco_project(tmp_path, name="proj"):
    data = tmp_path / f"{name}-data"
    data.mkdir()
    write2d(data / "a.png", np.zeros((40, 60), np.uint8))   # no spacing: mm are pixels
    write2d(data / "b.png", np.zeros((40, 60), np.uint8))
    p = Project.create(tmp_path / name, data)
    p.add_label("lesion")
    p.add_label("marker")
    p.set_tag("grade", ["1", "2"], scope="object")
    p.set_tag("quality", ["good", "blurry"])
    return p


@pytest.mark.req("OBJ-6")
def test_coco_export_import_roundtrip(tmp_path, capsys):
    from mivt_core.coco import export_coco, export_objects_csv, import_coco

    p = _coco_project(tmp_path)
    objs = ObjectSet(objects=[
        # a box around pixels 2..11 x 3..7: corners on pixel edges (centres are integers)
        box("1", 1.5, 2.5, 11.5, 7.5, tags={"grade": "2"}),
        pt("2", 20, 10, label=2),
        poly("3", [(30, 5), (40, 5), (40, 15)]),
        poly("4", [(0, 0), (5, 5)], kind="polyline")], tags={"quality": "blurry"})
    p.save_objects("a", objs, "ann", "desktop")
    out = tmp_path / "coco.json"
    s = export_coco(p, out)
    assert (s.images, s.objects) == (2, 3) and s.skipped == {
        "polylines (COCO has no open lines)": 1}
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert [i["file_name"] for i in doc["images"]] == ["a.png", "b.png"]
    assert doc["images"][0]["attributes"] == {"quality": "blurry"}
    b, k, g = doc["annotations"]
    assert b["bbox"] == [2.0, 3.0, 10.0, 5.0] and b["area"] == 50 and "segmentation" not in b
    assert b["attributes"] == {"grade": "2"}
    assert k["keypoints"] == [20.5, 10.5, 2] and k["category_id"] == 2
    assert g["segmentation"] == [[30.5, 5.5, 40.5, 5.5, 40.5, 15.5]] and g["area"] == 50
    cats = {c["name"]: c for c in doc["categories"]}
    assert cats["marker"]["keypoints"] == ["point"] and "keypoints" not in cats["lesion"]

    # into a new project: the same objects (polylines aside), labels and tags by name
    q = _coco_project(tmp_path, "other")
    doc["categories"].append({"id": 9, "name": "new thing"})
    doc["annotations"].append({"id": 9, "image_id": 2, "category_id": 9,
                               "segmentation": {"counts": "x", "size": [40, 60]}})
    doc["annotations"].append({"id": 10, "image_id": 2, "category_id": 9,
                               "bbox": [0, 0, 4, 4], "attributes": {"colour": "red"}})
    doc["images"].append({"id": 3, "file_name": "nope.png", "width": 1, "height": 1})
    (tmp_path / "in.json").write_text(json.dumps(doc), encoding="utf-8")
    s = import_coco(q, tmp_path / "in.json", "ann")
    assert s.new_labels == ["new thing"] and q.config.labels[3].name == "new thing"
    assert s.skipped == {"RLE masks (import them as masks instead)": 1,
                         "images with no case of that file name": 1,
                         "attribute colour (not a project tag or value)": 1}
    got = q.objects("a")
    assert got.tags == {"quality": "blurry"}
    assert [(o.kind, o.label, o.tags) for o in got.objects] == [
        ("box", 1, {"grade": "2"}), ("point", 2, {}), ("polygon", 1, {})]
    for a_, b_ in zip(got.objects, objs.objects[:3], strict=True):
        assert np.allclose(a_.points, b_.points)
    assert q.case("a").latest.tool == "import:coco"
    assert [o.label for o in q.objects("b").objects] == [3]

    rows = list(csv.DictReader(open(export_objects_csv(q, tmp_path / "o.csv"),
                                    encoding="utf-8")))
    assert [(r["case"], r["kind"], r["label_name"], r["tag:grade"]) for r in rows] == [
        ("a", "box", "lesion", "2"), ("a", "point", "marker", ""),
        ("a", "polygon", "lesion", ""), ("b", "box", "new thing", "")]
    assert (rows[0]["x0_mm"], rows[0]["x1_mm"]) == ("1.5", "11.5")

    # the CLI
    assert main(["project", "tag", str(q.folder), "site", "arm,leg"]) == 0
    assert main(["project", "export-coco", str(q.folder), str(tmp_path / "c2.json")]) == 0
    assert "4 object(s) on 2 image(s)" in capsys.readouterr().out
    assert Project.open(q.folder).config.tags["site"].values == ["arm", "leg"]


@pytest.mark.req("OBJ-6")
def test_coco_uses_image_geometry(tmp_path):
    """A DICOM-like 2D image with spacing and origin: COCO pixels map through it."""
    from mivt_core.coco import _Grid

    img = sitk.GetImageFromArray(np.zeros((40, 60), np.uint8))
    img.SetSpacing((0.5, 0.25))
    img.SetOrigin((10.0, 20.0))
    sitk.WriteImage(img, str(tmp_path / "g.nrrd"))
    g = _Grid(tmp_path / "g.nrrd")
    assert g.to_px((10.0, 20.0, 0)) == (0.5, 0.5)            # centre of the first pixel
    assert g.to_mm(0, 0) == (9.75, 19.875, 0.0)               # its top-left corner


@pytest.mark.req("OBJ-5")
def test_demo_2d_objects_and_import_predictions(tmp_path):
    from mivt_core.phantoms import demo_2d
    from mivt_core.profile import load_profile

    demo_2d(tmp_path / "data")
    cases, prof = discover(tmp_path / "data")
    profile = load_profile(prof)
    assert profile.objects.match_iou == 0.7 and profile.labels[5].name == "landmark"
    verdicts = {}
    for c in cases:
        r = verify_case(c.prediction, image=c.image, reference=c.reference, profile=profile,
                        prediction_objects=c.prediction_objects,
                        reference_objects=c.reference_objects)
        verdicts[c.id] = {f.check for f in r.findings if f.check.startswith("objects.")}
    assert verdicts["xray_001"] == set()                  # no defect: every object matches
    assert verdicts["xray_004"] == {"objects.missed"}     # the heart is missing

    p = Project.create(tmp_path / "proj", tmp_path / "data")
    p.import_predictions("ann")
    objs = p.objects("xray_001")
    assert [(o.kind, o.label) for o in objs.objects] == [("box", 3), ("point", 5), ("point", 5)]
    assert p.case("xray_001").latest.objects == "v0001.objects.json"
