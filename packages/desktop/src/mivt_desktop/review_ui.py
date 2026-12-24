"""Review and history for project cases: the lower part of the right column.

The panel only shows a case and emits requests. MainWindow carries them out against the
project (mivt_core.project), which owns every rule (who may decide what, and when).
"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from mivt_core.project import STATE_TEXT, ProjectCase
from mivt_desktop import theme
from mivt_desktop.panels import _rule, _Table, header

KIND_TEXT = {"submit": "submitted", "accept": "accepted", "needs_fix": "needs fix",
             "reopen": "reopened", "comment": "commented"}


def when(iso: str) -> str:
    """Local time: 14:32 today, otherwise 22 Dec 14:32."""
    t = datetime.fromisoformat(iso).astimezone()
    return t.strftime("%H:%M") if t.date() == datetime.now().astimezone().date() \
        else t.strftime("%d %b %H:%M")


def tool_text(tool: str) -> str:
    return {"import:prediction": "prediction", "external": "external file",
            "dicom-seg": "DICOM SEG", "dicom-rtstruct": "DICOM RTSTRUCT",
            "import:coco": "COCO", "mivt-edit": "edited",
            "mivt-edit:recovered": "edited (recovered)"}.get(
        tool, tool)


class ReviewPanel(QWidget):
    """REVIEW (state, last note, actions) and HISTORY (versions) for the current case."""

    actionRequested = Signal(str)         # submit | accept | needs_fix | reopen | comment
    locationRequested = Signal(tuple)     # LPS mm of the note's position
    compareRequested = Signal(str)        # an older version, compared with the latest
    compareEnded = Signal()

    def __init__(self, tokens: theme.Tokens, parent=None):
        super().__init__(parent)
        self.t = tokens
        self.setObjectName("Panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(_rule())
        lay.addWidget(header("Review"))

        box = QVBoxLayout()
        box.setContentsMargins(12, 0, 12, 10)
        box.setSpacing(4)
        row = QHBoxLayout()
        self.state = QLabel("")
        self.state.setObjectName("ReviewState")
        f = theme.ui_font()
        f.setPointSizeF(11)
        self.state.setFont(f)
        row.addWidget(self.state)
        row.addStretch()
        self.meta = QLabel("")
        self.meta.setObjectName("Muted")
        row.addWidget(self.meta)
        box.addLayout(row)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(self.note)
        self.note_by = QLabel("")
        self.note_by.setObjectName("Muted")
        box.addWidget(self.note_by)
        self.goto = QPushButton("")
        self.goto.setObjectName("Link")
        self.goto.setCursor(Qt.CursorShape.PointingHandCursor)
        self.goto.setFont(theme.mono_font(8.5))
        self.goto.clicked.connect(lambda: self._loc and self.locationRequested.emit(self._loc))
        box.addWidget(self.goto, 0, Qt.AlignmentFlag.AlignLeft)
        self._loc: tuple | None = None

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.setContentsMargins(0, 6, 0, 0)
        self.btn: dict[str, QPushButton] = {}
        for key, text, tip in (
                ("comment", "Comment", "Add a comment (Ctrl+M)"),
                ("reopen", "Reopen", "Reopen this accepted case"),
                ("needs_fix", "Needs fix", "Send the case back with a note (Ctrl+Shift+F)"),
                ("submit", "Submit", "Submit the latest version for review (Ctrl+Enter)"),
                ("accept", "Accept", "Accept this case (Ctrl+Shift+A)")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _=False, k=key: self.actionRequested.emit(k))
            buttons.addWidget(b)
            self.btn[key] = b
        self.btn["submit"].setObjectName("Primary")
        self.btn["accept"].setObjectName("Primary")
        box.addLayout(buttons)
        lay.addLayout(box)

        lay.addWidget(_rule())
        self.history_header = header("History")
        lay.addWidget(self.history_header)
        self.history = _Table(["Version", "By", "Made with", "Time"], right=(3,))
        hh = self.history.horizontalHeader()
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for col, w in ((0, 58), (1, 80), (3, 86)):
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.history.setColumnWidth(col, w)
        self.history.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.history.itemSelectionChanged.connect(self._selection)
        self.history.cellDoubleClicked.connect(lambda r, _c: self._compare_row(r))
        lay.addWidget(self.history)
        self.btn_compare = QPushButton("")
        self.btn_compare.setObjectName("Link")
        self.btn_compare.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_compare.setToolTip("Show what changed between the selected version and the "
                                    "latest (double-click a version does the same)")
        self.btn_compare.clicked.connect(lambda: self._compare_row(self._selected_row()))
        cb = QHBoxLayout()
        cb.setContentsMargins(12, 4, 12, 8)
        cb.addWidget(self.btn_compare)
        cb.addStretch()
        self.compare_link = QWidget()
        self.compare_link.setLayout(cb)
        lay.addWidget(self.compare_link)
        self._versions: list[str] = []      # newest first, as listed

        # what changed between two versions, while comparing
        self.compare_box = QWidget()
        cl = QVBoxLayout(self.compare_box)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)          # the rule above HISTORY separates it from REVIEW
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 12, 0)
        self.compare_header = header("Changes")
        top.addWidget(self.compare_header)
        self.compare_pair = QLabel("")
        self.compare_pair.setFont(theme.mono_font(8.5))
        top.addWidget(self.compare_pair)
        top.addStretch()
        self.btn_stop = QPushButton("Stop comparing  (Esc)")
        self.btn_stop.setObjectName("Link")
        self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop.clicked.connect(self.compareEnded)
        top.addWidget(self.btn_stop)
        cl.addLayout(top)
        self.compare_table = _Table(["Label", "Before", "After", "Dice"], right=(1, 2, 3))
        ch = self.compare_table.horizontalHeader()
        ch.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, w in ((1, 70), (2, 70), (3, 56)):
            ch.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.compare_table.setColumnWidth(col, w)
        cl.addWidget(self.compare_table)
        self.compare_note = QLabel("")
        self.compare_note.setObjectName("Muted")
        self.compare_note.setWordWrap(True)
        self.compare_note.setContentsMargins(12, 4, 12, 10)
        cl.addWidget(self.compare_note)
        self.compare_box.setVisible(False)
        lay.addWidget(self.compare_box)
        self.empty_history = QLabel("No versions yet. The first save creates v0001.")
        self.empty_history.setObjectName("Muted")
        self.empty_history.setWordWrap(True)
        self.empty_history.setContentsMargins(12, 2, 12, 12)
        lay.addWidget(self.empty_history)

    def set_tokens(self, t):
        self.t = t

    def show_case(self, c: ProjectCase):
        st = c.state
        self.state.setText(f"{_GLYPH[st]}  {STATE_TEXT[st]}")
        self.state.setProperty("review", st)
        self.state.style().unpolish(self.state)
        self.state.style().polish(self.state)
        d = c.last_decision
        self.meta.setText(f"{d.author} · {when(d.time)}" if d else
                          (f"{c.latest.id} · {when(c.latest.time)}" if c.latest else ""))
        n = c.last_note
        self.note.setVisible(n is not None)
        self.note_by.setVisible(n is not None)
        if n:
            self.note.setText(n.text)
            self.note_by.setText(f"{n.author}, {KIND_TEXT[n.kind]} {when(n.time)}"
                                 + (f" on {n.version}" if n.version else ""))
        self._loc = tuple(n.location_mm) if n and n.location_mm else None
        self.goto.setVisible(self._loc is not None)
        if self._loc:
            self.goto.setText("→ go to {:.0f}, {:.0f}, {:.0f} mm".format(*self._loc))

        show = {"unlabeled": (), "in_progress": ("comment", "submit"),
                "needs_fix": ("comment", "submit"), "submitted": ("comment", "needs_fix", "accept"),
                "accepted": ("comment", "reopen")}[st]
        for k, b in self.btn.items():
            b.setVisible(k in show)
        self.btn["submit"].setText("Resubmit" if st == "needs_fix" else "Submit")

        self.history.setRowCount(len(c.versions))
        self._versions = [v.id for v in reversed(c.versions)]
        for r, v in enumerate(reversed(c.versions)):
            vid = self.history.item_at(r, 0, v.id, mono=True)
            if r == 0:
                f = theme.mono_font()
                f.setBold(True)
                vid.setFont(f)
            self.history.item_at(r, 1, v.author)
            made = self.history.item_at(r, 2, tool_text(v.tool))
            made.setToolTip(f"{v.tool}\nsha256 {v.sha256}" + (f"\n{v.note}" if v.note else ""))
            self.history.item_at(r, 3, when(v.time), mono=True,
                                 align=Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        rows = min(len(c.versions), 5)
        self.history.setFixedHeight(28 + 26 * max(rows, 1))
        self.history.setVisible(bool(c.versions) and not self.compare_box.isVisible())
        self.empty_history.setVisible(not c.versions)
        self.history.blockSignals(True)
        self.history.clearSelection()
        if len(c.versions) > 1:
            self.history.selectRow(1)  # the version before the latest
        self.history.blockSignals(False)
        self._selection()

    # ------------------------------------------------------------ comparing versions
    def _selected_row(self) -> int:
        rows = self.history.selectionModel().selectedRows()
        return rows[0].row() if rows else -1

    def _selection(self):
        r = self._selected_row()
        ok = 0 < r < len(self._versions) and not self.compare_box.isVisible()
        self.compare_link.setVisible(ok)
        if ok:
            self.btn_compare.setText(f"Compare {self._versions[r]} with {self._versions[0]}")

    def _compare_row(self, r: int):
        if 0 < r < len(self._versions):
            self.compareRequested.emit(self._versions[r])

    def show_compare(self, old: str, new: str, rows: list[tuple[str, str, dict]],
                     unit: str = "mL", objects: tuple[int, int] | None = None):
        """rows: (label name, colour, label_diff entry in `unit`). `objects`: how many
        objects each version has, when either has any."""
        f = lambda v: theme.fmt_size(v, unit)  # noqa: E731
        self.compare_pair.setText(f"{old} → {new}")
        self.compare_table.setRowCount(len(rows))
        changed = 0
        for r, (name, color, d) in enumerate(rows):
            it = self.compare_table.item_at(r, 0, name)
            it.setData(Qt.ItemDataRole.DecorationRole, _dot(color))
            tip = f"added {f(d['added'])} {unit}, removed {f(d['removed'])} {unit}"
            it.setToolTip(tip)
            right = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
            self.compare_table.item_at(r, 1, f(d["old"]), mono=True, align=right)
            self.compare_table.item_at(r, 2, f(d["new"]), mono=True, align=right)
            dice = self.compare_table.item_at(r, 3, f"{d['dice']:.3f}", mono=True, align=right)
            dice.setToolTip(tip)
            changed += d["dice"] < 1.0
        self.compare_table.setFixedHeight(28 + 26 * max(min(len(rows), 6), 1))
        self.compare_note.setText(
            ("No label changed" if not changed else
             f"{changed} label{'s' * (changed != 1)} changed")
            + f" · {unit} · amber = added in {new}, red = removed"
            + (f" · objects {objects[0]} → {objects[1]}" if objects else ""))
        self.compare_note.setToolTip(
            f"In the views, amber hatching marks voxels added in {new} and red hatching voxels "
            f"removed since {old}. The strip beside each view marks the slices that changed.")
        self.compare_box.setVisible(True)
        self.history.setVisible(False)   # the header names both versions
        self.history_header.setVisible(False)
        self._selection()

    def hide_compare(self):
        self.compare_box.setVisible(False)
        self.history.setVisible(bool(self._versions))
        self.history_header.setVisible(True)
        self._selection()


def _dot(color: str):
    from PySide6.QtGui import QColor, QPainter, QPixmap

    pm = QPixmap(20, 20)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawRect(3, 3, 14, 14)
    p.end()
    pm.setDevicePixelRatio(2.0)
    return pm


_GLYPH = {"unlabeled": "○", "in_progress": "◐", "submitted": "●", "needs_fix": "▲",
          "accepted": "✓"}


class NoteDialog(QDialog):
    """Text for a decision or comment, optionally pinned to the current crosshair position."""

    def __init__(self, title: str, prompt: str, required: bool, position_mm, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(440)
        self.required = required
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lab = QLabel(prompt)
        lab.setWordWrap(True)
        lay.addWidget(lab)
        self.text = QPlainTextEdit()
        self.text.setFixedHeight(96)
        self.text.setTabChangesFocus(True)
        lay.addWidget(self.text)
        self.pin = QCheckBox("Attach the crosshair position ({:.0f}, {:.0f}, {:.0f} mm)".format(
            *position_mm) if position_mm else "Attach the crosshair position")
        self.pin.setChecked(position_mm is not None)
        self.pin.setEnabled(position_mm is not None)
        lay.addWidget(self.pin)
        self._pos = position_mm
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                              | QDialogButtonBox.StandardButton.Cancel)
        self.ok = bb.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText(title)
        self.ok.setObjectName("Primary")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.text.textChanged.connect(self._check)
        self._check()
        self.text.setFocus()

    def _check(self):
        self.ok.setEnabled(not self.required or bool(self.text.toPlainText().strip()))

    def values(self) -> tuple[str, tuple | None]:
        return (self.text.toPlainText().strip(),
                tuple(self._pos) if self.pin.isChecked() and self._pos else None)
