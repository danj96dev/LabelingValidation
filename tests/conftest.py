import json
import tomllib
from pathlib import Path

import numpy as np
import pytest
import SimpleITK as sitk

# --- requirement traceability: @pytest.mark.req("ID") -------------------------------------------

REQUIREMENTS = tomllib.loads((Path(__file__).parent / "requirements.toml").read_text("utf-8"))
_outcomes: dict[str, str] = {}


def pytest_addoption(parser):
    parser.addoption("--trace-out", help="write requirement -> test outcomes as JSON")


def pytest_configure(config):
    config.addinivalue_line("markers", "req(*ids): requirement ids (tests/requirements.toml)")


def pytest_collection_modifyitems(config, items):
    unknown = {(i.nodeid, r) for i in items for m in i.iter_markers("req") for r in m.args
               if r not in REQUIREMENTS}
    if unknown:
        raise pytest.UsageError(f"unknown requirement ids: {sorted(unknown)}")
    config._req_items = {i.nodeid: sorted({r for m in i.iter_markers("req") for r in m.args})
                         for i in items}


def pytest_runtest_logreport(report):
    if report.failed:  # in any phase, including teardown after a passing call
        _outcomes[report.nodeid] = "failed"
    elif report.skipped:
        _outcomes.setdefault(report.nodeid, "skipped")
    elif report.when == "call":
        _outcomes.setdefault(report.nodeid, "passed")


def pytest_sessionfinish(session):
    out = session.config.getoption("--trace-out")
    if out:
        tests = [{"nodeid": n, "reqs": r, "outcome": _outcomes.get(n, "not run")}
                 for n, r in getattr(session.config, "_req_items", {}).items()]
        Path(out).write_text(json.dumps({"requirements": REQUIREMENTS, "tests": tests}, indent=1),
                             encoding="utf-8")



def write_mask(path, arr, spacing=(1.0, 1.0, 1.0), direction=None, origin=None):
    """Write a z,y,x uint8 array as NIfTI and return the path as str."""
    img = sitk.GetImageFromArray(np.asarray(arr, dtype=np.uint8))
    img.SetSpacing(spacing)
    if direction is not None:
        img.SetDirection(direction)
    if origin is not None:
        img.SetOrigin(origin)
    sitk.WriteImage(img, str(path))
    return str(path)


@pytest.fixture
def cube():
    """20^3 array with a 10^3 cube of label 1 at index 5..14."""
    a = np.zeros((20, 20, 20), np.uint8)
    a[5:15, 5:15, 5:15] = 1
    return a
