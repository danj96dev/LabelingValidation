"""Subprocess job execution (M0 spike: proves `spawn` works in source and Nuitka builds)."""

from __future__ import annotations

import multiprocessing as mp
import os
from concurrent.futures import ProcessPoolExecutor


def _offset_sphere_dice(radius: float, offset: float) -> dict:
    """Runs in the worker process. Must stay importable at module level for `spawn`."""
    from mivt_core.metrics import dice
    from mivt_core.phantoms import analytic_dice_offset_spheres, sphere_mask

    size, spacing = (128, 128, 128), (0.5, 0.5, 0.5)
    c = 32.0
    a = sphere_mask(size, spacing, (c, c, c), radius)
    b = sphere_mask(size, spacing, (c + offset, c, c), radius)
    return {
        "pid": os.getpid(),
        "dice": dice(a, b),
        "analytic": analytic_dice_offset_spheres(radius, offset),
    }


def run_offset_sphere_dice(radius: float = 15.0, offset: float = 5.0) -> dict:
    """Compute the demo job in a spawned subprocess and return its result."""
    with ProcessPoolExecutor(max_workers=1, mp_context=mp.get_context("spawn")) as pool:
        result = pool.submit(_offset_sphere_dice, radius, offset).result(timeout=120)
    result["parent_pid"] = os.getpid()
    return result
