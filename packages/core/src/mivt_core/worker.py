"""Subprocess job execution. M2 replaces this with the job runner behind LocalProvider."""

from __future__ import annotations

import multiprocessing as mp
import os
import tempfile
from concurrent.futures import ProcessPoolExecutor


def _demo_verification() -> dict:
    """Runs in the worker process: generate the demo case and verify it end to end."""
    from mivt_core.phantoms import (
        DEMO_SPHERE_RADIUS_MM,
        DEMO_SPHERE_SHIFT_MM,
        analytic_dice_offset_spheres,
        demo_case,
    )
    from mivt_core.profile import load_profile
    from mivt_core.verify import verify_case

    with tempfile.TemporaryDirectory(prefix="mivt-selfcheck-") as tmp:
        p = demo_case(tmp)
        r = verify_case(p["prediction"], image=p["image"], reference=p["reference"],
                        profile=load_profile(p["profile"]))
    errors = [f"{f.check}:{f.label}" for f in r.findings if f.severity == "error"]
    return {
        "pid": os.getpid(),
        "verdict": r.verdict,
        "errors": errors,
        "dice": r.labels[0].comparison.dice,
        "analytic": analytic_dice_offset_spheres(DEMO_SPHERE_RADIUS_MM, DEMO_SPHERE_SHIFT_MM),
    }


def run_demo_verification() -> dict:
    """Verify the synthetic demo case in a spawned subprocess."""
    with ProcessPoolExecutor(max_workers=1, mp_context=mp.get_context("spawn")) as pool:
        result = pool.submit(_demo_verification).result(timeout=300)
    result["parent_pid"] = os.getpid()
    return result


def selfcheck_ok(r: dict) -> bool:
    """Expected outcome: only the planted defect fails, and Dice matches the analytic value."""
    return (
        r["pid"] != r["parent_pid"]
        and r["verdict"] == "fail"
        and r["errors"] == ["labels.components:2"]
        and abs(r["dice"] - r["analytic"]) < 0.01
    )


def serve_verification(inbox, outbox) -> None:
    """Worker-process loop: verify cases from `inbox`, post results to `outbox`, forever.

    Messages in: {"id", "prediction", "image", "reference", "profile"} (paths or None).
    Messages out: {"id", "ok": True, "result": dict} or {"id", "ok": False, "error": str}.
    """
    import json

    from mivt_core.profile import load_profile
    from mivt_core.verify import verify_case

    while True:
        job = inbox.get()
        try:
            r = verify_case(job["prediction"], image=job["image"], reference=job["reference"],
                            profile=load_profile(job["profile"]))
            outbox.put({"id": job["id"], "ok": True, "result": json.loads(r.model_dump_json())})
        except Exception as exc:  # noqa: BLE001 - reported to the UI, never retried
            outbox.put({"id": job["id"], "ok": False, "error": f"{type(exc).__name__}: {exc}"})
