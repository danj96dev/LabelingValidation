"""Job contract and operation registry, shared by every provider.

A job names an operation, references its inputs by path (and optionally by hash), and carries
a JSON config. Providers run jobs and report events; operations never know where they run.
The worker loop at the bottom is what a LocalProvider's subprocess executes.

States: queued -> running -> succeeded | failed | cancelled. Terminal states are final.
"""

from __future__ import annotations

import hashlib
import json
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

JOB_SCHEMA_VERSION = "1"

JobState = Literal["queued", "running", "succeeded", "failed", "cancelled"]
TERMINAL: frozenset[str] = frozenset({"succeeded", "failed", "cancelled"})
EventKind = Literal["state", "progress", "log", "warning"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DataRef(_Model):
    """An input file. When sha256 is given, the runner checks it before the job starts."""

    path: str
    sha256: str | None = None
    series_uid: str | None = None  # a DICOM folder with several series: which one


class InputSpec(_Model):
    required: bool = True
    description: str = ""


class OperationDescriptor(_Model):
    id: str
    version: str
    title: str
    inputs: dict[str, InputSpec]
    config_schema: dict = Field(default_factory=dict, description="JSON Schema of `config`")
    implementation: str = Field(description="which code runs it, so local/remote differences show")


class JobRequest(_Model):
    schema_version: Literal["1"] = JOB_SCHEMA_VERSION
    operation: str
    operation_version: str | None = None
    inputs: dict[str, DataRef]
    config: dict = Field(default_factory=dict)

    def config_hash(self) -> str:
        canon = json.dumps(self.config, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canon.encode()).hexdigest()


class JobEvent(_Model):
    seq: int
    job_id: str
    kind: EventKind
    state: JobState | None = None
    fraction: float | None = None
    message: str = ""
    at: datetime


class JobStatus(_Model):
    job_id: str
    operation: str
    state: JobState
    submitted_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None


class JobResult(_Model):
    job_id: str
    state: JobState
    payload: dict | None = None
    error: str | None = None


def now() -> datetime:
    return datetime.now(UTC)


# --- operations ------------------------------------------------------------------------------


class Cancelled(Exception):
    """Raised inside an operation when the job was cancelled cooperatively."""


@dataclass
class Context:
    """What a running operation may do: report progress and log lines, check cancellation."""

    provider: str
    emit: Callable[[str, float | None, str], None]   # kind, fraction, message
    cancelled: Callable[[], bool] = lambda: False

    def progress(self, fraction: float, message: str = "") -> None:
        if self.cancelled():
            raise Cancelled
        self.emit("progress", fraction, message)

    def log(self, message: str) -> None:
        self.emit("log", None, message)

    def warn(self, message: str) -> None:
        self.emit("warning", None, message)


@dataclass(frozen=True)
class Operation:
    descriptor: OperationDescriptor
    run: Callable[[JobRequest, Context], dict]


_REGISTRY: dict[str, Operation] = {}


def register(op: Operation) -> Operation:
    _REGISTRY[op.descriptor.id] = op
    return op


def operations() -> list[OperationDescriptor]:
    return [op.descriptor for op in _REGISTRY.values()]


def get_operation(op_id: str) -> Operation:
    try:
        return _REGISTRY[op_id]
    except KeyError:
        raise ValueError(f"unknown operation {op_id!r}") from None


def _verify_case(req: JobRequest, ctx: Context) -> dict:
    from mivt_core.profile import load_profile
    from mivt_core.verify import verify_case

    path = {k: v.path for k, v in req.inputs.items()}
    ctx.progress(0.05, "loading inputs")
    profile = load_profile(path.get("profile"))
    ctx.log(f"profile {profile.name} ({profile.sha256()[:12]})")
    result = verify_case(path["prediction"], image=path.get("image"),
                         reference=path.get("reference"), profile=profile,
                         prediction_objects=path.get("prediction_objects"),
                         reference_objects=path.get("reference_objects"),
                         image_series=req.inputs["image"].series_uid
                         if "image" in req.inputs else None)
    result.provenance.provider = ctx.provider
    ctx.progress(1.0, f"verdict {result.verdict}")
    return json.loads(result.model_dump_json())


def _predict(req: JobRequest, ctx: Context) -> dict:
    from mivt_core.predict import predict

    out = req.config.get("out")
    if not out:
        raise ValueError("segmentation.predict needs config.out: where to write the mask")
    image = req.inputs["image"]
    res = predict(image.path, req.inputs["model"].path, out, series_uid=image.series_uid,
                  progress=lambda f, m: ctx.progress(f, m))
    res["provider"] = ctx.provider
    return res


def _sleep(req: JobRequest, ctx: Context) -> dict:
    import time

    seconds = float(req.config.get("seconds", 1.0))
    steps = max(1, int(seconds / 0.05))
    for i in range(steps):
        time.sleep(seconds / steps)
        ctx.progress((i + 1) / steps)
    return {"slept_s": seconds}


VERIFY = register(Operation(
    OperationDescriptor(
        id="verification.verify_case", version="1", title="Verify a segmentation",
        inputs={
            "prediction": InputSpec(description="label mask to verify"),
            "image": InputSpec(required=False, description="image the mask belongs to"),
            "reference": InputSpec(required=False, description="reference label mask"),
            "profile": InputSpec(required=False, description="verification profile (TOML)"),
            "prediction_objects": InputSpec(required=False, description="boxes, points, "
                                            "polygons and tags to verify (.objects.json)"),
            "reference_objects": InputSpec(required=False, description="reference objects "
                                           "(.objects.json)"),
        },
        implementation="mivt_core.verify.verify_case",
    ),
    _verify_case,
))

PREDICT = register(Operation(
    OperationDescriptor(
        id="segmentation.predict", version="1", title="Pre-label an image with a model",
        inputs={
            "image": InputSpec(description="image (file or DICOM folder)"),
            "model": InputSpec(description="model folder or its model.toml (ONNX model)"),
        },
        config_schema={"type": "object", "required": ["out"],
                       "properties": {"out": {"type": "string",
                                              "description": "mask to write"}}},
        implementation="mivt_core.predict.predict",
    ),
    _predict,
))

register(Operation(
    OperationDescriptor(
        id="diagnostics.sleep", version="1",
        title="Wait and report progress (tests cancel and progress paths)",
        inputs={}, config_schema={"type": "object",
                                  "properties": {"seconds": {"type": "number"}}},
        implementation="mivt_core.jobs._sleep",
    ),
    _sleep,
))


def verify_request(prediction, *, image=None, reference=None, profile=None,
                   prediction_objects=None, reference_objects=None,
                   image_series: str | None = None) -> JobRequest:
    """Convenience: the JobRequest for verification.verify_case from plain paths."""
    inputs = {"prediction": DataRef(path=str(prediction))}
    for key, val in (("image", image), ("reference", reference), ("profile", profile),
                     ("prediction_objects", prediction_objects),
                     ("reference_objects", reference_objects)):
        if val is not None:
            inputs[key] = DataRef(path=str(val))
    if image_series is not None and "image" in inputs:
        inputs["image"].series_uid = image_series
    return JobRequest(operation=VERIFY.descriptor.id, operation_version=VERIFY.descriptor.version,
                      inputs=inputs)


# --- running ---------------------------------------------------------------------------------


def validate(req: JobRequest) -> Operation:
    """Raise ValueError if the request does not match a registered operation."""
    op = get_operation(req.operation)
    d = op.descriptor
    if req.operation_version not in (None, d.version):
        raise ValueError(f"{d.id} version {req.operation_version} not available "
                         f"(have {d.version})")
    missing = [k for k, s in d.inputs.items() if s.required and k not in req.inputs]
    unknown = [k for k in req.inputs if k not in d.inputs]
    if missing or unknown:
        raise ValueError(f"{d.id}: missing inputs {missing}, unknown inputs {unknown}")
    return op


def run_job(req: JobRequest, ctx: Context) -> dict:
    """Validate, check input hashes, run. Raises on failure (the caller records the error)."""
    from mivt_core.io import sha256_input

    op = validate(req)
    for key, ref in req.inputs.items():
        if ref.sha256 is not None and sha256_input(ref.path, ref.series_uid)[0] != ref.sha256:
            raise ValueError(f"input {key!r} does not match its sha256: {ref.path}")
    return op.run(req, ctx)


def serve(inbox, outbox, provider: str = "local") -> None:
    """Worker-process loop. In: {"job_id", "request"}. Out: event dicts, then one
    {"job_id", "done": True, "ok", "payload" | "error"} per job. Runs until killed."""
    while True:
        msg = inbox.get()
        if msg is None:
            return
        job_id = msg["job_id"]

        def emit(kind, fraction, message, job_id=job_id):
            outbox.put({"job_id": job_id, "kind": kind, "fraction": fraction,
                        "message": message})

        emit("state", None, "running")
        try:
            payload = run_job(JobRequest.model_validate(msg["request"]),
                              Context(provider=provider, emit=emit))
            outbox.put({"job_id": job_id, "done": True, "ok": True, "payload": payload})
        except Exception as exc:  # noqa: BLE001 - reported as a failed job, never retried
            emit("log", None, traceback.format_exc())
            outbox.put({"job_id": job_id, "done": True, "ok": False,
                        "error": f"{type(exc).__name__}: {exc}"})
