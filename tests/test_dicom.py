"""DICOM series as case images, and DICOM SEG (mivt_core.dicom)."""

import math

import numpy as np
import pytest
import SimpleITK as sitk

from mivt_core import dicom, io
from mivt_core.cli import main as cli
from mivt_core.dataset import discover
from mivt_core.phantoms import demo_dataset, intensity_from_mask, write_dicom_series
from mivt_core.profile import load_profile
from mivt_core.project import Project, ProjectError
from mivt_core.verify import verify_case


@pytest.fixture(scope="module")
def ds(tmp_path_factory):
    root = tmp_path_factory.mktemp("dicom")
    demo_dataset(root / "data", n_cases=2, dicom=True)
    return root / "data"


def grid(img):
    return io.grid_of(img)


@pytest.mark.req("DCM-1")
def test_series_folder_is_the_case_image(ds):
    cases, profile = discover(ds)
    assert [c.id for c in cases] == ["case_001", "case_002"] and profile is not None
    c = cases[0]
    assert c.image == ds / "case_001" / "image"
    img = io.read_image(c.image)
    ref = sitk.ReadImage(str(c.reference))
    assert io.grid_difference(grid(img), grid(ref)) is None
    assert img.GetPixelID() == sitk.sitkInt16
    # the case folder itself can be the series (DICOM files next to the masks)
    flat = ds.parent / "flat" / "case_x"
    write_dicom_series(intensity_from_mask(ref), flat)
    assert discover(flat.parent, need_prediction=False)[0][0].image == flat


@pytest.mark.req("DCM-1")
def test_oblique_series_keeps_its_geometry(tmp_path):
    a = math.radians(30)
    img = sitk.Image(40, 30, 12, sitk.sitkInt16)
    img.SetSpacing((0.7, 0.9, 2.5))
    img.SetOrigin((-12.0, 30.5, 7.25))
    img.SetDirection((math.cos(a), -math.sin(a), 0, math.sin(a), math.cos(a), 0, 0, 0, 1))
    arr = np.arange(40 * 30 * 12, dtype=np.int16).reshape(12, 30, 40) % 2000
    pix = sitk.GetImageFromArray(arr)
    pix.CopyInformation(img)
    write_dicom_series(pix, tmp_path / "s")
    back = io.read_image(tmp_path / "s")
    assert io.grid_difference(grid(back), grid(pix)) is None
    assert np.array_equal(sitk.GetArrayFromImage(back), arr)


@pytest.mark.req("DCM-1")
def test_largest_series_is_used(tmp_path, ds):
    ref = sitk.ReadImage(str(ds / "case_001" / "reference.nii.gz"))
    big = intensity_from_mask(ref)
    small = big[:, :, :20]
    write_dicom_series(big, tmp_path, description="big", series_number=1)
    write_dicom_series(small, tmp_path / "x", description="small", series_number=2)
    for f in (tmp_path / "x").iterdir():  # both series in one folder
        f.rename(tmp_path / f"S2_{f.name}")
    series = dicom.list_series(tmp_path)
    assert [(s.description, len(s.files)) for s in series] == [("big", 60), ("small", 20)]
    assert io.read_image(tmp_path).GetSize()[2] == 60
    assert dicom.read_series(tmp_path, series[1].uid).GetSize()[2] == 20


@pytest.mark.req("DCM-2")
def test_verification_with_a_dicom_image(ds, tmp_path):
    c = discover(ds)[0][0]
    nii = tmp_path / "image.nii.gz"
    sitk.WriteImage(io.read_image(c.image), str(nii))
    profile = load_profile(ds / "profile.toml")
    a = verify_case(c.prediction, image=c.image, reference=c.reference, profile=profile)
    b = verify_case(c.prediction, image=nii, reference=c.reference, profile=profile)
    assert a.verdict == b.verdict
    assert [lr.model_dump() for lr in a.labels] == [lr.model_dump() for lr in b.labels]
    assert {f.check for f in a.findings} == {f.check for f in b.findings}
    src = next(f for f in a.provenance.inputs if f.role == "image")
    files = dicom.dicom_files(c.image)
    assert src.size_bytes == sum(f.stat().st_size for f in files)
    sha = src.sha256
    data = bytearray(files[5].read_bytes())
    data[-1] ^= 1  # one pixel in one instance
    copy = tmp_path / "copy"
    copy.mkdir()
    for f in files:
        (copy / f.name).write_bytes(bytes(data) if f == files[5] else f.read_bytes())
    assert io.sha256_input(copy)[0] != sha


@pytest.mark.req("DCM-3")
def test_seg_round_trip(ds, tmp_path):
    c = discover(ds)[0][0]
    ref = sitk.ReadImage(str(c.reference))
    arr = sitk.GetArrayFromImage(ref).astype(np.uint8)
    arr[arr == 2] = 5  # non-contiguous label values survive
    arr[0:3, 0:4, 0:4] = 7
    m = sitk.GetImageFromArray(arr)
    m.CopyInformation(ref)
    labels = [dicom.SegLabel(1, "sphere", "#B27CE0"), dicom.SegLabel(5, "box")]
    out = dicom.write_seg(m, c.image, tmp_path / "seg.dcm", labels, creator="Doe^Jane")
    import pydicom

    seg = pydicom.dcmread(out)
    assert seg.Modality == "SEG" and seg.SegmentationType == "LABELMAP"
    named = [s.SegmentLabel for s in seg.SegmentSequence if s.SegmentNumber > 0]
    assert named == ["sphere", "box", "label_7"]  # labelmaps also carry a background segment 0
    back, got = dicom.read_seg(out, c.image)
    assert io.grid_difference(grid(back), grid(ref)) is None
    assert np.array_equal(sitk.GetArrayFromImage(back), arr)
    assert [(g.value, g.name) for g in got] == [(1, "sphere"), (5, "box"), (7, "label_7")]


@pytest.mark.req("DCM-4")
def test_wrong_grid_and_wrong_series_are_refused(ds, tmp_path):
    c1, c2 = discover(ds)[0]
    ref = sitk.ReadImage(str(c1.reference))
    shifted = sitk.Image(ref)
    shifted.SetOrigin((1.0, 0.0, 0.0))
    with pytest.raises(ValueError, match="not on the series grid"):
        dicom.write_seg(shifted, c1.image, tmp_path / "x.dcm")
    with pytest.raises(ValueError, match="empty"):
        dicom.write_seg(ref * 0, c1.image, tmp_path / "x.dcm")
    seg = dicom.write_seg(ref, c1.image, tmp_path / "s1.dcm")
    with pytest.raises(ValueError, match="does not reference"):
        dicom.read_seg(seg, c2.image)


@pytest.mark.req("DCM-5")
def test_project_seg_versions_and_export(ds, tmp_path):
    p = Project.create(tmp_path / "proj", ds)
    p.import_predictions("ann")
    c1, c2 = discover(ds)[0]
    seg = dicom.write_seg(c1.reference, c1.image, tmp_path / "ref.dcm")
    v = p.save_version("case_001", seg, "ann", "dicom-seg")
    assert v.id == "v0002" and v.note == "from DICOM SEG ref.dcm"
    on_disk = sitk.GetArrayFromImage(sitk.ReadImage(str(p.version_path("case_001"))))
    assert np.array_equal(on_disk, sitk.GetArrayFromImage(sitk.ReadImage(str(c1.reference))))
    with pytest.raises(ProjectError, match="does not reference"):
        p.save_version("case_002", seg, "ann", "dicom-seg")
    out = p.export_seg("case_001", tmp_path / "out.dcm")
    back, labels = dicom.read_seg(out, c1.image)
    assert np.array_equal(sitk.GetArrayFromImage(back), on_disk)
    assert {lab.name for lab in labels} == {"sphere", "box"}  # names from the schema


@pytest.mark.req("DCM-6")
def test_series_are_never_sent_to_a_server(ds):
    from mivt_core.jobs import verify_request
    from mivt_core.remote import RemoteProvider, TransferAuthorization

    c = discover(ds)[0][0]
    req = verify_request(c.prediction, image=c.image, reference=c.reference)
    url = "http://127.0.0.1:9"  # nothing listens: any send attempt would fail differently
    with RemoteProvider(url, "t" * 20) as remote:
        with pytest.raises(ValueError, match="DICOM series are not sent"):
            remote.submit(req, transfer=TransferAuthorization(destination=url))


@pytest.mark.req("DCM-7")
def test_description_has_no_patient_identifiers(ds):
    from mivt_desktop.data import image_source

    c = discover(ds)[0][0]
    text = image_source(c)
    assert text.startswith("DICOM CT") and "60 images" in text
    assert "PHANTOM" not in text and "MIVT-DEMO" not in text


@pytest.mark.req("DCM-8")
def test_cli(ds, tmp_path, capsys):
    c = discover(ds)[0][0]
    assert cli(["dicom", "info", str(c.image)]) == 0
    assert "CT, synthetic phantom, 60 images" in capsys.readouterr().out
    seg = tmp_path / "s.dcm"
    assert cli(["dicom", "export-seg", str(c.reference), "--series", str(c.image), "--out",
                str(seg), "--profile", str(ds / "profile.toml")]) == 0
    back = tmp_path / "back.nii.gz"
    assert cli(["dicom", "import-seg", str(seg), "--series", str(c.image), "--out",
                str(back)]) == 0
    assert "1: sphere" in capsys.readouterr().out
    assert cli(["dicom", "import-seg", str(seg), "--series",
                str(ds / "case_002" / "image"), "--out", str(back)]) == 2
    assert cli(["dicom", "info", str(tmp_path)]) == 2
    assert cli(["verify", str(back), "--image", str(c.image), "--reference",
                str(c.reference), "--profile", str(ds / "profile.toml")]) == 0
