"""Pre-labels from ONNX models (L7): model cards, inference, projects."""

import numpy as np
import pytest
import SimpleITK as sitk

from mivt_core import predict as P
from mivt_core.cli import main as cli
from mivt_core.phantoms import demo_2d, demo_dataset, write_demo_model
from mivt_core.project import Project, ProjectError

onnx = pytest.importorskip("onnx")
from onnx import TensorProto, helper  # noqa: E402


def score_model(path, dims: int = 3, t: float = 35.0):
    """A voxel-wise "model": scores (t - x, x - t), so argmax is x > t."""
    shape = [1, 1, *(["z", "y", "x"][-dims:])]
    x = helper.make_tensor_value_info("x", TensorProto.FLOAT, shape)
    y = helper.make_tensor_value_info("s", TensorProto.FLOAT, [1, 2, *shape[2:]])
    tt = helper.make_tensor("t", TensorProto.FLOAT, [], [t])
    nodes = [helper.make_node("Sub", ["x", "t"], ["pos"]),
             helper.make_node("Neg", ["pos"], ["neg"]),
             helper.make_node("Concat", ["neg", "pos"], ["s"], axis=1)]
    m = helper.make_model(helper.make_graph(nodes, "g", [x], [y], initializer=[tt]),
                          opset_imports=[helper.make_opsetid("", 17)])
    m.ir_version = 8
    path.mkdir(parents=True, exist_ok=True)
    onnx.save(m, str(path / "model.onnx"))


def card(path, **kw):
    lines = ['schema_version = "1"', 'id = "t"', 'version = "1"', 'name = "test"']
    lines += [f"{k} = {v}" for k, v in kw.items() if k != "labels"]
    lines += ["[labels]", *kw.get("labels", ['1 = "bright"'])]
    (path / "model.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.mark.req("AST-1")
def test_cards_are_checked(tmp_path):
    score_model(tmp_path / "m")
    card(tmp_path / "m")
    c, onnx_path = P.load_card(tmp_path / "m")
    assert c.tag == "t@1" and onnx_path.name == "model.onnx"
    bad = [({"labels": []}, "labels"),
           ({"intensity": '{mode = "window"}'}, "window"),
           ({"patch": "[16, 16]"}, "patch"),
           ({"file": '"missing.onnx"'}, "not found")]
    for kw, msg in bad:
        card(tmp_path / "m", **kw)
        with pytest.raises(ValueError, match=msg):
            P.load_card(tmp_path / "m")
    with pytest.raises(ValueError, match="no model.toml"):
        P.load_card(tmp_path)


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    root = tmp_path_factory.mktemp("pred")
    demo_dataset(root / "ct", n_cases=2)
    return root


def dice(a, b):
    return 2 * (a & b).sum() / max(a.sum() + b.sum(), 1)


@pytest.mark.req("AST-2")
def test_demo_model_on_the_phantom(data, tmp_path):
    write_demo_model(tmp_path / "demo")
    case = data / "ct" / "case_001"
    res = P.predict(case / "image.nii.gz", tmp_path / "demo", tmp_path / "out.nii.gz")
    out = sitk.ReadImage(str(tmp_path / "out.nii.gz"))
    img = sitk.ReadImage(str(case / "image.nii.gz"))
    assert out.GetSize() == img.GetSize() and out.GetDirection() == img.GetDirection()
    ref = sitk.GetArrayFromImage(sitk.ReadImage(str(case / "reference.nii.gz")))
    got = sitk.GetArrayFromImage(out)
    assert dice(got == 1, ref == 1) > 0.9 and dice(got == 2, ref == 2) > 0.9
    assert res["model"] == "mivt-demo-threshold@1" and res["voxels"]["sphere"] > 0


@pytest.mark.req("AST-2")
def test_patches_orientation_and_spacing(data, tmp_path):
    case = data / "ct" / "case_002" / "image.nii.gz"
    arr = sitk.GetArrayFromImage(sitk.ReadImage(str(case)))
    score_model(tmp_path / "m")
    card(tmp_path / "m")
    P.predict(case, tmp_path / "m", tmp_path / "whole.nii.gz")
    whole = sitk.GetArrayFromImage(sitk.ReadImage(str(tmp_path / "whole.nii.gz")))
    assert np.array_equal(whole, (arr > 35).astype(np.uint8))
    # patches that do not divide the image, with overlap, in RAS: the same answer
    card(tmp_path / "m", patch="[7, 23, 31]", overlap="0.4", orientation='"RAS"')
    P.predict(case, tmp_path / "m", tmp_path / "patched.nii.gz")
    patched = sitk.GetArrayFromImage(sitk.ReadImage(str(tmp_path / "patched.nii.gz")))
    assert np.array_equal(patched, whole)
    # window normalisation: 35 HU becomes 0.5 of [-965, 1035]
    (tmp_path / "w").mkdir()
    score_model(tmp_path / "w", t=0.5)
    card(tmp_path / "w", intensity='{mode = "window", window = [-965, 1035]}')
    P.predict(case, tmp_path / "w", tmp_path / "win.nii.gz")
    win = sitk.GetArrayFromImage(sitk.ReadImage(str(tmp_path / "win.nii.gz")))
    assert np.array_equal(win, whole)
    # resampled to coarser voxels and back: same grid, close result
    card(tmp_path / "m", spacing="[3.0, 3.0, 3.0]")
    P.predict(case, tmp_path / "m", tmp_path / "coarse.nii.gz")
    coarse = sitk.ReadImage(str(tmp_path / "coarse.nii.gz"))
    assert coarse.GetSize() == sitk.ReadImage(str(case)).GetSize()
    assert dice(sitk.GetArrayFromImage(coarse) == 1, whole == 1) > 0.85


@pytest.mark.req("AST-2")
def test_2d_model_on_a_2d_image(tmp_path):
    paths = demo_2d(tmp_path / "img", n_cases=2)
    png = next(p for p in paths if str(p).endswith(".png") and "xray" in str(p))
    score_model(tmp_path / "m2", dims=2, t=0.6)
    card(tmp_path / "m2", dims="2", intensity='{mode = "window", window = [0, 255]}')
    res = P.predict(png, tmp_path / "m2", tmp_path / "out.png")
    out = sitk.ReadImage(str(tmp_path / "out.png"))
    src = sitk.ReadImage(str(png))
    assert out.GetDimension() == 2 and out.GetSize() == src.GetSize()
    grey = sitk.GetArrayFromImage(src).astype(float)
    grey = grey if grey.ndim == 2 else grey[..., :3].mean(axis=-1)
    assert np.array_equal(sitk.GetArrayFromImage(out) == 1, grey / 255 > 0.6)
    assert res["voxels"]["bright"] > 0


@pytest.mark.req("AST-3")
def test_project_prelabel_and_csv(data, tmp_path, capsys):
    import csv

    write_demo_model(tmp_path / "demo")
    proj = Project.create(tmp_path / "p", data / "ct")
    assert cli(["project", "prelabel", str(proj.folder), "--model", str(tmp_path / "demo"),
                "--author", "ann"]) == 0
    assert "pre-label by Demo threshold" in capsys.readouterr().out
    proj = Project.open(tmp_path / "p")
    c = proj.case("case_001")
    assert [v.tool for v in c.versions] == ["model:mivt-demo-threshold@1"]
    assert {d.name for d in proj.config.labels.values()} == {"sphere", "box"}  # by name
    # nothing left without a version: a second run changes nothing
    assert cli(["project", "prelabel", str(proj.folder), "--model", str(tmp_path / "demo")]) == 0
    assert "every case has a version" in capsys.readouterr().out
    # the annotator corrects case_001: the CSV says how far from the pre-label
    ref = data / "ct" / "case_001" / "reference.nii.gz"
    proj.save_version("case_001", ref, "ann", "mivt-edit")
    proj.export_csv(tmp_path / "r.csv")
    rows = {r["case"]: r for r in csv.DictReader(open(tmp_path / "r.csv", encoding="utf-8"))}
    assert rows["case_001"]["prelabel_model"] == "mivt-demo-threshold@1"
    assert 0.9 < float(rows["case_001"]["prelabel_dice_min"]) < 1.0
    assert rows["case_002"]["prelabel_dice_min"] == "1.0000"
    # a model label the schema lacks is added
    score_model(tmp_path / "m")
    card(tmp_path / "m", labels=['1 = "bright parts"'])
    v = proj.prelabel("case_002", tmp_path / "m", "ann")
    assert "bright parts" in {d.name for d in proj.config.labels.values()}
    assert v.tool == "model:t@1"
    with pytest.raises(ProjectError, match="model"):
        proj.prelabel("case_002", tmp_path, "ann")


@pytest.mark.req("AST-3")
def test_prelabel_job_and_no_remote(data, tmp_path):
    from mivt_core import jobs
    from mivt_core.remote import RemoteProvider

    write_demo_model(tmp_path / "demo")
    req = jobs.JobRequest(operation="segmentation.predict", inputs={
        "image": jobs.DataRef(path=str(data / "ct" / "case_001" / "image.nii.gz")),
        "model": jobs.DataRef(path=str(tmp_path / "demo"))},
        config={"out": str(tmp_path / "o.nii.gz")})
    events = []
    res = jobs.run_job(req, jobs.Context("local", lambda k, f, m: events.append((k, f))))
    assert res["voxels"]["box"] > 0 and (tmp_path / "o.nii.gz").is_file()
    assert events[-1] == ("progress", 1.0)
    with pytest.raises(ValueError, match="on this computer"):
        RemoteProvider("http://127.0.0.1:9", token="x" * 24).submit(req)


@pytest.mark.req("AST-2")
def test_embedded_demo_model_is_current():
    import importlib.util
    from pathlib import Path

    from mivt_core import demo_model

    gen = Path(__file__).resolve().parents[1] / "build" / "models" / "demo_model.py"
    spec = importlib.util.spec_from_file_location("gen_demo_model", gen)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.build() == demo_model.onnx_bytes()
    assert P.ModelCard.model_validate(__import__("tomllib").loads(demo_model.CARD)).dims == 3


@pytest.mark.req("AST-4")
def test_desktop_prelabel(qtbot, data, tmp_path):
    from mivt_desktop import main_window as mw
    from mivt_desktop.remote_ui import Location

    write_demo_model(tmp_path / "demo")
    proj = Project.create(tmp_path / "p", data / "ct")
    win = mw.MainWindow(location=Location())
    win._ask_leave = lambda q: "discard"
    win._inform = lambda title, text: None
    qtbot.addWidget(win)
    win.resize(1440, 900)
    win.show()
    win.open_project(proj.folder)
    qtbot.waitUntil(lambda: win.current is not None, timeout=20000)
    todo = [c.id for c in win.project.cases if not c.versions]
    with qtbot.waitSignal(win.prelabelDone, timeout=60000):
        win.prelabel(str(tmp_path / "demo"), todo)
    assert win._prelabel is None
    assert all(c.versions[-1].tool == "model:mivt-demo-threshold@1" for c in win.project.cases)
    assert win.cases[0].prediction is not None
    # labels the run added to the project file reach the window's schema
    assert {d.name for d in win.project.config.labels.values()} == {"sphere", "box"}
    # Esc stops a run after the case in hand (cases named: all have a version now)
    with qtbot.waitSignal(win.prelabelDone, timeout=60000):
        win.prelabel(str(tmp_path / "demo"), [c.id for c in win.project.cases])
        win._escape()
    n = sum(len(c.versions) for c in Project.open(proj.folder).cases)
    assert n < 2 * len(todo)
    qtbot.waitUntil(lambda: win.current is not None, timeout=20000)  # let the reload settle
