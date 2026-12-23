"""Labeling projects: versions, review states, logs and export (mivt_core.project)."""

import csv
import hashlib

import numpy as np
import pytest

from conftest import write_mask
from mivt_core.cli import main as cli
from mivt_core.phantoms import demo_dataset
from mivt_core.project import PROJECT_FILE, Project, ProjectError


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


@pytest.fixture
def data(tmp_path):
    demo_dataset(tmp_path / "data", n_cases=3)
    return tmp_path / "data"


@pytest.fixture
def proj(tmp_path, data):
    return Project.create(tmp_path / "proj", data)


@pytest.mark.req("PRJ-1")
def test_project_never_touches_the_data_folder(tmp_path, data):
    before = snapshot(data)
    p = Project.create(tmp_path / "proj", data)
    p.import_predictions("ann")
    p.submit("case_001", "ann")
    p.accept("case_001", "rev", "fine")
    p.comment("case_002", "rev", "look at the edge", (1.0, 2.0, 3.0))
    p.export_csv(tmp_path / "out.csv")
    assert snapshot(data) == before
    assert (tmp_path / "proj" / PROJECT_FILE).is_file()
    assert p.config.data == "../data"  # relative: project and data can move together
    assert {lab.name for lab in p.config.labels.values()} == {"sphere", "box"}  # from profile


def test_create_refuses_a_used_folder(tmp_path, data):
    (tmp_path / "busy").mkdir()
    (tmp_path / "busy" / "x.txt").write_text("x")
    with pytest.raises(ProjectError, match="not empty"):
        Project.create(tmp_path / "busy", data)
    with pytest.raises(ProjectError, match="no such data folder"):
        Project.create(tmp_path / "p2", tmp_path / "missing")


@pytest.mark.req("PRJ-2")
def test_versions_are_never_overwritten(proj, data):
    v1 = proj.save_version("case_001", data / "case_001" / "prediction.nii.gz", "ann",
                           "import:prediction")
    v1_bytes = proj.version_path("case_001", "v0001").read_bytes()
    v2 = proj.save_version("case_001", data / "case_002" / "prediction.nii.gz", "bob", "brush",
                           note="second")
    assert (v1.id, v1.parent, v2.id, v2.parent) == ("v0001", None, "v0002", "v0001")
    assert proj.version_path("case_001", "v0001").read_bytes() == v1_bytes
    assert v2.author == "bob" and v2.tool == "brush" and v2.time
    for v in (v1, v2):
        f = proj.version_path("case_001", v.id)
        assert hashlib.sha256(f.read_bytes()).hexdigest() == v.sha256
    reopened = Project.open(proj.folder)
    assert [v.id for v in reopened.case("case_001").versions] == ["v0001", "v0002"]
    assert reopened.display_ref("case_001").prediction.name == "v0002.seg.nii.gz"


@pytest.mark.req("PRJ-3")
@pytest.mark.parametrize("change", ["size", "spacing", "origin", "direction"])
def test_mask_on_another_grid_is_refused(proj, tmp_path, change):
    import SimpleITK as sitk

    ref = sitk.ReadImage(str(proj.case("case_001").ref.image))
    shape = ref.GetSize()[::-1]
    kw = {"spacing": ref.GetSpacing(), "origin": ref.GetOrigin(),
          "direction": ref.GetDirection()}
    if change == "size":
        shape = (shape[0], shape[1], shape[2] + 1)
    elif change == "spacing":
        kw["spacing"] = tuple(s * 1.01 for s in kw["spacing"])
    elif change == "origin":
        kw["origin"] = tuple(o + 0.5 for o in kw["origin"])
    else:
        kw["direction"] = (0, 1, 0, 1, 0, 0, 0, 0, 1)
    bad = write_mask(tmp_path / "bad.nii.gz", np.zeros(shape, np.uint8), **kw)
    with pytest.raises(ProjectError, match="not on the case grid"):
        proj.save_version("case_001", bad, "ann", "external")
    assert proj.case("case_001").versions == []
    ok = write_mask(tmp_path / "ok.nii.gz", np.zeros(ref.GetSize()[::-1], np.uint8),
                    spacing=ref.GetSpacing(), origin=ref.GetOrigin(),
                    direction=ref.GetDirection())
    assert proj.save_version("case_001", ok, "ann", "external").id == "v0001"


@pytest.mark.req("PRJ-4")
def test_review_workflow(proj, data):
    c = proj.case("case_001")
    assert c.state == "unlabeled"
    with pytest.raises(ProjectError):
        proj.submit("case_001", "ann")  # nothing to submit
    pred = data / "case_001" / "prediction.nii.gz"
    proj.save_version("case_001", pred, "ann", "import:prediction")
    assert c.state == "in_progress"
    with pytest.raises(ProjectError, match="only a submitted case"):
        proj.accept("case_001", "rev")
    proj.submit("case_001", "ann")
    assert c.state == "submitted"
    with pytest.raises(ProjectError):
        proj.submit("case_001", "ann")  # already submitted
    proj.needs_fix("case_001", "rev", "tail missing", (1.0, 2.0, 3.0))
    assert c.state == "needs_fix"
    assert c.last_note.text == "tail missing" and c.last_note.location_mm == (1.0, 2.0, 3.0)
    proj.save_version("case_001", pred, "ann", "brush")
    assert c.state == "in_progress"  # fixing
    proj.submit("case_001", "ann", "extended the tail")
    proj.accept("case_001", "rev")
    assert c.state == "accepted"
    proj.comment("case_001", "rev", "nice")
    assert c.state == "accepted"  # comments never change the state
    proj.save_version("case_001", pred, "ann", "brush")
    assert c.state == "in_progress"  # editing an accepted case reopens it
    proj.submit("case_001", "ann")
    proj.accept("case_001", "rev")
    proj.reopen("case_001", "lead", "protocol changed")
    assert c.state == "in_progress"
    # the state is derived from the logs alone
    assert Project.open(proj.folder).case("case_001").state == "in_progress"
    assert proj.counts()["in_progress"] == 1 and proj.counts()["unlabeled"] == 2


@pytest.mark.req("PRJ-5")
def test_self_review_can_be_forbidden(proj, data):
    text = (proj.folder / PROJECT_FILE).read_text("utf-8")
    (proj.folder / PROJECT_FILE).write_text(
        text.replace("self_review = true", "self_review = false"), "utf-8")
    p = Project.open(proj.folder)
    p.import_predictions("ann")
    p.submit("case_001", "ann")
    with pytest.raises(ProjectError, match="your own submission"):
        p.accept("case_001", "ann")
    with pytest.raises(ProjectError, match="your own submission"):
        p.needs_fix("case_001", "ann", "x")
    p.accept("case_001", "rev")
    assert p.case("case_001").state == "accepted"


@pytest.mark.req("PRJ-6")
def test_notes_are_required_where_they_matter(proj):
    proj.import_predictions("ann")
    proj.submit("case_001", "ann")
    with pytest.raises(ProjectError, match="what needs fixing"):
        proj.needs_fix("case_001", "rev", "   ")
    with pytest.raises(ProjectError, match="needs text"):
        proj.comment("case_001", "rev", "")
    proj.accept("case_001", "rev")
    with pytest.raises(ProjectError, match="why"):
        proj.reopen("case_001", "rev", "")


@pytest.mark.req("PRJ-7")
def test_damaged_log_line_is_skipped(proj):
    proj.import_predictions("ann")
    proj.submit("case_001", "ann")
    with open(proj.reviews_path, "a", encoding="utf-8") as f:
        f.write('{"case": "case_001", "kind": "acc')  # a crash mid-write
    with open(proj.case_dir("case_002") / "history.jsonl", "a", encoding="utf-8") as f:
        f.write("not json\n")
    p = Project.open(proj.folder)
    assert p.case("case_001").state == "submitted"
    assert len(p.case("case_002").versions) == 1
    assert any("reviews.jsonl:2" in w for w in p.warnings)
    assert any("history.jsonl:2" in w for w in p.warnings)
    p.accept("case_001", "rev")  # appending after a damaged line still works
    assert Project.open(proj.folder).case("case_001").state == "accepted"


@pytest.mark.req("PRJ-8")
def test_csv_export(proj, tmp_path):
    proj.import_predictions("ann")
    proj.submit("case_002", "ann")
    proj.needs_fix("case_002", "rev", "edge, slice 12")
    proj.comment("case_003", "rev", "check the box")
    rows = list(csv.DictReader(open(proj.export_csv(tmp_path / "s.csv"), encoding="utf-8")))
    assert [r["case"] for r in rows] == ["case_001", "case_002", "case_003"]
    r = rows[1]
    assert (r["state"], r["latest_version"], r["last_decision"], r["decided_by"],
            r["last_note"]) == ("needs_fix", "v0001", "needs_fix", "rev", "edge, slice 12")
    assert rows[2]["comments"] == "1" and rows[0]["state"] == "in_progress"


def test_image_only_cases_are_project_cases(tmp_path):
    import shutil

    demo_dataset(tmp_path / "data", n_cases=2)
    for c in ("case_001", "case_002"):
        (tmp_path / "data" / c / "prediction.nii.gz").unlink()
        shutil.rmtree(tmp_path / "data" / c / "reference.nii.gz", ignore_errors=True)
    p = Project.create(tmp_path / "proj", tmp_path / "data")
    assert [c.state for c in p.cases] == ["unlabeled", "unlabeled"]
    assert p.import_predictions("ann") == []
    assert p.display_ref("case_001").prediction is None


@pytest.mark.req("PRJ-9")
def test_cli(tmp_path, data, capsys):
    proj = tmp_path / "proj"
    assert cli(["project", "init", str(proj), "--data", str(data), "--import-predictions",
                "--author", "ann"]) == 0
    assert cli(["project", "submit", str(proj), "case_001", "--author", "ann"]) == 0
    assert cli(["project", "accept", str(proj), "case_002", "--author", "rev"]) == 2
    assert "only a submitted case" in capsys.readouterr().err
    assert cli(["project", "needs-fix", str(proj), "case_001", "--author", "rev",
                "--note", "tail"]) == 0
    mask = data / "case_002" / "prediction.nii.gz"
    assert cli(["project", "add-version", str(proj), "case_001", str(mask), "--tool", "nnunet",
                "--author", "ann"]) == 0
    capsys.readouterr()
    assert cli(["project", "status", str(proj)]) == 0
    out = capsys.readouterr().out
    assert "case_001" in out and "v0002" in out and "in progress 3" in out
    assert cli(["project", "export", str(proj), "--csv", str(tmp_path / "s.csv")]) == 0
    p = Project.open(proj)
    assert p.case("case_001").latest.tool == "nnunet"
    assert [e.author for e in p.case("case_001").events] == ["ann", "rev"]


@pytest.mark.req("UI-3")
def test_desktop_review_flow(tmp_path, data, qtbot, monkeypatch):
    from mivt_desktop import main_window as mw
    from mivt_desktop.panels import ROLE_REVIEW
    from mivt_desktop.remote_ui import Location

    p = Project.create(tmp_path / "proj", data)
    p.import_predictions("ann")
    notes = []

    class FakeNote:
        def __init__(self, title, prompt, required, pos, parent=None):
            notes.append((title, pos))

        def exec(self):
            return mw.QDialog.DialogCode.Accepted

        def values(self):
            return (f"note {len(notes)}", (1.0, 2.0, 3.0))

    monkeypatch.setattr(mw, "NoteDialog", FakeNote)
    win = mw.MainWindow(location=Location())
    win.author = "ann"
    qtbot.addWidget(win)
    win.open_folder(tmp_path / "proj")
    qtbot.waitUntil(lambda: win.current is not None, timeout=20000)
    assert win.review.isVisible() or not win.isVisible()
    states = [win.queue.table.item(r, 2).data(ROLE_REVIEW) for r in range(3)]
    assert states == ["in_progress"] * 3

    win.review_action("submit")
    assert win.queue.table.item(0, 2).data(ROLE_REVIEW) == "submitted"
    assert win.review.btn["accept"].isVisibleTo(win.review)
    win.author = "rev"
    win.review_action("needs_fix")
    assert win.queue.table.item(0, 2).data(ROLE_REVIEW) == "needs_fix"
    assert "note 2" in win.review.note.text()
    assert win.review.btn["submit"].text() == "Resubmit"

    on_disk = Project.open(tmp_path / "proj").case("case_001")
    assert [(e.kind, e.author) for e in on_disk.events] == [("submit", "ann"),
                                                            ("needs_fix", "rev")]
    assert on_disk.events[-1].location_mm == (1.0, 2.0, 3.0)

    # a version saved elsewhere (CLI, another machine) shows after a reload, not the cached one
    p2 = Project.open(tmp_path / "proj")
    p2.save_version("case_001", data / "case_001" / "reference.nii.gz", "ann", "external")
    win.reload_project()
    qtbot.waitUntil(lambda: win.current is not None
                    and win.current.data.ref.prediction.name == "v0002.seg.nii.gz",
                    timeout=20000)
    assert win.queue.table.item(0, 2).data(ROLE_REVIEW) == "in_progress"
    assert win.review.history.rowCount() == 2
    win.close()
