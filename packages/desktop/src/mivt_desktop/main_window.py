"""The workstation window: case queue | four views with overview rulers | inspector."""

from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QRunnable, QSettings, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenuBar,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mivt_core import labelops as L
from mivt_core.buildinfo import version_string
from mivt_core.metrics import label_diff
from mivt_core.profile import Profile, load_profile
from mivt_core.project import Project, ProjectError, default_author
from mivt_desktop import data as D
from mivt_desktop import editing, theme
from mivt_desktop.jobs import Job, VerifyService
from mivt_desktop.label_ui import LabelPanel, LabelRow, ToolRail
from mivt_desktop.objects_ui import ObjectEditor, ObjectsPanel
from mivt_desktop.panels import CaseQueue, Inspector
from mivt_desktop.remote_ui import Location, LocationDialog, ask_transfer
from mivt_desktop.review_ui import NoteDialog, ReviewPanel
from mivt_desktop.ruler import OverviewRuler
from mivt_desktop.viewers import (
    AXIS_NAMES,
    SliceView,
    SurfaceView,
    build_label_surface,
    build_surfaces,
    overlay_lut,
    to_vtk,
)

MODES = ("agreement", "outlines", "labels")
# CT display windows (width, level) in Hounsfield units, as on most CT consoles
WL_PRESETS = (("Lung", 1500.0, -600.0), ("Soft tissue", 400.0, 40.0), ("Bone", 1800.0, 400.0),
              ("Brain", 80.0, 40.0))
CACHE_SIZE = 4
AUTOSAVE_MS = 4000      # recovery file this long after the last edit
SURFACE_MS = 700        # 3D surfaces rebuild this long after the last edit


def overlay_images(d: D.CaseData) -> dict:
    """VTK images per overlay mode. The labels image shares the array's memory, so edits
    show without copying the volume."""
    return {m: to_vtk(v, d.spacing, d.origin, share=(m == "labels"))
            for m, v in d.overlays.items()}


@dataclass
class Loaded:
    data: D.CaseData
    image_vtk: object
    overlay_vtk: dict
    surfaces: dict


class _LoadSignals(QObject):
    done = Signal(str, object)
    failed = Signal(str, str)


class _LoadTask(QRunnable):
    def __init__(self, ref: D.CaseRef):
        super().__init__()
        self.ref = ref
        self.signals = _LoadSignals()

    def run(self):
        try:
            d = D.load_case(self.ref)
            loaded = Loaded(
                data=d,
                image_vtk=to_vtk(d.rgb if d.rgb is not None else d.image, d.spacing, d.origin),
                overlay_vtk=overlay_images(d),
                surfaces=build_surfaces(d) if d.dims == 3 else {},  # 2D: no 3D view
            )
        except Exception as exc:  # noqa: BLE001 - shown in the UI
            self._emit(self.signals.failed, f"{type(exc).__name__}: {exc}")
            return
        self._emit(self.signals.done, loaded)

    def _emit(self, signal, payload):
        try:
            signal.emit(self.ref.id, payload)
        except RuntimeError:  # the window closed while this case was preloading
            pass


class _PrelabelSignals(QObject):
    progress = Signal(str, int, int, float)   # case id, number, of, fraction
    saved = Signal(str, str)                  # case id, version note
    failed = Signal(str, str)                 # case id, message
    finished = Signal(bool)                   # cancelled


class _PrelabelTask(QRunnable):
    """Run a model on cases one after the other, each saved as a version. Works on its own
    Project instance, so the window's stays untouched until it reloads."""

    def __init__(self, folder: Path, model: str, cases: list[str], author: str):
        super().__init__()
        self.folder, self.model, self.cases, self.author = folder, model, cases, author
        self.signals = _PrelabelSignals()
        self.cancelled = False

    def run(self):
        try:
            proj = Project.open(self.folder)
            for i, cid in enumerate(self.cases, 1):
                if self.cancelled:
                    break
                try:
                    v = proj.prelabel(cid, self.model, self.author, progress=lambda f, m, c=cid,
                                      n=i: self.signals.progress.emit(c, n, len(self.cases), f))
                except (ProjectError, OSError, ValueError) as exc:
                    self.signals.failed.emit(cid, str(exc))
                    continue
                self.signals.saved.emit(cid, v.note)
            self.signals.finished.emit(self.cancelled)
        except RuntimeError:  # the window closed meanwhile
            pass


class _SurfaceTask(QRunnable):
    """Rebuild the 3D surfaces of edited labels off the UI thread."""

    def __init__(self, case_id: str, d: D.CaseData, labels: set[int]):
        super().__init__()
        self.case_id, self.d, self.labels = case_id, d, labels
        self.signals = _LoadSignals()

    def run(self):
        try:
            polys = {lab: build_label_surface(self.d.prediction, lab, self.d.spacing,
                                              self.d.origin) for lab in self.labels}
            self.signals.done.emit(self.case_id, polys)
        except RuntimeError:
            pass


class MainWindow(QMainWindow):
    caseShown = Signal(str)
    prelabelDone = Signal()

    def __init__(self, tokens: theme.Tokens = theme.GRAPHITE, location: Location | None = None):
        super().__init__()
        self.t = tokens
        self.setWindowTitle("mivt")
        self.resize(1440, 900)
        self.cases: list[D.CaseRef] = []
        self.dataset_root: Path | None = None
        self.project: Project | None = None
        self.author = str(QSettings("mivt", "mivt").value("review/author", "")) or default_author()
        self.profile_path: Path | None = None
        self.profile = Profile()
        self.index = -1
        self.cache: OrderedDict[str, Loaded] = OrderedDict()
        self.loading: set[str] = set()
        self.results: dict[str, dict] = {}
        self.current: Loaded | None = None
        self.position = (0.0, 0.0, 0.0)
        self.window_level: tuple[float, float] | None = None
        self._wl_kind: tuple | None = None      # (colour, dims) the window was set for
        self._ct = False                        # the current image is in Hounsfield units
        self._prelabel: _PrelabelTask | None = None   # pre-labels running in the background
        self.mode = "agreement"
        self.overlay_on = True
        self.opacity = 0.45
        self.visible: set[int] | None = None
        self.active_axis = 2
        self.finding_cursor = -1
        self.pool = QThreadPool.globalInstance()
        self.loc = location or Location.load()  # the smoke test passes Location(): local
        self._session_transfer = None  # "don't ask again until I quit", per server
        self.jobs = VerifyService(self, provider=self._make_provider(self.loc))
        self.jobs.started.connect(self._job_started)
        self.jobs.finished.connect(self._job_finished)
        self.jobs.failed.connect(self._job_failed)
        self.jobs.cancelled.connect(self._jobs_cancelled)
        self.jobs.idle.connect(self._jobs_idle)
        self._job_t0: dict[str, float] = {}
        # Label mode
        self.ui_mode = "review"               # label | review
        self.tool = "brush"
        self.brush = 9                        # diameter in pixels
        self.overwrite = False
        self.three_d = False                  # 3D ball brush, grow in 3D
        self.tolerance = 10                   # grow: % of the display window width
        self._range_set = False               # range limit initialised from the first case
        self._compare: dict | None = None     # version comparison on screen
        self.locked: set[int] = set()
        self.edit: editing.EditSession | None = None
        self._review_overlay = self.mode
        self._stroke_axis: int | None = None
        self._stroke_last: tuple[int, int, int] | None = None
        self._derived_stale = False           # agreement/outline overlays lag the edits
        self._recovery_asked: set[str] = set()
        self._autosave = QTimer(self)
        self._autosave.setSingleShot(True)
        self._autosave.setInterval(AUTOSAVE_MS)
        self._autosave.timeout.connect(self._write_recovery)
        self._surface_timer = QTimer(self)
        self._surface_timer.setSingleShot(True)
        self._surface_timer.setInterval(SURFACE_MS)
        self._surface_timer.timeout.connect(self._rebuild_surfaces)
        self.objects = ObjectEditor(self)
        self._build_ui()
        self._build_actions()
        self._set_enabled(False)

    # ============================================================== layout
    def _build_ui(self):
        root = QWidget()
        root.setObjectName("Root")
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._top_bar())
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 0)
        self.progress.setFixedHeight(2)
        self.progress.setVisible(False)
        outer.addWidget(self.progress)

        self.queue = CaseQueue(self.t)
        self.queue.caseActivated.connect(self.go_to)
        self.inspector = Inspector(self.t)
        self.inspector.findingActivated.connect(self._jump_to_finding)
        self.inspector.reportRequested.connect(self.open_report)
        self.inspector.labelSelected.connect(self._jump_to_label)
        self.inspector.visibilityChanged.connect(self._set_visible)
        self.review = ReviewPanel(self.t)
        self.review.actionRequested.connect(self.review_action)
        self.review.locationRequested.connect(self.set_position)
        self.review.compareRequested.connect(self.compare_versions)
        self.review.compareEnded.connect(self.end_compare)
        self.review.setVisible(False)
        right = QWidget()
        right.setObjectName("Panel")
        right.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(0)
        # Review mode shows the verification inspector, Label mode the labels and tool
        # options; REVIEW and HISTORY stay below in both.
        self.label_panel = LabelPanel(self.t)
        self.label_panel.activeChanged.connect(self._active_label_changed)
        self.label_panel.visibilityChanged.connect(self._set_visible)
        self.label_panel.locksChanged.connect(self._locks_changed)
        self.label_panel.addRequested.connect(self.add_label)
        self.label_panel.sizeChanged.connect(self._brush_size_changed)
        self.label_panel.overwriteChanged.connect(self._overwrite_changed)
        self.label_panel.size_slider.setValue(self.brush)
        self.label_panel.threeDChanged.connect(self._three_d_changed)
        self.label_panel.toleranceChanged.connect(self._tolerance_changed)
        self.label_panel.sampleRequested.connect(self.sample_range)
        self.label_panel.opRequested.connect(self.label_op)
        self.objects_panel = ObjectsPanel(self.t)
        self.objects_panel.selectRequested.connect(self.objects.select)
        self.objects_panel.tagChanged.connect(
            lambda scope, name, value: self.objects.set_tag(scope, name, value or None))
        self.objects.changed.connect(self._refresh_objects_panel)
        label_page = QWidget()
        lp = QVBoxLayout(label_page)
        lp.setContentsMargins(0, 0, 0, 0)
        lp.setSpacing(0)
        lp.addWidget(self.label_panel, 1)
        lp.addWidget(self.objects_panel)
        self.right_stack = QStackedWidget()
        self.right_stack.addWidget(self.inspector)
        self.right_stack.addWidget(label_page)
        # the stack may shrink (its tables scroll), so REVIEW, HISTORY and CHANGES keep room
        self.right_stack.setMinimumHeight(240)
        rv.addWidget(self.right_stack, 1)
        rv.addWidget(self.review)

        self.rail = ToolRail(self.t)
        self.rail.toolChosen.connect(self.set_tool)
        self.rail.interpolateRequested.connect(self.interpolate)
        self.rail.undoRequested.connect(self.undo)
        self.rail.redoRequested.connect(self.redo)
        self.rail.saveRequested.connect(self.save_edits)
        self.rail.setVisible(False)
        work = QWidget()
        wl = QHBoxLayout(work)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(0)
        wl.addWidget(self.rail)
        wl.addWidget(self._views(), 1)
        self.center = QStackedWidget()
        self.center.addWidget(self._empty_state())
        self.center.addWidget(work)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(1)
        split.setChildrenCollapsible(False)
        split.addWidget(self.queue)
        split.addWidget(self.center)
        split.addWidget(right)
        self.queue.setMinimumWidth(220)
        right.setMinimumWidth(320)
        split.setStretchFactor(1, 1)
        split.setSizes([250, 850, 350])
        outer.addWidget(split, 1)
        self.setCentralWidget(root)

        sb = self.statusBar()
        sb.setSizeGripEnabled(False)
        self.st_worker = QLabel("Idle")
        self.st_profile = QLabel("")
        self.st_profile.setFont(theme.mono_font(8.5))
        self.st_cursor = QLabel("")
        self.st_cursor.setFont(theme.mono_font(8.5))
        self.st_image = QLabel("")
        self.st_image.setToolTip("Where the image comes from. Patient identifiers are never "
                                 "shown.")
        self.st_author = QLabel("")
        self.st_author.setToolTip("Name recorded with your versions and review decisions. "
                                  "Change it in File > Your name.")
        self.st_author.setVisible(False)
        self.st_edit = QLabel("")
        self.st_edit.setObjectName("EditState")
        self.st_edit.setVisible(False)
        for w in (self.st_worker, self.st_profile, self.st_image, self.st_author):
            sb.addWidget(w)
        # permanent: temporary messages hide normal widgets, and unsaved edits must stay visible
        sb.addPermanentWidget(self.st_edit)
        sb.addPermanentWidget(self.st_cursor)
        sb.addPermanentWidget(QLabel("Research use only · not for diagnostic use"))

    def _top_bar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("TopBar")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        bar.setFixedHeight(40)
        h = QHBoxLayout(bar)
        h.setContentsMargins(12, 0, 12, 0)
        h.setSpacing(8)
        mark = QLabel("mivt")
        f = theme.ui_font()
        f.setWeight(f.Weight.Bold)
        mark.setFont(f)
        h.addWidget(mark)
        # Menus live inside the one top bar: no separate menu row.
        self.menu_bar = QMenuBar()
        self.menu_bar.setNativeMenuBar(False)
        h.addWidget(self.menu_bar, 0, Qt.AlignmentFlag.AlignVCenter)
        h.addSpacing(4)
        self.btn_prev = QToolButton()
        self.btn_next = QToolButton()
        for b, tip in ((self.btn_prev, "Previous case (K)"), (self.btn_next, "Next case (J)")):
            b.setToolTip(tip)
            b.setFixedWidth(30)
            h.addWidget(b)
        self.btn_prev.clicked.connect(lambda: self.step_case(-1))
        self.btn_next.clicked.connect(lambda: self.step_case(1))
        self.case_counter = QLabel("")
        self.case_counter.setFont(theme.mono_font(9))
        self.case_counter.setObjectName("Muted")
        h.addWidget(self.case_counter)
        self.case_title = QLabel("No dataset open")
        self.case_title.setObjectName("CaseTitle")
        h.addWidget(self.case_title)
        h.addStretch()

        self.mode_seg = QButtonGroup(self)
        self.mode_seg.setExclusive(True)
        mode_box = QHBoxLayout()
        mode_box.setSpacing(0)
        for i, (mode, text) in enumerate((("label", "Label"), ("review", "Review"))):
            b = QToolButton()
            b.setText(text)
            b.setCheckable(True)
            b.setObjectName("SegFirst" if i == 0 else "SegLast")
            b.clicked.connect(lambda _=False, m=mode: self.set_ui_mode(m))
            self.mode_seg.addButton(b, i)
            mode_box.addWidget(b)
        self.mode_seg.button(0).setToolTip("Label mode: paint and correct masks (L)")
        self.mode_seg.button(1).setToolTip("Review mode: verify, review and accept (L)")
        self.mode_seg.button(1).setChecked(True)
        h.addLayout(mode_box)
        h.addSpacing(12)

        self.seg = QButtonGroup(self)
        self.seg.setExclusive(True)
        seg_box = QHBoxLayout()
        seg_box.setSpacing(0)
        for i, (mode, text, key) in enumerate((("agreement", "Agreement", "1"),
                                               ("outlines", "Outlines", "2"),
                                               ("labels", "Labels", "3"))):
            b = QToolButton()
            b.setText(text)
            b.setCheckable(True)
            b.setToolTip(f"Overlay: {text.lower()} ({key})")
            b.setObjectName("SegFirst" if i == 0 else "SegLast" if i == 2 else "Seg")
            b.clicked.connect(lambda _=False, m=mode: self.set_mode(m))
            self.seg.addButton(b, i)
            seg_box.addWidget(b)
        self.seg.button(0).setChecked(True)
        self.seg_box = QWidget()  # hidden in Label mode, which always shows the labels
        self.seg_box.setLayout(seg_box)
        seg_box.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.seg_box)
        h.addSpacing(8)
        self.wl_label = QLabel("")
        self.wl_label.setFont(theme.mono_font(9))
        self.wl_label.setObjectName("Muted")
        self.wl_label.setToolTip("Window / level. Right-drag in a slice view to adjust, "
                                 "click for CT windows (Shift+W cycles them).")
        self.wl_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.wl_label.mousePressEvent = lambda e: self.wl_menu.popup(
            self.wl_label.mapToGlobal(self.wl_label.rect().bottomLeft()))
        h.addWidget(self.wl_label)
        h.addSpacing(8)
        self.btn_verify = QPushButton("Verify")
        self.btn_verify.setObjectName("Primary")
        self.btn_verify.setToolTip("Verify this case (V)")
        self.btn_verify.clicked.connect(self.verify_current)
        self.btn_all = QPushButton("Verify all")
        self.btn_all.setToolTip("Verify every case in the queue (Shift+V)")
        self.btn_all.clicked.connect(self.verify_all)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setToolTip("Stop running and queued jobs (Esc)")
        self.btn_cancel.clicked.connect(self.jobs.cancel)
        self.btn_cancel.setEnabled(False)
        for b in (self.btn_verify, self.btn_all, self.btn_cancel):
            h.addWidget(b)
        h.addSpacing(12)
        self.location = QPushButton()
        self.location.setObjectName("Location")
        self.location.setFixedHeight(22)
        self.location.clicked.connect(self.choose_location)
        h.addWidget(self.location, 0, Qt.AlignmentFlag.AlignVCenter)
        self._show_location()
        self._refresh_icons()
        return bar

    def _refresh_icons(self):
        self.btn_prev.setIcon(theme.icon("prev", self.t.text))
        self.btn_next.setIcon(theme.icon("next", self.t.text))

    def _empty_state(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.addStretch()
        title = QLabel("Open a dataset or project to start")
        f = theme.ui_font()
        f.setPointSizeF(13)
        f.setWeight(f.Weight.DemiBold)
        title.setFont(f)
        body = QLabel(
            "Choose a folder of cases (one subfolder per case, each holding an image as NIfTI\n"
            "or a DICOM series, plus prediction and reference masks), a DICOM series folder,\n"
            "or a project folder. A profile.toml next to the cases sets the verification rules.")
        body.setObjectName("Muted")
        row = QHBoxLayout()
        b_open = QPushButton("Open folder…")
        b_open.setObjectName("Primary")
        b_open.clicked.connect(self.open_dialog)
        b_demo = QPushButton("Create demo dataset…")
        b_demo.clicked.connect(self.create_demo)
        row.addWidget(b_open)
        row.addWidget(b_demo)
        row.addStretch()
        keys = QLabel("J / K  next / previous case     ↑ / ↓  slice     V  verify     "
                      "1 2 3  overlay mode     N  next finding")
        keys.setObjectName("Muted")
        keys.setFont(theme.mono_font(8.5))
        box = QVBoxLayout()
        box.setSpacing(10)
        for x in (title, body):
            box.addWidget(x)
        box.addLayout(row)
        box.addSpacing(16)
        box.addWidget(keys)
        hb = QHBoxLayout()
        hb.addStretch()
        hb.addLayout(box)
        hb.addStretch()
        v.addLayout(hb)
        v.addStretch()
        return w

    def _views(self) -> QWidget:
        w = QWidget()
        w.setObjectName("Grid")
        grid = QGridLayout(w)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(1)
        self.slice_views: dict[int, SliceView] = {}
        self.rulers: dict[int, OverviewRuler] = {}
        self._cells: dict[int, QWidget] = {}   # -1 is the 3D view
        for axis, (r, c) in ((2, (0, 0)), (0, (0, 1)), (1, (1, 0))):
            view = SliceView(axis)
            ruler = OverviewRuler(axis, self.t)
            ruler.sliceRequested.connect(self._slice_requested)
            view.picked.connect(self.set_position)
            view.hovered.connect(self._hover)
            view.sliceStep.connect(self.step_slice)
            view.windowLevelDrag.connect(self._wl_drag)
            view.activated.connect(lambda v: self._activate(v.axis))
            view.strokeStarted.connect(self._stroke_start)
            view.strokeMoved.connect(self._stroke_move)
            view.strokeEnded.connect(self._stroke_end)
            view.filled.connect(self._click_tool)
            view.objPressed.connect(self.objects.press)
            view.objDragged.connect(self.objects.move)
            view.objReleased.connect(self.objects.release)
            view.objFinished.connect(lambda _axis: self.objects.finish())
            view.hovered.connect(self.objects.hover)
            view.hit = self.objects.hit
            cell = QWidget()
            hl = QHBoxLayout(cell)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setSpacing(0)
            hl.addWidget(view, 1)
            hl.addWidget(ruler)
            grid.addWidget(cell, r, c)
            self.slice_views[axis], self.rulers[axis] = view, ruler
            self._cells[axis] = cell
        self.surface = SurfaceView()
        cell = QWidget()
        hl = QHBoxLayout(cell)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(0)
        hl.addWidget(self.surface, 1)
        pad = OverviewRuler(-1, self.t)  # empty strip: keeps the right edge of the grid even
        pad.setToolTip("")
        pad.setCursor(Qt.CursorShape.ArrowCursor)
        hl.addWidget(pad)
        grid.addWidget(cell, 1, 1)
        self._cells[-1] = cell
        return w

    def _set_layout(self, dims: int):
        """Four views for a volume; one large view for a 2D image (hidden cells take no
        space in the grid)."""
        for key, cell in self._cells.items():
            cell.setVisible(dims == 3 or key == 2)
        self.rulers[2].setVisible(dims == 3)  # one slice: nothing to overview
        if dims == 2:
            self.active_axis = 2

    # ============================================================== actions & shortcuts
    def _build_actions(self):
        mb = self.menu_bar

        def act(menu, text, slot, keys=(), checkable=False):
            a = QAction(text, self)
            a.setShortcuts([QKeySequence(k) for k in keys])
            a.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
            a.setCheckable(checkable)
            a.triggered.connect(slot)
            menu.addAction(a)
            self.addAction(a)
            return a

        m = mb.addMenu("&File")
        act(m, "Open folder…", self.open_dialog, ["Ctrl+O"])
        act(m, "Create demo dataset…", self.create_demo)
        m.addSeparator()
        self.act_new_project = act(m, "New project from this dataset…", self.new_project,
                                   ["Ctrl+Shift+N"])
        self.act_reload = act(m, "Reload project", self.reload_project, ["F5"])
        act(m, "Your name…", self.set_author)
        m.addSeparator()
        self.act_add_version = act(m, "Add version from file…", self.add_version_from_file)
        self.act_export_seg = act(m, "Export mask as DICOM SEG…", self.export_seg,
                                  ["Ctrl+Shift+E"])
        m.addSeparator()
        act(m, "Quit", self.close, ["Ctrl+Q"])

        m = mb.addMenu("&Case")
        act(m, "Next case", lambda: self.step_case(1), ["J", "PgDown"])
        act(m, "Previous case", lambda: self.step_case(-1), ["K", "PgUp"])
        m.addSeparator()
        act(m, "Next slice", lambda: self.step_slice(self.active_axis, 1), ["Up"])
        act(m, "Previous slice", lambda: self.step_slice(self.active_axis, -1), ["Down"])
        act(m, "Forward 5 slices", lambda: self.step_slice(self.active_axis, 5), ["Shift+Up"])
        act(m, "Back 5 slices", lambda: self.step_slice(self.active_axis, -5), ["Shift+Down"])
        m.addSeparator()
        act(m, "Next finding", lambda: self.step_finding(1), ["N"])
        act(m, "Previous finding", lambda: self.step_finding(-1), ["Shift+N"])
        m.addSeparator()
        act(m, "Choose series…", self.choose_series)

        def keys_only(keys, slot):  # bound keys whose meaning depends on the mode
            a = QAction(self)
            a.setShortcuts([QKeySequence(k) for k in keys])
            a.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
            a.triggered.connect(slot)
            self.addAction(a)
            return a

        for n in range(1, 10):
            keys_only([str(n)], lambda _=False, k=n: self._digit(k))
        keys_only(["]"], lambda: self._bracket(1))
        keys_only(["["], lambda: self._bracket(-1))

        m = mb.addMenu("&View")
        group = QActionGroup(self)
        self.mode_actions = {}
        for mode, key in zip(MODES, "123", strict=True):
            # The key shows in the menu; the digit itself is dispatched by `_digit`.
            a = act(m, f"{mode.capitalize()} overlay\t{key}",
                    lambda _=False, md=mode: self.set_mode(md), checkable=True)
            group.addAction(a)
            self.mode_actions[mode] = a
        self.mode_actions["agreement"].setChecked(True)
        act(m, "Show overlay", self.toggle_overlay, ["O"])
        act(m, "More opaque overlay\t]", lambda: self.nudge_opacity(0.1))
        act(m, "Less opaque overlay\t[", lambda: self.nudge_opacity(-0.1))
        m.addSeparator()
        self.act_cross = act(m, "Crosshair", self.toggle_crosshair, ["C"], checkable=True)
        self.act_cross.setChecked(True)
        act(m, "Reset views", self.reset_views, ["R"])
        act(m, "Reset window/level", self.reset_wl, ["W"])
        self.wl_menu = m.addMenu("CT window")
        self.wl_actions = []
        for name, ww, wl in WL_PRESETS:
            a = act(self.wl_menu, f"{name}  (W {ww:.0f}  L {wl:.0f})",
                    lambda _=False, n=name: self.set_wl_preset(n))
            self.wl_actions.append(a)
        self.wl_menu.addSeparator()
        act(self.wl_menu, "Next CT window", self.next_wl_preset, ["Shift+W"])
        act(self.wl_menu, "Full range", self.reset_wl)
        m.addSeparator()
        act(m, "Light theme", self.toggle_theme, ["T"])

        m = mb.addMenu("&Label")
        self.act_label_mode = act(m, "Label mode", self.toggle_ui_mode, ["L"], checkable=True)
        m.addSeparator()
        self.label_actions = [
            act(m, "Undo", self.undo, ["Ctrl+Z"]),
            act(m, "Redo", self.redo, ["Ctrl+Y", "Ctrl+Shift+Z"]),
            act(m, "Save as new version", self.save_edits, ["Ctrl+S"]),
        ]
        m.addSeparator()
        for name, text, key in (("pointer", "Pointer", "A"), ("brush", "Brush", "B"),
                                ("eraser", "Eraser", "E"), ("fill", "Fill", "F"),
                                ("grow", "Grow region", "G"), ("box", "Box", "X"),
                                ("point", "Point", "."), ("polygon", "Polygon", "P"),
                                ("polyline", "Polyline", "Shift+P")):
            self.label_actions.append(
                act(m, text, lambda _=False, n=name: self.set_tool(n), [key]))
        self.label_actions += [
            act(m, "Delete selected object", self._delete_key, ["Del"]),
        ]
        # Enter and Backspace act on the drawing in progress; window shortcuts, enabled only
        # while they mean something, so dialogs and text fields keep their own keys.
        self.act_finish = keys_only(["Return", "Enter"], self.objects.finish)
        self.act_backspace = keys_only(["Backspace"], self.objects.backspace)
        for a in (self.act_finish, self.act_backspace):
            a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            a.setEnabled(False)
        self.label_actions += [
            act(m, "Larger brush\t]", lambda: self._bracket(1)),
            act(m, "Smaller brush\t[", lambda: self._bracket(-1)),
            act(m, "Paint over other labels", self._toggle_overwrite, ["Shift+O"]),
            act(m, "3D brush / grow in 3D", self._toggle_three_d, ["D"]),
            act(m, "Only intensities in range", self._toggle_range, ["Shift+I"]),
            act(m, "Sample range at crosshair", self.sample_range),
        ]
        m.addSeparator()
        self.label_actions += [
            act(m, "Fill between slices", self.interpolate, ["I"]),
            act(m, "Keep largest piece of active label",
                lambda: self._active_op("keep_largest")),
            act(m, "Remove small pieces of active label…",
                lambda: self._active_op("remove_small")),
            act(m, "Fill holes of active label", lambda: self._active_op("fill_holes"),
                ["Shift+H"]),
            act(m, "Merge active label into…", lambda: self._active_op("merge")),
            act(m, "Clear active label in this case", lambda: self._active_op("clear")),
        ]
        m.addSeparator()
        self.label_actions += [
            act(m, "Find label", self.label_panel.focus_search, ["/"]),
            act(m, "Add label…", self.add_label),
        ]
        m.addSeparator()
        self.label_actions.append(act(m, "Pre-label with model…", self.prelabel_dialog))

        m = mb.addMenu("&Verify")
        act(m, "Verify case", self.verify_current, ["V"])
        act(m, "Verify all cases", self.verify_all, ["Shift+V"])
        act(m, "Cancel\tEsc", self.jobs.cancel)
        keys_only(["Esc"], self._escape)
        act(m, "Processing location…", self.choose_location)
        m.addSeparator()
        act(m, "Open report", self.open_report, ["Ctrl+R"])
        act(m, "Export report…", self.export_report, ["Ctrl+E"])
        act(m, "Export result JSON…", self.export_json)

        m = mb.addMenu("&Review")
        self.review_actions = [
            act(m, "Submit for review", lambda: self.review_action("submit"),
                ["Ctrl+Return", "Ctrl+Enter"]),
            act(m, "Accept", lambda: self.review_action("accept"), ["Ctrl+Shift+A"]),
            act(m, "Needs fix…", lambda: self.review_action("needs_fix"), ["Ctrl+Shift+F"]),
            act(m, "Comment…", lambda: self.review_action("comment"), ["Ctrl+M"]),
            act(m, "Reopen…", lambda: self.review_action("reopen")),
        ]
        m.addSeparator()
        self.review_actions += [
            act(m, "Compare with previous version", self.compare_previous),
            act(m, "Next case to review", self.next_to_review, ["Ctrl+J"]),
            act(m, "Export review CSV…", self.export_csv),
            act(m, "Export project as DICOM…", self.export_dicom),
        ]

        m = mb.addMenu("&Help")
        act(m, "Keyboard shortcuts", self.show_shortcuts, ["F1"])
        act(m, "About mivt", self.show_about)

    def _set_enabled(self, on: bool):
        for w in (self.btn_prev, self.btn_next, self.btn_verify, self.btn_all):
            w.setEnabled(on)
        for b in self.seg.buttons():
            b.setEnabled(on)
        for a in getattr(self, "review_actions", []):
            a.setEnabled(on and self.project is not None)
        labeling = on and self.project is not None
        self.mode_seg.button(0).setEnabled(labeling)
        self.mode_seg.button(0).setToolTip(
            "Label mode: paint and correct masks (L)" if labeling else
            "Labeling saves versions in a project: File > New project from this dataset")
        if hasattr(self, "act_label_mode"):
            self.act_label_mode.setEnabled(labeling)
            for a in self.label_actions:
                a.setEnabled(labeling)
        if hasattr(self, "act_new_project"):
            self.act_new_project.setEnabled(on and self.project is None)
            self.act_reload.setEnabled(self.project is not None)
            self.act_add_version.setEnabled(on and self.project is not None)
            self.act_export_seg.setEnabled(on)

    # ============================================================== dataset
    def open_dialog(self):
        folder = QFileDialog.getExistingDirectory(self, "Open dataset folder")
        if folder:
            self.open_folder(folder)

    def create_demo(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose an empty folder for demo data")
        if not folder:
            return
        from mivt_core.phantoms import demo_dataset

        self.statusBar().showMessage("Writing 10 synthetic cases…")
        QApplication.processEvents()
        demo_dataset(Path(folder) / "mivt-demo", n_cases=10)
        self.open_folder(Path(folder) / "mivt-demo")

    def open_folder(self, folder: str | Path):
        if not self._confirm_leave():
            return
        self.end_compare()
        if Project.is_project(folder):
            self.open_project(folder)
            return
        cases, profile = D.discover(folder, need_prediction=False)
        if not cases:
            QMessageBox.warning(self, "No cases found",
                                "No case was found: a case needs an image (NIfTI or a DICOM "
                                f"series) or a prediction NIfTI.\n\n{folder}")
            return
        self.project = None
        self.dataset_root = Path(folder)
        self.edit = None
        if self.ui_mode == "label":
            self.set_ui_mode("review")
        self._open_cases(cases, profile, Path(folder).name)

    def open_project(self, folder: str | Path):
        try:
            proj = Project.open(folder)
        except (ProjectError, OSError, ValueError) as exc:
            QMessageBox.warning(self, "Cannot open project", str(exc))
            return
        if not proj.cases:
            QMessageBox.warning(self, "No cases found",
                                f"The project's data folder has no cases:\n{proj.data_dir}")
            return
        self.project = proj
        self.dataset_root = proj.data_dir
        self.edit = None
        self._recovery_asked.clear()
        self._open_cases([proj.display_ref(c.id) for c in proj.cases], proj.profile_path,
                         proj.config.name)
        if proj.warnings:
            self.statusBar().showMessage("Project: " + "; ".join(proj.warnings), 10000)

    def _open_cases(self, cases: list[D.CaseRef], profile: Path | None, title: str):
        self.jobs.cancel()
        self.cases, self.profile_path = cases, profile
        try:
            self.profile = load_profile(profile) if profile else Profile()
            pname = (f"profile {self.profile.name} · {self.profile.sha256()[:8]}" if profile
                     else "no profile (metrics only, no thresholds)")
        except Exception as exc:  # noqa: BLE001
            self.profile, pname = Profile(), f"profile error: {exc}"
        self.st_profile.setText(pname)
        self.cache.clear()
        self.results.clear()
        self.queue.set_cases([c.id for c in cases])
        self.setWindowTitle(f"mivt · {title}")
        self.center.setCurrentIndex(1)
        self._set_enabled(True)
        self.review.setVisible(self.project is not None)
        self.st_author.setVisible(self.project is not None)
        self.st_author.setText(f"as {self.author}")
        self.index = -1
        self.current = None
        self._refresh_review()
        self.go_to(0)

    # ============================================================== projects & review
    def new_project(self):
        if self.dataset_root is None or self.project is not None:
            return
        folder = QFileDialog.getExistingDirectory(
            self, "Choose an empty folder for the project (not inside the data folder)")
        if not folder:
            return
        has_pred = any(c.prediction is not None for c in self.cases)
        use_pred = has_pred and QMessageBox.question(
            self, "Start from the predictions?",
            "Make each case's prediction its first version (v0001)?\n\n"
            "Yes: annotators correct the predictions.\nNo: cases start unlabeled.",
        ) == QMessageBox.StandardButton.Yes
        try:
            proj = Project.create(folder, self.dataset_root, profile=self.profile_path)
            if use_pred:
                proj.import_predictions(self.author)
        except (ProjectError, OSError) as exc:
            QMessageBox.warning(self, "Cannot create project", str(exc))
            return
        self.open_project(proj.folder)

    def reload_project(self):
        if self.project is None or not self._confirm_leave():
            return
        self.end_compare()
        before = {c.id: c.prediction for c in self.cases}
        current_id = self.cases[self.index].id if 0 <= self.index < len(self.cases) else None
        self.project.reload()
        self.cases = [self.project.display_ref(c.id) for c in self.project.cases]
        changed = {c.id for c in self.cases if before.get(c.id) != c.prediction}
        for cid in changed:  # a new version: what was loaded and verified is stale
            self.cache.pop(cid, None)
            self.results.pop(cid, None)
        self.queue.set_cases([c.id for c in self.cases])
        for row, c in enumerate(self.cases):
            res = self.results.get(c.id)
            if res:
                dices = [lr["comparison"]["dice"] for lr in res["labels"]
                         if lr.get("comparison")]
                self.queue.set_state(row, res["verdict"], min(dices) if dices else None)
        ids = [c.id for c in self.cases]
        self.index = ids.index(current_id) if current_id in ids else 0
        if current_id in changed or current_id not in ids:
            self.current = None
            self.edit = None
            target, self.index = self.index, -1
            self.go_to(target)
        else:
            self.queue.set_current(self.index)
            self._refresh_label_panel()  # the schema may have changed on disk
        self._refresh_review()
        self.statusBar().showMessage(f"Project reloaded · {len(changed)} case(s) changed.", 4000)

    def set_author(self):
        name, ok = QInputDialog.getText(self, "Your name",
                                        "Name recorded with your versions and decisions:",
                                        text=self.author)
        if ok and name.strip():
            self.author = name.strip()
            QSettings("mivt", "mivt").setValue("review/author", self.author)
            self.st_author.setText(f"as {self.author}")

    def _project_case(self):
        if self.project is None or not 0 <= self.index < len(self.cases):
            return None
        return self.project.case(self.cases[self.index].id)

    def _refresh_review(self):
        if self.project is None:
            self.queue.set_review(None)
            return
        self.queue.set_review([c.state for c in self.project.cases])
        c = self._project_case()
        if c is not None:
            self.review.show_case(c)

    _PROMPTS = {
        "submit": ("Submit", "Optional note for the reviewer.", False),
        "accept": ("Accept", "Optional note.", False),
        "needs_fix": ("Needs fix", "What needs fixing? The annotator sees this note.", True),
        "reopen": ("Reopen", "Why is this accepted case reopened?", True),
        "comment": ("Comment", "Comment on this case.", True),
    }

    def review_action(self, kind: str):
        c = self._project_case()
        if c is None:
            return
        if kind == "submit" and not self._confirm_leave("Save your edits before submitting?"):
            return
        c = self._project_case()
        title, prompt, required = self._PROMPTS[kind]
        pos = self.position if self.current is not None else None
        dlg = NoteDialog(title, f"{c.id} · {prompt}", required, pos, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        text, loc = dlg.values()
        p = self.project
        try:
            if kind == "submit":
                p.submit(c.id, self.author, text)
            elif kind == "accept":
                p.accept(c.id, self.author, text, loc)
            elif kind == "needs_fix":
                p.needs_fix(c.id, self.author, text, loc)
            elif kind == "reopen":
                p.reopen(c.id, self.author, text)
            else:
                p.comment(c.id, self.author, text, loc)
        except (ProjectError, OSError) as exc:
            QMessageBox.warning(self, title, str(exc))
            return
        self._refresh_review()
        self.statusBar().showMessage(f"{c.id}: {c.state.replace('_', ' ')}", 4000)

    def add_version_from_file(self):
        """A mask made elsewhere (NIfTI; DICOM SEG or RTSTRUCT for a DICOM case) as the next
        version. RTSTRUCT structures become labels by name, new names join the schema."""
        c = self._project_case()
        if c is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, f"Add a version to {c.id}", str(c.ref.folder),
            "Masks (*.nii.gz *.nii *.dcm *.png *.tif *.tiff *.bmp);;NIfTI (*.nii.gz *.nii);;"
            "DICOM SEG or RTSTRUCT (*.dcm);;2D masks (*.png *.tif *.tiff *.bmp)")
        if not path:
            return
        tool = "external"
        if path.lower().endswith(".dcm"):
            from mivt_core.dicom import file_modality

            tool = "dicom-rtstruct" if file_modality(path) == "RTSTRUCT" else "dicom-seg"
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            v = self.project.save_version(c.id, path, self.author, tool)
        except (ProjectError, OSError, ValueError) as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Cannot add the version", str(exc))
            return
        QApplication.restoreOverrideCursor()
        self.reload_project()
        self._refresh_label_panel()  # an RTSTRUCT may have added labels
        self.statusBar().showMessage(f"{c.id}: saved {v.id}" + (f" · {v.note}" if v.note else ""),
                                     8000)

    def export_seg(self):
        """The mask on screen (a project's latest version, or the prediction) as DICOM SEG."""
        if self.current is None:
            return
        ref = self.cases[self.index]
        if ref.image is None or not Path(ref.image).is_dir():
            QMessageBox.information(self, "Export DICOM SEG",
                                    "DICOM SEG needs the case image to be a DICOM series.")
            return
        if ref.prediction is None:
            self.statusBar().showMessage("This case has no mask to export yet.", 4000)
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export mask as DICOM SEG",
                                              f"{ref.id}-seg.dcm", "DICOM SEG (*.dcm)")
        if not path:
            return
        from mivt_core.dicom import SegLabel, write_seg

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if self.project is not None and self.project.case(ref.id).versions:
                self.project.export_seg(ref.id, path, creator=self.author)
            else:
                labels = [SegLabel(lab, self.label_name(lab))
                          for lab in self.current.data.labels]
                write_seg(ref.prediction, ref.image, path, labels, creator=self.author,
                          series_uid=ref.image_series)
        except (ProjectError, OSError, ValueError) as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Export DICOM SEG", str(exc))
            return
        QApplication.restoreOverrideCursor()
        self.statusBar().showMessage(f"DICOM SEG saved: {path}", 6000)

    def next_to_review(self):
        if self.project is None:
            return
        n = len(self.project.cases)
        for k in range(1, n + 1):
            j = (self.index + k) % n
            if self.project.cases[j].state == "submitted":
                self.go_to(j)
                return
        self.statusBar().showMessage("No submitted case waits for review.", 4000)

    def export_csv(self):
        if self.project is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export review CSV",
                                              f"{self.project.config.name}-review.csv",
                                              "CSV (*.csv)")
        if path:
            self.project.export_csv(path)
            self.statusBar().showMessage(f"CSV saved: {path}", 6000)

    def export_dicom(self, out: str | None = None, pseudonymise: bool = True,
                     accepted_only: bool = False) -> dict | None:
        """Series and latest masks of the project's DICOM cases (asks unless `out` is
        given)."""
        from mivt_desktop.dicom_ui import ExportDicomDialog

        if self.project is None:
            return None
        if out is None:
            n = sum(1 for c in self.project.cases if c.versions and c.ref.image is not None
                    and c.ref.image.is_dir())
            start = str(self.project.folder.parent / f"{self.project.config.name}-dicom")
            dlg = ExportDicomDialog(n, start, self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return None
            out = dlg.folder.text().strip()
            pseudonymise, accepted_only = dlg.pseudo.isChecked(), dlg.accepted_only.isChecked()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            s = self.project.export_dicom(out, pseudonymise=pseudonymise,
                                          accepted_only=accepted_only, creator=self.author)
        except (ProjectError, OSError, ValueError) as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Export project as DICOM", str(exc))
            return None
        QApplication.restoreOverrideCursor()
        msg = f"{s['cases']} case(s) exported" + (" (pseudonymised)" if pseudonymise else "")
        if s["burned_in"] or s["skipped"]:
            lines = [msg + "."]
            if s["burned_in"]:
                lines.append("These cases declare text burned into the images, which was not "
                             "removed: " + ", ".join(s["burned_in"]))
            lines += s["skipped"]
            self._inform("Export project as DICOM", "\n\n".join(lines))
        self.statusBar().showMessage(msg, 6000)
        return s

    # ============================================================== label mode
    def toggle_ui_mode(self):
        self.set_ui_mode("review" if self.ui_mode == "label" else "label")

    def set_ui_mode(self, mode: str):
        if mode == "label" and self.project is None:
            self.statusBar().showMessage(
                "Labeling saves versions in a project: File > New project from this dataset.",
                6000)
            mode = "review"
        changed = mode != self.ui_mode
        self.ui_mode = mode
        label = mode == "label"
        self.mode_seg.button(0 if label else 1).setChecked(True)
        self.act_label_mode.setChecked(label)
        if not changed:
            return
        self.rail.setVisible(label)
        self.right_stack.setCurrentIndex(1 if label else 0)
        self.seg_box.setVisible(not label)
        if label:
            self.end_compare()
            self._review_overlay = self.mode
            self.set_mode("labels")
            self._start_session()
        else:
            self._refresh_derived()
            self.set_mode(self._review_overlay)
            self._refresh_inspector()
        self._apply_tool()
        self._show_edit_state()
        self.objects.reset()

    def _base_of(self, case_id: str) -> str:
        c = self.project.case(case_id)
        if c.latest is not None:
            return c.latest.id
        return "prediction" if c.ref.prediction is not None else "empty"

    def _start_session(self):
        """Edits apply to the case on screen; one session per case visit."""
        if self.current is None or self.project is None:
            return
        d = self.current.data
        if self.edit is None or self.edit.d is not d:
            cid = d.ref.id
            self.edit = editing.EditSession(d, self.current.overlay_vtk["labels"],
                                            self._base_of(cid), self.project.recovery_path(cid))
        self._init_range()
        self._refresh_label_panel()
        # what Label mode shows is the panel's eye column, which lists every schema label
        self.visible = None if not self.label_panel.hidden else self.label_panel.visible()
        self._refresh_overlay()
        self._apply_tool()
        self._show_edit_state()
        self._render_all()

    def _label_rows(self) -> list[LabelRow]:
        cfg = self.project.config.labels if self.project is not None else {}
        rows = [LabelRow(v, lab.name, lab.group, theme.label_color(v)) for v, lab in cfg.items()]
        present = set(self.edit.counts) if self.edit is not None else (
            set(self.current.data.labels) if self.current is not None else set())
        rows += [LabelRow(v, self.label_name(v), "not in schema", theme.label_color(v))
                 for v in sorted(present - set(cfg)) if v <= 199]
        return rows

    def _volumes(self) -> dict[int, float]:
        if self.edit is None:
            return {}
        k = self.edit.d.per_voxel
        return {v: n * k for v, n in self.edit.counts.items()}

    def _refresh_label_panel(self):
        unit = self.current.data.info.size_unit if self.current is not None else "mL"
        self.label_panel.set_labels(self._label_rows(), self._volumes(),
                                    can_add=self.project is not None, unit=unit)
        self.label_panel.set_tool(self.tool)
        self._update_size_text()

    def _apply_tool(self):
        """Tool and brush ring in every slice view; the ring takes the active label's colour."""
        tool = self.tool if self.ui_mode == "label" else "pointer"
        active = self.label_panel.active
        color = theme.label_color(active) if active else self.t.text
        if tool == "eraser":
            color = self.t.text
        for axis, view in self.slice_views.items():
            ring = 0.0
            if tool in ("brush", "eraser") and self.current is not None:
                fine = min(s for i, s in enumerate(self.current.data.spacing) if i != axis)
                ring = self.brush / 2 * fine
            view.set_tool(tool, ring, color)
        self.rail.set_tool(self.tool)

    def set_tool(self, tool: str):
        if self.ui_mode != "label":
            self.set_ui_mode("label")
            if self.ui_mode != "label":
                return
        self.tool = tool
        self.label_panel.set_tool(tool)
        self._apply_tool()
        if self.objects.draft is not None:
            self.objects.draft = None
            self.objects.redraw()
        self._sync_object_keys()

    def _digit(self, n: int):
        if self.ui_mode == "label":
            if self.label_panel.pick_key(n) and self.tool == "pointer" and self.objects.selected:
                self.objects.relabel(self.label_panel.active)
        elif n <= len(MODES):
            self.set_mode(MODES[n - 1])

    def _bracket(self, step: int):
        if self.ui_mode == "label" and self.tool == "grow":
            self.label_panel.tol_slider.setValue(int(np.clip(self.tolerance + step, 1, 50)))
        elif self.ui_mode == "label":
            k = max(1, round(self.brush * 0.15))  # finer steps for small brushes
            self.label_panel.size_slider.setValue(int(np.clip(self.brush + step * k, 1, 99)))
        else:
            self.nudge_opacity(0.1 * step)

    def _brush_size_changed(self, v: int):
        self.brush = int(v)
        self._update_size_text()
        self._apply_tool()
        self._render_all()

    def _update_size_text(self):
        self.label_panel.set_tolerance_text(f"{self.tolerance}% · ± {self._tolerance_value():.0f}")
        if self.current is None:
            self.label_panel.set_size_text(f"{self.brush} px")
            return
        d = self.current.data
        if not d.info.spacing_known:
            self.label_panel.set_size_text(f"{self.brush} px")
            return
        sp = d.spacing
        self.label_panel.set_size_text(f"{self.brush} px · {self.brush * min(sp[0], sp[1]):.1f} mm")

    def _overwrite_changed(self, on: bool):
        self.overwrite = bool(on)

    def _three_d_changed(self, on: bool):
        self.three_d = bool(on)

    def _in_3d(self) -> bool:
        """3D brush and grow: only for volumes."""
        return self.three_d and self.current is not None and self.current.data.dims == 3

    def _toggle_three_d(self):
        if self.current is not None and self.current.data.dims == 2:
            self.statusBar().showMessage("A 2D image has one slice: tools work in it.", 3000)
            return
        self.label_panel.three_d.setChecked(not self.label_panel.three_d.isChecked())
        self.statusBar().showMessage(
            ("3D on: the brush paints a ball across slices, grow fills in 3D." if self.three_d
             else "3D off: tools work in the slice you click."), 3000)

    def _toggle_range(self):
        on = not self.label_panel.range_on.isChecked()
        self.label_panel.range_on.setChecked(on)
        w = self.label_panel.window()
        self.statusBar().showMessage(
            f"Painting limited to intensities {w[0]:.0f} to {w[1]:.0f}." if on and w
            else "Intensity range off.", 3000)

    def _tolerance_changed(self, v: int):
        self.tolerance = int(v)
        self._update_size_text()

    def _tolerance_value(self) -> float:
        """Grow tolerance in image intensity units: a share of the display window width."""
        width = self.window_level[0] if self.window_level else 100.0
        return self.tolerance / 100 * width

    def _init_range(self):
        """The intensity range starts as the display window of the first case labelled."""
        if self._range_set or self.current is None or self.window_level is None:
            return
        w, c = self.window_level
        self.label_panel.set_range(c - w / 4, c + w / 4)
        self._range_set = True

    def sample_range(self):
        """Range from the voxels around the crosshair: their mean ± 2.5 standard deviations
        (at least 2% of the display window either side), and range limiting on."""
        if self.current is None:
            return
        if self.ui_mode != "label":
            self.set_ui_mode("label")
            if self.ui_mode != "label":
                return
        d = self.current.data
        z, y, x = self._zyx(self.position)
        block = d.image[max(z - 1, 0):z + 2, max(y - 2, 0):y + 3, max(x - 2, 0):x + 3]
        m, sd = float(block.mean()), float(block.std())
        half = max(2.5 * sd, 0.02 * (self.window_level[0] if self.window_level else 100.0))
        self.label_panel.set_range(m - half, m + half)
        self.label_panel.range_on.setChecked(True)
        self.statusBar().showMessage(
            f"Range {m - half:.0f} to {m + half:.0f}, sampled at the crosshair. Brush, eraser "
            "and fill now change only voxels in it (Shift+I turns it off).", 6000)

    def _toggle_overwrite(self):
        self.label_panel.overwrite.setChecked(not self.label_panel.overwrite.isChecked())

    def _active_label_changed(self, _value: int):
        self._apply_tool()

    def _locks_changed(self, locked: set[int]):
        self.locked = set(locked)

    def add_label(self):
        if self.project is None:
            return
        name, ok = QInputDialog.getText(self, "Add label", "Name of the new label:")
        if not ok or not name.strip():
            return
        # never reuse a value already painted in this case but missing from the schema
        used = set(self.project.config.labels) | {r.value for r in self.label_panel.rows}
        try:
            value = self.project.add_label(name, value=max(used, default=0) + 1)
        except (ProjectError, OSError) as exc:
            QMessageBox.warning(self, "Add label", str(exc))
            return
        self._refresh_label_panel()
        self.label_panel.set_active(value)
        self.statusBar().showMessage(f"Label {name.strip()} added as value {value}.", 4000)

    # --- painting -----------------------------------------------------------------------------
    def _zyx(self, p_mm) -> tuple[int, int, int]:
        x, y, z = self.current.data.to_index(p_mm)
        return z, y, x

    def _can_edit(self) -> bool:
        if self.ui_mode != "label" or self.edit is None or self.current is None:
            return False
        active = self.label_panel.active
        if active is None:
            self.statusBar().showMessage("Add a label first (Label > Add label).", 4000)
            return False
        if active in self.locked:
            self.statusBar().showMessage(
                f"{self.label_name(active)} is locked. Unlock it to paint.", 4000)
            return False
        return True

    def _paint(self, axis: int, pts) -> None:
        d = self.current.data
        c = L.stroke(d.prediction, pts, axis, self.brush, d.spacing, self.label_panel.active,
                     erase=self.tool == "eraser", overwrite=self.overwrite, locked=self.locked,
                     ball=self._in_3d(), image=d.image, window=self.label_panel.window())
        self.edit.stroke_part(c)
        if c is not None:
            self._render_slices()

    def _stroke_start(self, axis: int, p_mm):
        self._stroke_axis = None
        if not self._can_edit():
            return
        self._stroke_axis = axis
        self._stroke_last = self._zyx(p_mm)
        self._paint(axis, [self._stroke_last])

    def _stroke_move(self, axis: int, p_mm):
        if self._stroke_axis != axis:
            return
        pt = self._zyx(p_mm)
        if pt != self._stroke_last:
            self._paint(axis, [self._stroke_last, pt])
            self._stroke_last = pt

    def _stroke_end(self, axis: int):
        if self._stroke_axis != axis or self.edit is None:
            return
        self._stroke_axis = None
        self._after_edit(self.edit.end_stroke())

    def _click_tool(self, axis: int, p_mm):
        if self.tool == "grow":
            self._grow(axis, p_mm)
        else:
            self._fill(axis, p_mm)

    def _fill(self, axis: int, p_mm):
        if not self._can_edit():
            return
        d = self.current.data
        c = self.edit.single(L.fill(d.prediction, self._zyx(p_mm), axis, self.label_panel.active,
                                    overwrite=self.overwrite, locked=self.locked,
                                    image=d.image, window=self.label_panel.window()))
        if c is None:
            self.statusBar().showMessage(
                "Nothing to fill here: click inside an outline, on background "
                "(or turn on paint over)"
                + (", within the intensity range." if self.label_panel.window() else "."), 5000)
            return
        self._render_slices()
        self._after_edit(c)

    def _grow(self, axis: int, p_mm):
        if not self._can_edit():
            return
        d = self.current.data
        tol = self._tolerance_value()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            c = L.grow(d.prediction, d.image, self._zyx(p_mm), self.label_panel.active, tol,
                       plane_axis=None if self._in_3d() else axis, overwrite=self.overwrite,
                       locked=self.locked, max_voxels=d.prediction.size // 2)
        finally:
            QApplication.restoreOverrideCursor()
        c = self.edit.single(c)
        if c is None:
            self.statusBar().showMessage(
                "Nothing grown: the region would cover more than half the image, or the "
                "clicked voxel already holds a label. Lower the tolerance ( [ ) or click "
                "elsewhere.", 6000)
            return
        where = "in 3D" if self._in_3d() else "in this slice" if d.dims == 3 else ""
        self._after_edit(c, " ".join(w for w in ("Grown", where, f"at ± {tol:.0f}") if w))

    def interpolate(self):
        """Fill the empty slices between painted slices of the active label, along the view
        last worked in."""
        if self.ui_mode != "label":
            self.set_ui_mode("label")
        if not self._can_edit():
            return
        d = self.current.data
        if d.dims == 2:
            self.statusBar().showMessage("Fill between slices needs a volume; this is a 2D "
                                         "image.", 4000)
            return
        axis = self.active_axis
        view = ("sagittal", "coronal", "axial")[axis]
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            c = L.interpolate(d.prediction, self.label_panel.active, axis,
                              overwrite=self.overwrite, locked=self.locked)
        finally:
            QApplication.restoreOverrideCursor()
        c = self.edit.single(c)
        if c is None:
            self.statusBar().showMessage(
                f"Nothing to fill between: paint {self.label_name(self.label_panel.active)} on "
                f"two or more {view} slices with empty slices between them (the {view} view is "
                "the last one you worked in).", 7000)
            return
        self._after_edit(c, f"Filled between {view} slices")

    def _active_op(self, kind: str):
        if self.ui_mode != "label":
            self.set_ui_mode("label")
            if self.ui_mode != "label":
                return
        if self.label_panel.active is not None:
            self.label_op(kind, self.label_panel.active, 0)

    def _pick_target(self, value: int) -> int | None:
        """Ask which label to merge `value` into. A method so tests can answer it."""
        rows = [r for r in self.label_panel.rows if r.value != value]
        if not rows:
            return None
        names = [f"{r.name} ({r.value})" for r in rows]
        name, ok = QInputDialog.getItem(self, "Merge label",
                                        f"Merge {self.label_name(value)} into:", names, 0, False)
        return rows[names.index(name)].value if ok else None

    def _ask_min_ml(self, value: int) -> float | None:
        """Pieces smaller than this size (mL, mm² or px, as the image has it) are removed.
        A method so tests can answer it."""
        d = self.current.data
        unit = d.info.size_unit
        start, decimals = {"mL": (0.1, 3), "mm²": (10.0, 1)}.get(unit, (50.0, 0))
        ml, ok = QInputDialog.getDouble(
            self, "Remove small pieces",
            f"Remove pieces of {self.label_name(value)} smaller than ({unit}):", start, 0.0,
            1e9, decimals)
        return ml if ok else None

    def label_op(self, kind: str, value: int, target: int):
        """keep_largest | remove_small | fill_holes | merge | clear on one label, as one undo
        step."""
        if self.ui_mode != "label" or self.edit is None or self.current is None:
            return
        name = self.label_name(value)
        if value in self.locked or (kind == "merge" and target in self.locked):
            self.statusBar().showMessage("Locked labels never change. Unlock it first.", 4000)
            return
        d = self.current.data
        if kind == "merge" and not target:
            target = self._pick_target(value)
            if target is None:
                return
        min_voxels = 0
        if kind == "remove_small":
            ml = self._ask_min_ml(value)
            if ml is None:
                return
            min_voxels = int(np.ceil(ml / d.per_voxel))
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if kind == "keep_largest":
                c = L.remove_islands(d.prediction, value, keep_largest=True, locked=self.locked)
            elif kind == "remove_small":
                c = L.remove_islands(d.prediction, value, min_voxels=min_voxels,
                                     locked=self.locked)
            elif kind == "fill_holes":
                c = L.fill_holes(d.prediction, value, self.active_axis,
                                 overwrite=self.overwrite, locked=self.locked)
            elif kind == "merge":
                c = L.relabel(d.prediction, value, target, locked=self.locked)
            else:
                c = L.relabel(d.prediction, value, 0, locked=self.locked)
        finally:
            QApplication.restoreOverrideCursor()
        c = self.edit.single(c)
        if c is None:
            self.statusBar().showMessage({
                "keep_largest": f"{name} is already one piece (or empty).",
                "remove_small": f"{name} has no pieces that small.",
                "fill_holes": f"{name} has no holes in its "
                              f"{AXIS_NAMES[self.active_axis].lower()} slices.",
            }.get(kind, f"{name} has no voxels in this case."), 4000)
            return
        self._after_edit(c, {"keep_largest": f"{name}: kept the largest piece",
                             "remove_small": f"{name}: removed small pieces",
                             "fill_holes": f"{name}: filled the holes in each "
                                           f"{AXIS_NAMES[self.active_axis].lower()} slice",
                             "merge": f"{name} merged into {self.label_name(target)}",
                             "clear": f"{name} cleared"}[kind])
        if kind in ("merge", "clear"):
            self._refresh_label_panel()

    def undo(self):
        if self.edit is not None and self.ui_mode == "label":
            self._after_edit(self.edit.undo(), "Undone")

    def redo(self):
        if self.edit is not None and self.ui_mode == "label":
            self._after_edit(self.edit.redo(), "Redone")

    def _after_edit(self, change: L.Change | None, what: str = ""):
        if change is None:
            return
        if isinstance(change, editing.ObjChange):
            self._after_object_edit(change, what)
            return
        self._render_slices()
        self._derived_stale = True
        self.label_panel.set_volumes(self._volumes())
        if set(self.edit.counts) - {r.value for r in self.label_panel.rows}:
            self._refresh_label_panel()
        d = self.current.data
        for axis, r in self.rulers.items():
            r.set_data(d.missed[axis], d.extra[axis], d.extent[axis])
        self._surface_timer.start()
        self._autosave.start()
        state = self._project_case().state if self._project_case() else ""
        if what:
            unit = "voxels" if self.current.data.dims == 3 else "pixels"
            self.statusBar().showMessage(f"{what} ({change.voxels} {unit}).", 2500)
        elif state in ("submitted", "accepted") and self.edit.edits == 1:
            self.statusBar().showMessage(
                f"This case is {state}. Saving a new version puts it back in progress.", 6000)
        self._show_edit_state()

    def _after_object_edit(self, change, what: str = ""):
        if change is None:
            return
        if self.objects.selected and self.objects.objects.by_id(self.objects.selected) is None:
            self.objects.selected = None
        self.objects.redraw()
        self._refresh_objects_panel()
        self._autosave.start()
        if what:
            self.statusBar().showMessage(f"{what}.", 2500)
        self._show_edit_state()

    def _refresh_objects_panel(self):
        d = self.current.data if self.current is not None else None
        objs = d.objects if d is not None else None
        from mivt_core.objects import ObjectSet

        tags = self.project.config.tags if self.project is not None else {}
        self.objects_panel.show_state(objs or ObjectSet(), self.objects.selected, tags,
                                      self.label_name, self.objects.editable)
        self._sync_object_keys()

    def _sync_object_keys(self):
        drawing = self.objects.draft is not None
        label = self.ui_mode == "label"
        self.act_finish.setEnabled(label and drawing)
        self.act_backspace.setEnabled(label and (drawing or self.objects.selected is not None))

    def _delete_key(self):
        if self.ui_mode == "label" and not self.objects.delete_selected():
            self.statusBar().showMessage("Select an object with the pointer (A) to delete it.",
                                         3000)

    def _render_slices(self):
        for v in self.slice_views.values():
            v.render()

    def _rebuild_surfaces(self):
        if self.edit is None or not self.edit.touched or self.current is None:
            return
        labels, self.edit.touched = set(self.edit.touched), set()
        if self.current.data.dims == 2:
            return
        task = _SurfaceTask(self.current.data.ref.id, self.current.data, labels)
        task.signals.done.connect(self._surfaces_built)
        self.pool.start(task)

    def _surfaces_built(self, case_id: str, polys: dict):
        if self.current is None or self.current.data.ref.id != case_id:
            return
        for lab, poly in polys.items():
            if poly is None:
                self.current.surfaces.pop(lab, None)
            else:
                self.current.surfaces[lab] = poly
        self.surface.update_surfaces(polys, self.visible)
        self.surface.render()

    def _refresh_derived(self):
        """After edits, rebuild the agreement and outline overlays for Review mode."""
        if not self._derived_stale or self.current is None:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            d = self.current.data
            D.refresh_overlays(d)
            self.current.overlay_vtk = overlay_images(d)
            if self.edit is not None and self.edit.d is d:
                self.edit.vtk = self.current.overlay_vtk["labels"]
            for axis, r in self.rulers.items():
                r.set_data(d.missed[axis], d.extra[axis], d.extent[axis])
        finally:
            QApplication.restoreOverrideCursor()
        self._derived_stale = False

    def _show_edit_state(self):
        e = self.edit
        on = self.ui_mode == "label" or (e is not None and e.dirty)
        self.st_edit.setVisible(on and e is not None)
        if e is None:
            self.rail.set_history(False, False, False)
            return
        if e.dirty:
            auto = (f" · autosaved {time.strftime('%H:%M', time.localtime(e.autosaved_at))}"
                    if e.autosaved_at else "")
            text = f"Unsaved · {e.edits} edit{'s' * (e.edits != 1)}{auto} · Ctrl+S saves"
        else:
            text = f"Saved · {e.base}" if e.base.startswith("v") else "No edits"
        self.st_edit.setText(text)
        self.st_edit.setProperty("dirty", e.dirty)
        self.st_edit.style().unpolish(self.st_edit)
        self.st_edit.style().polish(self.st_edit)
        self.rail.set_history(bool(e.history.undo_stack), bool(e.history.redo_stack), e.dirty)

    # --- saving, leaving, recovery ------------------------------------------------------------
    def save_edits(self) -> bool:
        """Save the mask on screen as the case's next version (on the source grid)."""
        e = self.edit
        if e is None or self.project is None:
            return True
        if not e.dirty:
            self.statusBar().showMessage("No unsaved changes.", 3000)
            return True
        import shutil
        import tempfile

        import SimpleITK as sitk

        d = e.d
        cid = d.ref.id
        tmp = Path(tempfile.mkdtemp(prefix="mivt-save-"))
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            tool = "mivt-edit:recovered" if getattr(e, "recovered", False) else "mivt-edit"
            objects = e.objects if e.objects_dirty else None
            if not e.mask_dirty and objects is not None and self.project.case(cid).latest:
                v = self.project.save_objects(cid, objects, self.author, tool)
            else:
                path = tmp / f"{cid}{D.mask_suffix(d)}"
                sitk.WriteImage(D.mask_image(d), str(path), True)
                v = self.project.save_version(cid, path, self.author, tool, objects=objects)
        except (ProjectError, OSError, ValueError) as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Cannot save the version",
                                f"{exc}\n\nYour edits are kept; the recovery file stays.")
            return False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        QApplication.restoreOverrideCursor()
        self._autosave.stop()
        e.saved(v.id)
        e.recovered = False
        row = self._row(cid)
        self.cases[row] = self.project.display_ref(cid)
        d.ref = self.cases[row]
        verified = self.results.pop(cid, None) is not None
        self.queue.set_state(row, "none")
        self._refresh_review()
        self._show_edit_state()
        self.statusBar().showMessage(f"{cid}: saved {v.id}" + (" · verifying again"
                                                               if verified else ""), 5000)
        if verified:  # an earlier result described the old mask
            self._submit([self.cases[row]])
        return True

    def _inform(self, title: str, text: str) -> None:
        """A message to read before going on (tests replace it)."""
        QMessageBox.information(self, title, text)

    def _ask_leave(self, question: str) -> str:
        """save | discard | cancel. A method so tests can answer it."""
        box = QMessageBox(QMessageBox.Icon.Question, "Unsaved edits", question,
                          QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                          | QMessageBox.StandardButton.Cancel, self)
        box.setDefaultButton(QMessageBox.StandardButton.Save)
        ans = box.exec()
        return {QMessageBox.StandardButton.Save: "save",
                QMessageBox.StandardButton.Discard: "discard"}.get(
            QMessageBox.StandardButton(ans), "cancel")

    def choose_series(self, uid: str | None = None) -> None:
        """Pick the DICOM series of the current case (asks unless `uid` is given). Stored in
        the project, else kept for this session."""
        from mivt_core.dicom import list_series
        from mivt_desktop.dicom_ui import SeriesDialog

        if not 0 <= self.index < len(self.cases):
            return
        ref = self.cases[self.index]
        if ref.image is None or not ref.image.is_dir():
            self.statusBar().showMessage("This case's image is not a DICOM folder.", 4000)
            return
        series = list_series(ref.image)
        if len(series) < 2:
            self.statusBar().showMessage("This case's folder holds one image series.", 4000)
            return
        current = ref.image_series or series[0].uid
        if uid is None:
            locked = ""
            if self.project is not None and self.project.case(ref.id).versions:
                locked = ("This case has versions, made on the grid of the series in use, so "
                          "its series can no longer change.")
            dlg = SeriesDialog(series, current, locked, self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            uid = dlg.uid
        if uid == current or not self._confirm_leave():
            return
        if self.project is not None:
            try:
                self.project.set_series(ref.id, uid)
            except ProjectError as exc:
                QMessageBox.warning(self, "Choose series", str(exc))
                return
            self.cases[self.index] = self.project.display_ref(ref.id)
        else:
            ref.image_series = None if uid == series[0].uid else uid
        self.cache.pop(ref.id, None)
        self.results.pop(ref.id, None)
        self.queue.set_state(self.index, "none", None)
        self.current, self.edit = None, None
        target, self.index = self.index, -1
        self.go_to(target)

    def _confirm_leave(self, question: str | None = None) -> bool:
        """True when it is fine to move on: nothing unsaved, saved now, or discarded."""
        e = self.edit
        if e is None or not e.dirty:
            return True
        cid = e.d.ref.id
        ans = self._ask_leave(question or f"{cid} has {e.edits} unsaved "
                              f"edit{'s' * (e.edits != 1)}. Save them as a new version?")
        if ans == "save":
            return self.save_edits()
        if ans == "discard":
            self._autosave.stop()
            e.discard_recovery()
            self.edit = None
            self.cache.pop(cid, None)  # the edited arrays: read the case again
            self._derived_stale = False
            if self.current is not None and self.current.data is e.d:
                self.current = None
                if question is not None:  # staying on this case: show what is stored
                    target, self.index = self.index, -1
                    self.go_to(target)
            return True
        return False

    def _write_recovery(self):
        if self.edit is not None and self.edit.write_recovery():
            self._show_edit_state()

    def _ask_restore(self, case_id: str, when: str) -> bool:
        return QMessageBox.question(
            self, "Restore unsaved edits?",
            f"{case_id} has edits from {when} that were never saved (the app closed before "
            "they were saved).\n\nRestore them? You can then save or undo them.",
        ) == QMessageBox.StandardButton.Yes

    def _offer_recovery(self):
        if self.project is None or self.current is None:
            return
        cid = self.current.data.ref.id
        path = self.project.recovery_path(cid)
        if cid in self._recovery_asked or not path.is_file():
            return
        self._recovery_asked.add(cid)
        rec = editing.read_recovery(path)
        if rec is None:
            return
        meta, block = rec
        if meta.get("base") != self._base_of(cid):
            stale = path.with_name(f"recovery-{meta.get('base', 'old')}.npz")
            path.replace(stale)
            self.statusBar().showMessage(
                f"{cid}: unsaved edits were found for an older version; kept as {stale.name}.",
                8000)
            return
        when = time.strftime("%d %b %H:%M", time.localtime(meta.get("time", 0)))
        if not self._ask_restore(cid, when):
            path.unlink(missing_ok=True)
            return
        self.set_ui_mode("label")
        self._start_session()
        if self.edit is None or editing.restore(self.edit, meta, block) is None:
            self.statusBar().showMessage(f"{cid}: the recovery file does not fit the case.", 6000)
            return
        self.edit.recovered = True
        self._after_edit(self.edit.history.undo_stack[-1], "Restored")

    # --- comparing versions -------------------------------------------------------------------
    def _escape(self):
        if self.objects.cancel():
            return
        if self._prelabel is not None:
            self._prelabel.cancelled = True
            self.statusBar().showMessage("Pre-labelling stops after this case.", 4000)
            return
        if self._compare is not None:
            self.end_compare()
        else:
            self.jobs.cancel()

    # ============================================================== pre-labels
    def prelabel_dialog(self, folder: str | None = None):
        """Choose a model folder (asks unless given), then this case or every case without a
        version."""
        from mivt_core.predict import load_card

        if self.project is None or self._prelabel is not None:
            return
        settings = QSettings("mivt", "mivt")
        if folder is None:
            folder = QFileDialog.getExistingDirectory(
                self, "Model folder (model.onnx + model.toml)",
                str(settings.value("prelabel/model", "")))
        if not folder:
            return
        try:
            card, _ = load_card(folder)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Pre-label with model", str(exc))
            return
        settings.setValue("prelabel/model", folder)
        todo = [c.id for c in self.project.cases if not c.versions]
        current = self.cases[self.index].id if 0 <= self.index < len(self.cases) else None
        box = QMessageBox(self)
        box.setWindowTitle("Pre-label with model")
        box.setText(f"{card.name} ({card.tag})")
        box.setInformativeText(
            "Each pre-label is saved as a version, to correct like any other. Labels: "
            + ", ".join(card.labels.values()) + ".")
        b_all = box.addButton(f"All {len(todo)} cases without a version",
                              QMessageBox.ButtonRole.AcceptRole)
        b_all.setEnabled(bool(todo))
        b_one = box.addButton(f"This case ({current})", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        if box.clickedButton() is b_all:
            self.prelabel(folder, todo)
        elif box.clickedButton() is b_one and current is not None:
            self.prelabel(folder, [current])

    def prelabel(self, model: str, cases: list[str]) -> None:
        """Pre-label `cases` in the background; the queue and views follow as they finish."""
        if self.project is None or self._prelabel is not None or not cases:
            return
        if not self._confirm_leave():
            return
        task = _PrelabelTask(self.project.folder, model, cases, self.author)
        task.signals.progress.connect(self._prelabel_progress)
        task.signals.saved.connect(self._prelabel_saved)
        task.signals.failed.connect(self._prelabel_failed)
        task.signals.finished.connect(self._prelabel_finished)
        self._prelabel = task
        self._prelabel_log: list[str] = []
        self.pool.start(task)

    def _prelabel_progress(self, cid: str, n: int, total: int, fraction: float):
        self.statusBar().showMessage(
            f"Pre-labelling {cid} ({n} of {total}) · {fraction:.0%} · Esc stops", 0)

    def _prelabel_saved(self, cid: str, note: str):
        if self.edit is None or not self.edit.dirty:  # never prompt in the middle of a run
            self.reload_project()

    def _prelabel_failed(self, cid: str, message: str):
        self._prelabel_log.append(f"{cid}: {message}")

    def _prelabel_finished(self, cancelled: bool):
        self._prelabel = None
        self.reload_project()
        failed = self._prelabel_log
        msg = "Pre-labelling stopped." if cancelled else "Pre-labelling done."
        if failed:
            self._inform("Pre-label with model", msg + "\n\n" + "\n".join(failed))
        self.statusBar().showMessage(msg + (f" {len(failed)} failed." if failed else ""), 6000)
        self.prelabelDone.emit()

    def compare_previous(self):
        c = self._project_case()
        if c is None or len(c.versions) < 2:
            self.statusBar().showMessage("This case has fewer than two versions.", 4000)
            return
        self.compare_versions(c.versions[-2].id)

    def compare_versions(self, old_id: str):
        """Show what changed from an older version to the latest: per-label volumes and Dice,
        and in the views added (amber) and removed (red) voxels."""
        c = self._project_case()
        if c is None or self.current is None or c.latest is None:
            return
        if self.edit is not None and self.edit.dirty:
            self.statusBar().showMessage(
                "Save or undo your edits before comparing versions.", 5000)
            return
        if old_id == c.latest.id:
            return

        self.end_compare()
        if self.ui_mode == "label":
            self.set_ui_mode("review")
        d = self.current.data
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            old = D.read_mask_lps(self.project.version_path(c.id, old_id))
            if old.shape != d.prediction.shape:
                raise ValueError(f"{old_id} is on a different grid")
            rows = label_diff(old, d.prediction, d.per_voxel)
            self._compare = {"case": c.id, "old": old_id, "new": c.latest.id,
                             "reference": d.reference, "mode": self.mode}
            d.reference = old
            self._rebuild_overlays()
        except (OSError, RuntimeError, ValueError) as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Cannot compare", str(exc))
            return
        QApplication.restoreOverrideCursor()
        self.set_mode("agreement")
        n_old = len(self.project.objects(c.id, old_id).objects)
        n_new = len(self.project.objects(c.id).objects)
        self.review.show_compare(old_id, c.latest.id, [
            (self.label_name(r["label"]), theme.label_color(r["label"]), r) for r in rows],
            unit=d.info.size_unit, objects=(n_old, n_new) if n_old or n_new else None)
        self.statusBar().showMessage(
            f"Comparing {old_id} → {c.latest.id}: amber = added, red = removed. Esc stops.", 6000)

    def end_compare(self):
        cmp, self._compare = self._compare, None
        if cmp is None:
            return
        self.review.hide_compare()
        if self.current is None or self.current.data.ref.id != cmp["case"]:
            # the case on screen changed: put the reference back in the cached data
            loaded = self.cache.get(cmp["case"])
            if loaded is not None:
                loaded.data.reference = cmp["reference"]
                D.refresh_overlays(loaded.data)
                loaded.overlay_vtk = overlay_images(loaded.data)
            return
        self.current.data.reference = cmp["reference"]
        self._rebuild_overlays()
        self.set_mode(cmp["mode"])

    def _rebuild_overlays(self):
        d = self.current.data
        D.refresh_overlays(d)
        self.current.overlay_vtk = overlay_images(d)
        if self.edit is not None and self.edit.d is d:
            self.edit.vtk = self.current.overlay_vtk["labels"]
        for axis, r in self.rulers.items():
            r.set_data(d.missed[axis], d.extra[axis], d.extent[axis])
        self._refresh_overlay()
        self._render_all()

    # ============================================================== case navigation
    def step_case(self, delta: int):
        if self.cases:
            self.go_to(max(0, min(len(self.cases) - 1, self.index + delta)))

    def go_to(self, i: int):
        if not self.cases or i == self.index and self.current is not None:
            return
        if not self._confirm_leave():
            self.queue.set_current(self.index)  # the click selected the other row
            return
        self.end_compare()
        self.edit = None  # undo history belongs to the case being left
        self.index = i
        ref = self.cases[i]
        self.queue.set_current(i)
        self.case_counter.setText(f"{i + 1} / {len(self.cases)}")
        self.case_title.setText(ref.id)
        self._refresh_review()
        if ref.id in self.cache:
            self._show(self.cache[ref.id])
        else:
            self.statusBar().showMessage(f"Loading {ref.id}…")
            self._load(ref)
        for j in (i + 1, i - 1):
            if 0 <= j < len(self.cases):
                self._load(self.cases[j])

    def _load(self, ref: D.CaseRef):
        if ref.id in self.cache or ref.id in self.loading:
            return
        self.loading.add(ref.id)
        task = _LoadTask(ref)
        task.signals.done.connect(self._loaded)
        task.signals.failed.connect(self._load_failed)
        self.pool.start(task)

    def _loaded(self, case_id: str, loaded: Loaded):
        self.loading.discard(case_id)
        self.cache[case_id] = loaded
        while len(self.cache) > CACHE_SIZE:
            oldest = next(iter(self.cache))
            if self.current is not None and oldest == self.current.data.ref.id:
                self.cache.move_to_end(oldest)
                continue
            self.cache.popitem(last=False)
        if 0 <= self.index < len(self.cases) and self.cases[self.index].id == case_id:
            self.statusBar().clearMessage()
            self._show(loaded)

    def _load_failed(self, case_id: str, msg: str):
        self.loading.discard(case_id)
        row = next((r for r, c in enumerate(self.cases) if c.id == case_id), None)
        if row is not None:
            self.queue.set_state(row, "error")
        if self.cases and self.cases[self.index].id == case_id:
            self.inspector.set_verdict("none", "Could not load", msg)

    def _show(self, loaded: Loaded):
        prev = self.current
        d = loaded.data
        same_grid = (prev is not None and prev.data.shape_xyz == d.shape_xyz
                     and np.allclose(prev.data.spacing, d.spacing))
        self.current = loaded
        kind = (d.rgb is not None, d.dims)  # colour and greyscale windows do not carry over
        if self.window_level is None or kind != self._wl_kind:
            lo, hi = d.intensity_range
            self.window_level = (max(hi - lo, 1.0), (hi + lo) / 2)
            self._wl_kind = kind
        if not same_grid:
            self.position = d.center_mm()
        self._set_layout(d.dims)
        self.label_panel.set_volume_tools(d.dims == 3)
        self.rail.btn_interp.setEnabled(d.dims == 3)
        self.rail.btn_interp.setToolTip(
            "Fill between slices: fill the empty slices between painted slices of the active "
            "label (I)" if d.dims == 3 else "Fill between slices: for volumes only")
        for axis, view in self.slice_views.items():
            view.set_case(d, loaded.image_vtk, loaded.overlay_vtk[self.mode], keep_camera=same_grid)
            self.rulers[axis].set_data(d.missed[axis], d.extra[axis], d.extent[axis])
        self.surface.set_surfaces(loaded.surfaces, keep_camera=same_grid)
        self.visible = None
        self._refresh_overlay()
        self._apply_wl()
        self._ct = d.rgb is None and float(d.image.min()) <= -900
        for act in self.wl_actions:
            act.setEnabled(self._ct)
        self.set_position(self.position)
        self._refresh_inspector()
        self._refresh_review()
        self.slice_views[self.active_axis].setFocus()  # not the Prev button
        self.st_image.setText(d.source + (f" · {d.note}" if d.note else ""))
        if self.ui_mode == "label":
            self._start_session()
        self.objects.selected = None
        self.objects.reset()
        self._offer_recovery()
        self.caseShown.emit(d.ref.id)

    # ============================================================== position & slices
    def set_position(self, p_mm):
        if self.current is None:
            return
        d = self.current.data
        idx = d.to_index(p_mm)
        self.position = tuple(float(v) for v in p_mm)
        for axis, view in self.slice_views.items():
            view.set_position(self.position)
            self.rulers[axis].set_current(idx[axis])
        self.surface.set_position(self.position)
        self.objects.redraw(render=False)
        self._render_all()

    def step_slice(self, axis: int, delta: int):
        if self.current is None:
            return
        d = self.current.data
        idx = list(d.to_index(self.position))
        idx[axis] = int(np.clip(idx[axis] + delta, 0, d.shape_xyz[axis] - 1))
        p = list(self.position)
        p[axis] = d.to_mm(idx)[axis]
        self.set_position(tuple(p))

    def _slice_requested(self, axis: int, index: int):
        if self.current is None:
            return
        idx = list(self.current.data.to_index(self.position))
        idx[axis] = index
        p = list(self.position)
        p[axis] = self.current.data.to_mm(idx)[axis]
        self._activate(axis)
        self.set_position(tuple(p))

    def _activate(self, axis):
        if isinstance(axis, int):
            self.active_axis = axis

    def _hover(self, p_mm):
        if self.current is None:
            return
        d = self.current.data
        x, y, z = d.to_index(p_mm)
        val = d.image[z, y, x]
        pl = int(d.prediction[z, y, x])
        if d.dims == 2:  # pixel row and column, and the position in mm when known
            where = f"x {x:5d} y {y:5d} px"
            if d.info.spacing_known:
                where += f"  {p_mm[0]:7.1f} {p_mm[1]:7.1f} mm"
        else:
            where = f"{p_mm[0]:7.1f} {p_mm[1]:7.1f} {p_mm[2]:7.1f} mm"
        value = ("RGB {} {} {}".format(*d.rgb[z, y, x]) if d.rgb is not None
                 else f"I {val:7.1f}")
        parts = [where, value, f"pred {self.label_name(pl) if pl else '–'}"]
        if d.reference is not None:
            rl = int(d.reference[z, y, x])
            parts.append(f"ref {self.label_name(rl) if rl else '–'}")
        self.st_cursor.setText("   ".join(parts))

    def _render_all(self):
        for v in self.slice_views.values():
            v.render()
        self.surface.render()

    def reset_views(self):
        for v in self.slice_views.values():
            v.reset_camera()
        self.surface.reset_camera()
        self._render_all()

    # ============================================================== overlay & window/level
    def set_mode(self, mode: str):
        self.mode = mode
        self.seg.button(MODES.index(mode)).setChecked(True)
        self.mode_actions[mode].setChecked(True)
        self._refresh_overlay()
        self._render_all()

    def toggle_overlay(self):
        self.overlay_on = not self.overlay_on
        self._refresh_overlay()
        self._render_all()

    def nudge_opacity(self, delta: float):
        self.opacity = float(np.clip(self.opacity + delta, 0.1, 1.0))
        self._refresh_overlay()
        self._render_all()

    def _set_visible(self, visible: set[int]):
        self.visible = visible
        self.surface.set_visible_labels(visible)
        self._refresh_overlay()
        self.objects.redraw(render=False)
        self._render_all()

    def _refresh_overlay(self):
        if self.current is None:
            return
        lut = overlay_lut(self.mode, self.opacity, self.visible)
        for v in self.slice_views.values():
            v.set_overlay(self.current.overlay_vtk[self.mode], lut, self.overlay_on)

    def toggle_crosshair(self):
        for v in self.slice_views.values():
            v.set_crosshair_visible(self.act_cross.isChecked())
        self._render_all()

    def _wl_drag(self, dx: float, dy: float):
        if self.current is None or self.window_level is None:
            return
        lo, hi = self.current.data.intensity_range
        k = max(hi - lo, 1.0) / 400
        w, lvl = self.window_level
        self.window_level = (max(1.0, w + dx * k * 2), lvl - dy * k * 2)
        self._apply_wl()
        self._render_all()

    def reset_wl(self):
        if self.current is None:
            return
        lo, hi = self.current.data.intensity_range
        self.window_level = (max(hi - lo, 1.0), (hi + lo) / 2)
        self._apply_wl()
        self._render_all()

    def is_ct(self) -> bool:
        """Greyscale intensities that look like Hounsfield units (air near -1000)."""
        return self._ct

    def set_wl_preset(self, name: str) -> None:
        if not self.is_ct():
            self.statusBar().showMessage(
                "CT windows are in Hounsfield units: this image is not a CT.", 4000)
            return
        ww, wl = next((w, lv) for n, w, lv in WL_PRESETS if n == name)
        self.window_level = (ww, wl)
        self._apply_wl()
        self._render_all()

    def next_wl_preset(self) -> None:
        names = [n for n, _, _ in WL_PRESETS]
        cur = next((n for n, w, lv in WL_PRESETS if self.window_level == (w, lv)), None)
        self.set_wl_preset(names[(names.index(cur) + 1) % len(names)] if cur else names[0])

    def _apply_wl(self):
        if self.window_level is None:
            return
        w, lvl = self.window_level
        for v in self.slice_views.values():
            v.set_window_level(w, lvl)
        self.wl_label.setText(f"W {w:.0f}  L {lvl:.0f}")

    # ============================================================== inspector
    def _refresh_inspector(self):
        if self.current is None:
            return
        d = self.current.data
        res = self.results.get(d.ref.id)
        k = d.per_voxel
        names = {lab: self.label_name(lab) for lab in d.labels}
        stats: dict[int, dict] = {}
        for lab in d.labels:
            stats[lab] = {"pred": float((d.prediction == lab).sum()) * k,
                          "ref": (float((d.reference == lab).sum()) * k
                                  if d.reference is not None else None)}
        if res:
            failed_dice = {f.get("label") for f in res["findings"] if f["check"] == "compare.dice"}
            for lr in res["labels"]:
                s = stats.setdefault(lr["label"], {})
                names[lr["label"]] = self.label_name(lr["label"], lr["name"])
                if lr.get("comparison"):
                    s["dice"] = lr["comparison"]["dice"]
                    cmp = lr["comparison"]
                    s["hd95"] = cmp.get("hd95_mm") if cmp.get("hd95_mm") is not None \
                        else cmp.get("hd95_px")
                    s["dice_fail"] = lr["label"] in failed_dice
        self.inspector.set_labels(sorted(stats), names, stats, d.info.size_unit,
                                  d.info.length_unit)
        self.visible = self.inspector.visible_labels()
        if res:
            c = res["counts"]
            secs = self._job_t0.get(f"{d.ref.id}:dur")
            meta = (f"{c['error']} error{'s' * (c['error'] != 1)} · "
                    f"{c['warning']} warning{'s' * (c['warning'] != 1)} · "
                    f"{res['provenance']['provider']}"
                    + (f" · {secs:.1f} s" if secs else ""))
            self.inspector.set_verdict(res["verdict"], res["verdict"].capitalize(), meta)
            self.inspector.set_findings(res["findings"])
            self.inspector.set_objects(
                [{**o, "name": self.label_name(o["label"], o["name"])}
                 for o in res.get("objects", [])], d.info.length_unit)
        else:
            running = self.jobs.busy and d.ref.id in self._job_t0
            self.inspector.set_verdict("none", "Verifying…" if running else "Not verified",
                                       "Running locally." if running
                                       else "Press V to verify this case.")
            self.inspector.set_findings([])
            counts: dict[tuple, int] = {}
            for o in d.objects.objects:
                counts[(o.label, o.kind)] = counts.get((o.label, o.kind), 0) + 1
            self.inspector.set_objects([{"label": lab, "kind": kind, "n_pred": n,
                                         "name": self.label_name(lab)}
                                        for (lab, kind), n in sorted(counts.items())],
                                       d.info.length_unit)
        self.finding_cursor = -1

    def label_name(self, label: int, fallback: str | None = None) -> str:
        """The project's label schema names labels first, then the profile."""
        if self.project is not None and label in self.project.config.labels:
            return self.project.config.labels[label].name
        if fallback is not None:
            return fallback
        return self.profile.label_name(label)

    # ============================================================== reports
    def _current_result(self) -> dict | None:
        if self.current is None:
            return None
        res = self.results.get(self.current.data.ref.id)
        if res is None:
            self.statusBar().showMessage("Verify this case first (V).", 4000)
        return res

    def _render_report(self, res: dict) -> str:
        from mivt_core.report import render_html

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            return render_html(res)
        finally:
            QApplication.restoreOverrideCursor()

    def open_report(self):
        """Write the report to a temp folder (never next to the data) and open it."""
        res = self._current_result()
        if res is None:
            return
        import tempfile

        folder = Path(tempfile.gettempdir()) / "mivt-reports"
        folder.mkdir(exist_ok=True)
        out = folder / f"{self.current.data.ref.id}.html"
        out.write_text(self._render_report(res), encoding="utf-8")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(out)))
        self.statusBar().showMessage(f"Report: {out}", 6000)

    def export_report(self):
        res = self._current_result()
        if res is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export report",
                                              f"{self.current.data.ref.id}-report.html",
                                              "HTML report (*.html)")
        if path:
            Path(path).write_text(self._render_report(res), encoding="utf-8")
            self.statusBar().showMessage(f"Report saved: {path}", 6000)

    def export_json(self):
        res = self._current_result()
        if res is None:
            return
        import json

        path, _ = QFileDialog.getSaveFileName(self, "Export result JSON",
                                              f"{self.current.data.ref.id}-result.json",
                                              "Result JSON (*.json)")
        if path:
            Path(path).write_text(json.dumps(res, indent=2), encoding="utf-8")
            self.statusBar().showMessage(f"Result saved: {path}", 6000)

    def _jump_to_finding(self, f: dict):
        loc = f.get("location_mm")
        if loc:
            self.set_position(tuple(loc))
        elif f.get("label") is not None:
            self._jump_to_label(f["label"])

    def _jump_to_label(self, label: int):
        if self.current is None:
            return
        c = self.current.data.label_centroid_mm(label)
        if c:
            self.set_position(c)

    def step_finding(self, delta: int):
        n = self.inspector.finding_count
        if n:
            self.finding_cursor = (self.finding_cursor + delta) % n
            self.inspector.select_finding(self.finding_cursor)

    # ============================================================== verification
    def _job_for(self, ref: D.CaseRef) -> Job:
        return Job(case_id=ref.id, prediction=str(ref.prediction),
                   image=str(ref.image) if ref.image else None,
                   reference=str(ref.reference) if ref.reference else None,
                   profile=str(self.profile_path) if self.profile_path else None,
                   prediction_objects=(str(ref.prediction_objects)
                                       if ref.prediction_objects else None),
                   reference_objects=(str(ref.reference_objects)
                                      if ref.reference_objects else None),
                   image_series=ref.image_series)

    def verify_current(self):
        if self.cases:
            self._submit([self.cases[self.index]])

    def verify_all(self):
        self._submit(self.cases)

    def _submit(self, refs: list[D.CaseRef]):
        refs = [r for r in refs if r.prediction is not None]
        if not refs:
            self.statusBar().showMessage("Nothing to verify: the case has no mask yet.", 4000)
            return
        jobs = [self._job_for(r) for r in refs]
        transfer = None
        if self.jobs.remote:
            files = [Path(p) for j in jobs
                     for p in (j.prediction, j.image, j.reference, j.profile) if p]
            transfer = self._session_transfer or ask_transfer(self, self.loc.url, files)
            if transfer is None:
                self.statusBar().showMessage("Nothing sent.", 4000)
                return
            if transfer.paths is None:
                self._session_transfer = transfer
        for ref in refs:
            row = self.cases.index(ref)
            self.queue.set_state(row, "queued")
            self._job_t0[ref.id] = time.perf_counter()
            self.results.pop(ref.id, None)
        self.jobs.submit(jobs, transfer=transfer)
        self.btn_cancel.setEnabled(self.jobs.busy)
        self.progress.setVisible(True)
        self._refresh_inspector()

    # ============================================================== processing location
    @staticmethod
    def _make_provider(loc: Location):
        if loc.kind == "remote":
            from mivt_core.remote import RemoteProvider

            return RemoteProvider(loc.url, loc.token)
        from mivt_core.providers import LocalProvider

        return LocalProvider()

    def _show_location(self):
        if self.loc.kind == "remote":
            self.location.setText(f"Remote · {self.loc.host}")
            self.location.setProperty("remote", True)
            self.location.setToolTip(f"Verification runs on {self.loc.url}. Files are sent "
                                     "only after you agree. Click to change.")
        else:
            self.location.setText("Local")
            self.location.setProperty("remote", False)
            self.location.setToolTip("Verification runs on this computer. No data leaves "
                                     "it. Click to change.")
        self.location.style().unpolish(self.location)
        self.location.style().polish(self.location)

    def choose_location(self):
        if self.jobs.busy:
            self.statusBar().showMessage("Wait for running jobs, or cancel them, first.", 4000)
            return
        d = LocationDialog(self.loc, self)
        if d.exec() != LocationDialog.DialogCode.Accepted:
            return
        self.loc = d.location()
        self.loc.save()
        self._session_transfer = None
        self.jobs.set_provider(self._make_provider(self.loc))
        self._show_location()
        self._refresh_inspector()

    def _row(self, case_id: str) -> int:
        return next(r for r, c in enumerate(self.cases) if c.id == case_id)

    def _job_started(self, case_id: str):
        self._job_t0[case_id] = time.perf_counter()
        self.queue.set_state(self._row(case_id), "running")
        n = self.jobs.queued
        self.st_worker.setText(f"Verifying {case_id}" + (f" (+{n - 1} queued)"
                                                                 if n > 1 else ""))

    def _job_finished(self, case_id: str, result: dict):
        t0 = self._job_t0.pop(case_id, None)
        if t0:
            self._job_t0[f"{case_id}:dur"] = time.perf_counter() - t0
        self.results[case_id] = result
        dices = [lr["comparison"]["dice"] for lr in result["labels"] if lr.get("comparison")]
        self.queue.set_state(self._row(case_id), result["verdict"],
                             min(dices) if dices else None)
        if self.current is not None and self.current.data.ref.id == case_id:
            self._refresh_inspector()

    def _job_failed(self, case_id: str, msg: str):
        self._job_t0.pop(case_id, None)
        self.queue.set_state(self._row(case_id), "error")
        if self.current is not None and self.current.data.ref.id == case_id:
            self.inspector.set_verdict("none", "Verification failed", msg)

    def _jobs_cancelled(self, ids: list[str]):
        for cid in ids:
            self._job_t0.pop(cid, None)
            self.queue.set_state(self._row(cid), "none")
        self.statusBar().showMessage(f"Cancelled {len(ids)} job(s).", 4000)
        self._refresh_inspector()

    def _jobs_idle(self):
        self.btn_cancel.setEnabled(False)
        self.progress.setVisible(False)
        self.st_worker.setText("Idle")

    # ============================================================== theme, help, lifecycle
    def toggle_theme(self):
        self.t = theme.DAYLIGHT if self.t is theme.GRAPHITE else theme.GRAPHITE
        theme.apply(QApplication.instance(), self.t)
        for r in self.rulers.values():
            r.set_tokens(self.t)
        self.queue.set_tokens(self.t)
        self.inspector.set_tokens(self.t)
        self.review.set_tokens(self.t)
        self.rail.set_tokens(self.t)
        self.label_panel.set_tokens(self.t)
        self._show_edit_state()
        self._refresh_icons()
        self._refresh_inspector()

    def show_shortcuts(self):
        QMessageBox.information(self, "Keyboard shortcuts", (
            "J / K, PgDn / PgUp    next / previous case\n"
            "↑ / ↓ (Shift: ×5)      slice in the active view\n"
            "N / Shift+N            next / previous finding\n"
            "V / Shift+V            verify case / all cases\n"
            "Esc                    stop comparing, else cancel jobs\n"
            "Ctrl+R, Ctrl+E         open / export the HTML report\n"
            "1 2 3                  agreement / outlines / labels overlay\n"
            "O, [ ]                 overlay on/off, opacity\n"
            "C, R, W                crosshair, reset views, reset window/level\n"
            "Shift+W                next CT window (lung, soft tissue, bone, brain)\n"
            "T                      light / dark theme\n"
            "Ctrl+Enter             submit for review (projects)\n"
            "Ctrl+Shift+A / F       accept / needs fix\n"
            "Ctrl+M, Ctrl+J         comment, next case to review\n\n"
            "Label mode (L switches Label / Review)\n"
            "A B E F G              pointer, brush, eraser, fill, grow\n"
            "1 – 9, /               pick a label, find a label\n"
            "[ ]                    brush size (grow: tolerance)\n"
            "D                      3D: ball brush, grow across slices\n"
            "Shift+I                only intensities in range\n"
            "I                      fill between painted slices\n"
            "Shift+H                fill holes of the active label in each slice\n"
            "Shift+O                paint over other labels\n"
            "Ctrl+Z, Ctrl+Y         undo, redo\n"
            "Ctrl+S                 save as a new version\n\n"
            "Mouse: left = crosshair (Label mode: paint; Shift+left =\n"
            "crosshair), right drag = window/level, wheel = slice,\n"
            "Ctrl+wheel = zoom, middle drag = pan, double-click = reset\n"
            "view. Click the strip beside a view to jump."))

    def show_about(self):
        QMessageBox.about(self, "About mivt", (
            f"mivt {version_string()}\nSegmentation verification workstation.\n\n"
            "Research and engineering QA only. Not for diagnostic use."))

    def closeEvent(self, ev):
        if not self._confirm_leave():
            ev.ignore()
            return
        self._autosave.stop()
        self._surface_timer.stop()
        self.jobs.shutdown()
        for v in (*self.slice_views.values(), self.surface):
            v.finalize()
        super().closeEvent(ev)
