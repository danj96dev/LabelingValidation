"""Objects in the desktop: boxes, points, polygons and polylines drawn in the slice views, and
the case and object tags.

`ObjectEditor` turns view presses into object edits (one undoable step each, in the same
history as mask edits; see editing.ObjChange) and tells the views what to draw.
`ObjectsPanel` lists the case's objects and its tags under LABELS in Label mode.

Coordinates are LPS mm, which is also the views' world space. Box corners snap to pixel
edges (a box covers whole pixels), points to pixel centres; polygon and polyline vertices
stay where you click. Each object lies in the slice it was drawn in.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from mivt_core.objects import Obj, ObjectSet
from mivt_desktop import theme
from mivt_desktop.label_ui import _swatch
from mivt_desktop.panels import _rule, _Table, header
from mivt_desktop.viewers import OBJECT_TOOLS, PICK_PX

KIND_TEXT = {"box": "Box", "point": "Point", "polygon": "Polygon", "polyline": "Polyline"}
NONE = "–"


def _seg_dist(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> float:
    ab = b - a
    t = 0.0 if not ab.any() else float(np.clip(np.dot(p - a, ab) / np.dot(ab, ab), 0, 1))
    return float(np.linalg.norm(p - (a + t * ab)))


def _inside(poly: np.ndarray, p: np.ndarray) -> bool:
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        (xi, yi), (xj, yj) = poly[i], poly[j]
        if (yi > p[1]) != (yj > p[1]) and p[0] < (xj - xi) * (p[1] - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


class ObjectEditor(QObject):
    """Drawing and editing objects on the case on screen. `win` is the MainWindow."""

    changed = Signal()          # objects, selection or tags: refresh the panel

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.selected: str | None = None
        self.draft: dict | None = None     # kind, axis, pts (being drawn), hover
        self.drag: dict | None = None      # id, start, orig, handle, moved
        self.preview: Obj | None = None    # the dragged object, until release

    # ------------------------------------------------------------ state
    @property
    def d(self):
        return self.win.current.data if self.win.current is not None else None

    @property
    def objects(self) -> ObjectSet:
        return self.d.objects if self.d is not None else ObjectSet()

    @property
    def editable(self) -> bool:
        w = self.win
        return (w.ui_mode == "label" and w.edit is not None and self.d is not None
                and w.edit.d is self.d)

    def selected_obj(self) -> Obj | None:
        return self.objects.by_id(self.selected) if self.selected else None

    def reset(self):
        """A new case on screen, or the mode changed."""
        self.draft = self.drag = self.preview = None
        if self.selected and self.objects.by_id(self.selected) is None:
            self.selected = None
        self.redraw()
        self.changed.emit()

    def _status(self, text: str, ms: int = 4000):
        self.win.statusBar().showMessage(text, ms)

    # ------------------------------------------------------------ geometry
    def _slice_mm(self, axis: int) -> float:
        """The current slice's coordinate along `axis` (a voxel centre)."""
        d = self.d
        idx = d.to_index(self.win.position)
        return d.to_mm(idx)[axis]

    def _on_slice(self, o: Obj, axis: int) -> bool:
        d = self.d
        half = d.spacing[axis] / 2 + 1e-6
        here = self._slice_mm(axis)
        if o.kind == "point":
            return abs(o.points[0][axis] - here) <= half
        return o.axis == axis and abs(o.points[0][axis] - here) <= half

    def _center(self, p, axis: int) -> tuple:
        d = self.d
        q = list(d.to_mm(d.to_index(p)))
        return tuple(round(v, 4) for v in q)

    def _box(self, a, b, axis: int) -> list[tuple]:
        """Corners of the box that covers every pixel from the one under `a` to the one
        under `b`, inclusive: they sit on pixel edges, in the slice."""
        d = self.d
        ia, ib = d.to_index(a), d.to_index(b)
        lo, hi = [0.0] * 3, [0.0] * 3
        for k in range(3):
            if k == axis:
                lo[k] = hi[k] = self._slice_mm(axis)
            else:
                o, s = d.origin[k], d.spacing[k]
                lo[k] = o + (min(ia[k], ib[k]) - 0.5) * s
                hi[k] = o + (max(ia[k], ib[k]) + 0.5) * s
        return [tuple(round(v, 4) for v in lo), tuple(round(v, 4) for v in hi)]

    def _reach(self, fixed, p, axis: int) -> tuple:
        """A box corner dragged to `p`, with the opposite corner `fixed`: the far edge of the
        pixel under `p`, so that pixel is inside the box."""
        d = self.d
        idx = d.to_index(p)
        q = list(fixed)
        for k in range(3):
            if k != axis:
                o, s = d.origin[k], d.spacing[k]
                q[k] = o + (idx[k] + (0.5 if p[k] >= fixed[k] else -0.5)) * s
        return tuple(round(v, 4) for v in q)

    def _clamp(self, p, axis: int) -> tuple:
        d = self.d
        q = list(p)
        for a in range(3):
            o, s, n = d.origin[a], d.spacing[a], d.shape_xyz[a]
            q[a] = self._slice_mm(axis) if a == axis else float(
                np.clip(p[a], o - s / 2, o + (n - 0.5) * s))
        return tuple(round(v, 4) for v in q)

    @staticmethod
    def corners(o: Obj) -> list[tuple]:
        """A box's four corners in its plane, in drawing order."""
        lo, hi = o.lo, o.hi
        u, v = [a for a in (0, 1, 2) if a != o.axis]
        out = []
        for cu, cv in ((lo[u], lo[v]), (hi[u], lo[v]), (hi[u], hi[v]), (lo[u], hi[v])):
            p = list(lo)
            p[u], p[v] = cu, cv
            out.append(tuple(float(x) for x in p))
        return out

    def _handles(self, o: Obj) -> list[tuple]:
        return self.corners(o) if o.kind == "box" else [tuple(p) for p in o.points]

    def _dist(self, o: Obj, p, axis: int) -> float:
        """In-plane distance from `p` to the object's outline (0 inside a closed shape)."""
        keep = [a for a in (0, 1, 2) if a != axis]
        q = np.array([p[a] for a in keep])
        pts = np.array([[c[a] for a in keep] for c in
                        (self.corners(o) if o.kind == "box" else o.points)])
        if o.kind == "point":
            return float(np.linalg.norm(pts[0] - q))
        closed = o.kind in ("box", "polygon")
        if closed and _inside(pts, q):
            return 0.0
        segs = list(zip(pts[:-1], pts[1:], strict=True))
        if closed:
            segs.append((pts[-1], pts[0]))
        return min(_seg_dist(q, a, b) for a, b in segs)

    def _visible(self, axis: int) -> list[Obj]:
        hidden = self.win.label_panel.hidden if self.win.ui_mode == "label" else set()
        vis = self.win.visible
        return [o for o in self.objects.objects if self._on_slice(o, axis)
                and o.label not in hidden and (vis is None or o.label in vis)]

    def hit(self, axis: int, p, tol: float) -> bool:
        """Is there an object (or a handle of the selected one) under `p`? The views ask
        before turning a pointer press into an object press."""
        if self.d is None or not self.objects.objects:
            return False
        return self._pick(axis, p, tol) is not None

    def _pick(self, axis: int, p, tol: float) -> tuple[Obj, int | None] | None:
        sel = self.selected_obj()
        keep = [a for a in (0, 1, 2) if a != axis]
        if sel is not None and self._on_slice(sel, axis):
            for i, h in enumerate(self._handles(sel)):
                if np.hypot(*(h[a] - p[a] for a in keep)) <= tol:
                    return sel, i
        best = None
        for o in self._visible(axis):
            dist = self._dist(o, p, axis)
            if dist <= tol and (best is None or dist < best[0]):
                best = (dist, o)
        return (best[1], None) if best else None

    # ------------------------------------------------------------ drawing
    def redraw(self, render: bool = True):
        """Hand every view what lies in its slice."""
        w = self.win
        if not hasattr(w, "slice_views"):
            return
        if hasattr(w, "act_finish"):
            w._sync_object_keys()
        if self.d is None:
            for v in w.slice_views.values():
                v.set_objects([])
            return
        sel = self.selected
        for axis, view in w.slice_views.items():
            items, handles = [], []
            ref = self.d.ref_objects   # reference first: the prediction is drawn on top
            if w.ui_mode == "review" and ref is not None:
                items += [self._item(o, theme.REF_OUTLINE) for o in ref.objects
                          if self._on_slice(o, axis)]
            for o in self._visible(axis):
                if self.preview is not None and o.id == self.preview.id:
                    o = self.preview
                items.append(self._item(o, theme.label_color(o.label), bold=o.id == sel))
                if o.id == sel:
                    handles = self._handles(o)
            if self.draft is not None and self.draft["axis"] == axis:
                pts = list(self.draft["pts"])
                if self.draft.get("hover") is not None and self.draft["kind"] != "box":
                    pts.append(self.draft["hover"])
                active = w.label_panel.active
                color = theme.label_color(active) if active else w.t.text
                if self.draft["kind"] == "box":
                    o = Obj(id="draft", kind="box", label=1, axis=axis,
                            points=self._box(pts[0], pts[1], axis))
                    items.append(self._item(o, color, bold=True))
                else:
                    items.append({"pts": pts, "closed": False, "color": color, "bold": True})
                    handles = pts[:1]
            view.set_objects(items, handles)
        if render:
            w._render_slices()

    def _item(self, o: Obj, color: str, bold: bool = False) -> dict:
        if o.kind == "point":
            return {"pts": o.points, "marker": True, "color": color, "bold": bold}
        if o.kind == "box":
            return {"pts": self.corners(o), "closed": True, "color": color, "bold": bold}
        return {"pts": o.points, "closed": o.kind == "polygon", "color": color, "bold": bold}

    # ------------------------------------------------------------ edits
    def _commit(self, objs: ObjectSet, what: str):
        c = self.win.edit.obj_change(objs, what)
        self.win._after_object_edit(c, what)

    def _replace(self, o: Obj) -> ObjectSet:
        return self.objects.model_copy(update={"objects": [
            o if x.id == o.id else x for x in self.objects.objects]})

    def _add(self, kind: str, axis: int, pts: list) -> None:
        label = self.win.label_panel.active
        if label is None:
            self._status("Add a label first (Label > Add label).")
            return
        o = Obj(id=self.objects.next_id(), kind=kind, label=label, points=pts,
                axis=None if kind == "point" else axis)
        self.selected = o.id
        self._commit(self.objects.model_copy(update={"objects": [*self.objects.objects, o]}),
                     f"{KIND_TEXT[kind]} {o.id} added")

    def press(self, axis: int, p):
        if self.d is None:
            return
        tool = self.win.tool if self.win.ui_mode == "label" else "pointer"
        if tool == "pointer":
            picked = self._pick(axis, p, PICK_PX * self.win.slice_views[axis].px_mm())
            if picked is None:
                return
            o, handle = picked
            self.selected = o.id
            if self.editable:
                self.drag = {"id": o.id, "start": p, "orig": o, "handle": handle,
                             "moved": False, "axis": axis}
            self.redraw()
            self.changed.emit()
            return
        if not self.editable or tool not in OBJECT_TOOLS:
            return
        if not self.win._can_edit():
            return
        if tool == "point":
            self._add("point", axis, [self._center(p, axis)])
        elif tool == "box":
            self.draft = {"kind": "box", "axis": axis, "pts": [tuple(p), tuple(p)]}
            self.redraw()
        else:
            q = self._clamp(p, axis)
            dr = self.draft
            if dr is None or dr["axis"] != axis or dr["kind"] != tool:
                self.draft = {"kind": tool, "axis": axis, "pts": [q], "hover": None}
                self._status(f"{KIND_TEXT[tool]}: click to add points; double click or Enter "
                             "finishes" + (", or click the first point" if tool == "polygon"
                                           else "") + ". Esc cancels.", 6000)
            else:
                first = dr["pts"][0]
                keep = [a for a in (0, 1, 2) if a != axis]
                tol = PICK_PX * self.win.slice_views[axis].px_mm()
                if tool == "polygon" and len(dr["pts"]) >= 3 and \
                        np.hypot(*(first[a] - q[a] for a in keep)) <= tol:
                    self.finish()
                    return
                dr["pts"].append(q)
            self.redraw()

    def move(self, axis: int, p):
        if self.draft is not None and self.draft["kind"] == "box" and self.draft["axis"] == axis:
            self.draft["pts"][1] = tuple(p)
            self.redraw()
        elif self.drag is not None and self.drag["axis"] == axis:
            self.preview = self._dragged(p)
            self.drag["moved"] = True
            self.redraw()

    def hover(self, p):
        if self.draft is not None and self.draft["kind"] in ("polygon", "polyline"):
            self.draft["hover"] = self._clamp(p, self.draft["axis"])
            self.redraw()

    def release(self, axis: int, p):
        if self.draft is not None and self.draft["kind"] == "box":
            a, b = self.draft["pts"][0], tuple(p)
            self.draft = None
            if self.d.to_index(a) != self.d.to_index(b):
                self._add("box", axis, self._box(a, b, axis))
            else:  # a click: no box (a one-pixel box is a drag of one pixel)
                self._status("Drag to draw a box.", 3000)
                self.redraw()
            return
        if self.drag is not None:
            drag, self.drag = self.drag, None
            new, self.preview = self.preview, None
            if drag["moved"] and new is not None and new != drag["orig"]:
                what = "moved" if drag["handle"] is None else "reshaped"
                self._commit(self._replace(new), f"{KIND_TEXT[new.kind]} {new.id} {what}")
            else:
                self.redraw()

    def _dragged(self, p) -> Obj:
        dr = self.drag
        o: Obj = dr["orig"]
        axis = dr["axis"]
        keep = [a for a in (0, 1, 2) if a != axis]
        if dr["handle"] is None or o.kind == "point":
            delta = [0.0, 0.0, 0.0]
            for a in keep:
                delta[a] = p[a] - dr["start"][a]
            if o.kind in ("box", "point"):  # keep boxes on pixel edges, points on centres
                d = self.d
                for a in keep:
                    delta[a] = round(delta[a] / d.spacing[a]) * d.spacing[a]
            pts = [tuple(round(c + dl, 4) for c, dl in zip(q, delta, strict=True))
                   for q in o.points]
            return o.model_copy(update={"points": pts})
        if o.kind == "box":
            opposite = self.corners(o)[(dr["handle"] + 2) % 4]
            return o.model_copy(update={"points": [opposite, self._reach(opposite, p, axis)]})
        pts = list(o.points)
        pts[dr["handle"]] = self._clamp(p, axis)
        return o.model_copy(update={"points": pts})

    def finish(self) -> bool:
        """Close the polygon or end the polyline being drawn."""
        dr = self.draft
        if dr is None or dr["kind"] == "box":
            return False
        need = 3 if dr["kind"] == "polygon" else 2
        self.draft = None
        if len(dr["pts"]) < need:
            self._status(f"A {dr['kind']} needs at least {need} points.", 3000)
            self.redraw()
            return True
        self._add(dr["kind"], dr["axis"], dr["pts"])
        return True

    def cancel(self) -> bool:
        """Esc: drop the drawing in progress, else the selection."""
        if self.draft is not None:
            self.draft = None
        elif self.selected is not None:
            self.selected = None
            self.changed.emit()
        else:
            return False
        self.redraw()
        return True

    def backspace(self) -> bool:
        if self.draft is not None and self.draft["kind"] in ("polygon", "polyline"):
            self.draft["pts"].pop()
            if not self.draft["pts"]:
                self.draft = None
            self.redraw()
            return True
        return self.delete_selected()

    def delete_selected(self) -> bool:
        o = self.selected_obj()
        if o is None or not self.editable:
            return False
        self.selected = None
        self._commit(self.objects.model_copy(update={"objects": [
            x for x in self.objects.objects if x.id != o.id]}),
            f"{KIND_TEXT[o.kind]} {o.id} deleted")
        return True

    def relabel(self, label: int) -> bool:
        o = self.selected_obj()
        if o is None or not self.editable or o.label == label:
            return False
        self._commit(self._replace(o.model_copy(update={"label": label})),
                     f"{KIND_TEXT[o.kind]} {o.id} is now {self.win.label_name(label)}")
        return True

    def select(self, oid: str | None, jump: bool = True):
        self.selected = oid
        o = self.selected_obj()
        if o is not None and jump:
            self.win.set_position(o.center)
        self.redraw()
        self.changed.emit()

    def set_tag(self, scope: str, name: str, value: str | None):
        if not self.editable:
            return
        if scope == "case":
            tags = {k: v for k, v in self.objects.tags.items() if k != name}
            if value:
                tags[name] = value
            if tags != self.objects.tags:
                self._commit(self.objects.model_copy(update={"tags": tags}),
                             f"Case tag {name}: {value or 'cleared'}")
            return
        o = self.selected_obj()
        if o is None:
            return
        tags = {k: v for k, v in o.tags.items() if k != name}
        if value:
            tags[name] = value
        if tags != o.tags:
            self._commit(self._replace(o.model_copy(update={"tags": tags})),
                         f"{KIND_TEXT[o.kind]} {o.id}: {name} {value or 'cleared'}")


class ObjectsPanel(QWidget):
    """OBJECTS (id, kind, label) and TAGS (the case's, then the selected object's)."""

    selectRequested = Signal(str)
    tagChanged = Signal(str, str, str)     # scope, name, value ("" clears)

    def __init__(self, tokens: theme.Tokens, parent=None):
        super().__init__(parent)
        self.t = tokens
        self.setObjectName("Panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._ids: list[str] = []
        self._updating = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(_rule())
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 12, 0)
        top.addWidget(header("Objects"))
        top.addStretch()
        self.count = QLabel("")
        self.count.setObjectName("Muted")
        self.count.setFont(theme.mono_font(8.5))
        top.addWidget(self.count)
        lay.addLayout(top)
        self.table = _Table(["#", "Object", "Label"])
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for col, w in ((0, 34), (1, 86)):
            h.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(col, w)
        self.table.cellClicked.connect(lambda r, _c: self.selectRequested.emit(self._ids[r]))
        self.table.setFixedHeight(28 + 26 * 4)  # four objects in view, then it scrolls
        lay.addWidget(self.table)
        self.empty = QLabel("No objects. Draw one with Box (X), Point (.), Polygon (P) or "
                            "Polyline (Shift+P).")
        self.empty.setObjectName("Muted")
        self.empty.setWordWrap(True)
        self.empty.setContentsMargins(12, 4, 12, 8)
        lay.addWidget(self.empty)
        self.tags_box = QWidget()
        tl = QVBoxLayout(self.tags_box)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(0)
        tl.addWidget(_rule())
        tl.addWidget(header("Tags"))
        self.form = QFormLayout()
        self.form.setContentsMargins(12, 0, 12, 12)
        self.form.setHorizontalSpacing(10)
        self.form.setVerticalSpacing(6)
        tl.addLayout(self.form)
        lay.addWidget(self.tags_box)
        self.combos: dict[tuple[str, str], QComboBox] = {}
        self._shape = None

    def show_state(self, objs: ObjectSet, selected: str | None, tag_defs: dict,
                   label_name, editable: bool):
        self._updating = True
        self._ids = [o.id for o in objs.objects]
        self.table.setRowCount(len(objs.objects))
        sel_row = None
        for r, o in enumerate(objs.objects):
            self.table.item_at(r, 0, o.id, mono=True).setForeground(QColor(self.t.muted))
            self.table.item_at(r, 1, KIND_TEXT[o.kind])
            it = self.table.item_at(r, 2, label_name(o.label))
            it.setData(Qt.ItemDataRole.DecorationRole, _swatch(theme.label_color(o.label)))
            if o.id == selected:
                sel_row = r
        if sel_row is not None:
            self.table.selectRow(sel_row)
        else:
            self.table.clearSelection()
        n = len(objs.objects)
        self.count.setText(f"{n}" if n else "")
        self.table.setVisible(bool(n))
        self.empty.setVisible(not n)

        sel = objs.by_id(selected) if selected else None
        rows = [("case", name, t) for name, t in tag_defs.items() if t.scope == "case"]
        if sel is not None:
            rows += [("object", name, t) for name, t in tag_defs.items() if t.scope == "object"]
        shape = (sel.id if sel else None, tuple((sc, n, tuple(t.values)) for sc, n, t in rows))
        if shape != self._shape:  # rebuild only when the rows change: a tag edit keeps them,
            self._shape = shape   # and a combo must not be deleted inside its own signal
            while self.form.rowCount():
                self.form.removeRow(0)
            self.combos = {}
            for scope, name, t in rows:
                cb = QComboBox()
                cb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                cb.addItems([NONE, *t.values])
                cb.currentTextChanged.connect(
                    lambda v, s=scope, nm=name: None if self._updating else
                    self.tagChanged.emit(s, nm, "" if v == NONE else v))
                caption = name if scope == "case" else f"#{sel.id} {name}"
                self.form.addRow(QLabel(caption), cb)
                self.combos[(scope, name)] = cb
        for scope, name, t in rows:
            cb = self.combos[(scope, name)]
            current = (objs.tags if scope == "case" else sel.tags).get(name)
            cb.setCurrentIndex(t.values.index(current) + 1 if current in t.values else 0)
            cb.setEnabled(editable)
        self.tags_box.setVisible(bool(rows))
        self._updating = False

    def set_tokens(self, t: theme.Tokens):
        self.t = t
