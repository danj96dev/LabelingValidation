"""Processing location (local or a mivt server) and the consent asked before files are sent.

Settings live in QSettings ("mivt"). The server token is stored there in plain text, readable by
the signed-in user only; use a per-user token so it can be revoked.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
)

from mivt_core.remote import RemoteProvider, TransferAuthorization, normalize_url
from mivt_desktop.theme import mono_font


@dataclass
class Location:
    kind: str = "local"  # "local" | "remote"
    url: str = ""
    token: str = ""

    @classmethod
    def load(cls) -> Location:
        s = QSettings("mivt", "mivt")
        loc = cls(str(s.value("processing/kind", "local")), str(s.value("processing/url", "")),
                  str(s.value("processing/token", "")))
        return loc if loc.kind == "remote" and loc.url and loc.token else cls()

    def save(self) -> None:
        s = QSettings("mivt", "mivt")
        s.setValue("processing/kind", self.kind)
        s.setValue("processing/url", self.url)
        s.setValue("processing/token", self.token)

    @property
    def host(self) -> str:
        return self.url.split("://", 1)[-1]


class LocationDialog(QDialog):
    """Choose where verification runs. Switching never moves running jobs."""

    def __init__(self, current: Location, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Processing location")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        self.local = QRadioButton("This computer: no data leaves it")
        self.remote = QRadioButton("A mivt server: input files are sent there, after you agree")
        group = QButtonGroup(self)
        for b in (self.local, self.remote):
            group.addButton(b)
            lay.addWidget(b)
        form = QFormLayout()
        form.setContentsMargins(24, 4, 0, 4)
        self.url = QLineEdit(current.url)
        self.url.setPlaceholderText("https://mivt.example.org")
        self.token = QLineEdit(current.token)
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.token.setPlaceholderText("bearer token from your server administrator")
        form.addRow("Server", self.url)
        form.addRow("Token", self.token)
        lay.addLayout(form)
        self.test = QPushButton("Test connection")
        self.test.clicked.connect(self._test)
        self.result = QLabel("")
        self.result.setWordWrap(True)
        lay.addWidget(self.test, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.result)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        (self.remote if current.kind == "remote" else self.local).setChecked(True)
        self.remote.toggled.connect(self._sync)
        self._sync()

    def _sync(self):
        on = self.remote.isChecked()
        for w in (self.url, self.token, self.test):
            w.setEnabled(on)

    def _check(self) -> RemoteProvider | None:
        try:
            p = RemoteProvider(normalize_url(self.url.text()), self.token.text().strip())
        except ValueError as e:
            self.result.setText(str(e))
            return None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            h = p.health()
            ops = p.capabilities()
            self.result.setText(f"Connected to {h['server_id']} (mivt {h['version']}), "
                                f"{len(ops)} operations.")
            return p
        except Exception as e:  # noqa: BLE001 - shown to the user
            self.result.setText(f"Not connected: {e}")
            return None
        finally:
            QApplication.restoreOverrideCursor()

    def _test(self):
        p = self._check()
        if p:
            p.close()

    def _accept(self):
        if self.remote.isChecked():
            p = self._check()
            if p is None:
                return  # stay open: the message says why
            p.close()
        self.accept()

    def location(self) -> Location:
        if self.local.isChecked():
            return Location()
        return Location("remote", normalize_url(self.url.text()), self.token.text().strip())


def ask_transfer(parent, url: str, files: list[Path]) -> TransferAuthorization | None:
    """Show exactly what would be sent where. Cancel is the default."""
    files = sorted(set(files))
    total = sum(f.stat().st_size for f in files if f.is_file())
    d = QDialog(parent)
    d.setWindowTitle("Send files to server?")
    d.setMinimumWidth(480)
    lay = QVBoxLayout(d)
    head = QLabel(f"<b>{len(files)} file{'s' * (len(files) != 1)} "
                  f"({total / 2**20:.1f} MB)</b> will be sent to <b>{url}</b> for processing. "
                  "Files the server already has are not sent again. Only file names are "
                  "sent, not folder paths.")
    head.setWordWrap(True)
    lay.addWidget(head)
    shown = files[:12]
    body = "\n".join(f"{f.parent.name}/{f.name}" for f in shown)
    if len(files) > len(shown):
        body += f"\n… and {len(files) - len(shown)} more"
    listing = QLabel(body)
    listing.setFont(mono_font())
    listing.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    lay.addWidget(listing)
    remember = QCheckBox("Don't ask again for this server until I quit")
    lay.addWidget(remember)
    buttons = QDialogButtonBox()
    send = buttons.addButton(f"Send {len(files)} file{'s' * (len(files) != 1)}",
                             QDialogButtonBox.ButtonRole.AcceptRole)
    cancel = buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
    send.setAutoDefault(False)
    cancel.setDefault(True)
    buttons.accepted.connect(d.accept)
    buttons.rejected.connect(d.reject)
    lay.addWidget(buttons)
    if d.exec() != QDialog.DialogCode.Accepted:
        return None
    if remember.isChecked():
        return TransferAuthorization(destination=normalize_url(url))
    return TransferAuthorization.for_files(url, files)
