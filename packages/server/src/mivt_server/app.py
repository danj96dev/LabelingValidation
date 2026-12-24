"""The HTTP API. Jobs run through mivt_core's LocalProvider, exactly as on the desktop.

Blobs are content-addressed (`blobs/ab/<sha256>`) and verified on receipt. A job names its inputs
by sha256; the server links each into a per-job folder under a safe name (role + an allowed file
extension taken from the client's file name), so client paths are never used as paths.
State is in memory: jobs do not survive a restart, blobs do.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
import shutil
import tempfile
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict

from mivt_core import jobs as J
from mivt_core.providers import LocalProvider
from mivt_server import API_VERSION, __version__

SHA256 = r"^[0-9a-f]{64}$"
SUFFIXES = (".objects.json", ".nii.gz", ".nii", ".nrrd", ".mha", ".toml")  # longest match first
CHUNK = 1 << 20


class RemoteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str  # the client's file name; only its extension is used
    sha256: str


class RemoteJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: str = J.JOB_SCHEMA_VERSION
    operation: str
    operation_version: str | None = None
    inputs: dict[str, RemoteInput]
    config: dict = {}


def suffix_of(name: str) -> str:
    low = name.lower()
    for s in SUFFIXES:
        if low.endswith(s):
            return s
    raise HTTPException(422, f"unsupported file type: {Path(name).name!r} "
                             f"(allowed: {', '.join(SUFFIXES)})")


def create_app(data_dir: Path, token: str, server_id: str = "mivt",
               max_blob_bytes: int = 4 << 30) -> FastAPI:
    if not token:
        raise ValueError("a bearer token is required")
    data_dir = Path(data_dir)
    blobs, work = data_dir / "blobs", data_dir / "jobs"
    for d in (blobs, work):
        d.mkdir(parents=True, exist_ok=True)
    keys: dict[str, tuple[str, str]] = {}  # idempotency key -> (request hash, job id)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.provider = LocalProvider(name=f"remote:{server_id}")
        yield
        app.state.provider.close()

    app = FastAPI(title="mivt server", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None)

    def provider() -> LocalProvider:
        return app.state.provider

    def auth(authorization: str = Header(default="")) -> None:
        scheme, _, given = authorization.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(given.encode(), token.encode()):
            raise HTTPException(401, "missing or wrong bearer token",
                                headers={"WWW-Authenticate": "Bearer"})

    def blob_path(sha: str) -> Path:
        if not re.fullmatch(SHA256, sha):  # also keeps ids from naming other paths
            raise HTTPException(422, "blob id must be a lower-case sha256")
        return blobs / sha[:2] / sha

    def job_or_404(job_id: str):
        try:
            return provider().status(job_id)
        except KeyError:
            raise HTTPException(404, f"unknown job {job_id}") from None

    @app.get("/v1/health")
    def health():
        return {"status": "ok", "server_id": server_id, "version": __version__,
                "api": API_VERSION}

    @app.get("/v1/capabilities", dependencies=[Depends(auth)])
    def capabilities():
        return [d.model_dump() for d in provider().capabilities()]

    @app.head("/v1/blobs/{sha256}", dependencies=[Depends(auth)])
    def has_blob(sha256: str):
        if not blob_path(sha256).is_file():
            raise HTTPException(404, "no such blob")
        return Response(status_code=200)

    @app.put("/v1/blobs/{sha256}", dependencies=[Depends(auth)], status_code=201)
    async def put_blob(sha256: str, request: Request, response: Response):
        target = blob_path(sha256)
        if target.is_file():
            response.status_code = 200
            async for _ in request.stream():  # drain; already stored
                pass
            return {"sha256": sha256, "stored": False}
        target.parent.mkdir(exist_ok=True)
        h, size = hashlib.sha256(), 0
        fd, tmp = tempfile.mkstemp(dir=blobs, prefix=".upload-")
        try:
            with os.fdopen(fd, "wb") as f:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > max_blob_bytes:
                        raise HTTPException(413, f"blob larger than {max_blob_bytes} bytes")
                    h.update(chunk)
                    f.write(chunk)
            if h.hexdigest() != sha256:
                raise HTTPException(400, f"content hash {h.hexdigest()} does not match {sha256}")
            os.replace(tmp, target)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        return {"sha256": sha256, "stored": True, "size": size}

    @app.post("/v1/jobs", dependencies=[Depends(auth)], status_code=201)
    def submit(body: RemoteJobRequest, response: Response,
               idempotency_key: str = Header(alias="Idempotency-Key", min_length=8)):
        req_hash = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
        if idempotency_key in keys:
            seen_hash, job_id = keys[idempotency_key]
            if seen_hash != req_hash:
                raise HTTPException(409, "Idempotency-Key reused with a different request")
            response.status_code = 200
            return {"job_id": job_id, "created": False}
        missing = [r.sha256 for r in body.inputs.values() if not blob_path(r.sha256).is_file()]
        if missing:
            raise HTTPException(409, {"message": "inputs not uploaded", "missing": missing})
        folder = work / uuid.uuid4().hex
        folder.mkdir()
        inputs = {}
        for role, ref in body.inputs.items():
            if not role.isidentifier():
                raise HTTPException(422, f"bad input name {role!r}")
            dest = folder / f"{role}{suffix_of(ref.path)}"
            try:
                os.link(blob_path(ref.sha256), dest)
            except OSError:
                shutil.copyfile(blob_path(ref.sha256), dest)
            inputs[role] = J.DataRef(path=str(dest), sha256=ref.sha256)
        req = J.JobRequest(schema_version=body.schema_version, operation=body.operation,
                           operation_version=body.operation_version, inputs=inputs,
                           config=body.config)
        try:
            job_id = provider().submit(req)
        except ValueError as e:
            shutil.rmtree(folder, ignore_errors=True)
            raise HTTPException(422, str(e)) from None
        keys[idempotency_key] = (req_hash, job_id)
        return {"job_id": job_id, "created": True}

    @app.get("/v1/jobs/{job_id}", dependencies=[Depends(auth)])
    def status(job_id: str):
        return job_or_404(job_id).model_dump(mode="json")

    @app.get("/v1/jobs/{job_id}/events", dependencies=[Depends(auth)])
    def events(job_id: str, since: int = 0):
        job_or_404(job_id)
        return [e.model_dump(mode="json") for e in provider().poll(job_id, since)]

    @app.get("/v1/jobs/{job_id}/events/stream", dependencies=[Depends(auth)])
    async def stream(job_id: str, since: int = 0):
        job_or_404(job_id)

        async def gen():
            last, idle = since, 0.0
            while True:
                new = provider().poll(job_id, last)
                for e in new:
                    last = e.seq
                    yield f"id: {e.seq}\nevent: job\ndata: {e.model_dump_json()}\n\n"
                    if e.kind == "state" and e.state in J.TERMINAL:
                        return
                idle = 0.0 if new else idle + 0.1
                if idle >= 15:
                    idle = 0.0
                    yield ": keep-alive\n\n"
                await asyncio.sleep(0.1)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store"})

    @app.post("/v1/jobs/{job_id}/cancel", dependencies=[Depends(auth)])
    def cancel(job_id: str):
        job_or_404(job_id)
        provider().cancel(job_id)
        return provider().status(job_id).model_dump(mode="json")

    @app.get("/v1/jobs/{job_id}/result", dependencies=[Depends(auth)])
    def result(job_id: str):
        if job_or_404(job_id).state not in J.TERMINAL:
            raise HTTPException(409, "job not finished")
        return json.loads(provider().result(job_id, timeout=0).model_dump_json())

    @app.get("/v1/jobs/{job_id}/logs", dependencies=[Depends(auth)],
             response_class=PlainTextResponse)
    def logs(job_id: str):
        job_or_404(job_id)
        return provider().logs(job_id)

    return app
