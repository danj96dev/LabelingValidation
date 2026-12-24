"""Qt bridge to a ProcessingProvider: submit verification jobs, turn job events into signals.

The provider API is synchronous; `poll()` never blocks, so a QTimer on the UI thread reads
new events. Cancel cancels every unfinished job; nothing is retried automatically, and a job that
cannot be submitted (no consent, server unreachable) fails; it never runs elsewhere instead.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer, Signal

from mivt_core.jobs import TERMINAL, verify_request
from mivt_core.providers import LocalProvider, ProcessingProvider


@dataclass
class Job:
    case_id: str
    prediction: str
    image: str | None
    reference: str | None
    profile: str | None
    prediction_objects: str | None = None
    reference_objects: str | None = None
    image_series: str | None = None


class VerifyService(QObject):
    started = Signal(str)            # case id
    finished = Signal(str, dict)     # case id, result (VerificationResult as dict)
    failed = Signal(str, str)        # case id, message
    idle = Signal()
    cancelled = Signal(list)         # case ids dropped

    def __init__(self, parent=None, provider: ProcessingProvider | None = None):
        super().__init__(parent)
        self.provider = provider or LocalProvider()
        self._active: dict[str, tuple[str, int]] = {}   # job id -> (case id, last event seq)
        self._timer = QTimer(self)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._poll)

    @property
    def location(self) -> str:
        return self.provider.name

    @property
    def remote(self) -> bool:
        return self.provider.name.startswith("remote:")

    def set_provider(self, provider: ProcessingProvider) -> None:
        """Switch where new jobs run. Only while idle: running jobs are never moved."""
        if self._active:
            raise RuntimeError("cannot switch processing location while jobs are running")
        self.provider.close()
        self.provider = provider

    @property
    def busy(self) -> bool:
        return bool(self._active)

    @property
    def queued(self) -> int:
        return len(self._active)

    def submit(self, jobs: list[Job], transfer=None):
        running_cases = {cid for cid, _ in self._active.values()}
        for j in jobs:
            if j.case_id in running_cases:
                continue
            req = verify_request(j.prediction, image=j.image, reference=j.reference,
                                 profile=j.profile, prediction_objects=j.prediction_objects,
                                 reference_objects=j.reference_objects,
                                 image_series=j.image_series)
            try:
                job_id = self.provider.submit(req, transfer=transfer)
            except (ConnectionError, PermissionError, RuntimeError, ValueError) as exc:
                self.failed.emit(j.case_id, str(exc))
                continue
            self._active[job_id] = (j.case_id, 0)
        if self._active:
            self._timer.start()
        else:
            self.idle.emit()

    def cancel(self):
        dropped = []
        for job_id, (cid, _) in list(self._active.items()):
            self.provider.cancel(job_id)
            dropped.append(cid)
        self._active.clear()
        self._timer.stop()
        if dropped:
            self.cancelled.emit(dropped)
        self.idle.emit()

    def shutdown(self):
        self._timer.stop()
        self._active.clear()
        self.provider.close()

    def _poll(self):
        for job_id, (cid, since) in list(self._active.items()):
            events = self.provider.poll(job_id, since)
            if not events:
                continue
            self._active[job_id] = (cid, events[-1].seq)
            for e in events:
                if e.kind != "state":
                    continue
                if e.state == "running":
                    self.started.emit(cid)
                elif e.state in TERMINAL:
                    del self._active[job_id]
                    if e.state == "succeeded":
                        self.finished.emit(cid, self.provider.result(job_id).payload)
                    elif e.state == "failed":
                        self.failed.emit(cid, e.message or "job failed")
                    break
        if not self._active:
            self._timer.stop()
            self.idle.emit()
