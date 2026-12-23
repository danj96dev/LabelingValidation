"""Processing providers. The API is synchronous and thread-safe; callers poll or block.

`JobBook` holds what every provider shares: job records, the event log, waiting. Providers add
how jobs run. RemoteProvider (mivt_core.remote) is the other implementation.

LocalProvider runs jobs one at a time in a persistent spawned worker process (imports are
paid once). Cancelling the running job terminates that process; the next job starts a new
one. Nothing is retried automatically, and there is no fallback to any other provider.
`inline=True` runs jobs on a thread in this process instead (debugging, profiling, tests);
there, cancelling a running job is cooperative.
"""

from __future__ import annotations

import itertools
import multiprocessing as mp
import queue
import threading
import uuid
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Protocol

from mivt_core import jobs as J
from mivt_core.jobs import JobEvent, JobRequest, JobResult, JobStatus


class ProcessingProvider(Protocol):
    name: str

    def capabilities(self) -> list[J.OperationDescriptor]: ...
    def submit(self, req: JobRequest, *, idempotency_key: str | None = None,
               transfer=None) -> str: ...
    def status(self, job_id: str) -> JobStatus: ...
    def poll(self, job_id: str, since: int = 0) -> list[JobEvent]: ...
    def events(self, job_id: str, since: int = 0) -> Iterator[JobEvent]: ...
    def cancel(self, job_id: str) -> None: ...
    def result(self, job_id: str, timeout: float | None = None) -> JobResult: ...
    def logs(self, job_id: str) -> str: ...
    def close(self) -> None: ...


@dataclass
class _Record:
    request: JobRequest
    status: JobStatus
    events: list[JobEvent] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    payload: dict | None = None
    cancel_flag: bool = False
    extra: dict = field(default_factory=dict)  # provider-specific state


class JobBook:
    """Job records and events shared by providers. Methods named _x need the lock held."""

    name: str

    def __init__(self):
        self._lock = threading.Condition()
        self._jobs: dict[str, _Record] = {}
        self._keys: dict[str, str] = {}
        self._seq = itertools.count(1)

    def _new_job(self, req: JobRequest, idempotency_key: str | None) -> tuple[str, bool]:
        """(job id, created). An idempotency key seen before returns the existing job."""
        if idempotency_key and idempotency_key in self._keys:
            return self._keys[idempotency_key], False
        job_id = uuid.uuid4().hex[:12]
        self._jobs[job_id] = _Record(req, JobStatus(job_id=job_id, operation=req.operation,
                                                    state="queued", submitted_at=J.now()))
        self._event(job_id, "state", state="queued")
        if idempotency_key:
            self._keys[idempotency_key] = job_id
        return job_id, True

    def status(self, job_id: str) -> JobStatus:
        with self._lock:
            return self._rec(job_id).status.model_copy()

    def poll(self, job_id: str, since: int = 0) -> list[JobEvent]:
        """Events with seq > since, without blocking."""
        with self._lock:
            return [e for e in self._rec(job_id).events if e.seq > since]

    def events(self, job_id: str, since: int = 0) -> Iterator[JobEvent]:
        """Yield events as they arrive until the job is terminal."""
        while True:
            with self._lock:
                rec = self._rec(job_id)
                new = [e for e in rec.events if e.seq > since]
                if not new and rec.status.state not in J.TERMINAL:
                    self._lock.wait(0.5)
                    continue
                done = rec.status.state in J.TERMINAL
            yield from new
            if done:  # the terminal event is recorded with the state, so nothing follows it
                return
            since = new[-1].seq

    def result(self, job_id: str, timeout: float | None = None) -> JobResult:
        with self._lock:
            ok = self._lock.wait_for(
                lambda: self._rec(job_id).status.state in J.TERMINAL, timeout)
            if not ok:
                raise TimeoutError(f"job {job_id} still {self._rec(job_id).status.state}")
            rec = self._rec(job_id)
            return JobResult(job_id=job_id, state=rec.status.state, payload=rec.payload,
                             error=rec.status.error)

    def logs(self, job_id: str) -> str:
        with self._lock:
            return "\n".join(self._rec(job_id).logs)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:  # pragma: no cover - overridden
        pass

    def _rec(self, job_id: str) -> _Record:
        try:
            return self._jobs[job_id]
        except KeyError:
            raise KeyError(f"unknown job {job_id}") from None

    def _event(self, job_id, kind, state=None, fraction=None, message=""):
        rec = self._jobs[job_id]
        rec.events.append(JobEvent(seq=next(self._seq), job_id=job_id, kind=kind, state=state,
                                   fraction=fraction, message=message, at=J.now()))
        if kind in ("log", "warning") and message:
            rec.logs.append(f"{kind}: {message}" if kind == "warning" else message)

    def _finish(self, job_id, state, payload=None, error=None):
        rec = self._jobs[job_id]
        if rec.status.state in J.TERMINAL:
            return
        rec.status.state = state
        rec.status.finished_at = J.now()
        rec.status.error = error
        rec.payload = payload
        self._event(job_id, "state", state=state, message=error or "")
        self._lock.notify_all()

    def _start(self, job_id):
        rec = self._jobs[job_id]
        rec.status.state = "running"
        rec.status.started_at = J.now()
        self._event(job_id, "state", state="running")
        self._lock.notify_all()


class LocalProvider(JobBook):
    """`name` goes into result provenance; a server running jobs uses "remote:<server id>"."""

    def __init__(self, inline: bool = False, name: str = "local"):
        super().__init__()
        self.name = name
        self.inline = inline
        self._pending: deque[str] = deque()
        self._running: str | None = None
        self._ctx = mp.get_context("spawn")
        self._proc = None
        self._in = self._out = None
        self._closed = False
        self._thread = threading.Thread(target=self._loop, name="mivt-local-provider",
                                        daemon=True)
        self._thread.start()

    # --- API -------------------------------------------------------------------------------
    def capabilities(self) -> list[J.OperationDescriptor]:
        return J.operations()

    @property
    def worker_pid(self) -> int | None:
        """PID of the current worker process (None inline or before the first job)."""
        with self._lock:
            return self._proc.pid if self._proc is not None else None

    def submit(self, req: JobRequest, *, idempotency_key: str | None = None,
               transfer=None) -> str:
        """`transfer` is accepted for interface parity and ignored: nothing leaves the machine."""
        J.validate(req)  # bad requests fail here, synchronously, and never become jobs
        with self._lock:
            job_id, created = self._new_job(req, idempotency_key)
            if created:
                self._pending.append(job_id)
                self._lock.notify_all()
        return job_id

    def cancel(self, job_id: str) -> None:
        with self._lock:
            rec = self._rec(job_id)
            state = rec.status.state
            if state in J.TERMINAL:
                return
            if state == "queued":
                self._pending.remove(job_id)
                self._finish(job_id, "cancelled")
            elif self.inline:
                rec.cancel_flag = True   # the job stops at its next progress report
            else:
                self._stop_worker()
                self._running = None
                self._finish(job_id, "cancelled")
            self._lock.notify_all()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            for job_id in list(self._pending):
                self._finish(job_id, "cancelled")
            self._pending.clear()
            if self._running:
                self._finish(self._running, "cancelled")
                self._running = None
            self._stop_worker()
            self._lock.notify_all()
        self._thread.join(timeout=2)

    # --- internals (call with the lock held) -----------------------------------------------
    def _stop_worker(self):
        if self._proc is not None:
            self._proc.terminate()
            self._proc.join(timeout=2)
        self._proc = None

    def _apply(self, msg: dict):
        job_id = msg["job_id"]
        if job_id != self._running:
            return  # late message from a job that was cancelled
        if msg.get("done"):
            self._running = None
            if msg["ok"]:
                self._finish(job_id, "succeeded", payload=msg["payload"])
            else:
                self._finish(job_id, "failed", error=msg["error"])
        elif msg["kind"] != "state":
            self._event(job_id, msg["kind"], fraction=msg["fraction"], message=msg["message"])
        self._lock.notify_all()

    # --- dispatcher thread -----------------------------------------------------------------
    def _loop(self):
        while True:
            with self._lock:
                if self._closed:
                    return
                if self._running is None and self._pending:
                    job_id = self._pending.popleft()
                    self._running = job_id
                    self._start(job_id)
                    self._lock.notify_all()
                    if self.inline:
                        threading.Thread(target=self._run_inline, args=(job_id,),
                                         daemon=True).start()
                    else:
                        self._ensure_worker()
                        self._in.put({"job_id": job_id,
                                      "request": self._jobs[job_id].request.model_dump()})
                elif self._running is None:
                    self._lock.wait(0.5)
                    continue
                out, proc, running = self._out, self._proc, self._running
            if self.inline or out is None:
                with self._lock:
                    self._lock.wait(0.1)
                continue
            try:
                msg = out.get(timeout=0.1)
            except (queue.Empty, OSError, ValueError, EOFError):
                with self._lock:
                    if (running and self._running == running and proc is self._proc
                            and proc is not None and not proc.is_alive()):
                        self._running = None
                        self._proc = None
                        self._finish(running, "failed",
                                     error=f"worker process exited (code {proc.exitcode})")
                        self._lock.notify_all()
                continue
            with self._lock:
                self._apply(msg)

    def _ensure_worker(self):
        if self._proc is not None and self._proc.is_alive():
            return
        self._in, self._out = self._ctx.Queue(), self._ctx.Queue()
        self._proc = self._ctx.Process(target=J.serve, args=(self._in, self._out, self.name),
                                       name="mivt-worker", daemon=True)
        self._proc.start()

    def _run_inline(self, job_id: str):
        rec = self._jobs[job_id]

        def emit(kind, fraction, message):
            with self._lock:
                if self._running == job_id:
                    self._event(job_id, kind, fraction=fraction, message=message)
                    self._lock.notify_all()

        ctx = J.Context(provider=self.name, emit=emit, cancelled=lambda: rec.cancel_flag)
        try:
            payload = J.run_job(rec.request, ctx)
            outcome = ("succeeded", payload, None)
        except J.Cancelled:
            outcome = ("cancelled", None, None)
        except Exception as exc:  # noqa: BLE001
            import traceback
            emit("log", None, traceback.format_exc())
            outcome = ("failed", None, f"{type(exc).__name__}: {exc}")
        with self._lock:
            if self._running == job_id:
                self._running = None
            self._finish(job_id, *outcome)
            self._lock.notify_all()
