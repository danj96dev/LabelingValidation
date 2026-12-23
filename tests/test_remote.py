"""Remote processing: a real server on localhost, driven by RemoteProvider and raw HTTP."""

import hashlib
import json
import socket
import threading
import time
import urllib.request

import pytest
import uvicorn

from mivt_core.jobs import JobRequest, verify_request
from mivt_core.phantoms import demo_case as write_demo_case
from mivt_core.providers import LocalProvider
from mivt_core.remote import (
    RemoteError,
    RemoteProvider,
    TransferAuthorization,
    TransferNotAuthorized,
)
from mivt_server.app import create_app

TOKEN = "test-token-0123456789"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    data = tmp_path_factory.mktemp("server")
    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(create_app(data, TOKEN, "test"), host="127.0.0.1",
                                        port=port, log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    deadline = time.time() + 30
    while not srv.started:
        assert time.time() < deadline, "server did not start"
        time.sleep(0.05)
    yield {"url": f"http://127.0.0.1:{port}", "data": data}
    srv.should_exit = True
    t.join(timeout=10)


@pytest.fixture(scope="module")
def case(tmp_path_factory):
    d = tmp_path_factory.mktemp("case")
    write_demo_case(d)
    return d


@pytest.fixture
def remote(server):
    with RemoteProvider(server["url"], TOKEN) as p:
        yield p


def _req(case):
    return verify_request(case / "prediction.nii.gz", image=case / "image.nii.gz",
                          reference=case / "reference.nii.gz", profile=case / "profile.toml")


def _allow(server, req):
    return TransferAuthorization.for_files(server["url"], [r.path for r in req.inputs.values()])


def _raw(server, method, path, body=None, headers=None, token=TOKEN):
    data = json.dumps(body).encode() if isinstance(body, dict) else body
    h = {"Authorization": f"Bearer {token}", **(headers or {})}
    if isinstance(body, dict):
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(server["url"] + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def _comparable(payload: dict) -> dict:
    p = json.loads(json.dumps(payload))
    prov = p["provenance"]
    for k in ("provider", "environment", "started_at", "finished_at"):
        prov.pop(k)
    return p


@pytest.mark.req("REM-1")
def test_remote_and_local_results_are_identical(server, remote, case):
    req = _req(case)
    job = remote.submit(req, transfer=_allow(server, req))
    r = remote.result(job, timeout=120)
    assert r.state == "succeeded", (r.error, remote.logs(job))
    with LocalProvider() as local:
        lr = local.result(local.submit(req), timeout=120)
    assert r.payload["provenance"]["provider"] == "remote:test"
    assert lr.payload["provenance"]["provider"] == "local"
    assert _comparable(r.payload) == _comparable(lr.payload)  # metrics bit-identical


@pytest.mark.req("REM-1")
def test_remote_events_run_through_states(server, remote, case):
    req = _req(case)
    job = remote.submit(req, transfer=_allow(server, req))
    states = [e.state for e in remote.events(job) if e.kind == "state"]
    assert states == ["queued", "running", "succeeded"]


@pytest.mark.req("REM-2")
def test_nothing_is_sent_without_authorization(server, remote, tmp_path):
    d = tmp_path / "private"
    write_demo_case(d)
    req = _req(d)
    before = set((server["data"] / "blobs").rglob("*"))
    with pytest.raises(TransferNotAuthorized):
        remote.submit(req)
    partial = TransferAuthorization.for_files(server["url"], [d / "prediction.nii.gz"])
    with pytest.raises(TransferNotAuthorized):
        remote.submit(req, transfer=partial)
    other = TransferAuthorization(destination="https://elsewhere.example")
    with pytest.raises(TransferNotAuthorized):
        remote.submit(req, transfer=other)
    assert set((server["data"] / "blobs").rglob("*")) == before


@pytest.mark.req("REM-2")
def test_only_file_names_reach_the_server(server, remote, case):
    req = _req(case)
    job = remote.submit(req, transfer=_allow(server, req))
    assert remote.result(job, timeout=120).state == "succeeded"
    remote_id = remote._jobs[job].extra["remote_id"]
    _, raw = _raw(server, "GET", f"/v1/jobs/{remote_id}/result")
    server_paths = [f["path"] for f in raw["payload"]["provenance"]["inputs"]]
    assert all(str(case) not in p for p in server_paths)
    assert all(str(case) in f["path"] for f in remote.result(job).payload["provenance"]["inputs"])


@pytest.mark.req("REM-3")
def test_token_required(server):
    assert _raw(server, "GET", "/v1/health", token="")[0] == 200
    assert _raw(server, "GET", "/v1/capabilities", token="wrong-token")[0] == 401
    with RemoteProvider(server["url"], "wrong-token") as bad, pytest.raises(RemoteError) as e:
        bad.capabilities()
    assert e.value.status == 401


@pytest.mark.req("REM-4")
def test_blob_hash_is_verified_and_uploads_are_skipped(server, remote, case):
    good = b"some bytes"
    wrong = hashlib.sha256(b"other bytes").hexdigest()
    hdr = {"Content-Type": "application/octet-stream"}
    assert _raw(server, "PUT", f"/v1/blobs/{wrong}", good, hdr)[0] == 400
    assert _raw(server, "PUT", "/v1/blobs/..x", good, hdr)[0] in (404, 422)
    sha = hashlib.sha256(good).hexdigest()
    assert _raw(server, "PUT", f"/v1/blobs/{sha}", good, hdr)[0] == 201
    assert _raw(server, "PUT", f"/v1/blobs/{sha}", good, hdr)[0] == 200  # already stored
    req = _req(case)  # uploaded by earlier tests: hashes match, nothing is sent again
    job = remote.submit(req, transfer=_allow(server, req))
    assert remote.result(job, timeout=120).state == "succeeded"
    assert "uploading" not in remote.logs(job)


@pytest.mark.req("REM-5")
def test_idempotency_key(server):
    body = {"operation": "diagnostics.sleep", "inputs": {}, "config": {"seconds": 0.1}}
    k = {"Idempotency-Key": "key-0001-abcdef"}
    s1, a = _raw(server, "POST", "/v1/jobs", body, k)
    s2, b = _raw(server, "POST", "/v1/jobs", body, k)
    assert (s1, s2) == (201, 200) and a["job_id"] == b["job_id"]
    s3, _ = _raw(server, "POST", "/v1/jobs", {**body, "config": {"seconds": 0.2}}, k)
    assert s3 == 409
    assert _raw(server, "POST", "/v1/jobs", body)[0] == 422  # key is required


@pytest.mark.req("REM-5")
def test_server_rejects_bad_inputs(server):
    k = {"Idempotency-Key": "key-0002-abcdef"}
    missing = {"operation": "verification.verify_case",
               "inputs": {"prediction": {"path": "p.nii.gz", "sha256": "0" * 64}}}
    s, d = _raw(server, "POST", "/v1/jobs", missing, k)
    assert s == 409 and d["detail"]["missing"] == ["0" * 64]
    sha = hashlib.sha256(b"x").hexdigest()
    _raw(server, "PUT", f"/v1/blobs/{sha}", b"x", {"Content-Type": "application/octet-stream"})
    exe = {"operation": "verification.verify_case",
           "inputs": {"prediction": {"path": "evil.exe", "sha256": sha}}}
    assert _raw(server, "POST", "/v1/jobs", exe, {"Idempotency-Key": "key-0003-abc"})[0] == 422


@pytest.mark.req("REM-6")
def test_remote_cancel(server, remote):
    job = remote.submit(JobRequest(operation="diagnostics.sleep", inputs={},
                                   config={"seconds": 30}), transfer=None)
    deadline = time.time() + 30
    while remote.status(job).state != "running":
        assert time.time() < deadline
        time.sleep(0.05)
    remote.cancel(job)
    assert remote.result(job, timeout=30).state == "cancelled"


@pytest.mark.req("REM-7")
def test_unreachable_server_fails_and_never_runs_locally(case):
    with RemoteProvider(f"http://127.0.0.1:{_free_port()}", TOKEN) as p:
        req = _req(case)
        with pytest.raises(ConnectionError):
            p.submit(req, transfer=TransferAuthorization.for_files(p.url, [
                r.path for r in req.inputs.values()]))
        assert p._jobs == {}


@pytest.mark.req("REM-2", "CLI-1")
def test_cli_remote_needs_explicit_consent(server, tmp_path, monkeypatch, capsys):
    from mivt_core.cli import main

    d = tmp_path / "cli"
    write_demo_case(d)
    monkeypatch.setenv("MIVT_TOKEN", TOKEN)
    args = ["verify", str(d / "prediction.nii.gz"), "--reference", str(d / "reference.nii.gz"),
            "--profile", str(d / "profile.toml"), "--remote", server["url"]]
    before = set((server["data"] / "blobs").rglob("*"))
    assert main(args) == 2
    assert "--allow-upload" in capsys.readouterr().err
    assert set((server["data"] / "blobs").rglob("*")) == before
    out = tmp_path / "r.json"
    assert main([*args, "--allow-upload", "--out", str(out)]) == 1  # demo case fails, as planted
    assert json.loads(out.read_text())["provenance"]["provider"] == "remote:test"


@pytest.mark.req("REM-2", "UI-2")
def test_desktop_asks_before_sending_and_runs_remotely(server, tmp_path, qtbot, monkeypatch):
    from mivt_core.phantoms import demo_dataset
    from mivt_desktop import main_window as mw
    from mivt_desktop.remote_ui import Location

    demo_dataset(tmp_path / "ds", n_cases=2)
    asked = []

    def consent(answer):
        def ask(parent, url, files):
            asked.append((url, sorted(f.name for f in files)))
            return answer(url, files)
        return ask

    monkeypatch.setattr(mw, "ask_transfer", consent(lambda url, files: None))
    win = mw.MainWindow(location=Location("remote", server["url"], TOKEN))
    qtbot.addWidget(win)
    assert win.location.text().startswith("Remote")
    win.open_folder(tmp_path / "ds")
    qtbot.waitUntil(lambda: len(win.cases) == 2, timeout=20000)
    before = set((server["data"] / "blobs").rglob("*"))
    win.verify_all()  # declined: nothing queued, nothing sent
    assert asked and asked[-1][0] == server["url"] and not win.jobs.busy
    assert set((server["data"] / "blobs").rglob("*")) == before

    monkeypatch.setattr(mw, "ask_transfer", consent(TransferAuthorization.for_files))
    win.verify_all()
    qtbot.waitUntil(lambda: len(win.results) == 2, timeout=120000)
    assert {r["provenance"]["provider"] for r in win.results.values()} == {"remote:test"}
    assert "prediction.nii.gz" in asked[-1][1]
    win.close()
