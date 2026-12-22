"""Overview ruler: a slim strip beside each slice view, like a code editor's scrollbar marks.

One position per slice (top = highest index). It shows:
- a muted band where any label is present,
- missed voxels (reference only) as full-width red marks,
- extra voxels (prediction only) as right-half amber marks, so the two differ in shape,
  not only in hue,
- the current slice as a blue caret.
Click or drag to jump.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from mivt_desktop import theme

WIDTH = 12


class OverviewRuler(QWidget):
    sliceRequested = Signal(int, int)  # axis, index

    def __init__(self, axis: int, tokens: theme.Tokens, parent=None):
        super().__init__(parent)
        self.axis = axis
        self.t = tokens
        self.n = 0
        self.missed = self.extra = self.extent = np.zeros(0)
        self.current = 0
        self.setFixedWidth(WIDTH)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Disagreement by slice: red = missed, amber = extra. Click to jump.")

    def sizeHint(self) -> QSize:
        return QSize(WIDTH, 200)

    def set_tokens(self, t: theme.Tokens):
        self.t = t
        self.update()

    def set_data(self, missed: np.ndarray, extra: np.ndarray, extent: np.ndarray):
        self.n = len(extent)
        self.missed, self.extra, self.extent = missed, extra, extent
        self.update()

    def set_current(self, index: int):
        self.current = index
        self.update()

    def _y(self, i: int) -> float:
        h = self.height() - 4
        return 2 + (self.n - 1 - i) / max(self.n - 1, 1) * h

    def paintEvent(self, _ev):
        # The ruler belongs to the image well, so it uses the graphite tokens in both themes.
        g = theme.GRAPHITE
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(g.well))
        p.setPen(QColor(g.seam))
        p.drawLine(0, 0, 0, self.height())
        if self.n == 0:
            return
        w = self.width()
        step = (self.height() - 4) / max(self.n - 1, 1)
        band = QColor(g.muted)
        band.setAlphaF(0.22)
        for i in np.flatnonzero(self.extent):
            p.fillRect(QRectF(2, self._y(i) - step / 2, w - 3, step + 0.5), band)
        red, amber = QColor(theme.MISSED), QColor(theme.EXTRA)
        for i in np.flatnonzero(self.missed):
            p.fillRect(QRectF(2, self._y(i) - 1.5, w - 3, 3), red)
        for i in np.flatnonzero(self.extra):
            p.fillRect(QRectF(w / 2 + 1, self._y(i) - 1.5, w / 2 - 2, 3), amber)
        y = self._y(self.current)
        blue = QColor(g.blue)
        p.fillRect(QRectF(1, y - 1, w - 1, 2), blue)
        p.setBrush(blue)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(QPolygonF([QPointF(1, y - 4), QPointF(5, y), QPointF(1, y + 4)]))

    def _request(self, y: float):
        if self.n == 0:
            return
        h = self.height() - 4
        i = round(self.n - 1 - (y - 2) / max(h, 1) * (self.n - 1))
        self.sliceRequested.emit(self.axis, int(np.clip(i, 0, self.n - 1)))

    def mousePressEvent(self, ev):
        self._request(ev.position().y())

    def mouseMoveEvent(self, ev):
        if ev.buttons() & Qt.MouseButton.LeftButton:
            self._request(ev.position().y())
