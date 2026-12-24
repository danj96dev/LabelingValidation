"""RemoteProvider: run jobs on a mivt server (packages/server). Standard library only.

Data leaves the machine only with a TransferAuthorization that covers every input file for this
server, given by the user (consent dialog, `--allow-upload`) or by organization policy. The check
is here, in the provider, not in the UI. Without it `submit` raises before anything is sent.

Inputs go as content-addressed blobs (`PUT /v1/blobs/{sha256}`, skipped when the server has
them). Only the file name travels with a job, never the local folder. Events arrive over SSE.
Nothing is retried and nothing falls back to local processing: if the server is unreachable the
job fails and says so.
"""

from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal

from mivt_core import jobs as J
from mivt_core.io import sha256_file
from mivt_core.jobs import JobRequest
from mivt_core.providers import JobBook

API = "/v1"


def normalize_url(url: str) -> str:
    url = url.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise ValueError(f"server URL must start with http:// or https://: {url!r}")
    return url


@dataclass(frozen=True)
class TransferAuthorization:
    """Permission to send files to one server. `paths=None` covers any file (a session-wide
    "don't ask again" or an organization policy)."""

    destination: str
    paths: frozenset[str] | None = None
    granted_by: Literal["user", "policy"] = "user"
    granted_at: datetime = field(default_factory=J.now)

    @classmethod
    def for_files(cls, destination: str, paths, granted_by: Literal["user", "policy"] = "user"):
        return cls(normalize_url(destination), frozenset(_key(p) for p in paths), granted_by)

    def covers(self, destination: str, path) -> bool:
        return (normalize_url(destination) == normalize_url(self.destination)
                and (self.paths is None or _key(path) in self.paths))


def _key(path) -> str:
    return os.path.normcase(os.path.abspath(path))


class TransferNotAuthorized(PermissionError):
    """Raised by RemoteProvider.submit before any data is sent."""


class RemoteError(RuntimeError):
    def __init__(self, status: int, detail):
        super().__init__(f"server answered {status}: {detail}")
        self.status, self.detail = status, detail


class _Http:
    def __init__(self, base_url: str, token: str, timeout: float = 30):
        self.base, self.token, self.timeout = normalize_url(base_url), token, timeout

    def open(self, method: str, path: str, *, body=None, data=None, headers=None,
             timeout: float | None = None):
        h = {"Authorization": f"Bearer {self.token}", **(headers or {})}
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + API + path, data=data, method=method, headers=h)
        try:
            return urllib.request.urlopen(req, timeout=timeout or self.timeout)  # noqa: S310
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read() or b"{}").get("detail", e.reason)
            except ValueError:
                detail = e.reason
            raise RemoteError(e.code, detail) from None
        except urllib.error.URLError as e:
            raise ConnectionError(f"cannot reach {self.base}: {e.reason}") from None

    def json(self, method: str, path: str, **kw):
        with self.open(method, path, **kw) as r:
            return json.loads(r.read() or b"null")


class _Progress:
    """File wrapper that reports upload progress while urllib reads it."""

    def __init__(self, f, size: int, report):
        self.f, self.size, self.done, self.report = f, size, 0, report

    def read(self, n=-1):
        chunk = self.f.read(n)
        self.done += len(chunk)
        self.report(self.done / self.size if self.size else 1.0)
        return chunk


class RemoteProvider(JobBook):
    def __init__(self, url: str, token: str, *, timeout: float = 30):
        super().__init__()
        self.http = _Http(url, token, timeout)
        self.url = self.http.base
        self.name = f"remote:{self.url}"
        self._caps: list[J.OperationDescriptor] | None = None
        self._closed = False
        self._queue: list[str] = []
        self._sender = threading.Thread(target=self._send_loop, name="mivt-remote-send",
                                        daemon=True)
        self._sender.start()

    # --- API -------------------------------------------------------------------------------
    def health(self) -> dict:
        """Unauthenticated server identity; raises ConnectionError if unreachable."""
        return self.http.json("GET", "/health", timeout=10)

    def capabilities(self) -> list[J.OperationDescriptor]:
        if self._caps is None:
            self._caps = [J.OperationDescriptor.model_validate(d)
                          for d in self.http.json("GET", "/capabilities")]
        return self._caps

    def submit(self, req: JobRequest, *, idempotency_key: str | None = None,
               transfer: TransferAuthorization | None = None) -> str:
        if req.operation == "segmentation.predict":  # checked first, like series below
            raise ValueError("pre-labels run on this computer in this version; running models "
                             "on a server comes later")
        series = [Path(ref.path).name for ref in req.inputs.values() if Path(ref.path).is_dir()]
        if series:  # checked first: refused without contacting the server at all
            raise ValueError("DICOM series are not sent to servers yet: "
                             + ", ".join(series) + ". Verify locally, or convert to NIfTI.")
        self._validate(req)
        not_covered = [ref.path for ref in req.inputs.values()
                       if transfer is None or not transfer.covers(self.url, ref.path)]
        if not_covered:
            raise TransferNotAuthorized(
                f"sending {len(not_covered)} file(s) to {self.url} was not authorized: "
                + ", ".join(Path(p).name for p in not_covered))
        with self._lock:
            job_id, created = self._new_job(req, idempotency_key)
            if created:
                self._jobs[job_id].extra.update(
                    transfer=transfer, key=idempotency_key or uuid.uuid4().hex)
                self._queue.append(job_id)
                self._lock.notify_all()
        return job_id

    def cancel(self, job_id: str) -> None:
        with self._lock:
            rec = self._rec(job_id)
            if rec.status.state in J.TERMINAL:
                return
            rec.cancel_flag = True
            remote = rec.extra.get("remote_id")
            if remote is None:  # not sent yet: the sender skips it
                self._finish(job_id, "cancelled")
                return
        try:
            self.http.json("POST", f"/jobs/{remote}/cancel", timeout=10)
        except (ConnectionError, RemoteError) as e:
            with self._lock:
                self._finish(job_id, "cancelled",
                             error=f"cancel not confirmed by {self.url} ({e}); "
                                   f"remote job {remote} may still run")

    def logs(self, job_id: str) -> str:
        local = super().logs(job_id)
        remote = self._jobs[job_id].extra.get("remote_id")
        if remote is None:
            return local
        try:
            with self.http.open("GET", f"/jobs/{remote}/logs") as r:
                return "\n".join(x for x in (local, r.read().decode()) if x)
        except (ConnectionError, RemoteError):
            return local

    def close(self) -> None:
        with self._lock:
            self._closed = True
            active = [j for j, r in self._jobs.items() if r.status.state not in J.TERMINAL]
            self._lock.notify_all()
        for job_id in active:  # best effort: do not leave work running for a closed client
            try:
                self.cancel(job_id)
            except Exception:  # noqa: BLE001
                pass

    # --- internals -------------------------------------------------------------------------
    def _validate(self, req: JobRequest) -> None:
        ops = {d.id: d for d in self.capabilities()}
        d = ops.get(req.operation)
        if d is None:
            raise ValueError(f"{self.url} does not offer {req.operation!r}")
        if req.operation_version not in (None, d.version):
            raise ValueError(f"{d.id} version {req.operation_version} not available on "
                             f"{self.url} (has {d.version})")
        missing = [k for k, s in d.inputs.items() if s.required and k not in req.inputs]
        unknown = [k for k in req.inputs if k not in d.inputs]
        if missing or unknown:
            raise ValueError(f"{d.id}: missing inputs {missing}, unknown inputs {unknown}")

    def _emit(self, job_id, kind, fraction=None, message=""):
        with self._lock:
            if self._rec(job_id).status.state not in J.TERMINAL:
                self._event(job_id, kind, fraction=fraction, message=message)
                self._lock.notify_all()

    def _send_loop(self):
        while True:
            with self._lock:
                while not self._queue and not self._closed:
                    self._lock.wait(0.5)
                if self._closed:
                    return
                job_id = self._queue.pop(0)
                rec = self._rec(job_id)
                if rec.cancel_flag or rec.status.state in J.TERMINAL:
                    continue
            try:
                remote = self._send(job_id)
            except Exception as e:  # noqa: BLE001 - reported as a failed job, never retried
                with self._lock:
                    self._finish(job_id, "failed", error=f"{type(e).__name__}: {e}")
                continue
            threading.Thread(target=self._watch, args=(job_id, remote), daemon=True,
                             name=f"mivt-remote-{job_id}").start()

    def _send(self, job_id: str) -> str:
        rec = self._jobs[job_id]
        req, transfer = rec.request, rec.extra["transfer"]
        inputs = {}
        for role, ref in req.inputs.items():
            path = Path(ref.path)
            self._emit(job_id, "log", message=f"hashing {path.name}")
            sha = sha256_file(path)
            if ref.sha256 is not None and ref.sha256 != sha:
                raise ValueError(f"input {role!r} does not match its sha256: {path.name}")
            if not self._has_blob(sha):
                if not transfer.covers(self.url, path):  # defensive: checked at submit too
                    raise TransferNotAuthorized(f"{path.name} not authorized for {self.url}")
                self._upload(job_id, path, sha)
            if rec.cancel_flag:
                raise J.Cancelled
            inputs[role] = {"path": path.name, "sha256": sha}
        body = {"schema_version": req.schema_version, "operation": req.operation,
                "operation_version": req.operation_version, "inputs": inputs,
                "config": req.config}
        out = self.http.json("POST", "/jobs", body=body,
                             headers={"Idempotency-Key": rec.extra["key"]})
        with self._lock:
            rec.extra["remote_id"] = out["job_id"]
            self._event(job_id, "log", message=f"submitted to {self.url} as {out['job_id']}")
            self._lock.notify_all()
            cancelled_meanwhile = rec.cancel_flag
        if cancelled_meanwhile:
            self.http.json("POST", f"/jobs/{out['job_id']}/cancel")
        return out["job_id"]

    def _has_blob(self, sha: str) -> bool:
        try:
            self.http.open("HEAD", f"/blobs/{sha}").close()
            return True
        except RemoteError as e:
            if e.status == 404:
                return False
            raise

    def _upload(self, job_id: str, path: Path, sha: str) -> None:
        size = path.stat().st_size
        self._emit(job_id, "log", message=f"uploading {path.name} ({size / 2**20:.1f} MB)")
        last = [0.0]

        def report(frac):
            if frac - last[0] >= 0.1 or frac >= 1.0:
                last[0] = frac
                self._emit(job_id, "progress", fraction=0.0,
                           message=f"uploading {path.name} {frac:.0%}")

        with path.open("rb") as f:
            self.http.open("PUT", f"/blobs/{sha}", data=_Progress(f, size, report),
                           headers={"Content-Type": "application/octet-stream",
                                    "Content-Length": str(size)},
                           timeout=max(60, size / 2**20)).close()

    def _watch(self, job_id: str, remote: str) -> None:
        """Follow the remote job over SSE until it is terminal. Reconnects keep `since`."""
        since, failures = 0, 0
        while failures < 5:
            try:
                with self.http.open("GET", f"/jobs/{remote}/events/stream?since={since}",
                                    headers={"Accept": "text/event-stream"}, timeout=60) as r:
                    for e in _sse(r):
                        failures = 0
                        since = e["seq"]
                        if self._apply(job_id, remote, e):
                            return
            except (ConnectionError, RemoteError, OSError, TimeoutError):
                pass
            with self._lock:
                if self._closed or self._rec(job_id).status.state in J.TERMINAL:
                    return
                failures += 1
                self._lock.wait(min(2.0 * failures, 5.0))
        with self._lock:
            self._finish(job_id, "failed",
                         error=f"lost connection to {self.url}; remote job {remote} "
                               "may still be running there")

    def _apply(self, job_id: str, remote: str, e: dict) -> bool:
        """Mirror one remote event. Returns True once the job is terminal."""
        kind, state = e["kind"], e.get("state")
        if kind != "state":
            self._emit(job_id, kind, fraction=e.get("fraction"), message=e.get("message", ""))
            return False
        if state == "running":
            with self._lock:
                if self._rec(job_id).status.state == "queued":
                    self._start(job_id)
            return False
        if state not in J.TERMINAL:
            return False
        payload = None
        if state == "succeeded":
            res = self.http.json("GET", f"/jobs/{remote}/result")
            payload = self._restore_paths(job_id, res.get("payload"))
        with self._lock:
            self._finish(job_id, state, payload=payload, error=e.get("message") or None)
        return True

    def _restore_paths(self, job_id: str, payload: dict | None) -> dict | None:
        """The server saw its own copies; point provenance back at this machine's files."""
        prov = (payload or {}).get("provenance")
        if prov:
            local = {role: ref.path for role, ref in self._jobs[job_id].request.inputs.items()}
            for f in prov.get("inputs", []):
                if f.get("role") in local:
                    f["path"] = local[f["role"]]
        return payload


def _sse(resp):
    """Yield the JSON `data:` of each server-sent event."""
    data = []
    for raw in resp:
        line = raw.decode("utf-8").rstrip("\r\n")
        if line.startswith("data:"):
            data.append(line[5:].lstrip())
        elif not line and data:
            yield json.loads("\n".join(data))
            data = []
