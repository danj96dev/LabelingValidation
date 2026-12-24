"""Label mode widgets: the tool rail (left of the views) and the label panel (top of the right
column: LABELS, then the active tool's options). They show state and emit requests; MainWindow
does the editing."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStyledItemDelegate,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mivt_desktop import theme
from mivt_desktop.panels import _rule, _Table, header

TOOLS = (("pointer", "Pointer: move the crosshair", "A"),
         ("brush", "Brush: paint the active label", "B"),
         ("eraser", "Eraser: clear the active label", "E"),
         ("fill", "Fill: fill a closed outline in the slice", "F"),
         ("grow", "Grow: click a structure to fill similar connected voxels", "G"))
OBJECT_TOOLS = (("box", "Box: drag to draw a box in the slice", "X"),
                ("point", "Point: click to place a point", "."),
                ("polygon", "Polygon: click its corners; double click, Enter or the first "
                            "point closes it", "P"),
                ("polyline", "Polyline: click its points; double click or Enter ends it",
                 "Shift+P"))
TOOL_TEXT = {"brush": "Brush", "eraser": "Eraser", "fill": "Fill", "grow": "Grow",
             "pointer": "Pointer", "box": "Box", "point": "Point", "polygon": "Polygon",
             "polyline": "Polyline"}
ROLE_VALUE = Qt.ItemDataRole.UserRole + 10


class KeyButton(QToolButton):
    """A rail button that shows its key letter in the corner."""

    def __init__(self, key: str, parent=None):
        super().__init__(parent)
        self.key = key
        self.setObjectName("Tool")
        self.setFixedSize(32, 32)
        self.setIconSize(QSize(16, 16))
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.muted = "#8B949E"

    def paintEvent(self, ev):
        super().paintEvent(ev)
        if not self.key:
            return
        p = QPainter(self)
        f = QFont(self.font())
        f.setPointSizeF(6.5)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(QColor(self.muted))
        p.drawText(QRectF(0, 0, self.width() - 3, self.height() - 1),
                   int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom), self.key)
        p.end()


class ToolRail(QWidget):
    toolChosen = Signal(str)
    interpolateRequested = Signal()
    undoRequested = Signal()
    redoRequested = Signal()
    saveRequested = Signal()

    def __init__(self, tokens: theme.Tokens, parent=None):
        super().__init__(parent)
        self.t = tokens
        self.setObjectName("Rail")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedWidth(40)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 8, 4, 8)
        lay.setSpacing(4)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, KeyButton] = {}
        for tools in (TOOLS, OBJECT_TOOLS):
            if tools is OBJECT_TOOLS:  # paint tools, then object tools
                lay.addSpacing(4)
                lay.addWidget(self._rule(), 0, Qt.AlignmentFlag.AlignHCenter)
                lay.addSpacing(4)
            for name, tip, key in tools:
                b = KeyButton(key.replace("Shift+", "⇧"))
                b.setCheckable(True)
                b.setToolTip(f"{tip} ({key})")
                b.clicked.connect(lambda _=False, n=name: self.toolChosen.emit(n))
                self.group.addButton(b)
                self.buttons[name] = b
                lay.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
        rule = QWidget()
        rule.setObjectName("RailRule")
        rule.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        rule.setFixedSize(24, 1)
        lay.addSpacing(4)
        lay.addWidget(rule, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addSpacing(4)
        self.btn_interp = KeyButton("I")
        self.btn_interp.setToolTip("Fill between slices: fill the empty slices between "
                                   "painted slices of the active label (I)")
        self.btn_interp.clicked.connect(self.interpolateRequested)
        lay.addWidget(self.btn_interp, 0, Qt.AlignmentFlag.AlignHCenter)
        rule2 = QWidget()
        rule2.setObjectName("RailRule")
        rule2.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        rule2.setFixedSize(24, 1)
        lay.addSpacing(4)
        lay.addWidget(rule2, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addSpacing(4)
        self.btn_undo = KeyButton("")
        self.btn_undo.setToolTip("Undo (Ctrl+Z)")
        self.btn_undo.clicked.connect(self.undoRequested)
        self.btn_redo = KeyButton("")
        self.btn_redo.setToolTip("Redo (Ctrl+Y)")
        self.btn_redo.clicked.connect(self.redoRequested)
        for b in (self.btn_undo, self.btn_redo):
            lay.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch()
        self.btn_save = KeyButton("")
        self.btn_save.setToolTip("Save as a new version (Ctrl+S)")
        self.btn_save.clicked.connect(self.saveRequested)
        lay.addWidget(self.btn_save, 0, Qt.AlignmentFlag.AlignHCenter)
        self.set_tokens(tokens)
        self.set_tool("brush")
        self.set_history(False, False, False)

    @staticmethod
    def _rule() -> QWidget:
        rule = QWidget()
        rule.setObjectName("RailRule")
        rule.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        rule.setFixedSize(24, 1)
        return rule

    def set_tokens(self, t: theme.Tokens):
        self.t = t
        for name, b in self.buttons.items():
            b.setIcon(theme.icon(name, t.text))
            b.muted = t.muted
        self.btn_interp.setIcon(theme.icon("interpolate", t.text))
        self.btn_interp.muted = t.muted
        self.btn_undo.setIcon(theme.icon("undo", t.text))
        self.btn_redo.setIcon(theme.icon("redo", t.text))
        self.btn_save.setIcon(theme.icon("save", t.text))

    def set_tool(self, name: str):
        self.buttons[name].setChecked(True)

    def set_history(self, can_undo: bool, can_redo: bool, dirty: bool):
        self.btn_undo.setEnabled(can_undo)
        self.btn_redo.setEnabled(can_redo)
        self.btn_save.setEnabled(dirty)
        self.btn_save.setIcon(theme.icon("save", self.t.amber if dirty else self.t.muted))


@dataclass
class LabelRow:
    value: int
    name: str
    group: str | None
    color: str


class _ActiveBarDelegate(QStyledItemDelegate):
    """The active label's row carries a 3 px bar in the label's own colour."""

    def __init__(self, panel: LabelPanel):
        super().__init__(panel)
        self.panel = panel

    def paint(self, p, option, index):
        super().paint(p, option, index)
        value = index.data(ROLE_VALUE)
        if value is not None and value == self.panel.active:
            p.save()
            p.fillRect(QRectF(option.rect.left(), option.rect.top() + 1, 3,
                              option.rect.height() - 2),
                       QColor(theme.label_color(value)))
            p.restore()


class LabelPanel(QWidget):
    """LABELS (key, swatch, name, volume, eye, lock) and the tool's options."""

    activeChanged = Signal(int)
    visibilityChanged = Signal(set)
    locksChanged = Signal(set)
    addRequested = Signal()
    sizeChanged = Signal(int)
    overwriteChanged = Signal(bool)
    threeDChanged = Signal(bool)
    toleranceChanged = Signal(int)
    rangeChanged = Signal()               # the range checkbox or one of its bounds
    sampleRequested = Signal()
    opRequested = Signal(str, int, int)   # kind, label, target (merge)

    def __init__(self, tokens: theme.Tokens, parent=None):
        super().__init__(parent)
        self.t = tokens
        self.setObjectName("Panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.rows: list[LabelRow] = []
        self.active: int | None = None
        self.hidden: set[int] = set()
        self.locked: set[int] = set()
        self.volumes: dict[int, float] = {}
        self.can_add = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 12, 0)
        top.addWidget(header("Labels"))
        top.addStretch()
        self.btn_add = QPushButton("Add label…")
        self.btn_add.setObjectName("Link")
        self.btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add.setToolTip("Add a label to the project's schema")
        self.btn_add.clicked.connect(self.addRequested)
        top.addWidget(self.btn_add)
        lay.addLayout(top)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a label  ( / )")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._pick_first_match)
        sbox = QHBoxLayout()
        sbox.setContentsMargins(12, 0, 12, 6)
        sbox.addWidget(self.search)
        self.search_box = QWidget()
        self.search_box.setLayout(sbox)
        lay.addWidget(self.search_box)

        self.table = _Table(["Key", "Label", "mL", "", ""], right=(2,))
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col, w in ((0, 34), (2, 70), (3, 26), (4, 26)):  # 2: up to 7 digits of pixels
            h.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(col, w)
        self.table.horizontalHeaderItem(3).setToolTip("Shown in the views")
        self.table.horizontalHeaderItem(4).setToolTip("Locked: never painted or erased")
        self.bar = _ActiveBarDelegate(self)
        self.table.setItemDelegateForColumn(0, self.bar)
        self.table.cellClicked.connect(self._clicked)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.table.setMinimumHeight(28 + 26 * 4)  # four labels stay in view
        lay.addWidget(self.table, 1)
        self.empty = QLabel("No labels yet. Add the first label to start painting.")
        self.empty.setObjectName("Muted")
        self.empty.setWordWrap(True)
        self.empty.setContentsMargins(12, 4, 12, 12)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.empty, 1)  # takes the table's room while there are no labels
        lay.addWidget(_rule())

        self.tool_header = header("Brush")
        lay.addWidget(self.tool_header)
        opts = QVBoxLayout()
        opts.setContentsMargins(12, 0, 12, 12)
        opts.setSpacing(8)
        size_row = QHBoxLayout()
        size_row.setSpacing(8)
        self.size_caption = QLabel("Size")
        size_row.addWidget(self.size_caption)
        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(1, 99)
        self.size_slider.setValue(9)
        self.size_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.size_slider.setToolTip("Brush diameter in pixels ( [ smaller, ] larger )")
        self.size_slider.valueChanged.connect(self.sizeChanged)
        size_row.addWidget(self.size_slider, 1)
        self.size_text = QLabel("")
        self.size_text.setFont(theme.mono_font(8.5))
        self.size_text.setMinimumWidth(92)
        self.size_text.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        size_row.addWidget(self.size_text)
        opts.addLayout(size_row)
        tol_row = QHBoxLayout()
        tol_row.setSpacing(8)
        self.tol_caption = QLabel("Tolerance")
        tol_row.addWidget(self.tol_caption)
        self.tol_slider = QSlider(Qt.Orientation.Horizontal)
        self.tol_slider.setRange(1, 50)
        self.tol_slider.setValue(10)
        self.tol_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tol_slider.setToolTip("How far from the clicked intensity a voxel may be, as a share "
                                   "of the display window ( [ less, ] more )")
        self.tol_slider.valueChanged.connect(self.toleranceChanged)
        tol_row.addWidget(self.tol_slider, 1)
        self.tol_text = QLabel("")
        self.tol_text.setFont(theme.mono_font(8.5))
        self.tol_text.setMinimumWidth(92)
        self.tol_text.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        tol_row.addWidget(self.tol_text)
        opts.addLayout(tol_row)
        self.three_d = QCheckBox("3D ball across slices  (D)")
        self.three_d.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.three_d.toggled.connect(self.threeDChanged)
        opts.addWidget(self.three_d)
        self.overwrite = QCheckBox("Paint over other labels")
        self.overwrite.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.overwrite.setToolTip("Off: only background and the active label change. "
                                  "Locked labels never change.")
        self.overwrite.toggled.connect(self.overwriteChanged)
        opts.addWidget(self.overwrite)
        self.range_on = QCheckBox("Only intensities in range  (Shift+I)")
        self.range_on.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.range_on.setToolTip("Threshold-limited painting: voxels outside the range never "
                                 "change")
        self.range_on.toggled.connect(self._range_toggled)
        opts.addWidget(self.range_on)
        rr = QHBoxLayout()
        rr.setSpacing(6)
        rr.setContentsMargins(22, 0, 0, 0)
        self.range_lo, self.range_hi = QDoubleSpinBox(), QDoubleSpinBox()
        for sb in (self.range_lo, self.range_hi):
            sb.setRange(-1e7, 1e7)
            sb.setDecimals(0)
            sb.setKeyboardTracking(False)
            sb.setFont(theme.mono_font(8.5))
            sb.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            sb.setMinimumWidth(64)
            sb.valueChanged.connect(lambda _=0.0: self.rangeChanged.emit())
        rr.addWidget(self.range_lo)
        self.range_to = QLabel("to")
        self.range_to.setObjectName("Muted")
        rr.addWidget(self.range_to)
        rr.addWidget(self.range_hi)
        rr.addStretch()
        self.btn_sample = QPushButton("Sample")
        self.btn_sample.setObjectName("Link")
        self.btn_sample.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_sample.setToolTip("Set the range from the voxels around the crosshair")
        self.btn_sample.clicked.connect(self.sampleRequested)
        rr.addWidget(self.btn_sample)
        self.range_box = QWidget()
        self.range_box.setLayout(rr)
        opts.addWidget(self.range_box)
        self.hint = QLabel("")
        self.hint.setObjectName("Muted")
        self.hint.setWordWrap(True)
        # the hint keeps its text height; spare height goes to the LABELS table
        self.hint.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        opts.addWidget(self.hint)
        # in a widget that never grows: spare height goes to the LABELS table (a bare layout
        # with a word-wrapped label takes a share of it through Qt's height-for-width path)
        options = QWidget()
        options.setLayout(opts)
        options.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        lay.addWidget(options)
        self.unit = "mL"   # of the size column
        self.volume = True  # False for a 2D image: no 3D options
        self.tool = "brush"
        self.set_tool("brush")

    # ------------------------------------------------------------ labels
    def set_labels(self, rows: list[LabelRow], volumes: dict[int, float], can_add: bool,
                   unit: str = "mL"):
        """`volumes`: each label's size in `unit` (mL, mm² or px)."""
        self.unit = unit
        self.table.horizontalHeaderItem(2).setText(unit)
        known = {r.value for r in rows}
        self.rows = sorted(rows, key=lambda r: (r.group or "", r.value))
        self.volumes = volumes
        self.can_add = can_add
        self.hidden &= known
        self.locked &= known
        if self.active not in known:
            self.active = self.rows[0].value if self.rows else None
        self.btn_add.setVisible(can_add)
        self.search_box.setVisible(len(self.rows) > 9)
        self.empty.setVisible(not self.rows)
        self.empty.setText("No labels yet. Add the first label to start painting." if can_add
                           else "No labels: labeling needs a project with a label schema.")
        self.table.setVisible(bool(self.rows))
        self._build()

    def _build(self):
        self.table.setRowCount(len(self.rows))
        for r, row in enumerate(self.rows):
            key = self.table.item_at(r, 0, str(r + 1) if r < 9 else "", mono=True)
            key.setData(ROLE_VALUE, row.value)
            key.setForeground(QColor(self.t.muted))
            key.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            text = row.name + (f"  ·  {row.group}" if row.group else "")
            name = self.table.item_at(r, 1, text)
            name.setData(Qt.ItemDataRole.DecorationRole, _swatch(row.color))
            name.setToolTip(f"{row.name} (value {row.value})"
                            + (f", group {row.group}" if row.group else ""))
            vol = self.volumes.get(row.value)
            ml = self.table.item_at(r, 2, "–" if not vol else theme.fmt_size(vol, self.unit),
                                    mono=True,
                                    align=Qt.AlignmentFlag.AlignVCenter
                                    | Qt.AlignmentFlag.AlignRight)
            if not vol:
                ml.setToolTip("No voxels yet")
                ml.setForeground(QColor(self.t.muted))
            self._icon_cell(r, 3, "eye-off" if row.value in self.hidden else "eye",
                            "Hidden: click to show" if row.value in self.hidden
                            else "Shown: click to hide", row.value in self.hidden)
            self._icon_cell(r, 4, "lock" if row.value in self.locked else "unlock",
                            "Locked: click to unlock" if row.value in self.locked
                            else "Click to lock", row.value not in self.locked)
        self.table.viewport().update()
        self._filter(self.search.text())

    def _icon_cell(self, r: int, c: int, name: str, tip: str, dim: bool):
        it = QTableWidgetItem()
        it.setData(Qt.ItemDataRole.DecorationRole,
                   theme.icon(name, self.t.muted if dim else self.t.text, 14))
        it.setToolTip(tip)
        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.setItem(r, c, it)

    def set_volume_tools(self, on: bool):
        """3D options only for volumes."""
        self.volume = on
        self.set_tool(self.tool)

    def set_volumes(self, volumes: dict[int, float]):
        self.volumes = volumes
        for r, row in enumerate(self.rows):
            vol = volumes.get(row.value)
            it = self.table.item(r, 2)
            it.setText("–" if not vol else theme.fmt_size(vol, self.unit))
            it.setForeground(QColor(self.t.text if vol else self.t.muted))

    def set_active(self, value: int):
        if any(r.value == value for r in self.rows):
            self.active = value
            row = next(i for i, r in enumerate(self.rows) if r.value == value)
            self.table.selectRow(row)
            self.table.viewport().update()
            self.activeChanged.emit(value)

    def pick_key(self, n: int) -> bool:
        """Number key n (1-based) picks the n-th label as listed."""
        if 1 <= n <= min(len(self.rows), 9):
            self.set_active(self.rows[n - 1].value)
            return True
        return False

    def _clicked(self, row: int, col: int):
        value = self.rows[row].value
        if col == 3:
            self.hidden ^= {value}
            self._build()
            self.visibilityChanged.emit(self.visible())
        elif col == 4:
            self.locked ^= {value}
            self._build()
            self.locksChanged.emit(set(self.locked))
        else:
            self.set_active(value)

    def visible(self) -> set[int]:
        return {r.value for r in self.rows} - self.hidden

    def _filter(self, text: str):
        q = text.strip().lower()
        for r, row in enumerate(self.rows):
            hit = not q or q in row.name.lower() or q in (row.group or "").lower() \
                or q == str(row.value)
            self.table.setRowHidden(r, not hit)

    def _pick_first_match(self):
        for r, row in enumerate(self.rows):
            if not self.table.isRowHidden(r):
                self.set_active(row.value)
                self.search.clear()
                return

    def focus_search(self):
        if self.search_box.isVisible():
            self.search.setFocus()
            self.search.selectAll()

    # ------------------------------------------------------------ tool options
    def set_tool(self, tool: str):
        self.tool = tool
        self.tool_header.setText(TOOL_TEXT[tool])
        sized = tool in ("brush", "eraser")
        for w in (self.size_caption, self.size_slider, self.size_text):
            w.setVisible(sized)
        for w in (self.tol_caption, self.tol_slider, self.tol_text):
            w.setVisible(tool == "grow")
        self.three_d.setVisible(tool in ("brush", "eraser", "grow") and self.volume)
        self.three_d.setText("Grow in 3D, across slices  (D)" if tool == "grow"
                             else "3D ball across slices  (D)")
        self.overwrite.setVisible(tool in ("brush", "eraser", "fill", "grow"))
        self.overwrite.setText("Erase other labels too" if tool == "eraser"
                               else "Paint over other labels")
        ranged = tool in ("brush", "eraser", "fill")
        self.range_on.setVisible(ranged)
        self.range_box.setVisible(ranged)
        self._range_toggled(self.range_on.isChecked(), emit=False)
        self.hint.setText({
            "brush": "Drag to paint in the slice. [ ] size · Shift+drag moves the crosshair.",
            "eraser": "Drag to erase the active label. [ ] size.",
            "fill": "Click inside a closed outline to fill it in this slice.",
            "grow": "Click a structure: connected voxels of similar intensity get the active "
                    "label. Ctrl+Z if it leaks, then lower the tolerance.",
            "pointer": "Click to move the crosshair, or click an object to select it: drag "
                       "moves it, its handles reshape it, Delete removes it, a number key "
                       "relabels it.",
            "box": "Drag in a slice to draw a box with the active label. It covers whole "
                   "pixels.",
            "point": "Click to place a point with the active label.",
            "polygon": "Click the corners. Double click, Enter or a click on the first point "
                       "closes it. Backspace removes the last point, Esc cancels.",
            "polyline": "Click the points. Double click or Enter ends it. Backspace removes "
                        "the last point, Esc cancels.",
        }[tool])

    def _range_toggled(self, on: bool, emit: bool = True):
        for w in (self.range_lo, self.range_hi, self.range_to, self.btn_sample):
            w.setEnabled(on)
        if emit:
            self.rangeChanged.emit()

    def set_range(self, lo: float, hi: float):
        for sb, v in ((self.range_lo, lo), (self.range_hi, hi)):
            sb.blockSignals(True)
            sb.setValue(v)
            sb.blockSignals(False)
        self.rangeChanged.emit()

    def window(self) -> tuple[float, float] | None:
        """The intensity range when range limiting is on, else None."""
        if not self.range_on.isChecked():
            return None
        lo, hi = self.range_lo.value(), self.range_hi.value()
        return (min(lo, hi), max(lo, hi))

    def set_tolerance_text(self, text: str):
        self.tol_text.setText(text)

    # ------------------------------------------------------------ label operations
    def _menu(self, pos):
        row = self.table.rowAt(pos.y())
        if row < 0:
            return
        value = self.rows[row].value
        name = self.rows[row].name
        m = QMenu(self)
        m.addAction(f"Keep the largest piece of {name}",
                    lambda: self.opRequested.emit("keep_largest", value, 0))
        m.addAction("Remove small pieces…",
                    lambda: self.opRequested.emit("remove_small", value, 0))
        m.addAction(f"Fill holes of {name} (Shift+H)",
                    lambda: self.opRequested.emit("fill_holes", value, 0))
        merge = m.addMenu(f"Merge {name} into")
        for r in self.rows:
            if r.value != value:
                merge.addAction(_swatch(r.color), r.name,
                                lambda t=r.value: self.opRequested.emit("merge", value, t))
        merge.setEnabled(len(self.rows) > 1)
        m.addSeparator()
        m.addAction(f"Clear {name} in this case",
                    lambda: self.opRequested.emit("clear", value, 0))
        m.exec(self.table.viewport().mapToGlobal(pos))

    def set_size_text(self, text: str):
        self.size_text.setText(text)

    def set_tokens(self, t: theme.Tokens):
        self.t = t
        self._build()


def _swatch(color: str):
    from PySide6.QtGui import QPixmap

    pm = QPixmap(QSize(20, 20))
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawRect(3, 3, 14, 14)
    p.end()
    pm.setDevicePixelRatio(2.0)
    return pm
