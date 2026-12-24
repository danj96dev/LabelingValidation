"""Self-check: verify the synthetic demo case through LocalProvider's worker process, and
exercise the file formats and the model runtime.

Used by `mivt selfcheck` and the compiled-build smoke tests: it proves that spawning the
worker, the job contract and the verification engine all work in this build, and that the
libraries loaded by name at runtime (pydicom's pixel handlers, highdicom, dicognito, ONNX
Runtime, Pillow's image plugins) made it into a packaged build.
"""

from __future__ import annotations

import os
import tempfile


def run_demo_verification() -> dict:
    from mivt_core.jobs import verify_request
    from mivt_core.phantoms import (
        DEMO_SPHERE_RADIUS_MM,
        DEMO_SPHERE_SHIFT_MM,
        analytic_dice_offset_spheres,
        demo_case,
    )
    from mivt_core.providers import LocalProvider

    with tempfile.TemporaryDirectory(prefix="mivt-selfcheck-") as tmp, LocalProvider() as prov:
        p = demo_case(tmp)
        job = prov.submit(verify_request(p["prediction"], image=p["image"],
                                         reference=p["reference"], profile=p["profile"]))
        res = prov.result(job, timeout=300)
        worker_pid = prov.worker_pid
    if res.state != "succeeded":
        return {"state": res.state, "error": res.error, "parent_pid": os.getpid()}
    r = res.payload
    return {
        "state": res.state,
        "pid": worker_pid,
        "parent_pid": os.getpid(),
        "provider": r["provenance"]["provider"],
        "verdict": r["verdict"],
        "errors": [f"{f['check']}:{f['label']}" for f in r["findings"]
                   if f["severity"] == "error"],
        "dice": r["labels"][0]["comparison"]["dice"],
        "analytic": analytic_dice_offset_spheres(DEMO_SPHERE_RADIUS_MM, DEMO_SPHERE_SHIFT_MM),
    }


def selfcheck_ok(r: dict) -> bool:
    """Expected: ran in another process, only the planted defect fails, Dice is analytic."""
    return (
        r.get("state") == "succeeded"
        and r["pid"] not in (None, r["parent_pid"])
        and r["verdict"] == "fail"
        and r["errors"] == ["labels.components:2"]
        and abs(r["dice"] - r["analytic"]) < 0.01
    )


def run_format_checks() -> dict[str, str]:
    """Each check: "ok", or the error. DICOM series, SEG and pseudonymisation round trips,
    2D images, and the demo model."""
    import traceback
    from pathlib import Path

    import numpy as np
    import SimpleITK as sitk

    from mivt_core.phantoms import demo_2d, demo_case, write_demo_model, write_dicom_series

    out: dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="mivt-formats-") as tmp:
        root = Path(tmp)
        case = demo_case(root / "case")
        image = sitk.ReadImage(str(case["image"]))
        ref = sitk.GetArrayFromImage(sitk.ReadImage(str(case["reference"])))

        def check(name, fn):
            try:
                fn()
                out[name] = "ok"
            except Exception as exc:  # noqa: BLE001 - reported, not raised
                out[name] = f"{type(exc).__name__}: {exc}".strip()
                out[name + ".trace"] = traceback.format_exc(limit=-3)

        def dicom_series():
            from mivt_core.dicom import list_series, read_series

            write_dicom_series(image, root / "series")
            assert len(list_series(root / "series")) == 1
            got = sitk.GetArrayFromImage(read_series(root / "series"))
            assert got.shape == ref.shape, got.shape

        def dicom_seg():
            from mivt_core.dicom import SegLabel, read_seg, write_seg

            write_seg(case["reference"], root / "series", root / "seg.dcm",
                      [SegLabel(1, "sphere"), SegLabel(2, "box")])
            img, _ = read_seg(root / "seg.dcm", root / "series")
            assert np.array_equal(sitk.GetArrayFromImage(img), ref)

        def dicom_pseudonymise():
            import pydicom

            from mivt_core.dicom import pseudonymise_series

            res = pseudonymise_series(root / "series", root / "pseudo", "CASE-1", "seed")
            ds = pydicom.dcmread(res.files[0])
            assert str(ds.PatientID) == "CASE-1" and res.original_patient_id != "CASE-1"

        def images_2d():
            from mivt_core.io import read_image

            demo_2d(root / "2d", n_cases=2)
            files = [f for f in (root / "2d").iterdir() if f.suffix in (".png", ".jpg")]
            assert files and all(read_image(f).GetDimension() == 2 for f in files)

        def model():
            from mivt_core.metrics import label_diff
            from mivt_core.predict import predict

            write_demo_model(root / "model")
            predict(case["image"], root / "model", root / "pre.nii.gz")
            pre = sitk.GetArrayFromImage(sitk.ReadImage(str(root / "pre.nii.gz")))
            dice = min(r["dice"] for r in label_diff(ref, pre, 1.0))
            assert dice > 0.9, dice

        check("dicom_series", dicom_series)
        check("dicom_seg", dicom_seg)
        check("dicom_pseudonymise", dicom_pseudonymise)
        check("images_2d", images_2d)
        check("model", model)
    return out


def formats_ok(r: dict[str, str]) -> bool:
    return all(v == "ok" for k, v in r.items() if not k.endswith(".trace"))
