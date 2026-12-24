"""The edit state of the case on screen: undo history, unsaved changes and the recovery file.
No widgets here; MainWindow drives it and redraws.

The label array being edited is `CaseData.prediction` (display space, z, y, x). The labels
overlay shares memory with its VTK image, so a change shows after `Modified()` and a render.
Objects and case tags (`CaseData.objects`) are edited here too, in the same undo history.
"""

from __future__ import annotations

import io
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from mivt_core import labelops as L
from mivt_core.objects import ObjectSet
from mivt_desktop import data as D


@dataclass
class ObjChange:
    """An object edit in the undo history: the whole set before and after (sets are small).
    The session applies it; the label array is untouched."""

    before: ObjectSet
    after: ObjectSet
    what: str = ""
    voxels: int = 0

    @property
    def nbytes(self) -> int:
        return 4096

    def undo(self, labels) -> None:
        pass

    def redo(self, labels) -> None:
        pass


class EditSession:
    def __init__(self, data: D.CaseData, overlay_vtk, base: str, recovery: Path | None):
        self.d = data
        self.vtk = overlay_vtk
        self.base = base                  # what the edits start from: a version id, ...
        self.recovery = recovery          # where unsaved edits go, or None (no project)
        self.history = L.History()
        self.dirty = False
        self.edits = 0                    # undoable steps (and undos) since the last save
        self.autosaved_at: float | None = None
        self.recovered = False            # restored from a recovery file, not yet saved
        self._box: list[list[int]] | None = None   # union of edits since base: [lo, hi]
        self._stroke: list[L.Change] = []
        self.counts = self._count()
        self.touched: set[int] = set()    # labels whose 3D surface is stale
        self.objects_dirty = False        # objects or case tags changed since the base

    # ------------------------------------------------------------ objects
    @property
    def objects(self) -> ObjectSet:
        return self.d.objects

    def obj_change(self, after: ObjectSet, what: str = "") -> ObjChange | None:
        """Replace the objects with `after` as one undoable step."""
        before = self.d.objects
        if after == before:
            return None
        c = ObjChange(before, after, what)
        self.d.objects = after
        self.history.push(c)
        self.edits += 1
        self.objects_dirty = self.dirty = True
        return c

    def _apply(self, c, undo: bool) -> None:
        if isinstance(c, ObjChange):
            self.d.objects = c.before if undo else c.after
            self.objects_dirty = self.dirty = True
        else:
            self.show(L.Change(c.box, c.after, c.before) if undo else c)

    # ------------------------------------------------------------ applying changes
    def _count(self) -> dict[int, int]:
        bc = np.bincount(self.d.prediction.ravel())
        return {int(v): int(c) for v, c in enumerate(bc) if c and v}

    def show(self, change: L.Change) -> None:
        """Bring the overlay, ruler counts and label counts in line with a change."""
        b = change.box
        sub = self.d.prediction[b]
        self.d.overlays["labels"][b] = np.where(sub > 199, 0, sub).astype(np.uint8)
        self.vtk.GetPointData().GetScalars().Modified()
        self.vtk.Modified()
        for v, n in change.label_deltas().items():
            if v:
                self.counts[v] = self.counts.get(v, 0) + n
                self.touched.add(v)
        for axis in (0, 1, 2):  # per-slice extent counts, from the box alone
            arr_axis = 2 - axis
            other = tuple(a for a in (0, 1, 2) if a != arr_axis)
            delta = ((change.after > 0).sum(axis=other).astype(np.int64)
                     - (change.before > 0).sum(axis=other))
            ext = self.d.extent.get(axis)
            if ext is not None:
                ext[b[arr_axis]] += delta
        lo = [s.start for s in b]
        hi = [s.stop for s in b]
        if self._box is None:
            self._box = [lo, hi]
        else:
            self._box = [[min(a, c) for a, c in zip(self._box[0], lo, strict=True)],
                         [max(a, c) for a, c in zip(self._box[1], hi, strict=True)]]
        self.dirty = True

    def stroke_part(self, change: L.Change | None) -> None:
        if change is not None:
            self._stroke.append(change)
            self.show(change)

    def end_stroke(self) -> L.Change | None:
        c = L.combine(self._stroke, self.d.prediction)
        self._stroke = []
        self.history.push(c)
        self.edits += c is not None
        return c

    def single(self, change: L.Change | None) -> L.Change | None:
        if change is not None:
            self.show(change)
            self.history.push(change)
            self.edits += 1
        return change

    def undo(self) -> L.Change | ObjChange | None:
        c = self.history.undo(self.d.prediction)
        if c is not None:
            self._apply(c, undo=True)
            self.edits += 1
        return c

    def redo(self) -> L.Change | ObjChange | None:
        c = self.history.redo(self.d.prediction)
        if c is not None:
            self._apply(c, undo=False)
            self.edits += 1
        return c

    @property
    def mask_dirty(self) -> bool:
        return self._box is not None

    # ------------------------------------------------------------ saving and recovery
    def saved(self, base: str) -> None:
        """The current mask is now stored as `base`: no unsaved changes, no recovery."""
        self.base = base
        self.dirty = False
        self.objects_dirty = False
        self.edits = 0
        self._box = None
        self.discard_recovery()

    def write_recovery(self) -> bool:
        """The edited box since base, enough to rebuild the mask from base exactly."""
        if self.recovery is None or not self.dirty or (self._box is None
                                                        and not self.objects_dirty):
            return False
        lo, hi = self._box if self._box is not None else ([0, 0, 0], [0, 0, 0])
        box = tuple(slice(a, b) for a, b in zip(lo, hi, strict=True))
        meta = {"base": self.base, "shape": list(self.d.prediction.shape), "lo": lo, "hi": hi,
                "time": time.time()}
        if self.objects_dirty:
            meta["objects"] = self.d.objects.model_dump(mode="json")
        buf = io.BytesIO()
        np.savez_compressed(buf, block=self.d.prediction[box], meta=np.array(json.dumps(meta)))
        self.recovery.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.recovery.with_name(self.recovery.name + ".part")
        tmp.write_bytes(buf.getvalue())
        os.replace(tmp, self.recovery)
        self.autosaved_at = time.time()
        return True

    def discard_recovery(self) -> None:
        if self.recovery is not None:
            self.recovery.unlink(missing_ok=True)


def read_recovery(path: Path) -> tuple[dict, np.ndarray] | None:
    try:
        with np.load(path, allow_pickle=False) as z:
            return json.loads(str(z["meta"])), z["block"].copy()
    except (OSError, ValueError, KeyError):
        return None


def restore(session: EditSession, meta: dict, block: np.ndarray
            ) -> L.Change | ObjChange | None:
    """Put recovered edits back: the mask block as one undoable change, the objects (when
    they were edited) as another. Returns the last change made."""
    if list(session.d.prediction.shape) != list(meta["shape"]):
        return None
    out = None
    if block.size:
        box = tuple(slice(a, b) for a, b in zip(meta["lo"], meta["hi"], strict=True))
        before = session.d.prediction[box].copy()
        session.d.prediction[box] = block
        out = session.single(L.Change(box, before, block.copy()))
    if "objects" in meta:
        try:
            objs = ObjectSet.model_validate(meta["objects"])
        except ValueError:
            return out
        out = session.obj_change(objs, "Restored") or out
    return out
