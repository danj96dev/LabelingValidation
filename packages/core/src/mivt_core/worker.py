"""Self-check: verify the synthetic demo case through LocalProvider's worker process.

Used by `mivt selfcheck` and the compiled-build smoke tests: it proves that spawning the
worker, the job contract and the verification engine all work in this build.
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
