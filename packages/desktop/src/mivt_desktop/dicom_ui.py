"""DICOM dialogs: the series of a case when its folder holds several, and exporting a
project as DICOM (optionally pseudonymised)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from mivt_core.dicom import SeriesInfo
from mivt_desktop.panels import _Table

RIGHT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight


class SeriesDialog(QDialog):
    """The series of a folder, largest first; the one in use is selected. Shows what the
    headers say about each series, never patient identifiers."""

    def __init__(self, series: list[SeriesInfo], current: str, locked: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Choose series")
        self.setMinimumWidth(560)
        self.series = series
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        intro = QLabel("This case folder holds several image series. The largest is used unless "
                       "you choose another.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.table = _Table(["#", "Modality", "Description", "Slice", "Images"], right=(3, 4))
        self.table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for col, w in ((0, 40), (1, 80), (3, 64), (4, 64)):
            h.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(col, w)
        self.table.setRowCount(len(series))
        for r, s in enumerate(series):
            self.table.item_at(r, 0, s.series_number or "–", mono=True)
            self.table.item_at(r, 1, s.modality or "DICOM")
            desc = self.table.item_at(r, 2, s.description or "(no description)")
            desc.setToolTip(s.description)
            self.table.item_at(r, 3, f"{float(s.slice_thickness):g} mm"
                               if _number(s.slice_thickness) else "–", mono=True, align=RIGHT)
            self.table.item_at(r, 4, str(len(s.files)), mono=True, align=RIGHT)
        self.table.setFixedHeight(30 + 26 * min(len(series), 8))
        uids = [s.uid for s in series]
        self.table.selectRow(uids.index(current) if current in uids else 0)
        self.table.doubleClicked.connect(lambda _: self.accept())
        lay.addWidget(self.table)
        if locked:
            note = QLabel(locked)
            note.setObjectName("Muted")
            note.setWordWrap(True)
            lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                              | QDialogButtonBox.StandardButton.Cancel)
        ok = bb.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText("Use this series")
        ok.setObjectName("Primary")
        ok.setEnabled(not locked)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.table.setFocus()

    @property
    def uid(self) -> str:
        return self.series[max(self.table.currentRow(), 0)].uid


class ExportDicomDialog(QDialog):
    """Where to export, whether to pseudonymise (on by default), accepted cases only."""

    def __init__(self, n_cases: int, start: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export project as DICOM")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        intro = QLabel(f"Each DICOM case with a version ({n_cases}) is written as its series "
                       "and its latest mask as DICOM SEG, one folder per case.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        row = QHBoxLayout()
        self.folder = QLineEdit(start)
        self.folder.setPlaceholderText("a new, empty folder")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        lay.addLayout(row)
        self.pseudo = QCheckBox("Remove patient identifiers (pseudonymise)")
        self.pseudo.setChecked(True)
        lay.addWidget(self.pseudo)
        self.note = QLabel("Names and IDs become the case id; other identifiers are replaced, "
                           "dates shifted, private tags and free text removed. Text burned "
                           "into the images is not removed.")
        self.note.setObjectName("Muted")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.pseudo.toggled.connect(self.note.setVisible)
        self.accepted_only = QCheckBox("Accepted cases only")
        lay.addWidget(self.accepted_only)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                              | QDialogButtonBox.StandardButton.Cancel)
        self.ok = bb.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText("Export")
        self.ok.setObjectName("Primary")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.folder.textChanged.connect(lambda t: self.ok.setEnabled(bool(t.strip())))
        self.ok.setEnabled(bool(start.strip()))

    def _browse(self):
        path = QFileDialog.getExistingDirectory(self, "Export to", self.folder.text())
        if path:
            self.folder.setText(path)


def _number(text: str) -> bool:
    try:
        return float(text) > 0
    except ValueError:
        return False
