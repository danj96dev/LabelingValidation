"""Verification jobs in a persistent worker subprocess, so the UI thread never blocks.

One worker process serves jobs in order (imports are paid once). Cancel terminates the
process and drops queued jobs; nothing is retried automatically.
"""

from __future__ import annotations

import multiprocessing as mp
import queue
from collections import deque
from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer, Signal

from mivt_core.worker import serve_verification


@dataclass
class Job:
    case_id: str
    prediction: str
    image: str | None
    reference: str | None
    profile: str | None


class VerifyService(QObject):
    started = Signal(str)            # case id
    finished = Signal(str, dict)     # case id, result (VerificationResult as dict)
    failed = Signal(str, str)        # case id, message
    idle = Signal()
    cancelled = Signal(list)         # case ids dropped

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ctx = mp.get_context("spawn")
        self._proc = None
        self._in = self._out = None
        self._pending: deque[Job] = deque()
        self._running: Job | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._poll)

    @property
    def busy(self) -> bool:
        return self._running is not None or bool(self._pending)

    @property
    def queued(self) -> int:
        return len(self._pending) + (1 if self._running else 0)

    def submit(self, jobs: list[Job]):
        known = {j.case_id for j in self._pending} | ({self._running.case_id}
                                                      if self._running else set())
        self._pending.extend(j for j in jobs if j.case_id not in known)
        self._next()

    def cancel(self):
        dropped = [j.case_id for j in self._pending]
        if self._running:
            dropped.insert(0, self._running.case_id)
        self._pending.clear()
        self._running = None
        self._stop_worker()
        self._timer.stop()
        if dropped:
            self.cancelled.emit(dropped)
        self.idle.emit()

    def shutdown(self):
        self._pending.clear()
        self._running = None
        self._stop_worker()

    def _ensure_worker(self):
        if self._proc is not None and self._proc.is_alive():
            return
        self._in, self._out = self._ctx.Queue(), self._ctx.Queue()
        self._proc = self._ctx.Process(target=serve_verification, args=(self._in, self._out),
                                       daemon=True)
        self._proc.start()

    def _stop_worker(self):
        if self._proc is not None:
            self._proc.terminate()
            self._proc.join(timeout=2)
        self._proc = None

    def _next(self):
        if self._running or not self._pending:
            if not self.busy:
                self.idle.emit()
            return
        self._ensure_worker()
        self._running = self._pending.popleft()
        j = self._running
        self._in.put({"id": j.case_id, "prediction": j.prediction, "image": j.image,
                      "reference": j.reference, "profile": j.profile})
        self.started.emit(j.case_id)
        self._timer.start()

    def _poll(self):
        if self._running is None:
            self._timer.stop()
            return
        try:
            msg = self._out.get_nowait()
        except queue.Empty:
            if self._proc is not None and not self._proc.is_alive():
                cid = self._running.case_id
                self._running = None
                self._proc = None
                self.failed.emit(cid, "worker process exited unexpectedly")
                self._next()
            return
        cid = msg["id"]
        self._running = None
        if msg["ok"]:
            self.finished.emit(cid, msg["result"])
        else:
            self.failed.emit(cid, msg["error"])
        self._next()
