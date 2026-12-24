"""L4 core: 2D images (PNG, JPEG, TIFF, single DICOM images) as cases, pixel units, 2D
metrics, reports and project versions."""

import numpy as np
import pytest
import SimpleITK as sitk

from mivt_core.cli import main
from mivt_core.dataset import discover
from mivt_core.io import image_info, read_image, read_mask
from mivt_core.metrics import boundary
from mivt_core.phantoms import demo_2d
from mivt_core.profile import Profile
from mivt_core.project import Project, ProjectError
from mivt_core.report import render_html
from mivt_core.verify import verify_case


def write2d(path, arr, spacing=None, vector=False):
    img = sitk.GetImageFromArray(arr, isVector=vector)
    if spacing:
        img.SetSpacing(spacing)
    sitk.WriteImage(img, str(path))
    return path


def square(shape=(60, 80), x0=20, y0=15, n=20, value=1, dx=0):
    a = np.zeros(shape, np.uint8)
    a[y0:y0 + n, x0 + dx:x0 + dx + n] = value
    return a


@pytest.mark.req("IMG-1")
def test_flat_folder_and_case_folders(tmp_path):
    demo_2d(tmp_path / "flat", n_cases=6)
    cases, profile = discover(tmp_path / "flat")
    assert [c.id for c in cases] == ["skin_001", "skin_002", "xray_001", "xray_002",
                                     "xray_003", "xray_004"]
    assert profile is not None
    c = cases[0]
    assert c.image.name == "skin_001.jpg" and c.prediction.parent.name == "masks"
    assert c.reference.parent.name == "reference"

    # images only: every image is a case to label; needs a prediction otherwise
    (tmp_path / "only").mkdir()
    write2d(tmp_path / "only" / "a.png", square())
    write2d(tmp_path / "only" / "b.tif", square())
    assert discover(tmp_path / "only")[0] == []
    assert [c.id for c in discover(tmp_path / "only", need_prediction=False)[0]] == ["a", "b"]

    # a case folder with 2D files; a JPEG is never taken as a mask
    case = tmp_path / "ds" / "c1"
    case.mkdir(parents=True)
    write2d(case / "image.jpg", (np.random.rand(60, 80, 3) * 255).astype(np.uint8), vector=True)
    write2d(case / "prediction.png", square())
    write2d(case / "reference.jpg", square())
    (c1,), _ = discover(tmp_path / "ds")
    assert c1.image.name == "image.jpg" and c1.prediction.name == "prediction.png"
    assert c1.reference is None


@pytest.mark.req("IMG-3", "IMG-4")
def test_pixels_without_spacing(tmp_path):
    img = write2d(tmp_path / "img.png", (np.random.rand(60, 80) * 200).astype(np.uint8))
    ref = write2d(tmp_path / "ref.png", square())
    pred = write2d(tmp_path / "pred.png", square(dx=3))
    profile = Profile(defaults={"hd95_max_mm": 1.0, "hd_max_px": 2.0})
    r = verify_case(pred, image=img, reference=ref, profile=profile)
    assert (r.space.dims, r.space.spacing_known) == (2, False)
    lr = r.labels[0]
    c = lr.comparison
    assert lr.prediction.voxels == 400
    assert lr.prediction.volume_ml is None and lr.prediction.area_mm2 is None
    assert c.hd_px == pytest.approx(3.0) and c.hd_mm is None and c.hd95_mm is None
    assert c.assd_mm is None and c.nsd_tolerance_mm is None and c.volume_diff_ml is None
    assert c.nsd_tolerance_px == profile.nsd_tolerance_px
    assert c.dice == pytest.approx(2 * 17 * 20 / 800)
    checks = {(f.check, f.severity) for f in r.findings}
    assert ("compare.hd95_mm", "info") in checks          # mm limit: not applied
    assert ("compare.hd_px", "error") in checks           # px limit: applied
    # no mm anywhere in what a person reads
    rows = render_html(r, include_snapshots=False).split("<h2>Labels</h2>")[1].split("<h2>")[0]
    assert "Pred px" in rows and "HD95 px" in rows and "mm" not in rows.replace("mm²", "")


@pytest.mark.req("IMG-4")
def test_2d_boundary_and_known_spacing(tmp_path):
    m = square()[None]                     # a one-slice volume
    assert int(boundary(m).sum()) == 4 * 20 - 4   # the outline, not every pixel
    ref = write2d(tmp_path / "ref.nii.gz", square(), spacing=(0.5, 0.25))
    pred = write2d(tmp_path / "pred.nii.gz", square(dx=3), spacing=(0.5, 0.25))
    r = verify_case(pred, reference=ref)
    assert (r.space.dims, r.space.spacing_known) == (2, True)
    lr = r.labels[0]
    assert lr.prediction.area_mm2 == pytest.approx(400 * 0.125)
    assert lr.prediction.volume_ml is None
    assert lr.comparison.hd_mm == pytest.approx(1.5) and lr.comparison.hd_px is None
    assert not any(f.check == "geometry.anisotropy" for f in r.findings)


@pytest.mark.req("IMG-6", "IMG-2")
def test_binary_and_colour_masks(tmp_path):
    p = write2d(tmp_path / "m.png", square(value=255))
    img, note = read_mask(p)
    assert set(np.unique(sitk.GetArrayViewFromImage(img))) == {0, 1} and "label 1" in note
    r = verify_case(p, reference=write2d(tmp_path / "r.png", square()))
    assert r.labels[0].comparison.dice == 1.0
    assert any(f.check == "mask.binary_255" for f in r.findings)
    rgb = write2d(tmp_path / "c.png", np.zeros((10, 10, 3), np.uint8), vector=True)
    with pytest.raises(ValueError, match="colour mask"):
        read_mask(rgb)
    info = image_info(rgb, read_image(rgb))
    assert (info.dims, info.components, info.spacing_known) == (2, 3, False)


def _dicom(folder, **tags):
    import pydicom

    folder.mkdir()
    write2d(folder / "x.dcm", (np.random.rand(40, 50) * 1000).astype(np.uint16))
    ds = pydicom.dcmread(folder / "x.dcm")
    for key in ("PixelSpacing", "ImagerPixelSpacing"):
        if key in ds:
            delattr(ds, key)
    for key, value in tags.items():
        setattr(ds, key, value)
    ds.save_as(folder / "x.dcm")
    return folder


@pytest.mark.req("IMG-5")
def test_single_dicom_image(tmp_path):
    from mivt_core.dicom import display_facts, read_series

    a = _dicom(tmp_path / "a", PixelSpacing=[0.2, 0.3], PhotometricInterpretation="MONOCHROME1")
    assert display_facts(a) == (True, True)
    img = read_series(a)
    assert img.GetSize() == (50, 40, 1) and img.GetSpacing()[:2] == pytest.approx((0.3, 0.2))
    info = image_info(a, img)
    assert (info.dims, info.spacing_known, info.invert) == (2, True, True)
    b = _dicom(tmp_path / "b", ImagerPixelSpacing=[0.15, 0.15])
    assert read_series(b).GetSpacing()[:2] == pytest.approx((0.15, 0.15))
    c = _dicom(tmp_path / "c")
    assert display_facts(c) == (False, False)
    assert image_info(c, read_series(c)).length_unit == "px"


@pytest.mark.req("IMG-6", "IMG-3")
def test_project_versions_of_2d_images(tmp_path, capsys):
    demo_2d(tmp_path / "data", n_cases=3)
    p = Project.create(tmp_path / "proj", tmp_path / "data")
    p.import_predictions("ann")
    v = p.case("xray_001").versions[0]
    assert v.file == "v0001.seg.png"
    # a TIFF mask is stored as PNG; a mask on another grid is refused
    mask = sitk.ReadImage(str(p.version_path("xray_001")))
    sitk.WriteImage(mask, str(tmp_path / "fix.tif"))
    v2 = p.save_version("xray_001", tmp_path / "fix.tif", "ann", "external")
    assert v2.file == "v0002.seg.png"
    write2d(tmp_path / "small.png", square())
    with pytest.raises(ProjectError, match="not on the case grid"):
        p.save_version("xray_001", tmp_path / "small.png", "ann", "external")
    capsys.readouterr()
    assert main(["project", "compare", str(p.folder), "xray_001"]) == 0
    out = capsys.readouterr().out
    assert "before px" in out and "mL" not in out and "no label changed" in out


@pytest.mark.req("IMG-3", "IMG-1")
def test_cli_demo_and_verify_in_pixels(tmp_path, capsys):
    assert main(["demo-data", str(tmp_path / "d"), "--2d"]) == 0
    d = tmp_path / "d"
    capsys.readouterr()
    rc = main(["verify", str(d / "masks" / "xray_002.png"), "--image", str(d / "xray_002.png"),
               "--reference", str(d / "reference" / "xray_002.png"),
               "--profile", str(d / "profile.toml")])
    out = capsys.readouterr().out
    assert rc == 1 and "no pixel spacing" in out
    assert " px" in out and " mm" not in out and "mL" not in out
