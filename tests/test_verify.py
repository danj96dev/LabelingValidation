"""End-to-end verification, profiles, CLI exit codes and reproducibility (VER-*)."""

import json

import numpy as np
import pytest
import SimpleITK as sitk
from pydantic import ValidationError

from conftest import write_mask
from mivt_core.cli import main
from mivt_core.metrics import METRIC_SPEC_VERSION
from mivt_core.phantoms import (
    DEMO_SPHERE_RADIUS_MM,
    DEMO_SPHERE_SHIFT_MM,
    analytic_dice_offset_spheres,
    demo_case,
)
from mivt_core.profile import Profile, load_profile
from mivt_core.verify import verify_case


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    return demo_case(tmp_path_factory.mktemp("demo"))


def _run_demo(demo):
    return verify_case(demo["prediction"], image=demo["image"], reference=demo["reference"],
                       profile=load_profile(demo["profile"]))


@pytest.mark.req("VER-1")
def test_ver_demo_finds_exactly_the_planted_defect(demo):
    r = _run_demo(demo)
    assert r.verdict == "fail"
    errors = [(f.check, f.label) for f in r.findings if f.severity == "error"]
    assert errors == [("labels.components", 2)]
    sphere = r.labels[0].comparison
    expected = analytic_dice_offset_spheres(DEMO_SPHERE_RADIUS_MM, DEMO_SPHERE_SHIFT_MM)
    assert sphere.dice == pytest.approx(expected, abs=0.01)


@pytest.mark.req("VER-2")
def test_ver_findings_are_localised(demo):
    r = _run_demo(demo)
    frag = next(f for f in r.findings if f.check == "labels.components")
    # Planted fragment: array [50:52, 100:104, 100:104] at spacing (0.8, 0.8, 1.5).
    assert frag.location_mm == pytest.approx([101.5 * 0.8, 101.5 * 0.8, 50.5 * 1.5])
    assert r.labels[0].comparison.hd_location_mm is not None


@pytest.mark.req("VER-3")
def test_ver_reproducible_apart_from_timestamps(demo):
    def stable(r):
        d = r.model_dump(mode="json")
        for k in ("started_at", "finished_at"):
            d["provenance"].pop(k)
        return d

    assert stable(_run_demo(demo)) == stable(_run_demo(demo))


@pytest.mark.req("VER-4")
def test_ver_provenance_identifies_inputs_and_profile(demo):
    p = _run_demo(demo).provenance
    assert [i.role for i in p.inputs] == ["image", "prediction", "reference"]
    assert all(len(i.sha256) == 64 for i in p.inputs)
    assert p.profile_sha256 == load_profile(demo["profile"]).sha256()
    assert p.metric_spec_version == METRIC_SPEC_VERSION and p.limitations


@pytest.mark.req("VER-5")
def test_ver_threshold_failure_and_undefined_metric(tmp_path, cube):
    empty = np.zeros_like(cube)
    prof = Profile(defaults={"dice_min": 0.5, "hd95_max_mm": 2.0})
    r = verify_case(write_mask(tmp_path / "p.nii.gz", empty),
                    reference=write_mask(tmp_path / "r.nii.gz", cube), profile=prof)
    checks = {f.check for f in r.findings}
    assert {"compare.dice", "compare.hd95_mm"} <= checks
    assert "undefined" in next(f.message for f in r.findings if f.check == "compare.hd95_mm")


@pytest.mark.req("VER-6")
def test_ver_label_map_unexpected_and_missing(tmp_path, cube):
    arr = cube * 3  # label 3 only
    prof = Profile(labels={1: {"name": "liver"}})
    r = verify_case(write_mask(tmp_path / "p.nii.gz", arr), profile=prof)
    checks = {(f.check, f.label) for f in r.findings}
    assert {("labels.unexpected", 3), ("labels.missing", 1)} <= checks


@pytest.mark.req("VER-6")
def test_ver_non_integer_mask_rejected(tmp_path, cube):
    img = sitk.GetImageFromArray(cube.astype(np.float32))
    sitk.WriteImage(img, str(tmp_path / "f.nii.gz"))
    r = verify_case(tmp_path / "f.nii.gz")
    assert "mask.dtype" in {f.check for f in r.findings}


@pytest.mark.req("PRF-1")
def test_profile_per_label_override():
    prof = Profile(defaults={"dice_min": 0.8, "hd95_max_mm": 3},
                   labels={2: {"name": "x", "dice_min": 0.95}})
    t = prof.thresholds_for(2)
    assert (t.dice_min, t.hd95_max_mm) == (0.95, 3)
    assert prof.thresholds_for(1).dice_min == 0.8


@pytest.mark.req("PRF-1")
def test_profile_rejects_unknown_keys(tmp_path):
    (tmp_path / "bad.toml").write_text('schema_version = "1"\ndice_minn = 0.9\n')
    with pytest.raises(ValidationError):
        load_profile(tmp_path / "bad.toml")


@pytest.mark.req("CLI-1")
def test_cli_exit_codes(tmp_path, demo, cube, capsys):
    p = write_mask(tmp_path / "p.nii.gz", cube)
    assert main(["verify", p, "--reference", p]) == 0
    out = tmp_path / "r.json"
    assert main(["verify", str(demo["prediction"]), "--reference", str(demo["reference"]),
                 "--profile", str(demo["profile"]), "--out", str(out)]) == 1
    assert json.loads(out.read_text())["verdict"] == "fail"
    assert main(["verify", str(tmp_path / "missing.nii.gz")]) == 2
