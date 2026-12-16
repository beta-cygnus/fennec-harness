"""Warm paper-and-stone editorial design system inspired by Claude Desktop, OpenAI Codex Desktop,
and CardBOT // dash.

Palette:
- Canvas: warm linen paper `#F6F3EC`
- Left Rail: warm oat stone `#EFECE4` with hairline `#DFD9CC` borders
- Elevated Surface: soft ivory `#FAF8F4`
- Agent Message Bubble: warm parchment `#ECE7DC`
- Primary Ink / Action Pill: deep warm espresso `#24211E`
- Botanical Sage Accent: `#2F7D57` (live/ready status dots)
- Warm Ochre Accent: `#A96816` (gated live / warnings)

Preserves all shared widget symbols used across Screens 1-10 while adding:
- `avatar_badge`: circular pastel agent/role avatars (`L`, `A`, `M`, `R`)
- `StepDisclosure`: quiet collapsible `▸ Worked 18s · 2 steps` trace strip
- `AgentMessageBubble` & `UserActionBubble`: thread-first agent stream cards
"""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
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

# Warm Editorial Palette Tokens
BG_CANVAS = "#F6F3EC"
BG_RAIL = "#EFECE4"
BG_BAR = "#F1EEE6"
BG_SURFACE = "#FAF8F4"
BG_BUBBLE = "#ECE7DC"
BORDER_SUBTLE = "#DFD9CC"
BORDER_STRONG = "#CCC4B5"

INK = "#24211E"
MUTE = "#776F64"
TEAL = "#2F7D57"
GREEN = "#2F7D57"
AMBER = "#A96816"
CRIMSON = "#A63A4B"
COBALT = "#3A648F"

ICON_PATHS: Dict[str, str] = {
    "Home": "M4 6h16v10H8l-4 4V6z",
    "Builder": "M12 3l8 4.5v9L12 21l-8-4.5v-9z M12 12l8-4.5M12 12v9M12 12L4 7.5",
    "Pipeline": "M4 6h4v4H4z M10 10h4v4h-4z M16 14h4v4h-4z M8 8h2v2M14 12h2v2",
    "History": "M3 12a9 9 0 1 0 3-6.7L3 8m0-5v5h5M12 7v5l3 2",
    "SIM": "M4 6a8 3 0 0 0 16 0 8 3 0 0 0-16 0v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0",
    "Retrieval": "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14z m5 12l5 5M8 11h6M11 8v6",
    "Evaluation": "M3 20h18M6 16v-5m6 5V4m6 12V8",
    "Models": "M4 7h16v10H4z M8 3v4m8-4v4M8 17v4m8-4v4M9 12h6",
    "Automation": "M12 2v4m0 12v4M4.9 4.9l2.8 2.8m8.6 8.6l2.8 2.8M2 12h4m12 0h4M4.9 19.1l2.8-2.8m8.6-8.6l2.8-2.8M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z",
    "Help": "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20z M9.5 9a2.5 2.5 0 1 1 3.7 2.2c-.9.5-1.2 1-1.2 1.8m0 3.2h.01",
    "Folder": "M2 5h8l3 3h9v12H2z",
    "Refresh": "M20 11a8 8 0 1 0-2 7m2-7V5m0 6h-6",
    "Play": "M6 4l13 8-13 8z",
    "Stop": "M6 6h12v12H6z",
    "Shield": "M12 3l7 3v6c0 5-3.5 8.5-7 10-3.5-1.5-7-5-7-10V6z",
    "Tools": "M14.7 6.3a4 4 0 0 0-5.4 5.4l-5 5a1.5 1.5 0 0 0 2.1 2.1l5-5a4 4 0 0 0 5.4-5.4l-2.3 2.3-2.1-2.1z",
    "Lock": "M6 11h12v10H6z M8 11V7a4 4 0 0 1 8 0v4",
    "Plus": "M12 5v14M5 12h14",
    "Send": "M12 19V5M5 12l7-7 7 7",
    "PanelRight": "M3 5h18v14H3z M15 5v14",
    "SettingsGear": "M12 3v3m0 12v3M5.6 5.6l2.1 2.1m8.6 8.6l2.1 2.1M3 12h3m12 0h3M5.6 18.4l2.1-2.1m8.6-8.6l2.1-2.1M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z",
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
QWidget{font-family:'Segoe UI';font-size:13.5px;color:#24211E}
QMainWindow,QDialog,QScrollArea,QWidget#page{background:#F6F3EC;border:none}
QFrame#nav{background:#EFECE4;border-right:1px solid #DFD9CC}
QFrame#bar{background:#F1EEE6;border-bottom:1px solid #DFD9CC}
QFrame#inspector{background:#F2EFE8;border-left:1px solid #DFD9CC}
QFrame#card{background:#FAF8F4;border:1px solid #DFD9CC;border-radius:14px}
QFrame#bubble{background:#ECE7DC;border:1px solid #E1DBCE;border-radius:15px}
QFrame#userbubble{background:#24211E;border:none;border-radius:16px}
QFrame#composer{background:#FAF8F4;border:1.5px solid #CEC6B7;border-radius:22px}
QFrame#composer:focus-within{border:1.5px solid #24211E}
QFrame#hero{background:#ECE7DC;border:1px solid #DDD6C8;border-radius:15px}
QFrame#warnbanner{background:#FBF2E1;border:1px solid #E7D0A5;border-radius:12px}
QFrame#dangerbanner{background:#FCEEEF;border:1px solid #E8C0C6;border-radius:12px}
QFrame#sealedcard{background:#F7F3FB;border:1.5px solid #B59BD0;border-radius:14px}
QFrame#offlinebanner{background:#ECF5EF;border:1px solid #C2DEC9;border-radius:12px}

QPushButton{background:#FAF8F4;color:#24211E;border:1px solid #D8D1C3;border-radius:9px;font-weight:600;font-size:12.5px;padding:6px 13px;min-height:18px}
QPushButton:hover{background:#EFECE4;border-color:#BFB6A5}
QPushButton:disabled{color:#A39B8F;background:#F1EEE7;border-color:#E5DFD3}

QPushButton#primary{background:#24211E;color:#FAF8F4;border:1px solid #24211E;border-radius:9px}
QPushButton#primary:hover{background:#3A3530;border-color:#3A3530}
QPushButton#primary:disabled{background:#9B948A;border-color:#9B948A}

QPushButton#pill{background:#FAF8F4;color:#24211E;border:1px solid #D5CEBF;border-radius:14px;font-size:12.5px;font-weight:600;padding:4px 12px;min-height:18px}
QPushButton#pill:hover{background:#EAE4D8;border-color:#BEB5A3}

QPushButton#sendbtn{background:#24211E;color:#FAF8F4;border:none;border-radius:15px;padding:0px;min-height:30px;max-height:30px;min-width:30px;max-width:30px}
QPushButton#sendbtn:hover{background:#3D3833}
QPushButton#sendbtn:disabled{background:#C5BEB2}

QPushButton#link{background:transparent;border:0;color:#2F7D57;padding:3px 7px;font-weight:600}
QPushButton#link:hover{background:#E8F2EC;border-radius:7px}

QPushButton#danger{color:#9E2F40;background:#FDF2F3;border:1px solid #EBC0C7}
QPushButton#danger:hover{background:#FAE3E6}

QPushButton#killswitch{color:#FAF8F4;background:#A63A4B;border:1px solid #8E2C3C;font-weight:700;border-radius:9px}
QPushButton#killswitch:hover{background:#8A2B3A}

QPushButton#navbutton{font-size:13px;text-align:left;border:none;background:transparent;color:#554F47;padding:7px 10px;font-weight:500;border-radius:9px}
QPushButton#navbutton:hover{background:#E5E0D5;color:#24211E}
QPushButton#navbutton:checked{background:#E1DACB;color:#24211E;font-weight:700}

QPushButton#agentitem{text-align:left;border:none;background:transparent;color:#24211E;padding:6px 8px;border-radius:10px}
QPushButton#agentitem:hover{background:#E6E1D6}
QPushButton#agentitem:checked{background:#E0D9CA}

QPushButton#addbot{background:transparent;color:#524C44;border:1px solid #CEC6B7;border-radius:14px;font-size:12.5px;font-weight:600;padding:6px 12px;text-align:left}
QPushButton#addbot:hover{background:#E6E1D6;border-color:#B5AC9A;color:#24211E}

QPushButton#wstab{font-size:12px;border:1px solid transparent;background:transparent;color:#6E665C;padding:5px 8px;border-radius:8px;font-weight:600}
QPushButton#wstab:hover{background:#E5E0D5;color:#24211E}
QPushButton#wstab:checked{background:#FAF8F4;color:#24211E;border:1px solid #D5CEBF}

QLineEdit,QPlainTextEdit,QComboBox,QSpinBox,QDoubleSpinBox,QListWidget,QTableWidget,QTreeWidget{
    border:1px solid #D8D1C3;background:#FAF8F4;color:#24211E;padding:6px 8px;border-radius:8px;
    selection-background-color:#24211E;selection-color:#FAF8F4
}
QLineEdit#composerinput{border:none;background:transparent;padding:6px 6px;font-size:13.5px;color:#24211E}
QComboBox,QSpinBox,QDoubleSpinBox,QLineEdit{min-height:20px}
QLineEdit:focus,QComboBox:focus,QPlainTextEdit:focus{border:1px solid #7C7366}
QLineEdit#composerinput:focus{border:none}
QHeaderView::section{background:#EFECE4;color:#5D554B;font-weight:600;border:none;border-bottom:1px solid #DFD9CC;padding:6px 8px}
QProgressBar{background:#E6E0D4;border-radius:4px;border:none;max-height:7px;min-height:7px}
QProgressBar::chunk{background:#2F7D57;border-radius:4px}
QScrollBar:vertical{width:9px;background:transparent}
QScrollBar::handle:vertical{background:#CFC8BA;min-height:24px;border-radius:4px}
QScrollBar::handle:vertical:hover{background:#B5AD9E}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0}
QTabWidget::pane{border:1px solid #DFD9CC;border-radius:10px;background:#FAF8F4;padding:8px}
QTabBar::tab{background:#EFECE4;color:#686055;padding:7px 14px;border-top-left-radius:8px;border-top-right-radius:8px;margin-right:3px;font-weight:600}
QTabBar::tab:selected{background:#FAF8F4;color:#24211E;border:1px solid #DFD9CC;border-bottom:none}
QToolTip{background:#24211E;border:1px solid #3F3A35;padding:6px 9px;color:#FAF8F4;border-radius:6px}
"""


def svg_icon(name: str, color: str = INK, size: int = 18) -> QIcon:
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
    """Warm minimalist Fennec geometric fox-ear emblem in espresso charcoal & sage mint."""
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(2)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)

    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor("#24211E"))
    grad.setColorAt(1.0, QColor("#3A342E"))
    p.setBrush(grad)
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(1, 1, size - 2, size - 2), size * 0.28, size * 0.28)

    s = size / 24.0
    left_ear = QPolygonF([QPointF(5.5 * s, 5.2 * s), QPointF(10.8 * s, 10.6 * s), QPointF(7.2 * s, 13.0 * s)])
    right_ear = QPolygonF([QPointF(18.5 * s, 5.2 * s), QPointF(13.2 * s, 10.6 * s), QPointF(16.8 * s, 13.0 * s)])
    snout = QPolygonF([QPointF(7.4 * s, 11.4 * s), QPointF(16.6 * s, 11.4 * s), QPointF(12.0 * s, 19.2 * s)])

    p.setBrush(QColor("#E8D9B5"))
    p.drawPolygon(left_ear)
    p.drawPolygon(right_ear)
    p.setBrush(QColor("#F6F3EC"))
    p.drawPolygon(snout)
    p.setBrush(QColor("#2F7D57"))
    p.drawEllipse(QPointF(12.0 * s, 17.6 * s), 1.45 * s, 1.45 * s)
    p.end()
    return pm


def avatar_badge(letter: str, bg: str = "#D5E6F4", fg: str = "#2A4B6C", size: int = 28) -> QLabel:
    """Circular pastel agent avatar badge modeled directly on CardBOT / Claude Desktop."""
    lbl = QLabel(letter[:1].upper())
    lbl.setAlignment(Qt.AlignCenter)
    lbl.setFixedSize(size, size)
    r = size // 2
    fs = max(10, int(size * 0.44))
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
        ic_color = "#FAF8F4" if style in ("primary", "killswitch", "sendbtn") else "#524C44"
        b.setIcon(svg_icon(icon_name, ic_color, 15))
        b.setIconSize(QSize(15, 15))
    return b


def badge(text: str, tone: str = "good") -> QLabel:
    palette = {
        "good": ("#246645", "#E4F2EA", "#C3E2CF"),
        "gray": ("#615A50", "#ECE7DC", "#DCD5C8"),
        "bad": ("#9E2F40", "#FAE8EA", "#EBC2C8"),
        "gold": ("#8D560F", "#F9EED8", "#E6D0A7"),
        "warn": ("#8D560F", "#F9EED8", "#E6D0A7"),
        "blue": ("#2E567E", "#E6EFF7", "#C6D9EC"),
        "purple": ("#5B3E82", "#F1EBF8", "#D7C6EB"),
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
    """Explicitly distinguishes measured live, measured offline, simulated, fallback, stale, fixture, and missing values."""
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
    line.setStyleSheet("background:#E4DED1;border:0;")
    return line


class ScrollSafeMixin:
    """Prevents accidental mouse-wheel value mutations inside scrollable pages."""

    def wheelEvent(self, event: Any) -> None:
        if self.hasFocus():  # type: ignore[attr-defined]
            super().wheelEvent(event)  # type: ignore[misc]
        else:
            event.ignore()


class SafeComboBox(ScrollSafeMixin, QComboBox):
    pass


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
    """Beginner-friendly disclosure panel hiding technical details until expanded."""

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
            "QToolButton{border:none;background:transparent;font-weight:650;font-size:13.5px;color:#24211E;padding:4px;}"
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
    """Quiet inline collapsible trace row modeled on `▸ Worked 18s · 2 steps` in CardBOT / Claude."""

    def __init__(self, summary: str, detail_text: str, expanded: bool = False) -> None:
        super().__init__()
        ly = make_layout(True, 4, (36, 2, 0, 2))
        self._toggle = QToolButton()
        self._toggle.setText(" " + summary.replace("&", "&&"))
        self._toggle.setCheckable(True)
        self._toggle.setChecked(expanded)
        self._toggle.setCursor(Qt.PointingHandCursor)
        self._toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self._toggle.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
        self._toggle.setStyleSheet(
            "QToolButton{border:none;background:transparent;font-size:12px;font-weight:600;color:#776F64;padding:2px 0;}"
            "QToolButton:hover{color:#24211E;}"
        )
        self._detail = QFrame()
        self._detail.setStyleSheet(
            "QFrame{background:#F1ECE1;border-left:2px solid #CCC4B5;border-radius:4px;padding:6px 10px;}"
        )
        dl = make_layout(True, 3, (8, 6, 8, 6))
        dl.addWidget(make_label(detail_text, 12, "#575046", 400, wrap=True, mono=True))
        self._detail.setLayout(dl)
        self._detail.setVisible(expanded)

        ly.addWidget(self._toggle)
        ly.addWidget(self._detail)
        self.setLayout(ly)
        self._toggle.toggled.connect(self._on_toggle)

    def _on_toggle(self, checked: bool) -> None:
        self._toggle.setArrowType(Qt.DownArrow if checked else Qt.RightArrow)
        self._detail.setVisible(checked)


class AgentMessageBubble(QWidget):
    """Warm parchment assistant/run card with left avatar and quiet monospace telemetry footer."""

    def __init__(
        self,
        *,
        avatar_letter: str = "L",
        avatar_bg: str = "#CBE0F5",
        avatar_fg: str = "#27496D",
        title: str = "",
        body_paragraphs: Sequence[str] = (),
        bullets: Sequence[str] = (),
        footer_meta: str = "",
        origin: Optional[str] = None,
        action_buttons: Sequence[QPushButton] = (),
    ) -> None:
        super().__init__()
        outer = make_layout(True, 4, (0, 2, 0, 6))
        row_ly = make_layout(False, 10, 0)

        av_col = make_layout(True, 0, (0, 0, 0, 4))
        av_col.addStretch(1)
        av_col.addWidget(avatar_badge(avatar_letter, avatar_bg, avatar_fg, 28))
        row_ly.addLayout(av_col)

        bubble = QFrame()
        bubble.setObjectName("bubble")
        bl = make_layout(True, 7, (16, 13, 16, 13))
        if title or origin:
            top = hrow()
            if title:
                top.addWidget(make_label(title, 13.5, INK, 650, wrap=True), 1)
            else:
                top.addStretch(1)
            if origin:
                top.addWidget(origin_badge(origin))
            bl.addLayout(top)
        for para in body_paragraphs:
            if para:
                bl.addWidget(make_label(para, 13.5, INK, 400, wrap=True))
        if bullets:
            for b in bullets:
                bl.addWidget(make_label(f"•  {b}", 13, "#312D28", 400, wrap=True))
        if action_buttons:
            act_row = hrow(*action_buttons, 1, gap=8)
            act_row.setContentsMargins(0, 4, 0, 0)
            bl.addLayout(act_row)
        bubble.setLayout(bl)
        row_ly.addWidget(bubble, 1)
        outer.addLayout(row_ly)

        if footer_meta:
            foot = make_layout(False, 8, (40, 0, 0, 0))
            foot.addWidget(make_label(footer_meta, 11.5, MUTE, 400, mono=True))
            foot.addStretch(1)
            outer.addLayout(foot)

        self.setLayout(outer)


class UserActionBubble(QWidget):
    """Right-aligned warm charcoal user prompt/action pill matching CardBOT / Claude Desktop."""

    def __init__(self, text: str, timestamp: str = "", status_text: str = "replied") -> None:
        super().__init__()
        outer = make_layout(True, 4, (0, 4, 0, 4))
        top = hrow(1)
        pill = QFrame()
        pill.setObjectName("userbubble")
        pl = make_layout(True, 0, (15, 9, 15, 9))
        pl.addWidget(make_label(text, 13.5, "#FAF8F4", 500, wrap=True))
        pill.setLayout(pl)
        top.addWidget(pill)
        outer.addLayout(top)

        if timestamp or status_text:
            meta = hrow(1, gap=6)
            if timestamp:
                meta.addWidget(make_label(timestamp, 11, MUTE, 400, mono=True))
            if status_text:
                st = make_label(status_text, 10.5, "#615A50", 600)
                st.setStyleSheet(
                    "background:#ECE7DC;color:#615A50;border:1px solid #DDD6C8;border-radius:8px;padding:1px 7px;font-size:10.5px;font-weight:600;"
                )
                meta.addWidget(st)
            outer.addLayout(meta)
        self.setLayout(outer)


class MeshBanner(QWidget):
    """Subtle warm sage-and-ochre contour wave ornament harmonized with warm paper aesthetic."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(96)
        self.setMinimumWidth(90)

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = max(1, self.width())
        for i in range(16):
            path = QPainterPath()
            for x in range(0, w + 4, 4):
                t = x / w
                y = 48 + (i - 8) * 2.1 + 16 * math.sin(t * 6.5 + i * 0.14) + 9 * math.cos(t * 10 - i * 0.08)
                if x:
                    path.lineTo(x, y)
                else:
                    path.moveTo(x, y)
            grad = QLinearGradient(0, 0, w, 0)
            for stop, alpha in [(0.0, 0), (0.45, 90), (0.85, 160), (1.0, 30)]:
                grad.setColorAt(stop, QColor(47, 125, 87, alpha))
            p.setPen(QPen(grad, 1.0))
            p.drawPath(path)
        p.end()


class SimpleBarChart(QWidget):
    """Evidence-linked horizontal bar chart: every bar shows exact value, sample count, and emits click."""

    bar_clicked = Signal(str)

    def __init__(self, items: Sequence[Tuple[str, float, str, str, str]], max_val: float = 100.0) -> None:
        """items: list of (key, value, display_label, meta_text, hex_color)"""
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
            p.setPen(QColor(INK))
            p.drawText(QRectF(4, y, label_w - 8, 24), Qt.AlignVCenter | Qt.AlignLeft, short_text(disp, 28))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#E8E2D6"))
            p.drawRoundedRect(QRectF(label_w, y + 6, bar_w, 12), 5, 5)
            frac = max(0.0, min(1.0, val / self._max_val))
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(label_w, y + 6, max(4.0, bar_w * frac), 12), 5, 5)
            p.setFont(font_val)
            p.setPen(QColor(MUTE))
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
    """Interactive clickable stage graph rendering the exact live Fennec harness execution pipeline."""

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
            "ready": ("#2F7D57", "#ECF5EF"),
            "enforced": ("#3A648F", "#EAF1F8"),
            "running": ("#A96816", "#FBF2E1"),
            "blocked": ("#A63A4B", "#FCEEEF"),
            "idle": ("#776F64", "#EFECE4"),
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
            p.setPen(QPen(QColor("#24211E" if is_sel else fg), 2.2 if is_sel else 1.2))
            p.drawRoundedRect(rect, 12, 12)

            f_title = QFont("Segoe UI", 9)
            f_title.setWeight(QFont.Bold)
            p.setFont(f_title)
            p.setPen(QColor(INK))
            p.drawText(QRectF(x + 10, y + 8, box_w - 20, 22), Qt.AlignLeft | Qt.AlignVCenter, f"{idx + 1}. {short_text(st['name'], 22)}")

            f_sub = QFont("Segoe UI", 8)
            p.setFont(f_sub)
            p.setPen(QColor(MUTE))
            p.drawText(QRectF(x + 10, y + 30, box_w - 20, 20), Qt.AlignLeft | Qt.AlignVCenter, short_text(st.get("owner", ""), 28))

            p.setPen(QColor(fg))
            f_st = QFont("Consolas", 8)
            f_st.setWeight(QFont.Bold)
            p.setFont(f_st)
            p.drawText(QRectF(x + 10, y + 50, box_w - 20, 18), Qt.AlignLeft | Qt.AlignVCenter, str(st.get("state", "idle")).upper())

        p.setPen(QPen(QColor("#B7AEA0"), 1.5))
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
