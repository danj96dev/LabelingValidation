"""Subprocess execution (spawn) used by local jobs and the smoke test."""

import pytest

from mivt_core.worker import formats_ok, run_demo_verification, run_format_checks, selfcheck_ok


@pytest.mark.req("JOB-1")
def test_demo_verification_runs_in_spawned_subprocess():
    r = run_demo_verification()
    assert selfcheck_ok(r), r


@pytest.mark.req("REL-3")
def test_format_checks_pass_from_source():
    r = run_format_checks()
    assert formats_ok(r), r
