"""DICOM, the rest of L5: choosing a series, RTSTRUCT import, pseudonymised export."""

import numpy as np
import pytest
import SimpleITK as sitk

from mivt_core import dicom, io
from mivt_core.cli import main as cli
from mivt_core.phantoms import demo_dataset, intensity_from_mask, write_dicom_series
from mivt_core.project import Project, ProjectError
from mivt_core.verify import verify_case


@pytest.fixture(scope="module")
def two_series(tmp_path_factory):
    """A case whose image folder holds a 60-slice series and a 20-slice one (its first 20
    slices), with a mask on the small series' grid."""
    root = tmp_path_factory.mktemp("series")
    demo_dataset(root / "src", n_cases=1)
    ref = sitk.ReadImage(str(root / "src" / "case_001" / "reference.nii.gz"))
    img = intensity_from_mask(ref)
    case = root / "data" / "case_a"
    write_dicom_series(img, case / "image", description="thin", series_number=1)
    write_dicom_series(img[:, :, :20], case / "tmp", description="scout", series_number=2)
    for f in (case / "tmp").iterdir():
        f.rename(case / "image" / f"S2_{f.name}")
    (case / "tmp").rmdir()
    small = ref[:, :, :20]
    sitk.WriteImage(small, str(root / "small-mask.nii.gz"))
    uids = [s.uid for s in dicom.list_series(case / "image")]
    return root, case, uids


@pytest.mark.req("DCM-9")
def test_verification_reads_the_chosen_series(two_series):
    root, case, (big, small) = two_series
    mask = root / "small-mask.nii.gz"
    wrong = verify_case(mask, image=case / "image")
    assert any(f.check.startswith("geometry") and f.severity == "error" for f in wrong.findings)
    res = verify_case(mask, image=case / "image", image_series=small)
    assert not [f for f in res.findings if f.severity == "error"]
    image_in = next(f for f in res.provenance.inputs if f.role == "image")
    assert image_in.series_uid == small
    assert image_in.sha256 == dicom.series_sha256(case / "image", small)[0]
    assert image_in.sha256 != io.sha256_input(case / "image")[0]


@pytest.mark.req("DCM-9")
def test_project_stores_the_choice(two_series, tmp_path, capsys):
    root, case, (big, small) = two_series
    proj = Project.create(tmp_path / "p", case.parent)
    assert proj.case("case_a").ref.image_series is None
    proj.set_series("case_a", small)
    again = Project.open(tmp_path / "p")
    assert again.case("case_a").ref.image_series == small
    assert again.display_ref("case_a").image_series == small
    assert "[series]" in (tmp_path / "p" / "mivt-project.toml").read_text()
    with pytest.raises(ProjectError, match="no series"):
        again.set_series("case_a", "1.2.3")
    again.save_version("case_a", root / "small-mask.nii.gz", "ann", "external")  # small grid
    with pytest.raises(ProjectError, match="versions"):
        again.set_series("case_a", big)
    assert cli(["project", "series", str(tmp_path / "p"), "case_a"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith(f"  {big}") and out[1].startswith(f"* {small}")
    assert "scout · 20 images" in out[1]
    # choosing the largest again stores nothing
    proj2 = Project.create(tmp_path / "q", case.parent)
    proj2.set_series("case_a", small)
    proj2.set_series("case_a", big)
    assert proj2.config.series == {}


@pytest.mark.req("DCM-9")
def test_cli_verify_series_uid(two_series, tmp_path, capsys):
    root, case, (big, small) = two_series
    rc = cli(["verify", str(root / "small-mask.nii.gz"), "--image", str(case / "image"),
              "--series-uid", small, "--out", str(tmp_path / "r")])
    assert rc == 0
    assert "verdict: PASS" in capsys.readouterr().out


@pytest.mark.req("DCM-9")
def test_desktop_switches_series(qtbot, two_series):
    from mivt_desktop import main_window as mw
    from mivt_desktop.remote_ui import Location

    root, case, (big, small) = two_series
    win = mw.MainWindow(location=Location())
    win._ask_leave = lambda q: "discard"
    qtbot.addWidget(win)
    win.resize(1440, 900)
    win.show()
    win.open_folder(case.parent)
    qtbot.waitUntil(lambda: win.current is not None, timeout=20000)
    assert win.current.data.image.shape[0] == 60
    assert "2 series" in win.current.data.source
    win.choose_series(small)
    qtbot.waitUntil(lambda: win.current is not None and win.current.data.image.shape[0] == 20,
                    timeout=20000)
    assert win.cases[0].image_series == small
    assert win._job_for(win.cases[0]).image_series == small
    assert "scout" in win.current.data.source


def _contours(series_folder, mask: np.ndarray, value: int, kind: str) -> list:
    """Closed contours (patient mm) of one label, per slice: a circle of the same area
    around its centre ("circle"), or its bounding box on the pixel edges ("box")."""
    grid = dicom.read_series(series_folder)
    out = []
    for k in range(mask.shape[0]):
        ys, xs = np.nonzero(mask[k] == value)
        if not len(xs):
            continue
        if kind == "box":
            x0, x1, y0, y1 = xs.min() - 0.5, xs.max() + 0.5, ys.min() - 0.5, ys.max() + 0.5
            idx = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        else:
            r = np.sqrt(len(xs) / np.pi)
            t = np.linspace(0, 2 * np.pi, 64, endpoint=False)
            idx = list(zip(xs.mean() + r * np.cos(t), ys.mean() + r * np.sin(t), strict=True))
        out.append([grid.TransformContinuousIndexToPhysicalPoint((float(x), float(y), float(k)))
                    for x, y in idx])
    return out


def _ring(series_folder, k: int, cx: float, cy: float, r_out: float, r_in: float) -> list:
    grid = dicom.read_series(series_folder)
    t = np.linspace(0, 2 * np.pi, 48, endpoint=False)
    return [[grid.TransformContinuousIndexToPhysicalPoint(
        (float(cx + r * np.cos(a)), float(cy + r * np.sin(a)), float(k))) for a in t]
        for r in (r_out, r_in)]


@pytest.fixture(scope="module")
def rt_case(tmp_path_factory):
    from mivt_core.phantoms import write_rtstruct

    root = tmp_path_factory.mktemp("rt")
    demo_dataset(root / "data", n_cases=2, dicom=True)
    series = root / "data" / "case_001" / "image"
    ref = sitk.GetArrayFromImage(sitk.ReadImage(str(root / "data" / "case_001" /
                                                    "reference.nii.gz")))
    ring = _ring(series, 5, 12.0, 12.0, 8.0, 4.0)
    grid = dicom.read_series(series)
    between = [grid.TransformContinuousIndexToPhysicalPoint((float(x), float(y), 7.5))
               for x, y in ((20, 20), (30, 20), (30, 30))]  # between two slices
    write_rtstruct(series, root / "rt.dcm",
                   [("Sphere", _contours(series, ref, 1, "circle")),
                    ("box", _contours(series, ref, 2, "box")),
                    ("ring", [*ring, between])],
                   open_contours={"ring": [ring[0][:10]]})
    return root, series, ref


@pytest.mark.req("DCM-10")
def test_rtstruct_to_mask(rt_case):
    root, series, ref = rt_case
    img, rois, notes = dicom.read_rtstruct(root / "rt.dcm", series)
    arr = sitk.GetArrayFromImage(img)
    assert [(r.name, r.contours) for r in rois][:2] == [("Sphere", rois[0].contours),
                                                          ("box", rois[1].contours)]
    assert io.grid_difference(io.grid_of(img), io.grid_of(dicom.read_series(series))) is None
    assert np.array_equal(arr == 2, ref == 2)  # boxes on pixel edges come back exactly
    a, b = arr == 1, ref == 1
    assert 2 * (a & b).sum() / (a.sum() + b.sum()) > 0.9
    ring = arr[5] == 3
    yy, xx = np.mgrid[:ring.shape[0], :ring.shape[1]]
    d = np.hypot(xx - 12, yy - 12)
    assert ring[(d > 4.5) & (d < 7.5)].all() and not ring[d < 3.5].any()  # the hole is empty
    assert rois[2].skipped == 1 and rois[2].contours == 2
    assert any("open contours skipped" in n for n in notes)
    assert any("not in a slice" in n for n in notes)
    with pytest.raises(ValueError, match="does not reference"):
        dicom.read_rtstruct(root / "rt.dcm", root / "data" / "case_002" / "image")
    with pytest.raises(ValueError, match="not an RT Structure Set"):
        dicom.read_rtstruct(next(series.iterdir()), series)


@pytest.mark.req("DCM-10")
def test_rtstruct_as_project_version(rt_case, tmp_path, capsys):
    root, series, ref = rt_case
    proj = Project.create(tmp_path / "p", root / "data")
    assert {d.name for d in proj.config.labels.values()} == {"sphere", "box"}
    v = proj.save_version("case_001", root / "rt.dcm", "ann", "external")
    assert v.tool == "dicom-rtstruct" and v.note.startswith("from RTSTRUCT rt.dcm")
    names = {d.name: val for val, d in proj.config.labels.items()}
    assert names["sphere"] == 1 and names["box"] == 2 and names["ring"] == 3
    arr = sitk.GetArrayFromImage(sitk.ReadImage(str(proj.version_path("case_001"))))
    assert np.array_equal(arr == 2, ref == 2)
    out = tmp_path / "m.nii.gz"
    assert cli(["dicom", "import-rtstruct", str(root / "rt.dcm"), "--series", str(series),
                "--out", str(out)]) == 0
    text = capsys.readouterr().out
    assert "1: Sphere" in text and "note:" in text and out.is_file()
    assert cli(["dicom", "import-rtstruct", str(root / "rt.dcm"), "--series",
                str(root / "data" / "case_002" / "image"), "--out", str(out)]) == 2


@pytest.fixture
def dicom_project(tmp_path):
    import pydicom

    demo_dataset(tmp_path / "data", n_cases=2, dicom=True)
    first = sorted((tmp_path / "data" / "case_001" / "image").iterdir())[0]
    ds = pydicom.dcmread(first)  # identifying extras a real scan might carry
    ds.ImageComments = "seen by Dr Jane Roe"
    ds.add_new(0x00091010, "LO", "PRIVATE-SECRET")
    ds.BurnedInAnnotation = "YES"
    ds.save_as(first)
    proj = Project.create(tmp_path / "p", tmp_path / "data")
    proj.import_predictions("ann")
    return proj, tmp_path


@pytest.mark.req("DCM-11")
def test_pseudonymised_export(dicom_project, tmp_path):
    import pydicom

    proj, root = dicom_project
    out, key = root / "export", root / "private" / "key.csv"
    s = proj.export_dicom(out, pseudonymise=True, key=key, creator="ann")
    assert s["cases"] == 2 and s["burned_in"] == ["case_001"]
    orig = [pydicom.dcmread(f, stop_before_pixels=True)
            for f in dicom.pick_series(root / "data" / "case_001" / "image").files]
    files = sorted((out / "case_001").rglob("*.dcm"))
    assert len(files) == len(orig) + 1  # the series and its SEG
    blob = b"".join(f.read_bytes() for f in out.rglob("*.dcm"))
    for secret in (b"MIVT^PHANTOM", b"MIVT-DEMO", b"Jane Roe", b"PRIVATE-SECRET",
                   orig[0].StudyInstanceUID.encode(), orig[0].SeriesInstanceUID.encode(),
                   orig[0].SOPInstanceUID.encode(), orig[0].StudyDate.encode()):
        assert secret not in blob, secret
    for f in files:
        ds = pydicom.dcmread(f, stop_before_pixels=True)
        assert str(ds.PatientName) == "case_001" and ds.PatientID == "case_001"
        assert "ImageComments" not in ds
        assert not any(e.tag.is_private for e in ds)
    first = pydicom.dcmread(files[0], stop_before_pixels=True)
    assert "DICOGNITO" in str(first.DeidentificationMethod)
    # not claimed while the source does not say its pixels are free of text
    assert first.get("PatientIdentityRemoved") != "YES"
    # the SEG references the new series, and the mask survives the trip
    seg = out / "case_001" / "case_001-seg.dcm"
    back, _ = dicom.read_seg(seg, out / "case_001" / "series")
    mask = sitk.ReadImage(str(proj.version_path("case_001")))
    assert np.array_equal(sitk.GetArrayFromImage(back), sitk.GetArrayFromImage(mask))
    assert key.read_text().splitlines() == ["case,original_patient_id",
                                            "case_001,MIVT-DEMO-001", "case_002,MIVT-DEMO-002"]
    # the same seed: a second export gives the same pseudonyms
    proj.export_dicom(root / "again", pseudonymise=True)
    a = pydicom.dcmread(sorted((out / "case_002" / "series").iterdir())[3])
    b = pydicom.dcmread(sorted((root / "again" / "case_002" / "series").iterdir())[3])
    assert (a.SOPInstanceUID, a.StudyDate) == (b.SOPInstanceUID, b.StudyDate)
    assert "pseudonym-seed.txt" not in {p.name for p in out.rglob("*")}


@pytest.mark.req("DCM-11")
def test_export_refusals_and_plain_export(dicom_project, capsys):
    import pydicom

    proj, root = dicom_project
    with pytest.raises(ProjectError, match="inside the export"):
        proj.export_dicom(root / "e", pseudonymise=True, key=root / "e" / "key.csv")
    with pytest.raises(ProjectError, match="only makes sense"):
        proj.export_dicom(root / "e", key=root / "key.csv")
    (root / "full").mkdir()
    (root / "full" / "x").write_text("x")
    with pytest.raises(ProjectError, match="not empty"):
        proj.export_dicom(root / "full")
    assert cli(["project", "export-dicom", str(proj.folder), "--out", str(root / "plain")]) == 0
    assert "2 case(s) exported as DICOM" in capsys.readouterr().out
    src = sorted((root / "data" / "case_002" / "image").iterdir())[0]
    copy = root / "plain" / "case_002" / "series" / src.name
    assert pydicom.dcmread(copy).SOPInstanceUID == pydicom.dcmread(src).SOPInstanceUID
    assert cli(["project", "export-dicom", str(proj.folder), "--out", str(root / "ps"),
                "--pseudonymise"]) == 0
    err = capsys.readouterr().err
    assert "burned into" in err and "case_001" in err


@pytest.mark.req("DCM-11")
def test_desktop_export(qtbot, dicom_project):
    from mivt_desktop import main_window as mw
    from mivt_desktop.dicom_ui import ExportDicomDialog
    from mivt_desktop.remote_ui import Location

    proj, root = dicom_project
    win = mw.MainWindow(location=Location())
    win._ask_leave = lambda q: "discard"
    qtbot.addWidget(win)
    win.resize(1440, 900)
    win.show()
    win.open_folder(proj.folder)
    qtbot.waitUntil(lambda: win.current is not None, timeout=20000)
    told = []
    win._inform = lambda title, text: told.append(text)
    s = win.export_dicom(str(root / "out"), pseudonymise=True)
    assert "burned into the images" in told[0] and "case_001" in told[0]
    assert s["cases"] == 2 and (root / "out" / "case_002" / "case_002-seg.dcm").is_file()
    dlg = ExportDicomDialog(2, "", win)
    assert dlg.pseudo.isChecked() and not dlg.ok.isEnabled()  # pseudonymised by default
    dlg.folder.setText(str(root / "x"))
    assert dlg.ok.isEnabled()
