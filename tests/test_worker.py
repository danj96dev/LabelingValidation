"""Subprocess execution (spawn) used by local jobs and the smoke test."""

from mivt_core.worker import run_demo_verification, selfcheck_ok


def test_demo_verification_runs_in_spawned_subprocess():
    r = run_demo_verification()
    assert selfcheck_ok(r), r
