"""Design tokens and the Qt stylesheet. Graphite (dark, default) and daylight (light) variants.

Every colour in the UI comes from here. Accents are for state only:
blue = primary/focus, green = pass, amber = warning / extra voxels, red = error / missed voxels.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication


@dataclass(frozen=True)
class Tokens:
    name: str
    ground: str      # app background
    panel: str       # side panels, bars
    elevated: str    # hover, selected rows, inputs
    seam: str        # 1px dividers
    well: str        # image viewport background
    text: str
    muted: str
    blue: str
    green: str
    amber: str
    red: str
    on_accent: str   # text on a filled accent button


GRAPHITE = Tokens(
    name="graphite", ground="#0D1117", panel="#151A22", elevated="#1B212B", seam="#262C36",
    well="#06080B", text="#E6EDF3", muted="#8B949E", blue="#79C0FF", green="#56D364",
    amber="#E3B341", red="#F47067", on_accent="#0D1117",
)

DAYLIGHT = Tokens(
    name="daylight", ground="#F6F8FA", panel="#FFFFFF", elevated="#EEF1F4", seam="#D0D7DE",
    well="#06080B", text="#1F2328", muted="#59636E", blue="#0969DA", green="#1A7F37",
    amber="#9A6700", red="#CF222E", on_accent="#FFFFFF",
)

# Label colours (ids 1..N cycle). Chosen to stay apart under common colour-vision deficiencies;
# the overlay never relies on them alone (pattern + text carry meaning too).
# Blue (focus, crosshair) and green (pass) sit late so the first labels never read as state.
LABEL_COLORS = ["#B27CE0", "#D96FA6", "#4FC3D9", "#9DB04A", "#7E8CE0", "#4C9BE8", "#3FBF8A",
                "#E8A33D"]

# Agreement overlay roles (fixed across themes; they sit on the dark image well).
MISSED = "#F47067"   # reference only (false negative), hatched
EXTRA = "#E3B341"    # prediction only (false positive), hatched on the opposite diagonal
REF_OUTLINE = "#E6EDF3"


def label_color(label: int) -> str:
    return LABEL_COLORS[(label - 1) % len(LABEL_COLORS)]


def ui_font() -> QFont:
    f = QApplication.font()
    f.setPointSizeF(9.5)
    return f


def mono_font(size: float = 9.0) -> QFont:
    f = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    f.setPointSizeF(size)
    f.setStyleHint(QFont.StyleHint.Monospace)
    return f


def header_font() -> QFont:
    """Panel headers: small, semibold, tracked caps."""
    f = ui_font()
    f.setPointSizeF(8.0)
    f.setWeight(QFont.Weight.DemiBold)
    f.setCapitalization(QFont.Capitalization.AllUppercase)
    f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 112)
    return f


def apply(app: QApplication, t: Tokens) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    roles = {
        QPalette.ColorRole.Window: t.ground, QPalette.ColorRole.WindowText: t.text,
        QPalette.ColorRole.Base: t.panel, QPalette.ColorRole.AlternateBase: t.elevated,
        QPalette.ColorRole.Text: t.text, QPalette.ColorRole.Button: t.panel,
        QPalette.ColorRole.ButtonText: t.text, QPalette.ColorRole.Highlight: t.elevated,
        QPalette.ColorRole.HighlightedText: t.text, QPalette.ColorRole.ToolTipBase: t.elevated,
        QPalette.ColorRole.ToolTipText: t.text, QPalette.ColorRole.PlaceholderText: t.muted,
        QPalette.ColorRole.Link: t.blue,
    }
    for role, c in roles.items():
        pal.setColor(role, QColor(c))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(t.muted))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(t.muted))
    app.setPalette(pal)
    app.setFont(ui_font())
    app.setStyleSheet(stylesheet(t))


def stylesheet(t: Tokens) -> str:
    return f"""
QMainWindow, QWidget#Root {{ background: {t.ground}; }}
QToolTip {{ background: {t.elevated}; color: {t.text}; border: 1px solid {t.seam}; padding: 4px 6px; }}
QWidget#TopBar {{ background: {t.panel}; border-bottom: 1px solid {t.seam}; }}
QWidget#Panel {{ background: {t.panel}; }}
QStatusBar {{ background: {t.panel}; border-top: 1px solid {t.seam}; color: {t.muted}; }}
QStatusBar QLabel {{ color: {t.muted}; padding: 0 8px; }}
QSplitter::handle {{ background: {t.seam}; }}
QWidget#Rule {{ background: {t.seam}; }}
QWidget#Grid {{ background: {t.seam}; }}
QLabel#Header {{ color: {t.muted}; padding: 10px 12px 6px 12px; }}
QLabel#Muted {{ color: {t.muted}; }}
QLabel#CaseTitle {{ color: {t.text}; font-weight: 600; }}
QLabel#Verdict[verdict="pass"] {{ color: {t.green}; }}
QLabel#Verdict[verdict="fail"] {{ color: {t.red}; }}
QLabel#Verdict[verdict="none"] {{ color: {t.muted}; }}
QLabel#ReviewState {{ font-weight: 600; }}
QLabel#ReviewState[review="in_progress"] {{ color: {t.text}; }}
QLabel#ReviewState[review="submitted"] {{ color: {t.blue}; }}
QLabel#ReviewState[review="needs_fix"] {{ color: {t.amber}; }}
QLabel#ReviewState[review="accepted"] {{ color: {t.green}; }}
QLabel#ReviewState[review="unlabeled"] {{ color: {t.muted}; }}
QLineEdit, QPlainTextEdit {{
  background: {t.ground}; color: {t.text}; border: 1px solid {t.seam}; border-radius: 3px;
  padding: 4px 6px; selection-background-color: {t.blue}; selection-color: {t.on_accent};
}}
QLineEdit:focus, QPlainTextEdit:focus {{ border-color: {t.blue}; }}
QDialog {{ background: {t.panel}; }}
QPushButton#Location {{ color: {t.green}; background: transparent; border: 1px solid {t.seam}; border-radius: 3px; padding: 2px 8px; min-height: 0; }}
QPushButton#Location[remote="true"] {{ color: {t.amber}; }}
QPushButton#Location:hover {{ border-color: {t.muted}; }}

QPushButton, QToolButton {{
  background: transparent; color: {t.text}; border: 1px solid {t.seam}; border-radius: 3px;
  padding: 4px 10px; min-height: 18px;
}}
QPushButton:hover, QToolButton:hover {{ background: {t.elevated}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {t.seam}; }}
QPushButton:focus, QToolButton:focus {{ border-color: {t.blue}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {t.muted}; border-color: {t.seam}; }}
QPushButton#Primary {{ background: {t.blue}; color: {t.on_accent}; border-color: {t.blue}; font-weight: 600; }}
QPushButton#Primary:hover {{ background: {QColor(t.blue).lighter(110).name()}; }}
QPushButton#Primary:disabled {{ background: {t.elevated}; color: {t.muted}; border-color: {t.seam}; }}

QPushButton#Link {{ border: none; padding: 0; color: {t.blue}; text-align: left; min-height: 0; }}
QPushButton#Link:hover {{ background: transparent; text-decoration: underline; }}
QPushButton#Link:focus {{ text-decoration: underline; }}

QToolButton#Seg {{ border-radius: 0; border-right-width: 0; padding: 4px 10px; color: {t.muted}; }}
QToolButton#Seg:checked {{ background: {t.elevated}; color: {t.text}; }}
QToolButton#SegLast {{ border-top-left-radius: 0; border-bottom-left-radius: 0; color: {t.muted}; }}
QToolButton#SegLast:checked {{ background: {t.elevated}; color: {t.text}; }}
QToolButton#SegFirst {{ border-top-right-radius: 0; border-bottom-right-radius: 0; border-right-width: 0; color: {t.muted}; }}
QToolButton#SegFirst:checked {{ background: {t.elevated}; color: {t.text}; }}

QTableView, QListView, QTreeView {{
  background: {t.panel}; color: {t.text}; border: none; gridline-color: {t.seam};
  selection-background-color: {t.elevated}; selection-color: {t.text}; outline: 0;
}}
QTableView::item, QListView::item {{ padding: 0 4px; border-bottom: 1px solid {t.seam}; }}
QTableView::item:selected, QListView::item:selected {{ background: {t.elevated}; }}
QHeaderView::section {{
  background: {t.panel}; color: {t.muted}; border: none; border-bottom: 1px solid {t.seam};
  padding: 4px 4px; font-weight: 600;
}}
QScrollBar:vertical {{ background: {t.panel}; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {t.seam}; min-height: 24px; border-radius: 4px; margin: 2px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: {t.panel}; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {t.seam}; min-width: 24px; border-radius: 4px; margin: 2px; }}
QProgressBar {{ background: {t.elevated}; border: none; height: 3px; max-height: 3px; }}
QProgressBar::chunk {{ background: {t.blue}; }}
QMenu {{ background: {t.panel}; color: {t.text}; border: 1px solid {t.seam}; }}
QMenu::item {{ padding: 5px 24px 5px 12px; }}
QMenu::item:selected {{ background: {t.elevated}; }}
QMenu::separator {{ height: 1px; background: {t.seam}; margin: 4px 0; }}
QCheckBox {{ color: {t.text}; }}
QTableView::indicator, QCheckBox::indicator {{
  width: 12px; height: 12px; border: 1px solid {t.muted}; border-radius: 2px; background: transparent;
}}
QTableView::indicator:checked, QCheckBox::indicator:checked {{
  background: {t.blue}; border-color: {t.blue}; image: url({_tick_file(t)});
}}
QTableView::indicator:hover, QCheckBox::indicator:hover {{ border-color: {t.text}; }}
QRadioButton {{ color: {t.text}; spacing: 8px; }}
QRadioButton::indicator {{ width: 12px; height: 12px; border: 1px solid {t.muted}; border-radius: 7px; background: transparent; }}
QRadioButton::indicator:checked {{ border-color: {t.blue}; background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5, stop:0 {t.blue}, stop:0.5 {t.blue}, stop:0.6 transparent); }}
QRadioButton::indicator:hover {{ border-color: {t.text}; }}
QWidget#Rail {{ background: {t.panel}; border-right: 1px solid {t.seam}; }}
QToolButton#Tool {{ border: 1px solid transparent; border-radius: 4px; padding: 0; min-height: 0; }}
QToolButton#Tool:hover {{ background: {t.elevated}; }}
QToolButton#Tool:checked {{ background: {t.elevated}; border-color: {t.seam}; }}
QToolButton#Tool:disabled {{ border-color: transparent; }}
QWidget#RailRule {{ background: {t.seam}; }}
QLabel#EditState {{ color: {t.muted}; }}
QLabel#EditState[dirty="true"] {{ color: {t.amber}; }}
QSlider::groove:horizontal {{ height: 2px; background: {t.seam}; }}
QSlider::sub-page:horizontal {{ background: {t.blue}; }}
QSlider::handle:horizontal {{ width: 10px; height: 10px; margin: -4px 0; border-radius: 5px; background: {t.text}; }}
QMenuBar {{ background: transparent; color: {t.muted}; spacing: 0; }}
QMenuBar::item {{ padding: 4px 8px; border-radius: 3px; }}
QMenuBar::item:selected, QMenuBar::item:pressed {{ background: {t.elevated}; color: {t.text}; }}
"""


def _tick_file(t: Tokens) -> str:
    """Stylesheets take indicator images by path, so the tick SVG is written once per theme."""
    import tempfile
    from pathlib import Path

    d = Path(tempfile.gettempdir()) / "mivt-ui"
    d.mkdir(exist_ok=True)
    f = d / f"tick-{t.name}.svg"
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 12 12" fill="none" '
           f'stroke="{t.on_accent}" stroke-width="1.8" stroke-linecap="round" '
           f'stroke-linejoin="round"><path d="M2.5 6.2 5 8.6l4.5-5"/></svg>')
    if not f.is_file() or f.read_text() != svg:
        f.write_text(svg)
    return f.as_posix()


# --- Icons: authored SVG, one 1.5px stroke, 16px grid. ---------------------------------------

_ICONS = {
    "prev": '<path d="M10 3 5 8l5 5"/>',
    "next": '<path d="m6 3 5 5-5 5"/>',
    "verify": '<path d="M4.5 3v10l8-5z"/>',
    "stop": '<rect x="4" y="4" width="8" height="8" rx="1"/>',
    "folder": '<path d="M2 4.5h4l1.5 1.5H14v6.5H2z"/>',
    # Label mode tool rail
    "pointer": '<path d="M4 2.5v10l2.8-2.6 1.9 4 1.6-.8-1.9-3.9H12z"/>',
    "brush": '<path d="M13.5 2.5 7 9"/><path d="M7 9c-2 0-3 1.2-3 2.6 0 .9-.6 1.6-1.5 1.9 '
             '2.6.8 5.6.2 5.9-2.2z"/>',
    "eraser": '<path d="m9.5 3 4 4-6 6.5H4.3L2.5 11.7z"/><path d="m6 6.5 4 4"/>'
              '<path d="M8 13.5h5.5"/>',
    "fill": '<path d="m7 2.5 5.5 5.5-4.8 4.8a1.4 1.4 0 0 1-2 0L2.5 9.6a1.4 1.4 0 0 1 0-2z"/>'
            '<path d="M2.5 8h9.8"/><path d="M13.5 10.5s1.2 1.6 1.2 2.4a1.2 1.2 0 0 1-2.4 0'
            'c0-.8 1.2-2.4 1.2-2.4z"/>',
    "grow": '<circle cx="8" cy="8" r="1.4"/><path d="M4.6 5.2a4.4 4.4 0 0 1 6.8 0"/>'
            '<path d="M11.4 10.8a4.4 4.4 0 0 1-6.8 0"/><path d="M2.6 3.4a7 7 0 0 1 10.8 0"/>'
            '<path d="M13.4 12.6a7 7 0 0 1-10.8 0"/>',
    # objects: a dashed box with corner handles, a target point, a polygon, an open line
    "box": '<rect x="3" y="4" width="10" height="8" stroke-dasharray="2 1.6"/>'
           '<path d="M2 3h2v2H2zM12 3h2v2h-2zM2 11h2v2H2zM12 11h2v2h-2z" stroke-width="1.1"/>',
    "point": '<circle cx="8" cy="8" r="1.6"/><path d="M8 2v3M8 11v3M2 8h3M11 8h3"/>',
    "polygon": '<path d="M3 5.5 8 2.5l5 3.5-1.5 6.5h-7z"/>',
    "polyline": '<path d="M2.5 12 6 6l3.5 4 4-6.5"/><circle cx="2.5" cy="12" r=".9"/>'
                '<circle cx="13.5" cy="3.5" r=".9"/>',
    "interpolate": '<path d="M2.5 3.5h11"/><path d="M2.5 12.5h11"/>'
                   '<path d="M2.5 8h2M7 8h2M11.5 8h2"/>',
    "undo": '<path d="M5.5 3.5 2.5 6.5l3 3"/><path d="M2.5 6.5h7a4 4 0 0 1 0 8H7"/>',
    "redo": '<path d="m10.5 3.5 3 3-3 3"/><path d="M13.5 6.5h-7a4 4 0 0 0 0 8H9"/>',
    "save": '<path d="M3 2.5h8l2.5 2.5v8.5H3z"/><path d="M5.5 2.5v3.5h5v-3.5"/>'
            '<path d="M5.5 13.5v-4h5v4"/>',
    "eye": '<path d="M1.5 8S4 3.5 8 3.5 14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8z"/>'
           '<circle cx="8" cy="8" r="2"/>',
    "eye-off": '<path d="M1.5 8S4 3.5 8 3.5 14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8z"/>'
               '<path d="m2.5 13.5 11-11"/>',
    "lock": '<rect x="3.5" y="7" width="9" height="6.5" rx="1"/><path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2"/>',
    "unlock": '<rect x="3.5" y="7" width="9" height="6.5" rx="1"/><path d="M5.5 7V5a2.5 2.5 0 0 1 5-.5"/>',
}


def icon(name: str, color: str, size: int = 16) -> QIcon:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" fill="none" '
           f'stroke="{color}" stroke-width="1.5" stroke-linecap="round" '
           f'stroke-linejoin="round">{_ICONS[name]}</svg>')
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    renderer.render(p)
    p.end()
    pm.setDevicePixelRatio(2.0)
    return QIcon(pm)


def fmt_size(value: float, unit: str) -> str:
    """A label size in its unit, short enough for a narrow column: mL to 2 decimals below
    10 mL, 1 below 1000 mL and whole above (a lung is 1453 mL, a nodule 0.52 mL); mm² to 1
    decimal below 1000; pixels whole."""
    a = abs(value)
    if unit == "mL":
        return f"{value:.2f}" if a < 10 else f"{value:.1f}" if a < 1000 else f"{value:.0f}"
    if unit == "mm²":
        return f"{value:.1f}" if a < 1000 else f"{value:.0f}"
    return f"{value:.0f}"
