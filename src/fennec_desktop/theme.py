"""1-for-1 OpenAI ChatGPT / Codex Desktop matte obsidian dark theme for Fennec Harness.

Matched directly to the updated 2026 ChatGPT / Codex Windows desktop screenshots:
- Left Sidebar Rail: `#171717` with hairline `#262626` divider
- Main Thread Canvas: `#212121` matte obsidian gray
- Elevated Cards / Popovers / Composer / Code Boxes: `#2A2A2A` & `#2F2F2F` with `1px solid #3A3A3A`
- Primary Text: `#ECECEC` | Muted Text: `#9B9B9B` | Subtle Meta: `#787878`
- Primary Send / CTA Accent: crisp `#FFFFFF` pill with `#121212` icon/text (Signature Codex orb)
- Semantic Status Accents: soft emerald `#4ADE80`, warm amber `#FBBF24`, soft coral `#F87171`, soft blue `#60A5FA`
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal, QPoint, QPropertyAnimation, QEasingCurve
from PySide6.QtGui import QRegion
from PySide6.QtWidgets import QApplication, QMenu
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

# Matte Obsidian ChatGPT / Codex Palette Tokens
BG_SIDEBAR = "#171717"
BG_CANVAS = "#212121"
BG_SURFACE = "#2A2A2A"
BG_ELEVATED = "#2F2F2F"
BG_CODE = "#1B1B1B"
BORDER_SUBTLE = "#2D2D2D"
BORDER_STRONG = "#3C3C3C"

INK = "#ECECEC"
MUTE = "#9B9B9B"
TEAL = "#4ADE80"
GREEN = "#4ADE80"
AMBER = "#FBBF24"
CRIMSON = "#F87171"
COBALT = "#60A5FA"

ICON_PATHS: Dict[str, str] = {
    "Home": "M4 6h16v10H8l-4 4V6z",
    "Builder": "M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z",
    "Pipeline": "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20z M12 8v4l3 2",
    "History": "M4 6h16M4 12h16M4 18h10",
    "SIM": "M4 6a8 3 0 0 0 16 0 8 3 0 0 0-16 0v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0",
    "Retrieval": "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14z m5 12l5 5",
    "Evaluation": "M3 20h18M6 16v-5m6 5V4m6 12V8",
    "Models": "M4 7h16v10H4z M8 3v4m8-4v4M8 17v4m8-4v4M9 12h6",
    "Automation": "M12 3v3m0 12v3M5.6 5.6l2.1 2.1m8.6 8.6l2.1 2.1M3 12h3m12 0h3M5.6 18.4l2.1-2.1m8.6-8.6l2.1-2.1M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z",
    "Help": "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20z M9.5 9a2.5 2.5 0 1 1 3.7 2.2c-.9.5-1.2 1-1.2 1.8m0 3.2h.01",
    "Folder": "M2 6h8l2 2h10v11H2z",
    "Refresh": "M20 11a8 8 0 1 0-2 7m2-7V5m0 6h-6",
    "Play": "M6 4l13 8-13 8z",
    "Stop": "M6 6h12v12H6z",
    "Shield": "M12 3l7 3v6c0 5-3.5 8.5-7 10-3.5-1.5-7-5-7-10V6z",
    "Tools": "M14.7 6.3a4 4 0 0 0-5.4 5.4l-5 5a1.5 1.5 0 0 0 2.1 2.1l5-5a4 4 0 0 0 5.4-5.4l-2.3 2.3-2.1-2.1z",
    "Lock": "M6 11h12v10H6z M8 11V7a4 4 0 0 1 8 0v4",
    "Plus": "M12 5v14M5 12h14",
    "Send": "M12 19V5M5 12l7-7 7 7",
    "Search": "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14z m5 12l5 5",
    "Filter": "M4 6h16M7 12h10M10 18h4",
    "Grid": "M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h6v6h-6z",
    "PanelRight": "M3 5h18v14H3z M15 5v14",
    "ChevronDown": "M6 9l6 6 6-6",
    "ChevronRight": "M9 6l6 6-6 6",
    "SettingsGear": "M12 3v3m0 12v3M5.6 5.6l2.1 2.1m8.6 8.6l2.1 2.1M3 12h3m12 0h3M5.6 18.4l2.1-2.1m8.6-8.6l2.1-2.1M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z",
    "Share": "M12 3v12m0-12l-4 4m4-4l4 4M5 15v5h14v-5",
    "Sliders": "M4 7h16M4 17h16M9 4v6M15 14v6",
    "Copy": "M8 8h11v11H8z M5 15H4V4h11v1",
    "Terminal": "M4 17l6-5-6-5M12 19h8",
    "Check": "M5 13l4 4L19 7",
    # Neon Local Tools 10 module icons
    "Overview": "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
    "Router": "M4 6h4c5 0 4 12 9 12h4m-4-4 4 4-4 4M4 18h4l2-2m4-8 2-2h5m-4-4 4 4-4 4",
    "Providers": "M8 3v6m8-6v6M5 9h14v2a7 7 0 0 1-14 0z M12 18v4",
    "Agents": "M5 7h14q2 0 2 2v9q0 2-2 2H5q-2 0-2-2V9q0-2 2-2zM12 7V3H9M8 12v2m8-2v2",
    "Workflows": "M2 2h7v7H2zM15 15h7v7h-7zM9 5h6q4 0 4 4v6M5 9v6q0 4 4 4h6",
    "Research": "M4 3h12v7m-6 11H4z M4 3v18M7 7h6m-6 4h3M20 16a4 4 0 1 0-8 0 4 4 0 0 0 8 0m-1 3 3 3",
    "Evolution": "M5 3v13q0 3 3 3h8M5 11h7q6 0 6-5M8 4a3 3 0 1 0-6 0 3 3 0 1 0 6 0M21 4a3 3 0 1 0-6 0 3 3 0 1 0 6 0M22 19a3 3 0 1 0-6 0 3 3 0 1 0 6 0",
    "Benchmarks": "M3 20h18M6 16v-5m6 5V4m6 12V8",
    "Memory": "M4 6a8 3 0 0 0 16 0 8 3 0 0 0-16 0v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0",
    "Settings": "M3 6h4m5 0h9M3 18h9m5 0h4M12 6a2.5 2.5 0 1 0-5 0 2.5 2.5 0 1 0 5 0M17 18a2.5 2.5 0 1 0-5 0 2.5 2.5 0 1 0 5 0",
}

STYLE = """
QWidget{font-family:'Segoe UI';font-size:13.5px;color:#ECECEC}
QMainWindow,QDialog,QScrollArea,QWidget#page{background:#212121;border:none}
QFrame#nav{background:#171717;border-right:1px solid #262626}
QFrame#bar{background:#212121;border-bottom:1px solid #2B2B2B}
QFrame#inspector{background:#212121;border-left:1px solid #2B2B2B}
QFrame#floatingcard{background:#262626;border:1px solid #353535;border-radius:25px}
QFrame#card{background:#282828;border:1px solid #353535;border-radius:25px}
QFrame#codecard{background:#1B1B1B;border:1px solid #303030;border-radius:25px}
QFrame#bubble{background:transparent;border:none;border-radius:25px}
QFrame#userbubble{background:#2F2F2F;border:1px solid #3B3B3B;border-radius:25px}
QFrame#composer{background:#2F2F2F;border:1px solid #404040;border-radius:25px}
QFrame#composer:focus-within{border:1px solid #595959}
QFrame#popover{background:#262626;border:1px solid #3C3C3C;border-radius:25px}
QFrame#hero{background:#262626;border:1px solid #353535;border-radius:25px}
QFrame#warnbanner{background:#2D2618;border:1px solid #5B4820;border-radius:25px}
QFrame#dangerbanner{background:#301C1F;border:1px solid #693038;border-radius:25px}
QFrame#sealedcard{background:#262030;border:1.5px solid #6E5299;border-radius:25px}
QFrame#offlinebanner{background:#1B2A22;border:1px solid #2E543E;border-radius:25px}

QPushButton{background:#2A2A2A;color:#ECECEC;border:1px solid #3C3C3C;border-radius:15px;font-weight:600;font-size:12.5px;padding:6px 13px;min-height:18px}
QPushButton:hover{background:#343434;border-color:#4E4E4E}
QPushButton:disabled{color:#6B6B6B;background:#232323;border-color:#2E2E2E}

QPushButton#primary{background:#FFFFFF;color:#121212;border:1px solid #FFFFFF;border-radius:15px;font-weight:700}
QPushButton#primary:hover{background:#E2E2E2;border-color:#E2E2E2}
QPushButton#primary:disabled{background:#525252;color:#212121;border-color:#525252}

QPushButton#pill{background:#2A2A2A;color:#DCDCDC;border:1px solid #3A3A3A;border-radius:15px;font-size:12px;font-weight:600;padding:4px 11px;min-height:18px}
QPushButton#pill:hover{background:#353535;color:#FFFFFF;border-color:#4B4B4B}

QPushButton#ghosticon{background:transparent;color:#A8A8A8;border:none;border-radius:15px;padding:5px;min-width:28px;min-height:28px}
QPushButton#ghosticon:hover{background:#2D2D2D;color:#FFFFFF}

QPushButton#modeswitcher{background:transparent;color:#ECECEC;border:none;border-radius:15px;font-size:15px;font-weight:700;padding:5px 8px;text-align:left}
QPushButton#modeswitcher:hover{background:#262626}

QPushButton#sendbtn{background:#FFFFFF;color:#121212;border:none;border-radius:15px;padding:0px;min-height:30px;max-height:30px;min-width:30px;max-width:30px}
QPushButton#sendbtn:hover{background:#DFDFDF}
QPushButton#sendbtn:disabled{background:#4A4A4A}

QPushButton#link{background:transparent;border:0;color:#93C5FD;padding:3px 7px;font-weight:600}
QPushButton#link:hover{background:#2A2F38;border-radius:15px}

QPushButton#danger{color:#FCA5A5;background:#351D20;border:1px solid #6E333B}
QPushButton#danger:hover{background:#472328}

QPushButton#killswitch{color:#FFFFFF;background:#DC2626;border:1px solid #B91C1C;font-weight:700;border-radius:15px}
QPushButton#killswitch:hover{background:#B91C1C}

QPushButton#navbutton{font-size:13px;text-align:left;border:none;background:transparent;color:#D4D4D4;padding:6px 10px;font-weight:500;border-radius:15px}
QPushButton#navbutton:hover{background:#242424;color:#FFFFFF}
QPushButton#navbutton:checked{background:#2A2A2A;color:#FFFFFF;font-weight:600}

QPushButton#recentitem{font-size:12.5px;text-align:left;border:none;background:transparent;color:#C8C8C8;padding:6px 10px;font-weight:400;border-radius:15px}
QPushButton#recentitem:hover{background:#242424;color:#FFFFFF}
QPushButton#recentitem:checked{background:#2A2A2A;color:#FFFFFF;font-weight:600}

QPushButton#tilebtn{background:#2A2A2A;color:#E5E5E5;border:1px solid #383838;border-radius:15px;text-align:left;padding:12px;font-weight:600;font-size:12.5px}
QPushButton#tilebtn:hover{background:#333333;border-color:#4B4B4B;color:#FFFFFF}

QLineEdit,QPlainTextEdit,QComboBox,QSpinBox,QDoubleSpinBox,QListWidget,QTableWidget,QTreeWidget{
    border:1px solid #3B3B3B;background:#1C1C1C;color:#ECECEC;padding:6px 10px;border-radius:16px;
    selection-background-color:#3B82F6;selection-color:#FFFFFF
}
QComboBox{padding:6px 4px 6px 13px;border-radius:17px}
QComboBox:hover{background:#272727;border-color:#505050}
QComboBox::drop-down{border:none;background:transparent;width:27px}
QComboBox::down-arrow{image:url("__ICONS__/down.svg");width:15px;height:14px}
SafeComboBox::down-arrow{image:none;border:none;width:0;height:0}
QSpinBox::up-button,QDoubleSpinBox::up-button,QSpinBox::down-button,QDoubleSpinBox::down-button{background:transparent;border:none;width:29px;subcontrol-origin:border}
QSpinBox::up-button,QDoubleSpinBox::up-button{subcontrol-position:top right;padding-top:3px}
QSpinBox::down-button,QDoubleSpinBox::down-button{subcontrol-position:bottom right;padding-bottom:3px}
QSpinBox::up-arrow,QDoubleSpinBox::up-arrow{image:url("__ICONS__/up.svg");width:13px;height:12px}
QSpinBox::down-arrow,QDoubleSpinBox::down-arrow{image:url("__ICONS__/down.svg");width:13px;height:12px}
QComboBox QLineEdit{background:transparent;border:none;padding:0}
QComboBox QAbstractItemView::item{padding:8px 10px;border-radius:14px}
QComboBox QAbstractItemView{padding:7px;border-radius:18px;background:#262626;color:#ECECEC;border:1px solid #3E3E3E;selection-background-color:#383838;selection-color:#FFFFFF}
QLineEdit#composerinput{border:none;background:transparent;padding:6px 6px;font-size:13.5px;color:#ECECEC}
QComboBox,QSpinBox,QDoubleSpinBox,QLineEdit{min-height:20px}
QLineEdit:focus,QComboBox:focus,QPlainTextEdit:focus{border:1px solid #666666}
QLineEdit#composerinput:focus{border:none}
QCheckBox{color:#E5E5E5;spacing:8px}
QCheckBox::indicator{width:15px;height:15px;border-radius:4px;border:1px solid #525252;background:#1C1C1C}
QCheckBox::indicator:checked{background:#2F7D57;border:2px solid #86EFAC}
QHeaderView::section{background:#1C1C1C;color:#A8A8A8;font-weight:600;border:none;border-bottom:1px solid #333333;padding:6px 8px}
QTableCornerButton::section{background:#1C1C1C;border:none;border-bottom:1px solid #333333}
QTableWidget{gridline-color:#2E2E2E;alternate-background-color:#232323}
QTreeWidget::item:selected,QTableWidget::item:selected{background:#343434;color:#FFFFFF}
QProgressBar{background:#333333;border-radius:4px;border:none;max-height:6px;min-height:6px}
QProgressBar::chunk{background:#4ADE80;border-radius:4px}
QScrollBar:vertical{width:8px;background:transparent}
QScrollBar::handle:vertical{background:#3E3E3E;min-height:24px;border-radius:4px}
QScrollBar::handle:vertical:hover{background:#555555}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0}
QTabWidget::pane{border:1px solid #343434;border-radius:22px;background:#262626;padding:10px}
QTabBar::tab{background:#1D1D1D;color:#9B9B9B;padding:7px 14px;border-radius:15px;margin-right:4px;margin-bottom:6px;font-weight:600}
QTabBar::tab:selected{background:#262626;color:#FFFFFF;border:1px solid #484848}
QToolTip{background:#141414;border:1px solid #3A3A3A;padding:6px 9px;color:#ECECEC;border-radius:6px}
QMessageBox{background:#242424;color:#ECECEC}
""".replace("__ICONS__",Path(__file__).resolve().parent.as_posix())


def svg_icon(name: str, color: str = "#D4D4D4", size: int = 18) -> QIcon:
    path_d = ICON_PATHS.get(name, ICON_PATHS["Home"])
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(2)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<path d="{path_d}" fill="none" stroke="{color}" stroke-width="1.75" '
        f'stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    painter = QPainter(pm)
    QSvgRenderer(svg.encode("utf-8")).render(painter, QRectF(0, 0, size, size))
    painter.end()
    return QIcon(pm)


def fennec_logo_pixmap(size: int = 44) -> QPixmap:
    """Crisp monochrome obsidian & pure-white Fennec geometric mark matching OpenAI desktop aesthetic."""
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(2)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)

    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor("#181818"))
    grad.setColorAt(1.0, QColor("#2D2D2D"))
    p.setBrush(grad)
    p.setPen(QPen(QColor("#3E3E3E"), max(1.0, size * 0.03)))
    p.drawRoundedRect(QRectF(1, 1, size - 2, size - 2), size * 0.28, size * 0.28)

    s = size / 24.0
    left_ear = QPolygonF([QPointF(5.5 * s, 5.2 * s), QPointF(10.8 * s, 10.6 * s), QPointF(7.2 * s, 13.0 * s)])
    right_ear = QPolygonF([QPointF(18.5 * s, 5.2 * s), QPointF(13.2 * s, 10.6 * s), QPointF(16.8 * s, 13.0 * s)])
    snout = QPolygonF([QPointF(7.4 * s, 11.4 * s), QPointF(16.6 * s, 11.4 * s), QPointF(12.0 * s, 19.2 * s)])

    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#DCDCDC"))
    p.drawPolygon(left_ear)
    p.drawPolygon(right_ear)
    p.setBrush(QColor("#FFFFFF"))
    p.drawPolygon(snout)
    p.setBrush(QColor("#4ADE80"))
    p.drawEllipse(QPointF(12.0 * s, 17.6 * s), 1.45 * s, 1.45 * s)
    p.end()
    return pm


def avatar_badge(letter: str, bg: str = "#2F3A4A", fg: str = "#93C5FD", size: int = 24) -> QLabel:
    lbl = QLabel(letter[:1].upper())
    lbl.setAlignment(Qt.AlignCenter)
    lbl.setFixedSize(size, size)
    r = size // 2
    fs = max(9, int(size * 0.44))
    lbl.setStyleSheet(
        f"background:{bg};color:{fg};border-radius:{r}px;font-size:{fs}px;font-weight:700;border:none;"
    )
    return lbl


def short_text(text: Any, limit: int = 64) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= limit else s[: max(1, limit - 1)] + "…"


def make_label(text: Any, size: float = 13.5, color: str = INK, weight: int = 400, wrap: bool = False, mono: bool = False) -> QLabel:
    lbl = QLabel(str(text))
    lbl.setTextFormat(Qt.PlainText)
    lbl.setWordWrap(wrap)
    if wrap or mono:
        lbl.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        lbl.setCursor(Qt.IBeamCursor)
    fam = "'Cascadia Mono','Consolas',monospace" if mono else "'Segoe UI',sans-serif"
    lbl.setStyleSheet(f"font-family:{fam};color:{color};font-size:{size}px;font-weight:{weight};background:transparent;border:0;")
    return lbl


def heading(text: str) -> QLabel:
    return make_label(text, 15.5, INK, 700, wrap=True)


def hint(text: str) -> QLabel:
    return make_label(text, 12.5, MUTE, 400, wrap=True)


def make_layout(vert: bool = True, gap: int = 10, pad: Any = 0) -> QLayout:
    ly = QVBoxLayout() if vert else QHBoxLayout()
    if isinstance(pad, int):
        ly.setContentsMargins(pad, pad, pad, pad)
    else:
        ly.setContentsMargins(*pad)
    ly.setSpacing(gap)
    return ly


def add_items(ly: QLayout, *items: Any) -> QLayout:
    for x in items:
        if isinstance(x, int):
            ly.addStretch(x)
        elif isinstance(x, QLayout):
            ly.addLayout(x)
        else:
            ly.addWidget(x)
    return ly


def hrow(*items: Any, gap: int = 10) -> QHBoxLayout:
    return add_items(make_layout(False, gap), *items)  # type: ignore[return-value]


def vcol(*items: Any, gap: int = 5) -> QVBoxLayout:
    return add_items(make_layout(True, gap), *items)  # type: ignore[return-value]


def wrap_frame(ly: QLayout, style_name: Optional[str] = None) -> QFrame:
    f = QFrame()
    f.setLayout(ly)
    if style_name:
        f.setObjectName(style_name)
    return f


def card(*items: Any, pad: int = 18, gap: int = 11, style_name: str = "card") -> QFrame:
    return wrap_frame(add_items(make_layout(True, gap, pad), *items), style_name)


def btn(text: str, fn: Callable[[], Any], style: str = "button", icon_name: Optional[str] = None) -> QPushButton:
    safe_text = text.replace("&", "&&") if text else ""
    b = QPushButton(safe_text)
    b.setObjectName(style)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda checked=False: fn())
    if icon_name:
        ic_color = "#121212" if style in ("primary", "sendbtn") else ("#FFFFFF" if style == "killswitch" else "#BDBDBD")
        b.setIcon(svg_icon(icon_name, ic_color, 15))
        b.setIconSize(QSize(15, 15))
    return b


def badge(text: str, tone: str = "good") -> QLabel:
    palette = {
        "good": ("#86EFAC", "#1B2E24", "#2C523D"),
        "gray": ("#BDBDBD", "#2D2D2D", "#3D3D3D"),
        "bad": ("#FCA5A5", "#351D20", "#69323A"),
        "gold": ("#FCD34D", "#322715", "#614A1F"),
        "warn": ("#FCD34D", "#322715", "#614A1F"),
        "blue": ("#93C5FD", "#1B283A", "#2D4769"),
        "purple": ("#D8B4FE", "#2A2038", "#553C75"),
    }
    fg, bg, bd = palette.get(tone, palette["gray"])
    lbl = make_label(text, 11, fg, 650)
    lbl.setStyleSheet(
        f"color:{fg};background:{bg};border:1px solid {bd};font-size:11px;font-weight:650;border-radius:10px;padding:2px 9px;"
    )
    lbl.setFixedHeight(22)
    lbl.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    return lbl


def origin_badge(origin: str) -> QLabel:
    mapping = {
        "measured_live": ("Measured · Live", "good"),
        "measured_offline": ("Measured · Offline", "blue"),
        "simulated": ("Simulated · Functional", "gold"),
        "fallback": ("FALLBACK · Degraded", "bad"),
        "fixture": ("FIXTURE · Disconnected", "purple"),
        "stale": ("Stale", "gold"),
        "missing": ("No Data", "gray"),
    }
    label_txt, tone = mapping.get(origin, (origin, "gray"))
    return badge(label_txt, tone)


def hr() -> QFrame:
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet("background:#2F2F2F;border:0;")
    return line


class ScrollSafeMixin:
    def wheelEvent(self, event: Any) -> None:
        if self.hasFocus():  # type: ignore[attr-defined]
            super().wheelEvent(event)  # type: ignore[misc]
        else:
            event.ignore()


class RoundedMenu(QMenu):
    """Qt retains keyboard navigation, dismissal and action dispatch."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet("""
            QMenu{background:transparent;border:none;padding:16px;font-size:14px}
            QMenu::item{padding:12px 30px;min-width:144px}
            QMenu::separator{height:9px}
        """)
        self.fade = QPropertyAnimation(self,b"windowOpacity",self)
        self.fade.setDuration(120)
        self.fade.setStartValue(0.35)
        self.fade.setEndValue(1.)
        self.fade.setEasingCurve(QEasingCurve.OutCubic)

    def showEvent(self,event):
        super().showEvent(event)
        if QApplication.isEffectEnabled(Qt.UI_AnimateMenu):
            self.fade.start()

    def keyPressEvent(self,event):
        if event.key() in (Qt.Key_Home,Qt.Key_End):
            choices=[a for a in self.actions() if a.isEnabled() and a.isVisible() and not a.isSeparator()]
            if choices:
                self.setActiveAction(choices[0 if event.key()==Qt.Key_Home else -1])
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        panel=QRectF(self.rect()).adjusted(8.5,8.5,-8.5,-8.5)
        p.setPen(Qt.NoPen)
        for i in range(7,0,-1):
            p.setBrush(QColor(0,0,0,3+(7-i)*2))
            p.drawRoundedRect(panel.adjusted(-i,2-i,i,2+i),25+i,25+i)
        p.setPen(QColor("#494949"))
        p.setBrush(QColor("#292929"))
        p.drawRoundedRect(panel,25,25)
        for a in self.actions():
            r=self.actionGeometry(a)
            if r.isEmpty():
                continue
            y=r.center().y()
            if a.isSeparator():
                p.setPen(QColor("#404040"))
                p.drawLine(r.left()+12,y,r.right()-12,y)
                continue
            if a==self.activeAction() or a.isChecked():
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#434343" if a==self.activeAction() else "#363636"))
                p.drawRoundedRect(QRectF(r).adjusted(0,1,0,-1),17,17)
            text=r.adjusted(14,0,-14,0)
            if not a.icon().isNull():
                a.icon().paint(p,text.left(),y-9,18,18)
                text.adjust(29,0,0,0)
            if a.isCheckable():
                if a.isChecked():
                    svg_icon("Check","#f7f7f7",18).paint(p,text.right()-17,y-9,18,18)
                text.adjust(0,0,-28,0)
            detail=a.property("detail")
            if detail:
                p.save()
                font=p.font()
                font.setPixelSize(12)
                p.setFont(font)
                p.setPen(QColor("#b6b6b6"))
                p.drawText(text,Qt.AlignRight|Qt.AlignVCenter,detail)
                text.adjust(0,0,-p.fontMetrics().horizontalAdvance(detail)-16,0)
                p.restore()
            p.setPen(QColor("#f3f3f3" if a.isEnabled() else "#909090"))
            title=a.text().replace("&&","&")
            p.drawText(text,Qt.AlignLeft|Qt.AlignVCenter,p.fontMetrics().elidedText(title,Qt.ElideRight,text.width()))
        p.end()

    def anchor(self, widget):
        bounds=widget.screen().availableGeometry()
        top=widget.mapToGlobal(QPoint(0,0))
        size=self.sizeHint()
        below=top.y()+widget.height()+12 if widget.property("composerPicker") else top.y()+widget.height()-2
        if below+size.height()>bounds.bottom() and top.y()-size.height()>=bounds.top():
            below=top.y()-size.height()-2
        return QPoint(max(bounds.left(),min(top.x()-8,bounds.right()-size.width())),below)


class SafeComboBox(ScrollSafeMixin, QComboBox):
    popup_menu=None

    def __init__(self,*args):
        super().__init__(*args)
        self.setCursor(Qt.PointingHandCursor)
        self.setMaxVisibleItems(10)

    def paintEvent(self,event):
        super().paintEvent(event)
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#e9e9e9" if self.underMouse() or self.popup_menu else "#ababab"),
                      1.55,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
        p.translate(self.width()-16,self.height()/2)
        if self.popup_menu:
            p.rotate(180)
        p.drawPolyline(QPolygonF([QPointF(-4,-2),QPointF(0,2),QPointF(4,-2)]))
        p.end()

    def menu_detail(self,index):
        return ""

    def showPopup(self):
        if not self.count() or self.popup_menu:
            return
        if self.count()*46+36 > self.screen().availableGeometry().height():
            # Keep scrolling and type-to-search for large histories.
            super().showPopup()
            container=self.view().window()
            path=QPainterPath()
            path.addRoundedRect(QRectF(container.rect()),20,20)
            container.setMask(QRegion(path.toFillPolygon().toPolygon()))
            return
        menu=self.popup_menu=RoundedMenu(self)
        width=max(244,self.width()+16)
        for i in range(self.count()):
            label=self.itemText(i)
            detail=self.menu_detail(i)
            width=max(width,menu.fontMetrics().horizontalAdvance(label+detail)+112)
            a=menu.addAction(self.itemIcon(i),label.replace("&","&&"))
            a.setProperty("detail",detail)
            a.setCheckable(True)
            a.setChecked(i==self.currentIndex())
            a.setEnabled(bool(self.model().flags(self.model().index(i,self.modelColumn(),self.rootModelIndex())) & Qt.ItemIsEnabled))
            def select(checked=False,idx=i):
                self.setCurrentIndex(idx)
                self.activated.emit(idx)
                self.textActivated.emit(self.itemText(idx))
            a.triggered.connect(select)
        menu.setFixedWidth(min(width,520,self.screen().availableGeometry().width()))
        def closed():
            self.popup_menu=None
            self.update()
            menu.deleteLater()
        menu.aboutToHide.connect(closed)
        menu.popup(menu.anchor(self))
        self.update()

    def hidePopup(self):
        if self.popup_menu:
            self.popup_menu.close()
        super().hidePopup()


class SafeSpinBox(ScrollSafeMixin, QSpinBox):
    pass


class SafeDoubleSpinBox(ScrollSafeMixin, QDoubleSpinBox):
    pass


def labeled_field(title: str, widget: QWidget, tooltip: str = "") -> QVBoxLayout:
    lbl = make_label(title, 12, MUTE, 600)
    if tooltip:
        lbl.setToolTip(tooltip)
        widget.setToolTip(tooltip)
    return vcol(lbl, widget, gap=4)


class ExpandableSection(QFrame):
    def __init__(self, title: str, expanded: bool = False) -> None:
        super().__init__()
        self.setObjectName("card")
        self._toggle = QToolButton()
        self._toggle.setText(title.replace("&", "&&"))
        self._toggle.setCheckable(True)
        self._toggle.setChecked(expanded)
        self._toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self._toggle.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
        self._toggle.setStyleSheet(
            "QToolButton{border:none;background:transparent;font-weight:650;font-size:13.5px;color:#ECECEC;padding:4px;}"
        )
        self._body = QWidget()
        self.body_layout = QVBoxLayout(self._body)
        self.body_layout.setContentsMargins(6, 6, 6, 4)
        self.body_layout.setSpacing(8)
        self._body.setVisible(expanded)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 14, 10)
        outer.setSpacing(4)
        outer.addWidget(self._toggle)
        outer.addWidget(self._body)
        self._toggle.toggled.connect(self._on_toggle)

    def _on_toggle(self, checked: bool) -> None:
        self._toggle.setArrowType(Qt.DownArrow if checked else Qt.RightArrow)
        self._body.setVisible(checked)


class StepDisclosure(QWidget):
    """Exact ChatGPT / Codex `Worked for 30.2s ›` collapsible trace strip."""

    def __init__(self, summary: str, detail_text: str, expanded: bool = False) -> None:
        super().__init__()
        ly = make_layout(True, 4, (0, 2, 0, 2))
        self._toggle = QToolButton()
        self._toggle.setText(summary.replace("&", "&&") + "  ›")
        self._toggle.setCheckable(True)
        self._toggle.setChecked(expanded)
        self._toggle.setCursor(Qt.PointingHandCursor)
        self._toggle.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self._toggle.setStyleSheet(
            "QToolButton{border:none;background:transparent;font-size:12.5px;font-weight:500;color:#8E8E8E;padding:2px 0;text-align:left;}"
            "QToolButton:hover{color:#ECECEC;}"
        )
        self._detail = QFrame()
        self._detail.setObjectName("codecard")
        dl = make_layout(True, 3, (12, 10, 12, 10))
        dl.addWidget(make_label(detail_text, 12, "#BDBDBD", 400, wrap=True, mono=True))
        self._detail.setLayout(dl)
        self._detail.setVisible(expanded)

        ly.addWidget(self._toggle)
        ly.addWidget(self._detail)
        self.setLayout(ly)
        self._toggle.toggled.connect(self._on_toggle)

    def _on_toggle(self, checked: bool) -> None:
        raw = self._toggle.text()[:-3] if raw_ends(self._toggle.text()) else self._toggle.text()
        self._toggle.setText(raw + ("  ▾" if checked else "  ›"))
        self._detail.setVisible(checked)


def raw_ends(s: str) -> bool:
    return s.endswith("  ›") or s.endswith("  ▾")


class CodeSnippetCard(QFrame):
    """Exact ChatGPT / Codex `</> Plain text` dark rounded monospace block with copy button."""

    def __init__(self, header_label: str, code_text: str) -> None:
        super().__init__()
        self.setObjectName("codecard")
        ly = make_layout(True, 0, 0)
        hdr = QFrame()
        hdr.setStyleSheet("QFrame{background:#242424;border-top-left-radius:13px;border-top-right-radius:13px;border-bottom:1px solid #303030;}")
        hl = hrow(
            make_label(f"</>  {header_label}", 12, "#B5B5B5", 600, mono=True),
            1,
            btn("Copy", lambda t=code_text: _copy_clipboard(t), "link"),
        )
        hl.setContentsMargins(14, 7, 10, 7)
        hdr.setLayout(hl)
        ly.addWidget(hdr)

        body = make_label(code_text, 12.5, "#E0E0E0", 400, wrap=True, mono=True)
        body_wrap = make_layout(True, 0, (16, 12, 16, 14))
        body_wrap.addWidget(body)
        ly.addLayout(body_wrap)
        self.setLayout(ly)


def _copy_clipboard(text: str) -> None:
    from PySide6.QtWidgets import QApplication

    cb = QApplication.clipboard()
    if cb is not None:
        cb.setText(text)


class AgentMessageBubble(QWidget):
    """Clean frameless ChatGPT / Codex assistant prose section directly on `#212121` canvas."""

    def __init__(
        self,
        *,
        avatar_letter: str = "L",
        avatar_bg: str = "#2F3A4A",
        avatar_fg: str = "#93C5FD",
        title: str = "",
        body_paragraphs: Sequence[str] = (),
        bullets: Sequence[str] = (),
        footer_meta: str = "",
        origin: Optional[str] = None,
        action_buttons: Sequence[QPushButton] = (),
    ) -> None:
        super().__init__()
        ly = make_layout(True, 8, (0, 6, 0, 12))
        if title or origin:
            top = hrow(gap=8)
            if title:
                top.addWidget(make_label(title, 15.5, "#FFFFFF", 700, wrap=True), 1)
            else:
                top.addStretch(1)
            if origin:
                top.addWidget(origin_badge(origin))
            ly.addLayout(top)
        for para in body_paragraphs:
            if para:
                ly.addWidget(make_label(para, 13.5, "#E5E5E5", 400, wrap=True))
        if bullets:
            for b in bullets:
                ly.addWidget(make_label(f"•  {b}", 13.5, "#DCDCDC", 400, wrap=True))
        if action_buttons or footer_meta:
            foot = hrow(*action_buttons, gap=6)
            if footer_meta:
                foot.addWidget(make_label(footer_meta, 11.5, "#7E7E7E", 400, mono=True))
            foot.addStretch(1)
            foot.setContentsMargins(0, 4, 0, 0)
            ly.addLayout(foot)
        self.setLayout(ly)


class UserActionBubble(QWidget):
    """Exact ChatGPT / Codex right-aligned `#2F2F2F` rounded user message bubble."""

    def __init__(self, text: str, timestamp: str = "", status_text: str = "") -> None:
        super().__init__()
        outer = make_layout(True, 4, (0, 8, 0, 8))
        top = hrow(1)
        pill = QFrame()
        pill.setObjectName("userbubble")
        pill.setMaximumWidth(560)
        pl = make_layout(True, 0, (16, 11, 16, 11))
        pl.addWidget(make_label(text, 13.5, "#F2F2F2", 400, wrap=True))
        pill.setLayout(pl)
        top.addWidget(pill)
        outer.addLayout(top)

        if timestamp:
            meta = hrow(1, make_label(f"{timestamp}  {status_text}".strip(), 11, "#787878", 400, mono=True))
            outer.addLayout(meta)
        self.setLayout(outer)


class MeshBanner(QWidget):
    """Minimal subtle wave ornament for dark theme compatibility."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(88)
        self.setMinimumWidth(90)

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = max(1, self.width())
        for i in range(14):
            path = QPainterPath()
            for x in range(0, w + 4, 4):
                t = x / w
                y = 44 + (i - 7) * 2.0 + 14 * math.sin(t * 6.5 + i * 0.14)
                if x:
                    path.lineTo(x, y)
                else:
                    path.moveTo(x, y)
            grad = QLinearGradient(0, 0, w, 0)
            for stop, alpha in [(0.0, 0), (0.5, 65), (0.9, 120), (1.0, 20)]:
                grad.setColorAt(stop, QColor(74, 222, 128, alpha))
            p.setPen(QPen(grad, 1.0))
            p.drawPath(path)
        p.end()


class SimpleBarChart(QWidget):
    """Evidence-linked horizontal bar chart harmonized to matte obsidian dark theme."""

    bar_clicked = Signal(str)

    def __init__(self, items: Sequence[Tuple[str, float, str, str, str]], max_val: float = 100.0) -> None:
        super().__init__()
        self._items = list(items)
        self._max_val = max(1.0, float(max_val))
        self._hit_rects: List[Tuple[QRectF, str]] = []
        self.setMinimumHeight(max(64, 34 * len(self._items) + 16))
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self._hit_rects = []
        w = self.width()
        label_w = min(210, int(w * 0.34))
        val_w = 140
        bar_w = max(40, w - label_w - val_w - 18)
        y = 10
        font_lbl = QFont("Segoe UI", 9)
        font_lbl.setWeight(QFont.DemiBold)
        font_val = QFont("Consolas", 8.5)
        for key, val, disp, meta, color in self._items:
            row_rect = QRectF(0, y, w, 28)
            self._hit_rects.append((row_rect, key))
            p.setFont(font_lbl)
            p.setPen(QColor("#E5E5E5"))
            p.drawText(QRectF(4, y, label_w - 8, 24), Qt.AlignVCenter | Qt.AlignLeft, short_text(disp, 28))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#333333"))
            p.drawRoundedRect(QRectF(label_w, y + 6, bar_w, 12), 5, 5)
            frac = max(0.0, min(1.0, val / self._max_val))
            # Soften harsh legacy hexes slightly on dark bg
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(label_w, y + 6, max(4.0, bar_w * frac), 12), 5, 5)
            p.setFont(font_val)
            p.setPen(QColor("#9B9B9B"))
            p.drawText(QRectF(label_w + bar_w + 8, y, val_w, 24), Qt.AlignVCenter | Qt.AlignLeft, meta)
            y += 32
        p.end()

    def mousePressEvent(self, event: Any) -> None:
        pos = event.position()
        for rect, key in self._hit_rects:
            if rect.contains(pos):
                self.bar_clicked.emit(key)
                return


class PipelineFlowCanvas(QWidget):
    """Interactive clickable stage graph harmonized to matte obsidian dark theme."""

    stage_selected = Signal(dict)

    def __init__(self, stages: Sequence[Dict[str, Any]]) -> None:
        super().__init__()
        self._stages = list(stages)
        self._selected_id: Optional[str] = self._stages[0]["id"] if self._stages else None
        self._rects: List[Tuple[QRectF, Dict[str, Any]]] = []
        self.setMinimumHeight(210)
        self.setCursor(Qt.PointingHandCursor)

    def set_stages(self, stages: Sequence[Dict[str, Any]]) -> None:
        self._stages = list(stages)
        self.update()

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self._rects = []
        if not self._stages:
            p.end()
            return
        w = max(420, self.width())
        cols = 4
        gap_x = 18
        gap_y = 24
        box_w = max(130, (w - (cols + 1) * gap_x) // cols)
        box_h = 74

        state_colors = {
            "ready": ("#4ADE80", "#1B2A22"),
            "enforced": ("#60A5FA", "#1B2636"),
            "running": ("#FBBF24", "#302616"),
            "blocked": ("#F87171", "#331C20"),
            "idle": ("#9B9B9B", "#262626"),
        }

        for idx, st in enumerate(self._stages):
            r_idx = idx // cols
            c_idx = idx % cols
            x = gap_x + c_idx * (box_w + gap_x)
            y = 14 + r_idx * (box_h + gap_y)
            rect = QRectF(x, y, box_w, box_h)
            self._rects.append((rect, st))

            fg, bg = state_colors.get(st.get("state", "idle"), state_colors["idle"])
            is_sel = st.get("id") == self._selected_id
            p.setBrush(QColor(bg))
            p.setPen(QPen(QColor("#FFFFFF" if is_sel else fg), 2.0 if is_sel else 1.2))
            p.drawRoundedRect(rect, 11, 11)

            f_title = QFont("Segoe UI", 9)
            f_title.setWeight(QFont.Bold)
            p.setFont(f_title)
            p.setPen(QColor("#F2F2F2"))
            p.drawText(QRectF(x + 10, y + 8, box_w - 20, 22), Qt.AlignLeft | Qt.AlignVCenter, f"{idx + 1}. {short_text(st['name'], 22)}")

            f_sub = QFont("Segoe UI", 8)
            p.setFont(f_sub)
            p.setPen(QColor("#9B9B9B"))
            p.drawText(QRectF(x + 10, y + 30, box_w - 20, 20), Qt.AlignLeft | Qt.AlignVCenter, short_text(st.get("owner", ""), 28))

            p.setPen(QColor(fg))
            f_st = QFont("Consolas", 8)
            f_st.setWeight(QFont.Bold)
            p.setFont(f_st)
            p.drawText(QRectF(x + 10, y + 50, box_w - 20, 18), Qt.AlignLeft | Qt.AlignVCenter, str(st.get("state", "idle")).upper())

        p.setPen(QPen(QColor("#4E4E4E"), 1.5))
        for i in range(len(self._rects) - 1):
            r1 = self._rects[i][0]
            r2 = self._rects[i + 1][0]
            if abs(r1.y() - r2.y()) < 5:
                p.drawLine(QPointF(r1.right() + 2, r1.center().y()), QPointF(r2.left() - 2, r2.center().y()))
            else:
                mid_y = (r1.bottom() + r2.top()) / 2.0
                p.drawLine(QPointF(r1.center().x(), r1.bottom() + 2), QPointF(r1.center().x(), mid_y))
                p.drawLine(QPointF(r1.center().x(), mid_y), QPointF(r2.center().x(), mid_y))
                p.drawLine(QPointF(r2.center().x(), mid_y), QPointF(r2.center().x(), r2.top() - 2))
        p.end()

    def mousePressEvent(self, event: Any) -> None:
        pos = event.position()
        for rect, st in self._rects:
            if rect.contains(pos):
                self._selected_id = st.get("id")
                self.update()
                self.stage_selected.emit(st)
                return
