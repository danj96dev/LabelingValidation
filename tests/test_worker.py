"""Subprocess execution (spawn) used by local jobs and the smoke test."""

import pytest

from mivt_core.worker import run_demo_verification, selfcheck_ok


@pytest.mark.req("JOB-1")
def test_demo_verification_runs_in_spawned_subprocess():
    r = run_demo_verification()
    assert selfcheck_ok(r), r
