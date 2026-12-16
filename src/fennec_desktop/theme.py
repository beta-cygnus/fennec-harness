"""Shared visual design system extending Neon's clean light-slate & dark-teal aesthetic for Fennec.

Includes:
- Consistent typography, spacing, high-contrast status tags, and ScrollSafe controls
- Crisp vector SVG icons for all 10 Fennec screens + 10 Neon Local Tools screens
- Custom Fennec geometric logo & `.ico` exporter
- Reusable widgets: `ExpandableSection`, `OriginBadge`, `SimpleBarChart`, `PipelineFlowCanvas`, `MeshBanner`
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

INK = "#162337"
MUTE = "#5c6f85"
TEAL = "#007965"
GREEN = "#51e1b0"
AMBER = "#b97309"
CRIMSON = "#b32842"
COBALT = "#2c5aa0"

ICON_PATHS: Dict[str, str] = {
    "Home": "M3 10.5L12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z",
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
QWidget{font-family:'Segoe UI';font-size:13.5px;color:#142537}
QMainWindow,QDialog,QScrollArea,QWidget#page{background:#f5f7fa;border:none}
QFrame#nav{background:#101e30}
QFrame#bar{background:white;border-bottom:1px solid #e1e6ee}
QFrame#card{background:white;border:1px solid #dfe5ed;border-radius:12px}
QFrame#hero{background:#123146;border-radius:12px}
QFrame#warnbanner{background:#fff8e6;border:1px solid #f0d08a;border-radius:10px}
QFrame#dangerbanner{background:#fff1f3;border:1px solid #f3b5c0;border-radius:10px}
QFrame#sealedcard{background:#fdfaff;border:2px solid #8a63b8;border-radius:12px}
QFrame#offlinebanner{background:#eaf7f2;border:1px solid #9ad9c5;border-radius:10px}
QPushButton{background:white;border:1px solid #d4dde6;border-radius:7px;font-weight:600;font-size:13px;padding:7px 13px;min-height:18px}
QPushButton:hover{background:#edf5f6;border-color:#8cb6b0}
QPushButton:disabled{color:#93a2af;background:#eef2f5;border-color:#e0e6ec}
QPushButton#primary{background:#087862;color:white;border:1px solid #087862}
QPushButton#primary:hover{background:#005c4e}
QPushButton#primary:disabled{background:#93b7b1;border-color:#93b7b1}
QPushButton#link{background:transparent;border:0;color:#007660;padding:4px 7px}
QPushButton#link:hover{background:#edf9f5}
QPushButton#danger{color:#b02643;background:#fff4f5;border-color:#f4c2cb}
QPushButton#danger:hover{background:#ffe5e9}
QPushButton#killswitch{color:white;background:#b32842;border:1px solid #941b32;font-weight:700}
QPushButton#killswitch:hover{background:#921a30}
QPushButton#navbutton{font-size:13.5px;text-align:left;border:none;background:transparent;color:#bfccdc;padding:9px 13px;font-weight:500;border-radius:7px}
QPushButton#navbutton:hover{background:#1c3045}
QPushButton#navbutton:checked{background:#194039;color:#7deec7;font-weight:600}
QPushButton#wstab{font-size:12.5px;border:1px solid #2b425c;background:#16293f;color:#c0d1e2;padding:6px 10px;border-radius:7px;font-weight:600}
QPushButton#wstab:hover{background:#213a56}
QPushButton#wstab:checked{background:#087862;color:white;border-color:#51e1b0}
QLineEdit,QPlainTextEdit,QComboBox,QSpinBox,QDoubleSpinBox,QListWidget,QTableWidget,QTreeWidget{border:1px solid #d4dde6;background:white;padding:6px;border-radius:6px;selection-background-color:#117b68;selection-color:white}
QComboBox,QSpinBox,QDoubleSpinBox,QLineEdit{min-height:20px}
QLineEdit:focus,QComboBox:focus,QPlainTextEdit:focus{border:1px solid #00a483}
QHeaderView::section{background:#f1f5f9;color:#47596d;font-weight:600;border:none;border-bottom:1px solid #dce3eb;padding:6px 8px}
QProgressBar{background:#e6edf1;border-radius:4px;border:none;max-height:8px;min-height:8px}
QProgressBar::chunk{background:#10a686;border-radius:4px}
QScrollBar:vertical{width:10px;background:transparent}
QScrollBar::handle:vertical{background:#c5d1dc;min-height:24px;border-radius:5px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0}
QTabWidget::pane{border:1px solid #dfe5ed;border-radius:8px;background:white;padding:6px}
QTabBar::tab{background:#edf2f7;color:#495d73;padding:7px 14px;border-top-left-radius:7px;border-top-right-radius:7px;margin-right:3px;font-weight:600}
QTabBar::tab:selected{background:white;color:#007965;border:1px solid #dfe5ed;border-bottom:none}
QToolTip{background:white;border:1px solid #ccd8e4;padding:6px;color:#183247}
"""


def svg_icon(name: str, color: str = INK, size: int = 18) -> QIcon:
    path_d = ICON_PATHS.get(name, ICON_PATHS["Home"])
    pix = QPixmap(size * 2, size * 2)
    pix.fill(Qt.transparent)
    pix.setDevicePixelRatio(2)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<path d="{path_d}" fill="none" stroke="{color}" stroke-width="1.8" '
        f'stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    painter = QPainter(pix)
    QSvgRenderer(svg.encode("utf-8")).render(painter, QRectF(0, 0, size, size))
    painter.end()
    return QIcon(pix)


def fennec_logo_pixmap(size: int = 64) -> QPixmap:
    """Crisp geometric Fennec emblem (dark navy rounded badge + stylized teal/mint fox ears & F mark)."""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 64.0, size / 64.0)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#102335"))
    p.drawRoundedRect(QRectF(0, 0, 64, 64), 15, 15)
    # Left ear
    p.setBrush(QColor("#51e1b0"))
    p.drawPolygon(QPolygonF([QPointF(10, 12), QPointF(28, 22), QPointF(16, 36)]))
    # Right ear
    p.drawPolygon(QPolygonF([QPointF(54, 12), QPointF(36, 22), QPointF(48, 36)]))
    # Head / snout diamond
    p.setBrush(QColor("#1fae93"))
    p.drawPolygon(QPolygonF([QPointF(16, 26), QPointF(48, 26), QPointF(32, 54)]))
    # Inner face highlight
    p.setBrush(QColor("#b8ffea"))
    p.drawPolygon(QPolygonF([QPointF(24, 30), QPointF(40, 30), QPointF(32, 46)]))
    p.end()
    return pix


def make_label(text: Any, size: int = 13, color: str = INK, weight: int = 400, wrap: bool = False) -> QLabel:
    lbl = QLabel(str(text))
    lbl.setTextFormat(Qt.PlainText)
    lbl.setWordWrap(wrap)
    lbl.setStyleSheet(f"color:{color};font-size:{size}px;font-weight:{weight};background:transparent;border:0;")
    return lbl


def heading(text: str) -> QLabel:
    return make_label(text, 17, INK, 650, wrap=True)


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
        ic_color = "white" if style in ("primary", "killswitch") else TEAL
        b.setIcon(svg_icon(icon_name, ic_color, 16))
        b.setIconSize(QSize(16, 16))
    return b


def badge(text: str, tone: str = "good") -> QLabel:
    palette = {
        "good": ("#006852", "#daf7ec"),
        "gray": ("#53647a", "#edf1f6"),
        "bad": ("#b32842", "#ffebed"),
        "gold": ("#8c5804", "#fff2d6"),
        "blue": ("#2c5aa0", "#e9efff"),
        "purple": ("#5c378a", "#f2ebff"),
    }
    fg, bg = palette.get(tone, palette["gray"])
    lbl = make_label(text, 11.5, fg, 650)
    lbl.setStyleSheet(f"color:{fg};background:{bg};font-size:11.5px;font-weight:650;border-radius:6px;padding:3px 9px;")
    lbl.setFixedHeight(24)
    lbl.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    return lbl


def origin_badge(origin: str) -> QLabel:
    """Explicitly distinguishes measured live, measured offline, simulated, fallback, stale, fixture, and missing values."""
    mapping = {
        "measured_live": ("Measured (Live)", "good"),
        "measured_offline": ("Measured (Offline)", "blue"),
        "simulated": ("Simulated (Functional Check)", "gold"),
        "fallback": ("FALLBACK (Degraded)", "bad"),
        "fixture": ("FIXTURE (Disconnected)", "purple"),
        "stale": ("Stale", "gold"),
        "missing": ("No Data", "gray"),
    }
    label_txt, tone = mapping.get(origin, (origin, "gray"))
    return badge(label_txt, tone)


def hr() -> QFrame:
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet("background:#e7ecf2;")
    return line


def short_text(s: Any, n: int = 56) -> str:
    txt = " ".join(str(s).split())
    return txt if len(txt) <= n else txt[: n - 1] + "…"


class ScrollSafeMixin:
    def wheelEvent(self, event: Any) -> None:
        event.ignore()


class SafeComboBox(ScrollSafeMixin, QComboBox):
    pass


class SafeSpinBox(ScrollSafeMixin, QSpinBox):
    pass


class SafeDoubleSpinBox(ScrollSafeMixin, QDoubleSpinBox):
    pass


def labeled_field(title: str, widget: QWidget, tooltip: str = "") -> QVBoxLayout:
    lbl = make_label(title, 12.5, MUTE, 600)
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
            "QToolButton{border:none;background:transparent;font-weight:650;font-size:14px;color:#162337;padding:4px;}"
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


class MeshBanner(QWidget):
    """Animated-style static teal wave ornament inherited from Neon's hero header."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(112)
        self.setMinimumWidth(100)

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = max(1, self.width())
        for i in range(20):
            path = QPainterPath()
            for x in range(0, w + 4, 4):
                t = x / w
                y = 58 + (i - 10) * 2 + 20 * math.sin(t * 7 + i * 0.13) + 11 * math.cos(t * 11 - i * 0.09)
                if x:
                    path.lineTo(x, y)
                else:
                    path.moveTo(x, y)
            grad = QLinearGradient(0, 0, w, 0)
            for stop, alpha in [(0.0, 0), (0.45, 130), (0.85, 220), (1.0, 40)]:
                grad.setColorAt(stop, QColor(81, 225, 176, alpha))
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
        val_w = 135
        bar_w = max(40, w - label_w - val_w - 18)
        y = 10
        font_lbl = QFont("Segoe UI", 9)
        font_lbl.setWeight(QFont.DemiBold)
        font_val = QFont("Segoe UI", 9)
        for key, val, disp, meta, color in self._items:
            row_rect = QRectF(0, y, w, 28)
            self._hit_rects.append((row_rect, key))
            p.setFont(font_lbl)
            p.setPen(QColor(INK))
            p.drawText(QRectF(4, y, label_w - 8, 24), Qt.AlignVCenter | Qt.AlignLeft, short_text(disp, 28))
            # Track
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#e9eff4"))
            p.drawRoundedRect(QRectF(label_w, y + 5, bar_w, 14), 5, 5)
            # Fill
            frac = max(0.0, min(1.0, val / self._max_val))
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(label_w, y + 5, max(4.0, bar_w * frac), 14), 5, 5)
            # Value + sample metadata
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
        gap_x = 20
        gap_y = 26
        box_w = max(130, (w - (cols + 1) * gap_x) // cols)
        box_h = 74

        state_colors = {
            "ready": ("#007965", "#eaf8f3"),
            "enforced": ("#2c5aa0", "#edf3ff"),
            "running": ("#0b6bcb", "#dff0ff"),
            "blocked": ("#b32842", "#ffebee"),
            "idle": ("#62758a", "#f4f7fa"),
        }

        centers: List[QPointF] = []
        for idx, st in enumerate(self._stages):
            r_idx = idx // cols
            c_idx = idx % cols
            x = gap_x + c_idx * (box_w + gap_x)
            y = 14 + r_idx * (box_h + gap_y)
            rect = QRectF(x, y, box_w, box_h)
            self._rects.append((rect, st))
            centers.append(rect.center())

            fg, bg = state_colors.get(st.get("state", "idle"), state_colors["idle"])
            is_sel = st.get("id") == self._selected_id
            p.setBrush(QColor(bg))
            p.setPen(QPen(QColor("#007965" if is_sel else fg), 2.4 if is_sel else 1.3))
            p.drawRoundedRect(rect, 10, 10)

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
            f_st = QFont("Segoe UI", 8)
            f_st.setWeight(QFont.Bold)
            p.setFont(f_st)
            p.drawText(QRectF(x + 10, y + 50, box_w - 20, 18), Qt.AlignLeft | Qt.AlignVCenter, str(st.get("state", "idle")).upper())

        # Draw crisp flow connectors between consecutive stages
        p.setPen(QPen(QColor("#8aa0b5"), 1.6))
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
                self._selected_id = st["id"]
                self.update()
                self.stage_selected.emit(st)
                return
