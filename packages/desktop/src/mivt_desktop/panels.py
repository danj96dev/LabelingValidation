"""Side panels: the case queue (left) and the inspector (right). Hairline-divided, no cards."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mivt_desktop import theme

ROLE_STATE = Qt.ItemDataRole.UserRole + 1
ROLE_REVIEW = Qt.ItemDataRole.UserRole + 2


def header(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("Header")
    lab.setFont(theme.header_font())
    return lab


def paint_state(p: QPainter, rect: QRectF, state: str, t: theme.Tokens):
    """Verdict marks differ by shape, not only colour: pass = ring, fail = solid diamond,
    error = cross, running = arc, not run = short dash."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    c = rect.center()
    r = 4.5
    if state == "pass":
        p.setPen(QPen(QColor(t.green), 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, r, r)
    elif state == "fail":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor(t.red)))
        p.drawPolygon(QPolygonF([c + QRectF(0, -r - 1, 0, 0).topLeft(),
                                 c + QRectF(r + 1, 0, 0, 0).topLeft(),
                                 c + QRectF(0, r + 1, 0, 0).topLeft(),
                                 c + QRectF(-r - 1, 0, 0, 0).topLeft()]))
    elif state == "error":
        p.setPen(QPen(QColor(t.amber), 1.6))
        p.drawLine(c.x() - r, c.y() - r, c.x() + r, c.y() + r)
        p.drawLine(c.x() - r, c.y() + r, c.x() + r, c.y() - r)
    elif state in ("running", "queued"):
        p.setPen(QPen(QColor(t.blue), 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        span = 270 if state == "running" else 90
        p.drawArc(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), 90 * 16, -span * 16)
    else:
        p.setPen(QPen(QColor(t.muted), 1.4))
        p.drawLine(c.x() - 3, c.y(), c.x() + 3, c.y())
    p.restore()


def paint_severity(p: QPainter, c, severity: str, t: theme.Tokens):
    """Finding severity by shape: error = solid diamond, warning = triangle, info = ring."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r = 4.0
    if severity == "error":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor(t.red)))
        p.drawPolygon(QPolygonF([QPointF(c.x(), c.y() - r - 1), QPointF(c.x() + r + 1, c.y()),
                                 QPointF(c.x(), c.y() + r + 1), QPointF(c.x() - r - 1, c.y())]))
    elif severity == "warning":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor(t.amber)))
        p.drawPolygon(QPolygonF([QPointF(c.x(), c.y() - r - 0.5),
                                 QPointF(c.x() + r + 0.5, c.y() + r),
                                 QPointF(c.x() - r - 0.5, c.y() + r)]))
    else:
        p.setPen(QPen(QColor(t.muted), 1.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, r - 0.5, r - 0.5)
    p.restore()


class SeverityDelegate(QStyledItemDelegate):
    """Shape mark, then the severity word in its colour."""

    def __init__(self, tokens, parent=None):
        super().__init__(parent)
        self.t = tokens

    def paint(self, p, option, index):
        sev = index.data(Qt.ItemDataRole.DisplayRole) or ""
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        opt.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, p, opt.widget)
        rect = QRectF(option.rect)
        paint_severity(p, QPointF(rect.left() + 10, rect.center().y()), sev, self.t)
        p.save()
        p.setPen(QColor({"error": self.t.red, "warning": self.t.amber}.get(sev, self.t.muted)))
        p.drawText(rect.adjusted(20, 0, 0, 0),
                   int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), sev)
        p.restore()


class StateDelegate(QStyledItemDelegate):
    def __init__(self, tokens, parent=None):
        super().__init__(parent)
        self.t = tokens

    def paint(self, p, option, index):
        super().paint(p, option, index)
        paint_state(p, QRectF(option.rect), index.data(ROLE_STATE) or "none", self.t)


def review_color(state: str, t: theme.Tokens) -> str:
    return {"submitted": t.blue, "needs_fix": t.amber, "accepted": t.green,
            "in_progress": t.text}.get(state, t.muted)


def paint_review(p: QPainter, c: QPointF, state: str, t: theme.Tokens):
    """Review state by shape, filling up as work advances: unlabeled = ring, in progress =
    half disc, submitted = full disc, needs fix = triangle, accepted = check mark."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    col = QColor(review_color(state, t))
    r = 4.5
    box = QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)
    if state == "needs_fix":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawPolygon(QPolygonF([QPointF(c.x(), c.y() - r - 0.5),
                                 QPointF(c.x() + r + 0.5, c.y() + r),
                                 QPointF(c.x() - r - 0.5, c.y() + r)]))
    elif state == "accepted":
        p.setPen(QPen(col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline(QPolygonF([QPointF(c.x() - r, c.y()), QPointF(c.x() - 1.2, c.y() + r - 1),
                                  QPointF(c.x() + r, c.y() - r + 0.5)]))
    elif state == "submitted":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(box)
    else:
        p.setPen(QPen(col, 1.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(box)
        if state == "in_progress":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(col))
            p.drawPie(box, 90 * 16, 180 * 16)  # left half filled
    p.restore()


class ReviewDelegate(QStyledItemDelegate):
    def __init__(self, tokens, parent=None):
        super().__init__(parent)
        self.t = tokens

    def paint(self, p, option, index):
        super().paint(p, option, index)
        state = index.data(ROLE_REVIEW)
        if state:
            paint_review(p, QRectF(option.rect).center(), state, self.t)


class _Table(QTableWidget):
    def __init__(self, cols: list[str], right: tuple[int, ...] = (), parent=None):
        super().__init__(0, len(cols), parent)
        self.setHorizontalHeaderLabels(cols)
        for i in range(len(cols)):  # headers align with their column's content
            self.horizontalHeaderItem(i).setTextAlignment(
                Qt.AlignmentFlag.AlignVCenter
                | (Qt.AlignmentFlag.AlignRight if i in right else Qt.AlignmentFlag.AlignLeft))
        self.verticalHeader().hide()
        self.setShowGrid(False)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.verticalHeader().setDefaultSectionSize(26)
        self.horizontalHeader().setHighlightSections(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def item_at(self, row: int, col: int, text: str = "", mono: bool = False,
                align=Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft):
        it = QTableWidgetItem(text)
        it.setTextAlignment(align)
        if mono:
            it.setFont(theme.mono_font())
        self.setItem(row, col, it)
        return it


RIGHT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight


class CaseQueue(QWidget):
    caseActivated = Signal(int)

    def __init__(self, tokens: theme.Tokens, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 12, 0)
        top.addWidget(header("Cases"))
        top.addStretch()
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        self.summary.setFont(theme.mono_font(8.5))
        top.addWidget(self.summary)
        lay.addLayout(top)
        self.table = _Table(["#", "Case", "", "", "Dice min"], right=(0, 4))
        self.table.horizontalHeaderItem(2).setToolTip("Review state")
        self.table.horizontalHeaderItem(3).setToolTip("Verification verdict")
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col, w in ((0, 34), (2, 24), (3, 26), (4, 70)):
            h.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(col, w)
        self.delegate = StateDelegate(tokens, self.table)
        self.table.setItemDelegateForColumn(3, self.delegate)
        self.review_delegate = ReviewDelegate(tokens, self.table)
        self.table.setItemDelegateForColumn(2, self.review_delegate)
        self.table.setColumnHidden(2, True)  # shown for projects
        self.table.cellClicked.connect(lambda r, _c: self.caseActivated.emit(r))
        lay.addWidget(self.table, 1)
        self.footer = QLabel("")
        self.footer.setObjectName("Muted")
        self.footer.setWordWrap(True)
        self.footer.setContentsMargins(12, 8, 12, 10)
        self.footer.setVisible(False)
        lay.addWidget(self.footer)

    def set_review(self, states: list[str] | None):
        """Review state per row, or None for a plain dataset (no review column)."""
        self.table.setColumnHidden(2, states is None)
        self.footer.setVisible(states is not None)
        if states is None:
            return
        for r, st in enumerate(states):
            it = self.table.item(r, 2)
            it.setData(ROLE_REVIEW, st)
            it.setToolTip(st.replace("_", " ").capitalize())
        order = (("accepted", "✓ accepted"), ("submitted", "● submitted"),
                 ("needs_fix", "▲ needs fix"), ("in_progress", "◐ in progress"),
                 ("unlabeled", "○ unlabeled"))
        parts = [f"{text} {states.count(k)}".replace(" ", "\u00a0") for k, text in order
                 if states.count(k)]
        self.footer.setText("   ".join(parts))  # wraps only between states
        self.table.viewport().update()

    def set_tokens(self, t):
        self.delegate.t = t
        self.review_delegate.t = t
        for r in range(self.table.rowCount()):
            self.table.item(r, 0).setForeground(QColor(t.muted))
        self.table.viewport().update()

    def set_cases(self, ids: list[str]):
        self.table.setRowCount(len(ids))
        for r, cid in enumerate(ids):
            self.table.item_at(r, 0, str(r + 1), mono=True, align=RIGHT).setForeground(
                QColor(self.delegate.t.muted))
            self.table.item_at(r, 1, cid)
            self.table.item_at(r, 2)
            self.table.item_at(r, 3).setData(ROLE_STATE, "none")
            self.table.item_at(r, 4, "–", mono=True, align=RIGHT)
        self._update_summary()

    def set_current(self, row: int):
        self.table.selectRow(row)
        self.table.scrollToItem(self.table.item(row, 1),
                                QAbstractItemView.ScrollHint.EnsureVisible)

    def set_state(self, row: int, state: str, dice_min: float | None = None):
        self.table.item(row, 3).setData(ROLE_STATE, state)
        if dice_min is not None:
            self.table.item(row, 4).setText(f"{dice_min:.3f}")
        elif state in ("running", "queued", "none", "error"):
            self.table.item(row, 4).setText({"running": "running", "queued": "queued",
                                             "error": "error"}.get(state, "–"))
        self._update_summary()

    def _update_summary(self):
        states = [self.table.item(r, 3).data(ROLE_STATE) for r in range(self.table.rowCount())]
        n = len(states)
        fails = states.count("fail")
        done = sum(s in ("pass", "fail") for s in states)
        self.summary.setText(f"{done}/{n} run · {fails} fail" if n else "")


class Inspector(QWidget):
    findingActivated = Signal(dict)       # finding dict
    reportRequested = Signal()
    labelSelected = Signal(int)
    visibilityChanged = Signal(set)

    def __init__(self, tokens: theme.Tokens, parent=None):
        super().__init__(parent)
        self.t = tokens
        self.setObjectName("Panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        vbox = QVBoxLayout()  # the verdict word heads the panel; no eyebrow above it
        vbox.setContentsMargins(12, 12, 12, 12)
        vbox.setSpacing(2)
        self.verdict = QLabel("Not verified")
        self.verdict.setObjectName("Verdict")
        self.verdict.setProperty("verdict", "none")
        f = theme.ui_font()
        f.setPointSizeF(15)
        f.setWeight(f.Weight.DemiBold)
        self.verdict.setFont(f)
        self.meta = QLabel("Press V to verify this case.")
        self.meta.setObjectName("Muted")
        self.meta.setWordWrap(True)
        vbox.addWidget(self.verdict)
        vbox.addWidget(self.meta)
        self.report_btn = QPushButton("Open report")
        self.report_btn.setObjectName("Link")
        self.report_btn.setToolTip("Open the HTML report for this case (Ctrl+R)")
        self.report_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.report_btn.clicked.connect(self.reportRequested)
        self.report_btn.setVisible(False)
        rb = QHBoxLayout()
        rb.setContentsMargins(0, 4, 0, 0)
        rb.addWidget(self.report_btn)
        rb.addStretch()
        vbox.addLayout(rb)
        lay.addLayout(vbox)
        lay.addWidget(_rule())

        lay.addWidget(header("Labels"))
        self.labels = _Table(["", "Label", "Pred mL", "Ref mL", "Dice", "HD95"], right=(2, 3, 4, 5))
        lh = self.labels.horizontalHeader()
        lh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col, w in ((0, 24), (2, 58), (3, 58), (4, 54), (5, 50)):
            lh.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.labels.setColumnWidth(col, w)
        self.labels.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.labels.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.labels.itemChanged.connect(self._vis_changed)
        self.labels.cellClicked.connect(self._label_clicked)
        self.labels.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        lay.addWidget(self.labels)
        lay.addWidget(_rule())

        # boxes, points, polygons: matched against the reference objects (when verified)
        self.objects_box = QWidget()
        ol = QVBoxLayout(self.objects_box)
        ol.setContentsMargins(0, 0, 0, 0)
        ol.setSpacing(0)
        ol.addWidget(header("Objects"))
        self.objects = _Table(["Label", "Kind", "Match", "Prec", "Recall", "Fit"],
                              right=(2, 3, 4, 5))
        oh = self.objects.horizontalHeader()
        oh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, w in ((1, 52), (2, 58), (3, 42), (4, 46), (5, 52)):
            oh.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.objects.setColumnWidth(col, w)
        self.objects.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.objects.horizontalHeaderItem(5).setToolTip(
            "Boxes and polygons: mean IoU of the matches. Points: mean distance of the "
            "matches.")
        ol.addWidget(self.objects)
        ol.addWidget(_rule())
        self.objects_box.setVisible(False)
        lay.addWidget(self.objects_box)

        lay.addWidget(header("Findings"))
        self.findings = _Table(["", "Sev", "Finding"])
        fh = self.findings.horizontalHeader()
        fh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for col, w in ((0, 34), (1, 76)):
            fh.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.findings.setColumnWidth(col, w)
        self.sev_delegate = SeverityDelegate(tokens, self.findings)
        self.findings.setItemDelegateForColumn(1, self.sev_delegate)
        self.findings.setWordWrap(True)
        self.findings.cellClicked.connect(self._finding_clicked)
        self._finding_data: list[dict] = []
        self.empty_findings = QLabel("No findings yet.")
        self.empty_findings.setObjectName("Muted")
        self.empty_findings.setContentsMargins(12, 4, 12, 12)
        lay.addWidget(self.empty_findings)
        lay.addWidget(self.findings, 1)
        lay.addStretch(0)  # takes the slack only while the findings table is hidden
        self._label_ids: list[int] = []
        self._building = False

    def set_tokens(self, t):
        self.t = t
        self.sev_delegate.t = t

    # --- objects ------------------------------------------------------------------------------
    def set_objects(self, rows: list[dict], length_unit: str = "mm"):
        """One row per label and kind: the result's `objects` entries, or counts only
        (`n_pred`) before verification. Hidden when the case has no objects."""
        self.objects.setRowCount(len(rows))
        right = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight

        def num(v, fmt="{:.2f}"):
            return "–" if v is None else fmt.format(v)

        for r, o in enumerate(rows):
            it = self.objects.item_at(r, 0, o["name"])
            it.setData(Qt.ItemDataRole.DecorationRole, _swatch(o["label"]))
            self.objects.item_at(r, 1, o["kind"])
            matched = (f"{o['matched']}/{o['n_ref']}" if o.get("n_ref") is not None
                       and o.get("matched") is not None else str(o["n_pred"]))
            self.objects.item_at(r, 2, matched, mono=True, align=right).setToolTip(
                f"{o['n_pred']} predicted, {o.get('n_ref', '–')} in the reference")
            self.objects.item_at(r, 3, num(o.get("precision")), mono=True, align=right)
            self.objects.item_at(r, 4, num(o.get("recall")), mono=True, align=right)
            iou = o.get("mean_iou")
            dist = o.get("mean_distance")
            last = num(iou) if iou is not None else num(dist, "{:.1f}")
            cell = self.objects.item_at(r, 5, last, mono=True, align=right)
            if iou is None and dist is not None:
                cell.setToolTip(f"mean distance, {length_unit}")
            for col, key in ((3, "precision"), (4, "recall")):
                v = o.get(key)
                if v is not None and v < 1:
                    self.objects.item(r, col).setForeground(QColor(self.t.red))
        self.objects.setFixedHeight(28 + 26 * max(len(rows), 1))
        self.objects_box.setVisible(bool(rows))

    # --- labels -------------------------------------------------------------------------------
    def set_labels(self, labels: list[int], names: dict[int, str], stats: dict[int, dict],
                   size_unit: str = "mL", length_unit: str = "mm"):
        """stats per label: pred / ref size (in `size_unit`), dice, hd95 (in `length_unit`)."""
        self._building = True
        for col, text in ((2, f"Pred {size_unit}"), (3, f"Ref {size_unit}")):
            self.labels.horizontalHeaderItem(col).setText(text)
        self.labels.horizontalHeaderItem(5).setToolTip(f"95% Hausdorff distance ({length_unit})")
        self._label_ids = labels
        self.labels.setRowCount(len(labels))
        for r, lab in enumerate(labels):
            vis = self.labels.item_at(r, 0)
            vis.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            vis.setCheckState(Qt.CheckState.Checked)
            name = self.labels.item_at(r, 1, names.get(lab, f"label_{lab}"))
            name.setData(Qt.ItemDataRole.DecorationRole, _swatch(lab))
            name.setToolTip(f"{names.get(lab, f'label_{lab}')} (value {lab})")
            s = stats.get(lab, {})
            for col, key in ((2, "pred"), (3, "ref"), (4, "dice"), (5, "hd95")):
                v = s.get(key)
                text = ("–" if v is None else theme.fmt_size(v, size_unit) if col < 4
                        else f"{v:.3f}" if col == 4 else f"{v:.2f}")
                self.labels.item_at(r, col, text, mono=True, align=RIGHT)
            if s.get("dice_fail"):
                self.labels.item(r, 4).setForeground(QColor(self.t.red))
        self.labels.setFixedHeight(28 + 26 * max(len(labels), 1))
        self._building = False

    def visible_labels(self) -> set[int]:
        return {lab for r, lab in enumerate(self._label_ids)
                if self.labels.item(r, 0).checkState() == Qt.CheckState.Checked}

    def _vis_changed(self, item):
        if not self._building and item.column() == 0:
            self.visibilityChanged.emit(self.visible_labels())

    def _label_clicked(self, row, col):
        if col != 0 and row < len(self._label_ids):
            self.labelSelected.emit(self._label_ids[row])

    # --- verdict & findings -------------------------------------------------------------------
    def set_verdict(self, state: str, text: str, meta: str):
        self.verdict.setText(text)
        self.verdict.setProperty("verdict", {"pass": "pass", "fail": "fail"}.get(state, "none"))
        self.verdict.style().unpolish(self.verdict)
        self.verdict.style().polish(self.verdict)
        self.meta.setText(meta)
        self.report_btn.setVisible(state in ("pass", "fail"))

    def set_findings(self, findings: list[dict]):
        order = {"error": 0, "warning": 1, "info": 2}
        self._finding_data = sorted(findings, key=lambda f: order[f["severity"]])
        self.findings.setRowCount(len(self._finding_data))
        colors = {"error": self.t.red, "warning": self.t.amber, "info": self.t.muted}
        for r, f in enumerate(self._finding_data):
            self.findings.item_at(r, 0, f"F{r + 1}", mono=True)
            sev = self.findings.item_at(r, 1, f["severity"])
            sev.setForeground(QColor(colors[f["severity"]]))
            it = self.findings.item_at(r, 2, f["message"])
            it.setToolTip(f"{f['check']}\n{f['message']}" +
                          ("\nClick to jump to the location." if f.get("location_mm") else ""))
        self.findings.resizeRowsToContents()
        self.empty_findings.setVisible(not findings)
        self.findings.setVisible(bool(findings))

    def select_finding(self, row: int):
        if 0 <= row < len(self._finding_data):
            self.findings.selectRow(row)
            self.findingActivated.emit(self._finding_data[row])

    @property
    def finding_count(self) -> int:
        return len(self._finding_data)

    def _finding_clicked(self, row, _col):
        self.select_finding(row)


def _rule() -> QWidget:
    w = QWidget()
    w.setFixedHeight(1)
    w.setObjectName("Rule")
    w.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
    return w


def _swatch(label: int):
    from PySide6.QtGui import QPixmap

    pm = QPixmap(QSize(20, 20))
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(theme.label_color(label)))
    p.drawRect(3, 3, 14, 14)
    p.end()
    pm.setDevicePixelRatio(2.0)
    return pm
