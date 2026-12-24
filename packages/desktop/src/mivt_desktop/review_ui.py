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
            "dicom-seg": "DICOM SEG", "mivt-edit": "edited",
            "mivt-edit:recovered": "edited (recovered)"}.get(
        tool, tool)


class ReviewPanel(QWidget):
    """REVIEW (state, last note, actions) and HISTORY (versions) for the current case."""

    actionRequested = Signal(str)         # submit | accept | needs_fix | reopen | comment
    locationRequested = Signal(tuple)     # LPS mm of the note's position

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
        lay.addWidget(header("History"))
        self.history = _Table(["Version", "By", "Made with", "Time"], right=(3,))
        hh = self.history.horizontalHeader()
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for col, w in ((0, 58), (1, 80), (3, 86)):
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.history.setColumnWidth(col, w)
        self.history.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        lay.addWidget(self.history)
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
        self.history.setVisible(bool(c.versions))
        self.empty_history.setVisible(not c.versions)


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
