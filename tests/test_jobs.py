"""Job contract and LocalProvider: states, events, idempotency, cancel, failures."""

import pytest

from mivt_core.jobs import JobRequest, verify_request
from mivt_core.phantoms import demo_case
from mivt_core.providers import LocalProvider


def sleep_req(seconds: float) -> JobRequest:
    return JobRequest(operation="diagnostics.sleep", inputs={}, config={"seconds": seconds})


def states(provider, job_id):
    return [e.state for e in provider.poll(job_id) if e.kind == "state"]


@pytest.fixture(params=[True, False], ids=["inline", "subprocess"])
def provider(request):
    p = LocalProvider(inline=request.param)
    yield p
    p.close()


@pytest.mark.req("JOB-1")
def test_job_verify_case_end_to_end(provider, tmp_path):
    p = demo_case(tmp_path)
    job = provider.submit(verify_request(p["prediction"], image=p["image"],
                                         reference=p["reference"], profile=p["profile"]))
    res = provider.result(job, timeout=120)
    assert res.state == "succeeded", res.error
    assert res.payload["verdict"] == "fail"
    assert res.payload["provenance"]["provider"] == "local"
    assert states(provider, job) == ["queued", "running", "succeeded"]
    progress = [e.fraction for e in provider.poll(job) if e.kind == "progress"]
    assert progress == sorted(progress) and progress[-1] == 1.0
    assert "profile demo" in provider.logs(job)


@pytest.mark.req("JOB-1")
def test_job_events_iterator_ends_at_terminal_state(provider):
    job = provider.submit(sleep_req(0.2))
    events = list(provider.events(job))
    assert events[-1].state == "succeeded"
    assert [e.seq for e in events] == sorted(e.seq for e in events)


@pytest.mark.req("JOB-2")
def test_job_idempotency_key_returns_same_job(provider):
    a = provider.submit(sleep_req(0.05), idempotency_key="k1")
    b = provider.submit(sleep_req(0.05), idempotency_key="k1")
    assert a == b
    assert provider.result(a, timeout=60).state == "succeeded"


@pytest.mark.req("JOB-3")
def test_job_cancel_queued_and_running(provider):
    first = provider.submit(sleep_req(30))
    second = provider.submit(sleep_req(30))
    for e in provider.events(first):
        if e.kind == "progress":
            break  # first is running
    provider.cancel(second)
    provider.cancel(first)
    assert provider.result(first, timeout=10).state == "cancelled"
    assert provider.result(second, timeout=10).state == "cancelled"
    assert states(provider, second) == ["queued", "cancelled"]
    # the provider keeps working after a cancel (a new worker starts if needed)
    again = provider.submit(sleep_req(0.05))
    assert provider.result(again, timeout=60).state == "succeeded"


@pytest.mark.req("JOB-4")
def test_job_failure_is_reported_not_retried(provider, tmp_path):
    job = provider.submit(verify_request(tmp_path / "missing.nii.gz"))
    res = provider.result(job, timeout=60)
    assert res.state == "failed"
    assert res.error
    assert "Traceback" in provider.logs(job)
    assert states(provider, job) == ["queued", "running", "failed"]


@pytest.mark.req("JOB-4")
def test_job_bad_requests_are_rejected_at_submit():
    with LocalProvider(inline=True) as p:
        with pytest.raises(ValueError, match="unknown operation"):
            p.submit(JobRequest(operation="nope", inputs={}))
        with pytest.raises(ValueError, match="missing inputs"):
            p.submit(JobRequest(operation="verification.verify_case", inputs={}))
        with pytest.raises(ValueError, match="version"):
            p.submit(JobRequest(operation="diagnostics.sleep", operation_version="9",
                                inputs={}))


@pytest.mark.req("JOB-5")
def test_job_input_hash_mismatch_fails(tmp_path):
    p = demo_case(tmp_path)
    req = verify_request(p["prediction"])
    req.inputs["prediction"].sha256 = "0" * 64
    with LocalProvider(inline=True) as prov:
        res = prov.result(prov.submit(req), timeout=60)
    assert res.state == "failed" and "sha256" in res.error


@pytest.mark.req("JOB-6")
def test_capabilities_describe_verification():
    with LocalProvider(inline=True) as p:
        ops = {d.id: d for d in p.capabilities()}
    v = ops["verification.verify_case"]
    assert v.inputs["prediction"].required and not v.inputs["reference"].required
