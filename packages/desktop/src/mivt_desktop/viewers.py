"""VTK viewports embedded in Qt: three orthogonal slice views and a 3D surface view.

Interaction is handled here in Qt terms (VTK's own interactor styles and key bindings are
bypassed, so stray keys like 'q' or 'e' can never close a render window):
  left click/drag   move the crosshair          right drag   window/level
  wheel             step slice                  Ctrl+wheel   zoom
  middle drag       pan
In Label mode with a paint tool, left drag paints instead and Shift+left moves the crosshair.
With an object tool (box, point, polygon, polyline) a left click or drag draws; with the
pointer, a press on an object selects and drags it (see objects_ui).
"""

from __future__ import annotations

import vtkmodules.qt

vtkmodules.qt.PyQtImpl = "PySide6"

# ruff: noqa: E402  (PyQtImpl must be set before the Qt interactor import)
import numpy as np
import vtkmodules.vtkRenderingFreeType  # noqa: F401  text rendering
import vtkmodules.vtkRenderingOpenGL2  # noqa: F401  OpenGL backend
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor
from vtkmodules.util.numpy_support import numpy_to_vtk
from vtkmodules.vtkCommonCore import VTK_FONT_FILE, vtkLookupTable, vtkPoints, vtkUnsignedCharArray
from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkImageData, vtkPolyData
from vtkmodules.vtkFiltersCore import vtkPolyDataNormals, vtkWindowedSincPolyDataFilter
from vtkmodules.vtkFiltersGeneral import vtkDiscreteFlyingEdges3D
from vtkmodules.vtkFiltersSources import vtkLineSource, vtkRegularPolygonSource, vtkSphereSource
from vtkmodules.vtkRenderingCore import (
    vtkActor,
    vtkImageProperty,
    vtkImageSlice,
    vtkPolyDataMapper,
    vtkRenderer,
    vtkTextActor,
)
from vtkmodules.vtkRenderingImage import vtkImageResliceMapper, vtkImageStack

from mivt_desktop import data as D
from mivt_desktop import theme

AXIS_NAMES = {0: "Sagittal", 1: "Coronal", 2: "Axial"}
OBJECT_TOOLS = ("box", "point", "polygon", "polyline")
PICK_PX = 6  # how close (screen pixels) a press must be to an object or handle
# Radiological convention in LPS space: direction of projection and view-up per axis.
_CAMERA = {2: ((0, 0, 1), (0, -1, 0)), 1: ((0, 1, 0), (0, 0, 1)), 0: ((-1, 0, 0), (0, 0, 1))}
# Edge letters: left, right, top, bottom.
_LETTERS = {2: "RLAP", 1: "RLSI", 0: "APSI"}


def _rgb(hex_color: str) -> tuple[float, float, float]:
    c = QColor(hex_color)
    return c.redF(), c.greenF(), c.blueF()


_MONO_CANDIDATES = (
    "C:/Windows/Fonts/CascadiaMono.ttf", "C:/Windows/Fonts/consola.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/dejavu-sans-mono-fonts/DejaVuSansMono.ttf",
    "/usr/share/fonts/TTF/DejaVuSansMono.ttf",
    "/System/Library/Fonts/Menlo.ttc",
)


def _mono_font_file() -> str | None:
    from pathlib import Path
    return next((c for c in _MONO_CANDIDATES if Path(c).is_file()), None)


_MONO_FILE = _mono_font_file()


def style_text(t: vtkTextActor, size: int = 12, color: str = "#8B949E") -> None:
    """Muted mono text for in-view readouts (falls back to VTK's Courier)."""
    p = t.GetTextProperty()
    p.SetFontSize(size)
    p.SetColor(*_rgb(color))
    if _MONO_FILE:
        p.SetFontFamily(VTK_FONT_FILE)
        p.SetFontFile(_MONO_FILE)
    else:
        p.SetFontFamilyToCourier()


def to_vtk(arr_zyx: np.ndarray, spacing, origin, share: bool = False) -> vtkImageData:
    """With `share`, the VTK image uses the array's memory: edits to the (contiguous) array
    show after `Modified()`. The array must outlive the image."""
    img = vtkImageData()
    z, y, x = arr_zyx.shape[:3]
    comps = arr_zyx.shape[3] if arr_zyx.ndim == 4 else 1  # colour: z, y, x, 3
    img.SetDimensions(x, y, z)
    img.SetSpacing(spacing)
    img.SetOrigin(origin)
    if share and not arr_zyx.flags.c_contiguous:
        raise ValueError("a shared array must be C-contiguous")
    flat = arr_zyx.reshape(-1, comps) if share else np.ascontiguousarray(arr_zyx).reshape(-1, comps)
    img.GetPointData().SetScalars(numpy_to_vtk(flat if comps > 1 else flat.ravel(),
                                               deep=not share))
    return img


def overlay_lut(mode: str, opacity: float, visible: set[int] | None) -> vtkLookupTable:
    lut = vtkLookupTable()
    lut.SetNumberOfTableValues(256)
    lut.SetTableRange(0, 255)
    for i in range(256):
        lut.SetTableValue(i, 0, 0, 0, 0)
    fill = 1.0 if mode == "outlines" else opacity
    for lab in range(1, 200):
        if visible is None or lab in visible:
            lut.SetTableValue(lab, *_rgb(theme.label_color(lab)), fill)
    lut.SetTableValue(D.CODE_MISSED_STRIPE, *_rgb(theme.MISSED), min(1.0, opacity + 0.4))
    lut.SetTableValue(D.CODE_MISSED, *_rgb(theme.MISSED), opacity * 0.35)
    lut.SetTableValue(D.CODE_EXTRA_STRIPE, *_rgb(theme.EXTRA), min(1.0, opacity + 0.4))
    lut.SetTableValue(D.CODE_EXTRA, *_rgb(theme.EXTRA), opacity * 0.5)
    lut.SetTableValue(D.CODE_REF_OUTLINE, *_rgb(theme.REF_OUTLINE), 0.9)
    lut.Build()
    return lut


class _View(QVTKRenderWindowInteractor):
    activated = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.renderer = vtkRenderer()
        self.renderer.SetBackground(*_rgb("#06080B"))
        self.GetRenderWindow().AddRenderer(self.renderer)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._last = None
        self._button = None

    # Keys go to the main window's shortcuts, never to VTK.
    def keyPressEvent(self, ev):
        ev.ignore()

    def keyReleaseEvent(self, ev):
        ev.ignore()

    def render(self):
        self.GetRenderWindow().Render()

    def finalize(self):
        self.Finalize()

    def _dpr(self) -> float:
        return self.devicePixelRatioF()


class SliceView(_View):
    picked = Signal(tuple)              # LPS mm
    hovered = Signal(tuple)             # LPS mm
    sliceStep = Signal(int, int)        # axis, delta
    windowLevelDrag = Signal(float, float)
    strokeStarted = Signal(int, tuple)  # axis, LPS mm (paint tools)
    strokeMoved = Signal(int, tuple)
    strokeEnded = Signal(int)
    filled = Signal(int, tuple)         # click with a click tool (fill, grow)
    objPressed = Signal(int, tuple)     # object tools, or the pointer on an object
    objDragged = Signal(int, tuple)
    objReleased = Signal(int, tuple)
    objFinished = Signal(int)           # double click: finish a polygon or polyline

    def __init__(self, axis: int, parent=None):
        super().__init__(parent)
        self.axis = axis
        self.data: D.CaseData | None = None
        self._stack = vtkImageStack()
        self._img_slice = vtkImageSlice()
        self._ovl_slice = vtkImageSlice()
        self._img_mapper = vtkImageResliceMapper()
        self._ovl_mapper = vtkImageResliceMapper()
        for m, s in ((self._img_mapper, self._img_slice), (self._ovl_mapper, self._ovl_slice)):
            m.SliceFacesCameraOn()
            m.SliceAtFocalPointOn()
            s.SetMapper(m)
        self._img_prop = vtkImageProperty()
        self._img_prop.SetInterpolationTypeToLinear()
        self._img_slice.SetProperty(self._img_prop)
        self._ovl_prop = vtkImageProperty()
        self._ovl_prop.SetInterpolationTypeToNearest()
        self._ovl_prop.UseLookupTableScalarRangeOn()
        self._ovl_slice.SetProperty(self._ovl_prop)
        self._stack.AddImage(self._img_slice)
        self._stack.AddImage(self._ovl_slice)
        self._lines = [vtkLineSource() for _ in range(4)]  # two per axis, gapped at the point
        self._line_actors = []
        for src in self._lines:
            mapper = vtkPolyDataMapper()
            mapper.SetInputConnection(src.GetOutputPort())
            act = vtkActor()
            act.SetMapper(mapper)
            act.GetProperty().SetColor(*_rgb("#79C0FF"))
            act.GetProperty().SetOpacity(1.0)  # translucent lines blend unevenly with the slice
            act.GetProperty().LightingOff()  # flat colour, whatever the camera
            act.GetProperty().SetLineWidth(1.0)
            self._line_actors.append(act)
        self._texts = {k: self._text() for k in ("title", "index", "L", "R", "T", "B", "badge")}
        self._texts["title"].SetInput(AXIS_NAMES[axis])
        self._position = (0.0, 0.0, 0.0)
        self._has_data = False
        # Label mode: the tool decides what a left drag does; the ring shows the brush.
        self.tool = "pointer"           # pointer | brush | eraser | fill | grow
        self._stroking = False
        self._ring_src = vtkRegularPolygonSource()
        self._ring_src.SetNumberOfSides(64)
        self._ring_src.GeneratePolygonOff()
        self._ring_src.SetNormal(*_CAMERA[axis][0])
        ring_mapper = vtkPolyDataMapper()
        ring_mapper.SetInputConnection(self._ring_src.GetOutputPort())
        self._ring = vtkActor()
        self._ring.SetMapper(ring_mapper)
        self._ring.GetProperty().LightingOff()
        self._ring.GetProperty().SetLineWidth(1.5)
        self._ring.SetVisibility(False)
        self._ring_mm = 0.0
        # Objects: thin lines, the selected object bold, and its handles as filled squares.
        self._obj = {k: vtkPolyData() for k in ("thin", "bold", "handles")}
        self._obj_actors = {}
        for k, poly in self._obj.items():
            m = vtkPolyDataMapper()
            m.SetInputData(poly)
            m.SetColorModeToDirectScalars()
            m.SetScalarModeToUseCellData()
            a = vtkActor()
            a.SetMapper(m)
            a.GetProperty().LightingOff()
            a.GetProperty().SetLineWidth({"thin": 1.5, "bold": 2.5, "handles": 1.0}[k])
            self._obj_actors[k] = a
        self._obj_items: list[dict] = []
        self._obj_handles: list[tuple] = []
        self.hit = None                 # set by the object editor: (axis, p, tol_mm) -> bool
        self._obj_drag = False

    def _text(self) -> vtkTextActor:
        t = vtkTextActor()
        style_text(t)
        self.renderer.AddViewProp(t)
        return t

    # --- data ---------------------------------------------------------------------------------
    def set_case(self, d: D.CaseData, image_vtk: vtkImageData, overlay_vtk: vtkImageData,
                 keep_camera: bool):
        self.data = d
        self._img_mapper.SetInputData(image_vtk)
        self._ovl_mapper.SetInputData(overlay_vtk)
        if not self._has_data:
            self.renderer.AddViewProp(self._stack)
            for a in self._line_actors:
                self.renderer.AddActor(a)
            self.renderer.AddActor(self._ring)
            for a in self._obj_actors.values():
                self.renderer.AddActor(a)
            self._has_data = True
        cam = self.renderer.GetActiveCamera()
        cam.ParallelProjectionOn()
        if not keep_camera:
            self.reset_camera()
        self._texts["badge"].SetInput("oblique: shown on nearest axes" if d.oblique else "")
        self._texts["title"].SetInput(AXIS_NAMES[self.axis] if d.dims == 3 else "Image")
        self._place_texts()

    def set_overlay(self, overlay_vtk: vtkImageData, lut: vtkLookupTable, visible: bool):
        self._ovl_mapper.SetInputData(overlay_vtk)
        self._ovl_prop.SetLookupTable(lut)
        self._ovl_slice.SetVisibility(visible)

    def set_window_level(self, window: float, level: float):
        self._img_prop.SetColorWindow(window)
        self._img_prop.SetColorLevel(level)

    def reset_camera(self):
        if self.data is None:
            return
        d, up = _CAMERA[self.axis]
        c = self.data.center_mm()
        cam = self.renderer.GetActiveCamera()
        cam.SetFocalPoint(*c)
        cam.SetPosition(*(ci - di * 1000 for ci, di in zip(c, d, strict=True)))
        cam.SetViewUp(*up)
        ext = [n * s for n, s in zip(self.data.shape_xyz, self.data.spacing, strict=True)]
        in_plane = [e for i, e in enumerate(ext) if i != self.axis]
        h, w = max(self.height(), 1), max(self.width(), 1)
        vert = ext[2] if self.axis != 2 else ext[1]
        horiz = in_plane[0]
        cam.SetParallelScale(max(vert / 2, horiz / 2 * h / w) * 1.04)
        self.renderer.ResetCameraClippingRange()
        self.set_position(self._position if self._position != (0, 0, 0) else c)
        self._build_objects()

    # --- position -----------------------------------------------------------------------------
    def set_position(self, p_mm):
        self._position = tuple(p_mm)
        if self.data is None:
            return
        d, _ = _CAMERA[self.axis]
        cam = self.renderer.GetActiveCamera()
        f = list(cam.GetFocalPoint())
        f[self.axis] = p_mm[self.axis]
        cam.SetFocalPoint(*f)
        cam.SetPosition(*(fi - di * 1000 for fi, di in zip(f, d, strict=True)))
        self.renderer.ResetCameraClippingRange()
        # Crosshair: two lines through p in the slice plane, nudged toward the camera.
        lo = self.data.origin
        hi = [o + (n - 1) * s for o, n, s in
              zip(self.data.origin, self.data.shape_xyz, self.data.spacing, strict=True)]
        others = [a for a in (0, 1, 2) if a != self.axis]
        nudge = [-di * 0.5 for di in d]
        gap = 8 * cam.GetParallelScale() * 2 / max(self.height(), 1)  # 8 px either side
        segs = []
        for a in others:
            segs += [(a, lo[a], p_mm[a] - gap), (a, p_mm[a] + gap, hi[a])]
        for src, (a, x0, x1) in zip(self._lines, segs, strict=True):
            p1, p2 = list(p_mm), list(p_mm)
            p1[a], p2[a] = x0, max(x0, x1)  # degenerate when the point sits at an edge
            src.SetPoint1(*(v + n for v, n in zip(p1, nudge, strict=True)))
            src.SetPoint2(*(v + n for v, n in zip(p2, nudge, strict=True)))
        self._build_objects()
        idx = self.data.to_index(p_mm)[self.axis]
        n = self.data.shape_xyz[self.axis]
        name = "xyz"[self.axis]
        if self.data.dims == 2:  # one image: its size, and the pixel size when known
            x, y, _ = self.data.shape_xyz
            px = (f"  ·  {self.data.spacing[0]:.3g} mm/px" if self.data.info.spacing_known
                  else "")
            self._texts["index"].SetInput(f"{x} × {y} px{px}")
        else:
            self._texts["index"].SetInput(
                f"{name} {idx + 1} / {n}  ·  {self.data.spacing[self.axis]:.2f} mm")

    def set_tool(self, tool: str, ring_mm: float = 0.0, color: str = "#E6EDF3"):
        """`ring_mm` is the brush radius; 0 hides the ring (pointer and fill)."""
        self.tool = tool
        self._ring_mm = ring_mm
        self._ring_src.SetRadius(max(ring_mm, 0.01))
        self._ring.GetProperty().SetColor(*_rgb(color))
        if not ring_mm:
            self._ring.SetVisibility(False)
        self.setCursor(Qt.CursorShape.ArrowCursor if tool == "pointer"
                       else Qt.CursorShape.CrossCursor)
        self._obj_drag = False

    def _move_ring(self, p_mm) -> None:
        if not self._ring_mm or self.data is None:
            return
        d, _ = _CAMERA[self.axis]
        self._ring_src.SetCenter(*(v - di * 0.6 for v, di in zip(p_mm, d, strict=True)))
        self._ring.SetVisibility(True)
        self.render()

    def leaveEvent(self, ev):
        if self._ring.GetVisibility():
            self._ring.SetVisibility(False)
            self.render()
        super().leaveEvent(ev)

    # --- objects ------------------------------------------------------------------------------
    def px_mm(self) -> float:
        """World length of one screen pixel."""
        return self.renderer.GetActiveCamera().GetParallelScale() * 2 / max(self.height(), 1)

    def set_objects(self, items: list[dict], handles: list[tuple] = ()):
        """Draw objects in this slice. Each item: `pts` (LPS mm), `closed`, `color` (hex),
        `marker` (a point: drawn as a cross), `bold` (selected or being drawn). `handles`:
        positions to draw as small squares (the selected object's vertices)."""
        self._obj_items = list(items)
        self._obj_handles = list(handles)
        self._build_objects()

    def _build_objects(self):
        if not self._has_data:
            return
        d, _ = _CAMERA[self.axis]
        depth = self._position[self.axis]
        others = [a for a in (0, 1, 2) if a != self.axis]
        unit = self.px_mm()

        def place(p, lift=0.6):
            q = list(p)
            q[self.axis] = depth
            return [v - di * lift for v, di in zip(q, d, strict=True)]

        def offset(p, du, dv):
            q = list(p)
            q[others[0]] += du * unit
            q[others[1]] += dv * unit
            return q

        built = {k: (vtkPoints(), vtkCellArray(), vtkCellArray(), []) for k in self._obj}
        for it in self._obj_items:
            # points are always drawn bold: a few pixels must stay visible on any image
            pts, lines, polys, cols = built["bold" if it.get("bold") or it.get("marker")
                                           else "thin"]
            rgb = tuple(int(c * 255) for c in _rgb(it["color"]))
            if it.get("marker"):
                c = place(it["pts"][0])
                for a, b in (((-9, 0), (-4, 0)), ((4, 0), (9, 0)), ((0, -9), (0, -4)),
                             ((0, 4), (0, 9))):
                    i = pts.InsertNextPoint(*offset(c, *a))
                    pts.InsertNextPoint(*offset(c, *b))
                    lines.InsertNextCell(2, (i, i + 1))
                    cols.append(rgb)
                ring = [(-3, -3), (3, -3), (3, 3), (-3, 3)] if not it.get("bold") else \
                    [(-4, -4), (4, -4), (4, 4), (-4, 4)]
                ids = [pts.InsertNextPoint(*offset(c, *o)) for o in ring]
                lines.InsertNextCell(5, (*ids, ids[0]))
                cols.append(rgb)
                continue
            ids = [pts.InsertNextPoint(*place(p)) for p in it["pts"]]
            if it.get("closed") and len(ids) > 2:
                ids.append(ids[0])
            if len(ids) > 1:
                lines.InsertNextCell(len(ids), ids)
                cols.append(rgb)
        pts, lines, polys, cols = built["handles"]
        for h in self._obj_handles:
            c = place(h, 0.8)
            ids = [pts.InsertNextPoint(*offset(c, *o))
                   for o in ((-3, -3), (3, -3), (3, 3), (-3, 3))]
            polys.InsertNextCell(4, ids)
            cols.append((230, 237, 243))
        for k, (pts, lines, polys, cols) in built.items():
            poly = self._obj[k]
            poly.SetPoints(pts)
            poly.SetLines(lines)
            poly.SetPolys(polys)
            arr = vtkUnsignedCharArray()
            arr.SetNumberOfComponents(3)
            for c in cols:
                arr.InsertNextTuple3(*c)
            poly.GetCellData().SetScalars(arr)
            poly.Modified()

    def set_crosshair_visible(self, on: bool):
        for a in self._line_actors:
            a.SetVisibility(on)

    def _place_texts(self):
        w, h = self.width() * self._dpr(), self.height() * self._dpr()
        pad = 10 * self._dpr()
        t = self._texts
        t["title"].SetDisplayPosition(int(pad), int(h - pad - 14 * self._dpr()))
        t["index"].GetTextProperty().SetJustificationToRight()
        t["index"].SetDisplayPosition(int(w - pad), int(h - pad - 14 * self._dpr()))
        t["badge"].GetTextProperty().SetColor(*_rgb("#E3B341"))
        t["badge"].SetDisplayPosition(int(pad), int(pad))
        # A 2D image has no known patient orientation: no L/R/A/P letters.
        letters = _LETTERS[self.axis] if self.data is None or self.data.dims == 3 else "    "
        for key, ch, pos in (("L", letters[0], (pad, h / 2)), ("R", letters[1], (w - pad, h / 2)),
                             ("T", letters[2], (w / 2, h - pad - 14 * self._dpr())),
                             ("B", letters[3], (w / 2, pad + 14 * self._dpr()))):
            t[key].SetInput(ch)
            prop = t[key].GetTextProperty()
            if key in "TB":
                prop.SetJustificationToCentered()
            elif key == "R":
                prop.SetJustificationToRight()
            else:
                prop.SetJustificationToLeft()
            t[key].SetDisplayPosition(int(pos[0]), int(pos[1]))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._place_texts()

    # --- picking & interaction ----------------------------------------------------------------
    def _world(self, qx: float, qy: float):
        dpr = self._dpr()
        self.renderer.SetDisplayPoint(qx * dpr, (self.height() - qy) * dpr, 0)
        self.renderer.DisplayToWorld()
        x, y, z, w = self.renderer.GetWorldPoint()
        p = [x / w, y / w, z / w]
        p[self.axis] = self._position[self.axis]
        return tuple(p)

    def _paints(self, ev) -> bool:
        return (self.tool != "pointer"
                and not ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)

    def mousePressEvent(self, ev):
        self.activated.emit(self)
        self.setFocus()
        self._button = ev.button()
        self._last = ev.position()
        if ev.button() == Qt.MouseButton.LeftButton and self.data is not None:
            p = self._world(ev.position().x(), ev.position().y())
            shift = bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if not shift and (self.tool in OBJECT_TOOLS or (
                    self.tool == "pointer" and self.hit is not None
                    and self.hit(self.axis, p, PICK_PX * self.px_mm()))):
                self._obj_drag = True
                self.objPressed.emit(self.axis, p)
            elif self._paints(ev) and self.tool in ("fill", "grow"):
                self.filled.emit(self.axis, p)
                self._button = None
            elif self._paints(ev):
                self._stroking = True
                self.strokeStarted.emit(self.axis, p)
            else:
                self.picked.emit(p)

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        if self.data is not None:
            p = self._world(pos.x(), pos.y())
            self.hovered.emit(p)
            self._move_ring(p)
        if self._button is None or self._last is None:
            return
        dx, dy = pos.x() - self._last.x(), pos.y() - self._last.y()
        self._last = pos
        if self._button == Qt.MouseButton.LeftButton and self.data is not None:
            if self._obj_drag:
                self.objDragged.emit(self.axis, self._world(pos.x(), pos.y()))
            elif self._stroking:
                self.strokeMoved.emit(self.axis, self._world(pos.x(), pos.y()))
            else:
                self.picked.emit(self._world(pos.x(), pos.y()))
        elif self._button == Qt.MouseButton.RightButton:
            self.windowLevelDrag.emit(dx, dy)
        elif self._button == Qt.MouseButton.MiddleButton:
            cam = self.renderer.GetActiveCamera()
            scale = cam.GetParallelScale() * 2 / max(self.height(), 1)
            d, up = _CAMERA[self.axis]
            right = np.cross(d, up)
            shift = -dx * scale * right + dy * scale * np.array(up)
            cam.SetFocalPoint(*(np.array(cam.GetFocalPoint()) + shift))
            cam.SetPosition(*(np.array(cam.GetPosition()) + shift))
            self.render()

    def mouseReleaseEvent(self, ev):
        self._button = None
        if self._obj_drag:
            self._obj_drag = False
            if self.data is not None:
                self.objReleased.emit(self.axis, self._world(ev.position().x(),
                                                             ev.position().y()))
        if self._stroking:
            self._stroking = False
            self.strokeEnded.emit(self.axis)

    def mouseDoubleClickEvent(self, ev):
        if self.tool in ("polygon", "polyline"):
            self.objFinished.emit(self.axis)
            return
        if self.tool in OBJECT_TOOLS:
            self.mousePressEvent(ev)
            return
        if self.tool == "pointer" and self.hit is not None and self.data is not None and \
                self.hit(self.axis, self._world(ev.position().x(), ev.position().y()),
                         PICK_PX * self.px_mm()):
            return  # a double click on an object is no view reset
        if self.tool != "pointer":  # a quick second dab, not a view reset
            self.mousePressEvent(ev)
            return
        self.reset_camera()
        self.render()

    def wheelEvent(self, ev):
        delta = ev.angleDelta().y()
        if not delta:
            return
        if ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            cam = self.renderer.GetActiveCamera()
            cam.SetParallelScale(cam.GetParallelScale() * (0.9 if delta > 0 else 1 / 0.9))
            self.set_position(self._position)  # keep the crosshair gap constant on screen
            self._build_objects()              # point markers keep their screen size
            self.render()
        else:
            self.sliceStep.emit(self.axis, 1 if delta > 0 else -1)

    def enterEvent(self, ev):
        super().enterEvent(ev)


class SurfaceView(_View):
    """Prediction surfaces per label, anterior view. Visibility follows the label table."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.renderer.SetBackground(*_rgb("#06080B"))
        self._actors: dict[int, vtkActor] = {}
        self._title = vtkTextActor()
        self._title.SetInput("3D")
        style_text(self._title)
        self.renderer.AddViewProp(self._title)
        self._button = None
        # 3D cursor at the crosshair point: a dot and three axis ticks on an overlay layer that
        # shares the camera, so surfaces never hide it.
        rw = self.GetRenderWindow()
        rw.SetNumberOfLayers(2)
        self._top = vtkRenderer()
        self._top.SetLayer(1)
        self._top.InteractiveOff()
        self._top.SetActiveCamera(self.renderer.GetActiveCamera())
        rw.AddRenderer(self._top)
        self._cursor_src = vtkSphereSource()
        self._cursor_src.SetRadius(1.2)
        self._ticks = [vtkLineSource() for _ in range(3)]
        self._cursor_actors = []
        for src, width in ((self._cursor_src, 1.0), *((t, 2.0) for t in self._ticks)):
            m = vtkPolyDataMapper()
            m.SetInputConnection(src.GetOutputPort())
            a = vtkActor()
            a.SetMapper(m)
            a.GetProperty().SetColor(*_rgb("#79C0FF"))
            a.GetProperty().LightingOff()
            a.GetProperty().SetLineWidth(width)
            a.SetVisibility(False)
            self._top.AddActor(a)
            self._cursor_actors.append(a)

    def set_position(self, p_mm):
        """Move the 3D cursor. The camera keeps its framing so the whole case stays in view."""
        self._cursor_src.SetCenter(*p_mm)
        arm = 6.0
        for axis, src in enumerate(self._ticks):
            a, b = list(p_mm), list(p_mm)
            a[axis] -= arm
            b[axis] += arm
            src.SetPoint1(*a)
            src.SetPoint2(*b)
        for a in self._cursor_actors:
            a.SetVisibility(True)
        self.renderer.ResetCameraClippingRange()

    def set_surfaces(self, polys: dict[int, vtkPolyData], keep_camera: bool):
        for a in self._actors.values():
            self.renderer.RemoveActor(a)
        self._actors.clear()
        for lab, poly in polys.items():
            m = vtkPolyDataMapper()
            m.SetInputData(poly)
            m.ScalarVisibilityOff()
            a = vtkActor()
            a.SetMapper(m)
            a.GetProperty().SetColor(*_rgb(theme.label_color(lab)))
            a.GetProperty().SetSpecular(0.05)
            a.GetProperty().SetDiffuse(0.85)
            self.renderer.AddActor(a)
            self._actors[lab] = a
        if not keep_camera:
            self.reset_camera()

    def update_surfaces(self, polys: dict[int, vtkPolyData | None], visible: set[int] | None):
        """Replace the surfaces of some labels (None removes one) and keep the camera, unless
        this is the first surface: then frame it. A label's first surface re-fits the view to
        everything, keeping the direction the user looks from."""
        first = not self._actors
        new = False
        for lab, poly in polys.items():
            old = self._actors.pop(lab, None)
            if old is not None:
                self.renderer.RemoveActor(old)
            if poly is None:
                continue
            m = vtkPolyDataMapper()
            m.SetInputData(poly)
            m.ScalarVisibilityOff()
            a = vtkActor()
            a.SetMapper(m)
            a.GetProperty().SetColor(*_rgb(theme.label_color(lab)))
            a.GetProperty().SetSpecular(0.05)
            a.GetProperty().SetDiffuse(0.85)
            a.SetVisibility(visible is None or lab in visible)
            new |= old is None
            self.renderer.AddActor(a)
            self._actors[lab] = a
        if first and self._actors:
            self.reset_camera()
        elif new:
            self.renderer.ResetCamera()
            self.renderer.GetActiveCamera().Zoom(1.2)
        self.renderer.ResetCameraClippingRange()

    def set_visible_labels(self, visible: set[int]):
        for lab, a in self._actors.items():
            a.SetVisibility(lab in visible)

    def reset_camera(self):
        cam = self.renderer.GetActiveCamera()
        cam.SetFocalPoint(0, 0, 0)
        cam.SetPosition(0, -1, 0)   # anterior (-y in LPS) looking posterior
        cam.SetViewUp(0, 0, 1)
        self.renderer.ResetCamera()
        cam.Zoom(1.2)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        dpr = self._dpr()
        self._title.SetDisplayPosition(int(10 * dpr), int(self.height() * dpr - 24 * dpr))

    def mousePressEvent(self, ev):
        self.activated.emit(self)
        self._button = ev.button()
        self._last = ev.position()

    def mouseMoveEvent(self, ev):
        if self._button is None:
            return
        pos = ev.position()
        dx, dy = pos.x() - self._last.x(), pos.y() - self._last.y()
        self._last = pos
        cam = self.renderer.GetActiveCamera()
        if self._button == Qt.MouseButton.LeftButton:
            cam.Azimuth(-dx * 0.4)
            cam.Elevation(dy * 0.4)
            cam.OrthogonalizeViewUp()
        elif self._button == Qt.MouseButton.RightButton:
            cam.Zoom(1.0 - dy * 0.005)
        self.renderer.ResetCameraClippingRange()
        self.render()

    def mouseReleaseEvent(self, ev):
        self._button = None

    def mouseDoubleClickEvent(self, ev):
        self.reset_camera()
        self.render()

    def wheelEvent(self, ev):
        delta = ev.angleDelta().y()
        self.renderer.GetActiveCamera().Zoom(1.1 if delta > 0 else 1 / 1.1)
        self.renderer.ResetCameraClippingRange()
        self.render()


def build_surfaces(d: D.CaseData) -> dict[int, vtkPolyData]:
    """Smoothed prediction surfaces per label. Safe to call off the UI thread (no rendering)."""
    out = {}
    for lab in d.labels:
        poly = build_label_surface(d.prediction, lab, d.spacing, d.origin)
        if poly is not None:
            out[lab] = poly
    return out


def build_label_surface(labels: np.ndarray, lab: int, spacing, origin) -> vtkPolyData | None:
    """One label's surface, computed on the label's bounding box only (fast after an edit).
    None when the label has no voxels. Safe off the UI thread."""
    m = labels == lab
    if not m.any():
        return None
    lo, hi = [], []
    for a in range(3):
        idx = np.nonzero(m.any(axis=tuple(b for b in range(3) if b != a)))[0]
        lo.append(max(int(idx[0]) - 1, 0))
        hi.append(min(int(idx[-1]) + 2, m.shape[a]))
    crop = np.ascontiguousarray(m[lo[0]:hi[0], lo[1]:hi[1], lo[2]:hi[2]]).astype(np.uint8)
    sub_origin = tuple(o + i * s for o, i, s in zip(origin, (lo[2], lo[1], lo[0]), spacing,
                                                      strict=True))
    fe = vtkDiscreteFlyingEdges3D()
    fe.SetInputData(to_vtk(crop, spacing, sub_origin))
    fe.SetValue(0, 1)
    sm = vtkWindowedSincPolyDataFilter()
    sm.SetInputConnection(fe.GetOutputPort())
    sm.SetNumberOfIterations(30)
    sm.SetPassBand(0.02)
    sm.NonManifoldSmoothingOn()
    sm.NormalizeCoordinatesOn()
    nm = vtkPolyDataNormals()
    nm.SetInputConnection(sm.GetOutputPort())
    nm.SetFeatureAngle(80)
    nm.Update()
    poly = vtkPolyData()
    poly.DeepCopy(nm.GetOutput())
    return poly
