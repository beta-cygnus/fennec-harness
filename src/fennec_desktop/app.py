"""1-for-1 OpenAI ChatGPT / Codex Desktop UI Shell for Fennec Harness.

Matched directly to the updated 2026 ChatGPT / Codex Windows desktop screenshots:
- Left Sidebar (`#171717`, `236px`):
  - Top-left Mode Dropdown (`Fennec ▾`):
    1. `Fennec`        — Run, inspect, and evolve (clean Codex sidebar + Recents)
    2. `Harness Lab`   — Extra dropdown item exposing SIM Explorer, Retrieval Lab,
                         Evaluation & Sealed, Models & Budgets, Controls & Safety, Pipeline, Builder, Diffs
    3. `Local Tools`   — All 10 preserved Neon modules in isolated side-by-side state
  - Top-right `≡` filter & `🔍` Command Palette (`Ctrl+K`)
  - Primary icon items (`New experiment`, `Thread & Home`, `Runs & Diffs`, `Live Pipeline`, `Retrieval Lab`, `More`)
  - `Projects ›` (trusted repo root switcher) + `Recents` (live clickable run history)
  - Bottom workspace status footer with `?` (F1) and `⚙` (Controls)
- Center Matte Canvas (`#212121`):
  - Slim top header (`Fennec · <view> ▾` + `OFFLINE SAFE $0` pill + `↻` + `◫` Context Card + `+` Quick Lab Tiles)
  - Floating Right Context Panel (`Outputs / Subagents / Sources` — Screenshot 4) & Quick Lab Launcher (`+ New tab` 2x2 tiles — Screenshot 3)
  - Floating `Search Fennec` Command Palette Modal (`Ctrl+K` — Screenshot 5)

All guardrails, read-only SQLite bridge, evolution-proof controls, Persistent Mode close-guard,
stale async generation guard, and isolated Neon Local Tools remain 100% intact.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

# Support direct script invocation under Python `-I` (isolated mode), which ignores PYTHONPATH
_SRC_DIR = str(Path(__file__).resolve().parents[1])
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from PySide6.QtCore import QLockFile, QPoint, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QFontDatabase, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from fennec_desktop.async_worker import AsyncTaskRunner
from fennec_desktop.harness_adapter import (
    SubprocessBridgeAdapter,
    discover_default_fennec_root,
    discover_fennec_python,
)
from fennec_desktop.neon_workspace import NEON_MODULES, NeonLocalToolsHost, discover_neon_source
from fennec_desktop.prefs_store import UIPrefsStore
from fennec_desktop.screens_core import BuilderScreen, HistoryScreen, HomeScreen, PipelineScreen
from fennec_desktop.screens_lab import (
    AutomationControlsScreen,
    EvaluationScreen,
    HelpScreen,
    ModelsBudgetsScreen,
    RetrievalLabScreen,
    SIMExplorerScreen,
)
from fennec_desktop.theme import (
    AMBER,
    CRIMSON,
    INK,
    MUTE,
    STYLE,
    TEAL,
    avatar_badge,
    badge,
    btn,
    fennec_logo_pixmap,
    hint,
    hr,
    hrow,
    make_label,
    make_layout,
    short_text,
    svg_icon,
    vcol,
    wrap_frame,
)

# Canonical 10 Fennec screens (Ctrl+1..Ctrl+9, Ctrl+0)
FENNEC_SCREEN_META: List[Tuple[str, str, str, str]] = [
    ("Home", "Thread & Home", "Home", "Main Fennec thread, loop diagram & $0 command composer"),
    ("Builder", "New experiment", "Builder", "Configure, preview cost, and launch offline or gated live runs"),
    ("Pipeline", "Live Pipeline", "Pipeline", "8-stage verified execution graph, logs & pause/cancel"),
    ("History", "Runs & Diffs", "History", "Immutable run history, parent/child diff & confounder audit"),
    ("SIM", "SIM Explorer", "SIM", "Optimizer-only root causes + separate Proposal Audit Log"),
    ("Retrieval", "Retrieval Lab", "Retrieval", "Word BM25F, char n-gram, local ONNX dense & fallback probe"),
    ("Evaluation", "Evaluation & Sealed", "Evaluation", "4-arm CRSI transfer + Human-Only Sealed Scorecards"),
    ("Models", "Models & Budgets", "Models", "Requested vs verified role bindings & SQLite API spend ledger"),
    ("Automation", "Controls & Safety", "Automation", "Evolution-proof Persistent Mode, Circuit Breakers & Kill Switch"),
    ("Help", "Help & Guide", "Help", "Safe offline walkthrough, shortcuts & interactive F1 field guide"),
]

FENNEC_SCREEN_ORDER: List[str] = [k for k, _, _, _ in FENNEC_SCREEN_META]
SCREEN_LABEL_MAP: Dict[str, str] = {k: title for k, title, _, _ in FENNEC_SCREEN_META}
SCREEN_ICON_MAP: Dict[str, str] = {k: ic for k, _, ic, _ in FENNEC_SCREEN_META}

# Codex-style slim primary items when in `Fennec` mode (matching Screenshot 3)
CODEX_PRIMARY_ITEMS: List[Tuple[str, str, str]] = [
    ("Builder", "New experiment", "Builder"),
    ("Home", "Thread & Home", "Home"),
    ("Pipeline", "Live Pipeline", "Pipeline"),
    ("History", "Runs & Diffs", "History"),
    ("Retrieval", "Retrieval Lab", "Retrieval"),
]

# Extra dropdown item `Harness Lab` exposes every deep research & governance screen directly
HARNESS_LAB_ITEMS: List[Tuple[str, str, str]] = [
    ("SIM", "SIM Explorer", "SIM"),
    ("Models", "Models & Budgets", "Models"),
    ("Retrieval", "Retrieval Lab", "Retrieval"),
    ("Evaluation", "Evaluation & Sealed", "Evaluation"),
    ("Automation", "Controls & Safety", "Automation"),
    ("Pipeline", "Live Pipeline", "Pipeline"),
    ("History", "Runs & Diffs", "History"),
    ("Builder", "Experiment Builder", "Builder"),
    ("Help", "Help & Guide", "Help"),
]

NEON_NAV_GROUPS: List[Tuple[str, List[str]]] = [
    ("WORKSPACE", ["Overview", "Router", "Providers", "Agents", "Workflows"]),
    ("LAB", ["Research", "Evolution", "Benchmarks", "Memory"]),
    ("SYSTEM", ["Settings"]),
]


def discover_tutorial_path(explicit: Optional[str] = None, fennec_root: Optional[Path] = None) -> Path:
    candidates: List[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_p = os.environ.get("FENNEC_TUTORIAL_PATH")
    if env_p:
        candidates.append(Path(env_p))
    if fennec_root:
        candidates.append(fennec_root / "dist" / "Fennec-Desktop" / "Fennec-Tutorial.html")
        candidates.append(fennec_root / "docs" / "Fennec-Tutorial.html")
    here = Path(__file__).resolve()
    if len(here.parents) >= 3:
        candidates.append(here.parents[2] / "dist" / "Fennec-Desktop" / "Fennec-Tutorial.html")
    for c in candidates:
        if c.is_file():
            return c
    return candidates[0] if candidates else Path("Fennec-Tutorial.html")


class _ModePopupRow(QFrame):
    """Uniform fixed-height clickable row inside the top-left mode dropdown."""

    def __init__(self, title: str, subtitle: str, is_current: bool, on_click: Callable[[], None]) -> None:
        super().__init__()
        self._on_click = on_click
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("modepoprow")
        self.setFixedHeight(44)
        bg = "#323232" if is_current else "transparent"
        self.setStyleSheet(
            f"QFrame#modepoprow{{background:{bg};border:none;border-radius:9px;}}"
            "QFrame#modepoprow:hover{background:#363636;}"
        )
        chk_lbl = QLabel()
        chk_lbl.setFixedSize(16, 16)
        chk_lbl.setStyleSheet("background:transparent;border:none;")
        if is_current:
            chk_lbl.setPixmap(svg_icon("Check", "#ECECEC", 15).pixmap(15, 15))
        ly = hrow(
            vcol(
                make_label(title, 13, "#FFFFFF", 650, wrap=False),
                make_label(subtitle, 11.5, "#9A9A9A", 400, wrap=False),
                gap=1,
            ),
            1,
            chk_lbl,
            gap=8,
        )
        ly.setContentsMargins(10, 5, 10, 5)
        self.setLayout(ly)

    def mousePressEvent(self, event: Any) -> None:
        self._on_click()
        super().mousePressEvent(event)


class _ModeDropdownPopup(QFrame):
    """Exact 1-for-1 tight replica of Screenshot 2's top-left `Codex ▾` floating switcher card
    with the extra `Harness Lab` item for SIM Explorer, Models & Budgets, Retrieval, Evaluation & Controls."""

    def __init__(self, active_mode: str, on_select: Callable[[str], None], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setStyleSheet("background:transparent;border:none;")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        card_f = QFrame()
        card_f.setObjectName("popover")
        card_f.setStyleSheet("QFrame#popover{background:#262626;border:1px solid #3C3C3C;border-radius:12px;}")
        ly = make_layout(True, 2, 6)

        modes = [
            ("fennec", "Fennec", "Run, inspect, and evolve"),
            ("lab", "Harness Lab", "SIM, Models, Retrieval & Controls"),
            ("neon", "Local Tools", "Preserved Neon modules (isolated)"),
        ]
        for key, title, sub in modes:
            row = _ModePopupRow(title, sub, key == active_mode, lambda k=key: (self.close(), on_select(k)))
            ly.addWidget(row)

        card_f.setLayout(ly)
        outer.addWidget(card_f)
        self.setFixedSize(256, 3 * 44 + 2 * 2 + 12)


class _CommandPaletteDialog(QDialog):
    """Exact 1-for-1 replica of Screenshot 5's `Search ChatGPT` floating modal (`Ctrl+K`)."""

    def __init__(self, win: "FennecMainWindow") -> None:
        super().__init__(win)
        self.win = win
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setModal(True)
        self.resize(620, 460)
        self.setStyleSheet("QDialog{background:#222222;border:1px solid #3C3C3C;border-radius:16px;}")

        self._category: str = "All"
        outer = make_layout(True, 0, 0)

        # Top Search Input Bar
        top = hrow(gap=8)
        top.setContentsMargins(16, 12, 12, 10)
        self._search = QLineEdit()
        self._search.setObjectName("composerinput")
        self._search.setPlaceholderText("Search Fennec runs, Harness Lab screens, or actions…")
        self._search.textChanged.connect(self._render_results)
        close_b = btn("×", self.reject, "ghosticon")
        top.addWidget(self._search, 1)
        top.addWidget(close_b)
        outer.addLayout(top)
        outer.addWidget(hr())

        # Scrollable Results Body
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setStyleSheet("background:transparent;")
        outer.addWidget(self._scroll, 1)

        # Bottom Category Filter Strip (`All | Runs | Actions | Lab | Local`)
        outer.addWidget(hr())
        foot = hrow(gap=4)
        foot.setContentsMargins(12, 8, 12, 8)
        self._cat_btns: Dict[str, QPushButton] = {}
        for cat in ("All", "Runs", "Actions", "Lab", "Local"):
            b = btn(cat, lambda c=cat: self._set_cat(c), "navbutton")
            b.setCheckable(True)
            b.setChecked(cat == "All")
            self._cat_btns[cat] = b
            foot.addWidget(b)
        foot.addStretch(1)
        foot.addWidget(make_label("Esc to close", 11, "#7A7A7A", 400, mono=True))
        outer.addLayout(foot)

        self.setLayout(outer)
        self._render_results()
        self._search.setFocus()

    def _set_cat(self, cat: str) -> None:
        self._category = cat
        for k, b in self._cat_btns.items():
            b.setChecked(k == cat)
        self._render_results()

    def _run_and_close(self, fn: Callable[[], Any]) -> None:
        self.accept()
        fn()

    def _render_results(self) -> None:
        q = self._search.text().strip().lower()
        body = QWidget()
        body.setStyleSheet("background:transparent;")
        ly = make_layout(True, 3, (12, 10, 12, 10))

        def _matches(text: str) -> bool:
            return (not q) or (q in text.lower())

        def _row(icon_name: str, label_txt: str, right_hint: str, fn: Callable[[], Any]) -> None:
            b = QPushButton()
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(
                "QPushButton{background:transparent;border:none;border-radius:8px;padding:6px 10px;text-align:left;}"
                "QPushButton:hover{background:#303030;}"
            )
            rl = hrow(make_label(label_txt, 13, "#ECECEC", 500), 1, make_label(right_hint, 11.5, "#8A8A8A", 400, mono=True))
            rl.setContentsMargins(24, 2, 6, 2)
            b.setLayout(rl)
            b.setIcon(svg_icon(icon_name, "#B0B0B0", 15))
            b.setIconSize(QSize(15, 15))
            b.setFixedHeight(34)
            b.clicked.connect(lambda _=False: self._run_and_close(fn))
            ly.addWidget(b)

        # Quick Actions
        if self._category in ("All", "Actions"):
            actions = [
                ("Builder", "New experiment", "Ctrl+N", lambda: self.win.navigate("Builder")),
                ("Folder", "Open Fennec root folder…", "Ctrl+O", self.win._choose_fennec_root_dialog),
                ("Play", "Replay offline ($0)", "$0 local", lambda: (self.win.navigate("Home"), self.win.screens["Home"]._quick_offline_replay())),
                ("Help", "Open Interactive Tutorial", "F1", self.win.open_tutorial),
            ]
            shown = [a for a in actions if _matches(a[1] + " " + a[2])]
            if shown:
                ly.addWidget(make_label("Quick actions", 11.5, "#8E8E8E", 600))
                for ic, lbl, sh, fn in shown:
                    _row(ic, lbl, sh, fn)

        # Harness Lab Screens
        if self._category in ("All", "Lab"):
            lab_rows = [m for m in FENNEC_SCREEN_META if _matches(m[1] + " " + m[3])]
            if lab_rows:
                ly.addSpacing(6)
                ly.addWidget(make_label("Harness Lab & Workbench", 11.5, "#8E8E8E", 600))
                for key, title, ic, desc in lab_rows:
                    _row(ic, title, short_text(desc, 34), lambda k=key: self.win.navigate(k))

        # Recent Runs
        if self._category in ("All", "Runs"):
            runs = [r for r in self.win._cached_runs if _matches(str(r.get("run_id", "")) + " " + str(r.get("model_id", "")))]
            if runs:
                ly.addSpacing(6)
                ly.addWidget(make_label("Recent runs", 11.5, "#8E8E8E", 600))
                for r in runs[:8]:
                    rid = str(r.get("run_id", ""))
                    sc = r.get("primary_score_pct")
                    meta = f"{sc:.1f}% · {r.get('model_id', '')}" if isinstance(sc, (int, float)) else str(r.get("track", ""))
                    _row("History", short_text(rid, 42), meta, lambda r_id=rid: self.win.open_recent_run(r_id))

        # Neon Local Tools
        if self._category in ("All", "Local"):
            mods = [m for m in NEON_MODULES if _matches("neon local " + m)]
            if mods:
                ly.addSpacing(6)
                ly.addWidget(make_label("Local Tools (Neon Side-by-Side)", 11.5, "#8E8E8E", 600))
                for m in mods[:6]:
                    _row(m, f"Local Tools · {m}", "isolated", lambda mod=m: (self.win.switch_workspace("neon"), self.win.navigate_neon(mod)))

        ly.addStretch(1)
        body.setLayout(ly)
        self._scroll.setWidget(body)


class FennecMainWindow(QMainWindow):
    """1-for-1 ChatGPT / Codex Desktop UI Shell hosting all 10 Fennec screens + 10 isolated Neon modules."""

    def __init__(
        self,
        fennec_root: Optional[Path] = None,
        state_dir: Optional[Path] = None,
        fennec_python: Optional[str] = None,
        neon_source_dir: Optional[Path] = None,
        tutorial_path: Optional[Path] = None,
        skip_initial_async: bool = False,
    ) -> None:
        super().__init__()
        self.setWindowTitle("Fennec")
        self.setWindowIcon(QIcon(fennec_logo_pixmap(64)))
        self.setMinimumSize(980, 640)
        self.resize(1340, 860)

        resolved_root = fennec_root if fennec_root is not None else discover_default_fennec_root()
        self.state_dir = Path(state_dir) if state_dir else ((resolved_root / "desktop_state") if resolved_root else (Path.home() / ".fennec_desktop"))
        self.state_dir.mkdir(parents=True, exist_ok=True)

        self.prefs = UIPrefsStore(self.state_dir / "fennec_ui_prefs.sqlite3")
        if fennec_root is None:
            saved_root = self.prefs.get("fennec_root")
            if saved_root and Path(saved_root).is_dir():
                resolved_root = Path(saved_root)

        self.fennec_python = discover_fennec_python(fennec_python)
        self.adapter = SubprocessBridgeAdapter(project_root=resolved_root, python_exe=self.fennec_python)
        self.runner = AsyncTaskRunner(max_threads=4, parent=self)
        self.tutorial_path = discover_tutorial_path(str(tutorial_path) if tutorial_path else None, resolved_root)
        self._neon_source_dir = neon_source_dir or discover_neon_source()

        self.workspace_mode: str = "fennec"  # "fennec" | "neon" (compatible with existing tests)
        self.sidebar_mode: str = "fennec"  # "fennec" | "lab" | "neon" (3-item top-left dropdown!)
        self.active_screen: str = "Home"
        self.active_neon_module: str = "Overview"
        self.root_generation: int = 0
        self._latest_health: Dict[str, Any] = {}
        self._cached_runs: List[Dict[str, Any]] = []
        self._fennec_nav_btns: Dict[str, QPushButton] = {}
        self._lab_nav_btns: Dict[str, QPushButton] = {}
        self._neon_nav_btns: Dict[str, QPushButton] = {}
        self._neon_host: Optional[NeonLocalToolsHost] = None
        self._shortcuts: List[QShortcut] = []
        self._right_panel_mode: str = "context"  # "none" | "context" (Screenshot 4) | "tiles" (Screenshot 3)

        self._build_chrome()
        self._build_screens()
        self._wire_shortcuts()

        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(lambda: self.toast_lbl.setText(""))

        self.switch_workspace("fennec", refresh_active=not skip_initial_async)

    def _build_chrome(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # =====================================================================
        # LEFT SIDEBAR (`#171717`, 236px) — 1-for-1 ChatGPT / Codex Layout
        # =====================================================================
        side = make_layout(True, 6, (10, 10, 10, 10))

        # Top Row: `Fennec ▾` Mode Dropdown + `≡` Filter + `🔍` Command Palette
        self.mode_dropdown_btn = QPushButton("Fennec  ▾")
        self.mode_dropdown_btn.setObjectName("modeswitcher")
        self.mode_dropdown_btn.setCursor(Qt.PointingHandCursor)
        self.mode_dropdown_btn.setToolTip("Switch between Fennec, Harness Lab (SIM/Models/Retrieval/Safety), and Local Tools")
        self.mode_dropdown_btn.clicked.connect(self._show_mode_dropdown)

        filter_btn = btn("", lambda: self.navigate("History"), "ghosticon", "Filter")
        filter_btn.setToolTip("Filter runs & diffs (Ctrl+4)")
        search_btn = btn("", self.open_command_palette, "ghosticon", "Search")
        search_btn.setToolTip("Search Fennec runs, Harness Lab & commands (Ctrl+K)")

        side.addLayout(hrow(self.mode_dropdown_btn, 1, filter_btn, search_btn, gap=2))

        # Stacked Sidebar Navigation:
        #   index 0 = `Fennec` mode (clean Codex primary items + More + Projects › + Recents)
        #   index 1 = `Harness Lab` mode (the extra dropdown item showing ALL extra Fennec screens!)
        #   index 2 = `Local Tools` mode (all 10 isolated original Neon modules)
        self.nav_stack = QStackedWidget()
        self.nav_stack.setStyleSheet("background:transparent;")

        # --- Index 0: Clean Codex `Fennec` Sidebar ---
        f_scroll = QScrollArea()
        f_scroll.setWidgetResizable(True)
        f_scroll.setFrameShape(QFrame.NoFrame)
        f_scroll.setStyleSheet("background:transparent;")
        f_inner = QWidget()
        f_inner.setStyleSheet("background:transparent;")
        f_ly = make_layout(True, 2, (0, 2, 0, 4))

        for key, title, ic in CODEX_PRIMARY_ITEMS:
            b = btn(f"  {title}", lambda _=False, k=key: self.navigate(k), "navbutton")
            b.setCheckable(True)
            b.setFixedHeight(32)
            b.setIconSize(QSize(15, 15))
            b.setIcon(svg_icon(ic, "#BDBDBD", 15))
            self._fennec_nav_btns[key] = b
            f_ly.addWidget(b)

        # `More` button (exact match of Screenshot 1-5 `⊞ More` -> opens Harness Lab menu!)
        self._more_btn = btn("  More", self._show_more_menu, "navbutton")
        self._more_btn.setFixedHeight(32)
        self._more_btn.setIconSize(QSize(15, 15))
        self._more_btn.setIcon(svg_icon("Grid", "#BDBDBD", 15))
        self._more_btn.setToolTip("Access SIM Explorer, Models & Budgets, Evaluation & Sealed, Controls & Safety, and Local Tools")
        f_ly.addWidget(self._more_btn)

        f_ly.addSpacing(10)
        # `Projects ›` clickable root switcher (exact match of Screenshot 1-5 `Projects ›`)
        self.projects_btn = btn("Projects  ›", self._choose_fennec_root_dialog, "navbutton")
        self.projects_btn.setFixedHeight(28)
        self.projects_btn.setStyleSheet(
            "QPushButton{font-size:12px;text-align:left;border:none;background:transparent;color:#9B9B9B;padding:4px 10px;font-weight:600;border-radius:7px;}"
            "QPushButton:hover{background:#242424;color:#ECECEC;}"
        )
        f_ly.addWidget(self.projects_btn)

        f_ly.addSpacing(6)
        f_ly.addWidget(make_label("  Recents", 11.5, "#7E7E7E", 600))
        self._recents_container = QWidget()
        self._recents_container.setStyleSheet("background:transparent;")
        self._recents_layout = make_layout(True, 1, (0, 2, 0, 2))
        self._recents_container.setLayout(self._recents_layout)
        f_ly.addWidget(self._recents_container)
        f_ly.addStretch(1)
        f_inner.setLayout(f_ly)
        f_scroll.setWidget(f_inner)

        # --- Index 1: Extra Dropdown Item `Harness Lab` Sidebar (All Fennec Research & Governance Tools) ---
        l_scroll = QScrollArea()
        l_scroll.setWidgetResizable(True)
        l_scroll.setFrameShape(QFrame.NoFrame)
        l_scroll.setStyleSheet("background:transparent;")
        l_inner = QWidget()
        l_inner.setStyleSheet("background:transparent;")
        l_ly = make_layout(True, 2, (0, 4, 0, 4))
        l_ly.addWidget(make_label("  HARNESS LAB", 10.5, "#7E7E7E", 700))
        l_ly.addSpacing(2)
        for key, title, ic in HARNESS_LAB_ITEMS:
            b = btn(f"  {title}", lambda _=False, k=key: self.navigate(k), "navbutton")
            b.setCheckable(True)
            b.setFixedHeight(34)
            b.setIconSize(QSize(15, 15))
            b.setIcon(svg_icon(ic, "#BDBDBD", 15))
            self._lab_nav_btns[key] = b
            l_ly.addWidget(b)
        l_ly.addSpacing(8)
        l_ly.addWidget(hr())
        l_ly.addSpacing(4)
        back_b = btn("  ← Back to Fennec Thread", lambda: self._set_sidebar_mode("fennec"), "navbutton")
        back_b.setFixedHeight(32)
        l_ly.addWidget(back_b)
        l_ly.addStretch(1)
        l_inner.setLayout(l_ly)
        l_scroll.setWidget(l_inner)

        # --- Index 2: `Local Tools` (Neon Side-by-Side) Sidebar ---
        n_scroll = QScrollArea()
        n_scroll.setWidgetResizable(True)
        n_scroll.setFrameShape(QFrame.NoFrame)
        n_scroll.setStyleSheet("background:transparent;")
        n_inner = QWidget()
        n_inner.setStyleSheet("background:transparent;")
        n_ly = make_layout(True, 2, (0, 4, 0, 4))
        for group_title, names in NEON_NAV_GROUPS:
            n_ly.addSpacing(6)
            n_ly.addWidget(make_label("  " + group_title, 10.5, "#7E7E7E", 700))
            n_ly.addSpacing(2)
            for name in names:
                b = btn(f"  {name}", lambda _=False, m=name: self.navigate_neon(m), "navbutton")
                b.setCheckable(True)
                b.setFixedHeight(32)
                b.setIconSize(QSize(15, 15))
                b.setIcon(svg_icon(name, "#BDBDBD", 15))
                self._neon_nav_btns[name] = b
                n_ly.addWidget(b)
        n_ly.addStretch(1)
        n_inner.setLayout(n_ly)
        n_scroll.setWidget(n_inner)

        self.nav_stack.addWidget(f_scroll)  # 0
        self.nav_stack.addWidget(l_scroll)  # 1
        self.nav_stack.addWidget(n_scroll)  # 2
        side.addWidget(self.nav_stack, 1)

        # Bottom Sidebar Footer (1-for-1 match of Screenshots 1-5: pink/mint dot + user/budget + `?` + `⚙`)
        self.sidebar_dot = avatar_badge("F", "#C084FC", "#171717", 20)
        self.sidebar_status_lbl = make_label("fennec · $24.29", 12, "#BDBDBD", 500)
        help_foot_btn = btn("", self.open_tutorial, "ghosticon", "Help")
        help_foot_btn.setToolTip("Interactive 20-Lesson Field Guide (F1)")
        cfg_foot_btn = btn("", lambda: self.navigate("Automation"), "ghosticon", "SettingsGear")
        cfg_foot_btn.setToolTip("Evolution-Proof Controls & Safety (Ctrl+9)")
        side.addLayout(hrow(self.sidebar_dot, self.sidebar_status_lbl, 1, help_foot_btn, cfg_foot_btn, gap=6))

        nav_frame = wrap_frame(side, "nav")
        nav_frame.setFixedWidth(236)
        outer.addWidget(nav_frame)

        # =====================================================================
        # RIGHT AREA: SLIM HEADER + CENTER CANVAS + FLOATING RIGHT PANEL
        # =====================================================================
        right_shell = make_layout(True, 0, 0)

        # Top Slim Header (`Build a continual self-improvement harness ▾    [OFFLINE $0] [↻] [◫] [+]`)
        self.crumb_btn = QPushButton("Thread && Home  ▾")
        self.crumb_btn.setCursor(Qt.PointingHandCursor)
        self.crumb_btn.setStyleSheet(
            "QPushButton{background:transparent;color:#ECECEC;border:none;border-radius:8px;font-size:13.5px;font-weight:600;padding:4px 8px;text-align:left;}"
            "QPushButton:hover{background:#2B2B2B;}"
        )
        self.crumb_btn.clicked.connect(self._show_more_menu)
        self.crumb_lbl = self.crumb_btn  # keep compatibility attribute

        self.toast_lbl = make_label("", 12, TEAL, 500)
        self.mode_pill = badge("OFFLINE SAFE $0", "good")
        refresh_b = btn("", self.refresh_current, "ghosticon", "Refresh")
        refresh_b.setToolTip("Refresh view (F5)")
        ctx_panel_b = btn("", lambda: self._toggle_right_panel("context"), "ghosticon", "Sliders")
        ctx_panel_b.setToolTip("Toggle Outputs / Subagents / Sources panel")
        tiles_panel_b = btn("", lambda: self._toggle_right_panel("tiles"), "ghosticon", "PanelRight")
        tiles_panel_b.setToolTip("Toggle Harness Lab Quick Launcher split pane")

        top_bar = hrow(self.crumb_btn, 1, self.toast_lbl, self.mode_pill, refresh_b, ctx_panel_b, tiles_panel_b, gap=6)
        top_bar.setContentsMargins(16, 7, 14, 7)
        top_frame = wrap_frame(top_bar, "bar")
        top_frame.setFixedHeight(44)
        right_shell.addWidget(top_frame)

        # Horizontal split: Center Workspace Stack + Right Floating Context / Lab Pane
        mid_row = QHBoxLayout()
        mid_row.setContentsMargins(0, 0, 0, 0)
        mid_row.setSpacing(0)

        self.workspace_stack = QStackedWidget()
        self.fennec_pages_stack = QStackedWidget()
        self.workspace_stack.addWidget(self.fennec_pages_stack)

        self._neon_slot = QWidget()
        self._neon_slot_layout = QVBoxLayout(self._neon_slot)
        self._neon_slot_layout.setContentsMargins(0, 0, 0, 0)
        self.workspace_stack.addWidget(self._neon_slot)
        mid_row.addWidget(self.workspace_stack, 1)

        self._right_panel = self._build_right_panel()
        mid_row.addWidget(self._right_panel)

        right_shell.addLayout(mid_row, 1)
        outer.addLayout(right_shell, 1)

        self._update_projects_label()

    def _build_right_panel(self) -> QFrame:
        """Dual-mode Right Panel:
        - Mode 0 ('context', Screenshot 4): Floating `Outputs / Subagents / Sources` dark card!
        - Mode 1 ('tiles', Screenshot 3): `+ New tab` search bar + 2x2 quick launcher tiles!
        """
        self._right_stack = QStackedWidget()
        self._right_stack.setStyleSheet("background:transparent;")

        # --- Page 0: Screenshot 4 Floating `Outputs / Subagents / Sources` Card ---
        ctx_page = QWidget()
        ctx_page.setStyleSheet("background:transparent;")
        cpl = make_layout(True, 0, (10, 14, 14, 14))

        float_card = QFrame()
        float_card.setObjectName("floatingcard")
        fl = make_layout(True, 10, (14, 14, 14, 14))

        # Outputs section
        fl.addLayout(hrow(make_label("Outputs", 12, "#9B9B9B", 600), 1, btn("+", lambda: self.navigate("Builder"), "ghosticon")))
        self._ctx_output_lbl = make_label("hybrid_word_dense_minmax · 69.05%", 12.5, "#DCDCDC", 500, wrap=True)
        fl.addWidget(self._ctx_output_lbl)

        fl.addWidget(hr())
        # Subagents section (4 colored dots + status — exact match of Screenshot 4!)
        fl.addWidget(make_label("Subagents", 12, "#9B9B9B", 600))
        dots_row = hrow(
            avatar_badge("L", "#38BDF8", "#0F172A", 18),
            avatar_badge("A", "#F472B6", "#0F172A", 18),
            avatar_badge("M", "#4ADE80", "#0F172A", 18),
            avatar_badge("R", "#FBBF24", "#0F172A", 18),
            gap=5,
        )
        self._ctx_subagents_lbl = make_label("4 ready", 12, "#BDBDBD", 500)
        dots_row.addWidget(self._ctx_subagents_lbl)
        dots_row.addStretch(1)
        fl.addLayout(dots_row)

        fl.addWidget(hr())
        # Sources section
        fl.addLayout(hrow(make_label("Sources", 12, "#9B9B9B", 600), 1, btn("+", self._choose_fennec_root_dialog, "ghosticon")))
        self._ctx_sources_box = QWidget()
        self._ctx_sources_box.setStyleSheet("background:transparent;")
        self._ctx_sources_ly = make_layout(True, 4, 0)
        self._ctx_sources_box.setLayout(self._ctx_sources_ly)
        fl.addWidget(self._ctx_sources_box)
        fl.addWidget(btn("View all runs →", lambda: self.navigate("History"), "link"))

        fl.addWidget(hr())
        # Compact Budget & Safety footer inside floating card
        self._ctx_budget_lbl = make_label("Budget: $0.71 / $25.00", 11.5, "#9B9B9B", 500, mono=True)
        self._ctx_budget_bar = QProgressBar()
        self._ctx_budget_bar.setRange(0, 1000)
        self._ctx_budget_bar.setValue(0)
        self._ctx_budget_bar.setTextVisible(False)
        self._ctx_guards_lbl = make_label("Persistent: OFF · Breaker: CLOSED", 11, "#8A8A8A", 400, mono=True, wrap=True)
        fl.addWidget(self._ctx_budget_lbl)
        fl.addWidget(self._ctx_budget_bar)
        fl.addWidget(self._ctx_guards_lbl)

        float_card.setLayout(fl)
        cpl.addWidget(float_card)
        cpl.addStretch(1)
        ctx_page.setLayout(cpl)

        # --- Page 1: Screenshot 3 Quick Lab Split Launcher (`+ New tab` + Search + 2x2 Open Tiles) ---
        tiles_page = QWidget()
        tiles_page.setStyleSheet("background:transparent;")
        tpl = make_layout(True, 14, (14, 14, 14, 14))
        tpl.addLayout(hrow(badge("+ Harness Lab", "gray"), 1, btn("×", lambda: self._toggle_right_panel("none"), "ghosticon")))
        quick_search_btn = btn("  Search Fennec (Ctrl+K)…", self.open_command_palette, "pill", "Search")
        quick_search_btn.setFixedHeight(36)
        tpl.addWidget(quick_search_btn)

        tpl.addWidget(make_label("Open", 12, "#9B9B9B", 600))
        grid = QGridLayout()
        grid.setSpacing(8)
        tile_defs = [
            (0, 0, "SIM", "SIM Explorer", "SIM"),
            (0, 1, "Models", "Models & Budgets", "Models"),
            (1, 0, "Retrieval", "Retrieval Lab", "Retrieval"),
            (1, 1, "Evaluation", "Evaluation & Sealed", "Evaluation"),
            (2, 0, "Automation", "Controls & Safety", "Automation"),
            (2, 1, "Tools", "Local Tools (Neon)", "__neon__"),
        ]
        for r, c, ic, lbl, target in tile_defs:
            tb = btn(f"\n{lbl}", (lambda: self.switch_workspace("neon")) if target == "__neon__" else (lambda t=target: self.navigate(t)), "tilebtn", ic)
            tb.setMinimumHeight(64)
            grid.addWidget(tb, r, c)
        tpl.addLayout(grid)
        tpl.addStretch(1)
        tiles_page.setLayout(tpl)

        self._right_stack.addWidget(ctx_page)
        self._right_stack.addWidget(tiles_page)

        wrap = QFrame()
        wrap.setObjectName("inspector")
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.addWidget(self._right_stack)
        wrap.setFixedWidth(264)
        return wrap

    def _toggle_right_panel(self, target_mode: str) -> None:
        if target_mode == "none" or (self._right_panel.isVisible() and self._right_panel_mode == target_mode):
            self._right_panel.setVisible(False)
            self._right_panel_mode = "none"
            return
        self._right_panel_mode = target_mode
        self._right_stack.setCurrentIndex(0 if target_mode == "context" else 1)
        self._right_panel.setVisible(True)

    def _show_mode_dropdown(self) -> None:
        popup = _ModeDropdownPopup(self.sidebar_mode, self._set_sidebar_mode, self)
        pos = self.mode_dropdown_btn.mapToGlobal(QPoint(0, self.mode_dropdown_btn.height() + 4))
        popup.move(pos)
        popup.show()

    def _set_sidebar_mode(self, mode: str) -> None:
        self.sidebar_mode = mode
        if mode == "neon":
            self.mode_dropdown_btn.setText("Local Tools  ▾")
            self.switch_workspace("neon")
        elif mode == "lab":
            self.mode_dropdown_btn.setText("Harness Lab  ▾")
            self.workspace_mode = "fennec"
            self.nav_stack.setCurrentIndex(1)
            self.workspace_stack.setCurrentIndex(0)
            if self.active_screen == "Home":
                self.navigate("SIM")
            else:
                self._sync_nav_highlights()
        else:
            self.mode_dropdown_btn.setText("Fennec  ▾")
            self.workspace_mode = "fennec"
            self.nav_stack.setCurrentIndex(0)
            self.workspace_stack.setCurrentIndex(0)
            self._sync_nav_highlights()

    def _show_more_menu(self) -> None:
        m = QMenu(self)
        m.setStyleSheet(
            "QMenu{background:#262626;color:#ECECEC;border:1px solid #3C3C3C;border-radius:12px;padding:6px;}"
            "QMenu::item{padding:7px 14px;border-radius:7px;}"
            "QMenu::item:selected{background:#343434;}"
            "QMenu::separator{height:1px;background:#363636;margin:4px 8px;}"
        )
        m.addAction("SIM Explorer (Ctrl+5)", lambda: self.navigate("SIM"))
        m.addAction("Retrieval Lab (Ctrl+6)", lambda: self.navigate("Retrieval"))
        m.addAction("Evaluation & Sealed (Ctrl+7)", lambda: self.navigate("Evaluation"))
        m.addAction("Models & Budgets (Ctrl+8)", lambda: self.navigate("Models"))
        m.addAction("Controls & Safety (Ctrl+9)", lambda: self.navigate("Automation"))
        m.addSeparator()
        m.addAction("Switch Sidebar to Harness Lab", lambda: self._set_sidebar_mode("lab"))
        m.addAction("Switch to Local Tools (Neon)", lambda: self._set_sidebar_mode("neon"))
        m.addSeparator()
        m.addAction("Help & Walkthrough (Ctrl+0 / F1)", lambda: self.navigate("Help"))
        m.exec(self.sender().mapToGlobal(QPoint(0, 34)) if isinstance(self.sender(), QWidget) else self.mapToGlobal(QPoint(240, 200)))

    def open_command_palette(self) -> None:
        dlg = _CommandPaletteDialog(self)
        dlg.move(self.geometry().center() - dlg.rect().center())
        dlg.exec()

    def _build_screens(self) -> None:
        self.screens: Dict[str, QWidget] = {
            "Home": HomeScreen(self),
            "Builder": BuilderScreen(self),
            "Pipeline": PipelineScreen(self),
            "History": HistoryScreen(self),
            "SIM": SIMExplorerScreen(self),
            "Retrieval": RetrievalLabScreen(self),
            "Evaluation": EvaluationScreen(self),
            "Models": ModelsBudgetsScreen(self),
            "Automation": AutomationControlsScreen(self),
            "Help": HelpScreen(self),
        }
        for key in FENNEC_SCREEN_ORDER:
            self.fennec_pages_stack.addWidget(self.screens[key])

    def _wire_shortcuts(self) -> None:
        for seq, fn in [
            ("F1", self.open_tutorial),
            ("F5", self.refresh_current),
            ("Ctrl+K", self.open_command_palette),
            ("Ctrl+N", lambda: self.navigate("Builder")),
            ("Ctrl+O", self._choose_fennec_root_dialog),
        ]:
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(fn)
            self._shortcuts.append(sc)

        keys = ["Ctrl+1", "Ctrl+2", "Ctrl+3", "Ctrl+4", "Ctrl+5", "Ctrl+6", "Ctrl+7", "Ctrl+8", "Ctrl+9", "Ctrl+0"]
        for idx, seq in enumerate(keys):
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(lambda i=idx: self._shortcut_index(i))
            self._shortcuts.append(sc)

    def _shortcut_index(self, idx: int) -> None:
        if self.workspace_mode == "fennec":
            if 0 <= idx < len(FENNEC_SCREEN_ORDER):
                self.navigate(FENNEC_SCREEN_ORDER[idx])
        else:
            if 0 <= idx < len(NEON_MODULES):
                self.navigate_neon(NEON_MODULES[idx])

    def ensure_neon_mounted(self) -> NeonLocalToolsHost:
        if self._neon_host is None:
            self._neon_host = NeonLocalToolsHost(
                state_dir=self.state_dir,
                neon_source_dir=self._neon_source_dir,
                on_open_tutorial=lambda frag: self.open_tutorial(fragment=frag),
            )
            self._neon_host.page_changed.connect(self._sync_neon_nav_state)
            self._neon_slot_layout.addWidget(self._neon_host, 1)
        return self._neon_host

    def switch_workspace(self, mode: str, refresh_active: bool = True) -> None:
        self.workspace_mode = "neon" if mode == "neon" else "fennec"
        if self.workspace_mode == "fennec":
            if self.sidebar_mode == "neon":
                self.sidebar_mode = "fennec"
            self.mode_dropdown_btn.setText("Harness Lab  ▾" if self.sidebar_mode == "lab" else "Fennec  ▾")
            self.nav_stack.setCurrentIndex(1 if self.sidebar_mode == "lab" else 0)
            self.workspace_stack.setCurrentIndex(0)
            self.navigate(self.active_screen, refresh=refresh_active)
        else:
            self.sidebar_mode = "neon"
            self.mode_dropdown_btn.setText("Local Tools  ▾")
            host = self.ensure_neon_mounted()
            self.nav_stack.setCurrentIndex(2)
            self.workspace_stack.setCurrentIndex(1)
            self.navigate_neon(self.active_neon_module)
            if not host.available:
                self.toast("Neon source folder not found — showing integration guide")

    def navigate(
        self,
        screen_key: str,
        *,
        refresh: bool = True,
        focus_run_id: Optional[str] = None,
        load_spec: Optional[Dict[str, Any]] = None,
        note: str = "",
    ) -> None:
        if screen_key not in self.screens:
            return
        if self.workspace_mode != "fennec":
            self.workspace_mode = "fennec"
            self.sidebar_mode = "fennec"
            self.mode_dropdown_btn.setText("Fennec  ▾")
            self.nav_stack.setCurrentIndex(0)
            self.workspace_stack.setCurrentIndex(0)

        self.active_screen = screen_key
        idx = FENNEC_SCREEN_ORDER.index(screen_key)
        self.fennec_pages_stack.setCurrentIndex(idx)
        title_escaped = SCREEN_LABEL_MAP.get(screen_key, screen_key).replace("&", "&&")
        self.crumb_btn.setText(f"{title_escaped}  ▾")
        self._sync_nav_highlights()

        # Auto-show floating Outputs/Subagents/Sources panel on Home when wide; hide on dense data screens to maximize room
        if screen_key == "Home" and self.width() >= 1180 and self._right_panel_mode == "context":
            self._right_panel.setVisible(True)
        elif screen_key != "Home" and self._right_panel_mode == "context":
            self._right_panel.setVisible(False)

        scr = self.screens[screen_key]
        if screen_key == "Builder" and load_spec is not None and isinstance(scr, BuilderScreen):
            scr.load_spec(load_spec, banner_note=note)
        elif screen_key == "History" and focus_run_id and isinstance(scr, HistoryScreen):
            scr.focus_run(focus_run_id)
        elif refresh and hasattr(scr, "refresh"):
            scr.refresh()

    def _sync_nav_highlights(self) -> None:
        for k, b in self._fennec_nav_btns.items():
            checked = k == self.active_screen
            b.setChecked(checked)
            b.setIcon(svg_icon(SCREEN_ICON_MAP[k], "#FFFFFF" if checked else "#BDBDBD", 15))
        for k, b in self._lab_nav_btns.items():
            checked = k == self.active_screen
            b.setChecked(checked)
            b.setIcon(svg_icon(SCREEN_ICON_MAP[k], "#FFFFFF" if checked else "#BDBDBD", 15))

    def open_recent_run(self, run_id: str) -> None:
        home_scr = self.screens.get("Home")
        if isinstance(home_scr, HomeScreen):
            home_scr.focus_recent_run(run_id)
        self.navigate("Home", refresh=False)
        self.crumb_btn.setText(f"{short_text(run_id, 42).replace('&', '&&')}  ▾")

    def navigate_neon(self, module_name: str) -> None:
        if module_name not in NEON_MODULES:
            return
        host = self.ensure_neon_mounted()
        self.active_neon_module = module_name
        host.navigate(module_name)
        self._sync_neon_nav_state(module_name)

    def _sync_neon_nav_state(self, module_name: str) -> None:
        self.active_neon_module = module_name
        if self.workspace_mode == "neon":
            self.crumb_btn.setText(f"Local Tools · {module_name}  ▾")
            self._right_panel.setVisible(False)
        for name, b in self._neon_nav_btns.items():
            checked = name == module_name
            b.setChecked(checked)
            b.setIcon(svg_icon(name, "#FFFFFF" if checked else "#BDBDBD", 15))

    def refresh_current(self) -> None:
        if self.workspace_mode == "fennec":
            scr = self.screens.get(self.active_screen)
            if scr and hasattr(scr, "refresh"):
                scr.refresh()
                self.toast(f"Refreshed {self.active_screen}")
        else:
            if self._neon_host and self._neon_host.available:
                self._neon_host.navigate(self.active_neon_module)
                self.toast(f"Refreshed Neon · {self.active_neon_module}")

    def toast(self, text: str) -> None:
        self.toast_lbl.setText(short_text(text, 44))
        self._toast_timer.start(5000)

    def _update_projects_label(self) -> None:
        if self.adapter.project_root:
            self.projects_btn.setText(f"Projects · {short_text(self.adapter.project_root.name, 15)}  ›")
            self.projects_btn.setToolTip(f"Connected root: {self.adapter.project_root} (click to switch)")
        else:
            self.projects_btn.setText("Projects · Disconnected  ›")
            self.projects_btn.setToolTip("Click to select a valid Fennec repository root")

    def _choose_fennec_root_dialog(self) -> None:
        start = str(self.adapter.project_root) if self.adapter.project_root else str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "Select trusted Fennec Harness repository root", start)
        if folder:
            self.set_fennec_root(Path(folder))

    def set_fennec_root(self, folder: Path) -> None:
        self.root_generation += 1
        self.adapter.set_root(folder)
        if self.adapter.is_configured() and self.adapter.project_root:
            self.prefs.set("fennec_root", str(self.adapter.project_root))
            self.tutorial_path = discover_tutorial_path(None, self.adapter.project_root)
            self.toast(f"Connected to {self.adapter.project_root.name}")
        else:
            self.adapter.set_root(None)
            self.on_health_updated({"connected": False})
            self.toast("Invalid Fennec root — showing explicit disconnected fixture state")
        self._update_projects_label()
        self.refresh_current()

    def on_runs_loaded(self, runs: List[Dict[str, Any]]) -> None:
        self._cached_runs = list(runs or [])
        # Populate left sidebar `Recents` exactly like ChatGPT / Codex screenshots!
        while self._recents_layout.count():
            it = self._recents_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for r in self._cached_runs[:12]:
            rid = str(r.get("run_id", ""))
            b = btn(short_text(rid, 26), lambda r_id=rid: self.open_recent_run(r_id), "recentitem")
            b.setFixedHeight(29)
            b.setToolTip(f"{rid} ({r.get('track')} · {r.get('primary_score_pct')}% · ${float(r.get('cost_usd', 0.0)):.4f})")
            self._recents_layout.addWidget(b)

        # Populate right floating `Sources` card links
        while self._ctx_sources_ly.count():
            it = self._ctx_sources_ly.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if self.adapter.project_root:
            src_items = [
                ("FENNEC.md", str(self.adapter.project_root / "FENNEC.md")),
                ("config/fennec.yaml", str(self.adapter.project_root / "config" / "fennec.yaml")),
                ("control/operator_policy.json", str(self.adapter.project_root / "control" / "operator_policy.json")),
            ]
            for r in self._cached_runs[:2]:
                ap = str(r.get("artifact_path", ""))
                if ap:
                    src_items.append((Path(ap).name, ap))
            for lbl, path_s in src_items[:4]:
                sb = btn(short_text(lbl, 28), lambda p=path_s: QDesktopServices.openUrl(QUrl.fromLocalFile(p)) if Path(p).exists() else None, "recentitem")
                sb.setFixedHeight(26)
                self._ctx_sources_ly.addWidget(sb)

    def on_health_updated(self, health: Dict[str, Any]) -> None:
        self._latest_health = health or {}
        connected = bool(health.get("connected", False))
        op = health.get("operator_policy", {})
        ctrls = op.get("controls", {})
        cb = op.get("circuit_breaker", {})
        workers = int(health.get("active_workers", 0))
        budget = health.get("budget", {})
        budget_used = float(budget.get("used_total_usd", 0.0))
        budget_cap = max(0.01, float(budget.get("daily_cap_usd", 25.0)))
        budget_rem = float(budget.get("remaining_day_usd", 0.0))
        hero_s = health.get("hero_summary", {})

        # Update right floating Outputs/Subagents/Sources card
        latest_id = hero_s.get("latest_run_id") or "No completed run"
        latest_sc = hero_s.get("last_score_pct")
        sc_txt = f"{latest_sc:.2f}%" if isinstance(latest_sc, (int, float)) else "—"
        self._ctx_output_lbl.setText(f"{short_text(latest_id, 30)}\n{sc_txt}  ·  {hero_s.get('latest_track', 'Harness')}")
        self._ctx_subagents_lbl.setText(f"{workers} active · 4 roles ready" if connected else "disconnected")
        self._ctx_budget_lbl.setText(f"${budget_used:.4f} / ${budget_cap:.2f} (${budget_rem:.2f} left)")
        self._ctx_budget_bar.setValue(min(1000, int((budget_used / budget_cap) * 1000)))
        self._ctx_guards_lbl.setText(
            f"Persistent: {'ON' if ctrls.get('persistent_mode') else 'OFF'} · Observer: {'ON' if ctrls.get('read_only_observer_mode') else 'OFF'}\n"
            f"Breaker: {cb.get('state', 'CLOSED')}"
        )

        if not connected:
            self.sidebar_status_lbl.setText("disconnected")
            self._set_mode_pill("DISCONNECTED FIXTURE", "warn")
            return

        if cb.get("state") == "OPEN" or ctrls.get("emergency_kill_switch"):
            self.sidebar_status_lbl.setText("HALTED · safety")
            self._set_mode_pill("SAFETY HALT", "bad")
        elif ctrls.get("read_only_observer_mode"):
            self.sidebar_status_lbl.setText(f"observer · ${budget_rem:.2f}")
            self._set_mode_pill("READ-ONLY OBSERVER", "blue")
        elif ctrls.get("persistent_mode"):
            self.sidebar_status_lbl.setText(f"persistent · ${budget_rem:.2f}")
            self._set_mode_pill("PERSISTENT MODE", "good")
        else:
            self.sidebar_status_lbl.setText(f"fennec · ${budget_rem:.2f}")
            self._set_mode_pill("OFFLINE SAFE $0", "good")

    def _set_mode_pill(self, text: str, tone: str) -> None:
        palettes = {
            "good": ("#86EFAC", "#1B2E24", "#2C523D"),
            "warn": ("#FCD34D", "#322715", "#614A1F"),
            "bad": ("#FCA5A5", "#351D20", "#69323A"),
            "blue": ("#93C5FD", "#1B283A", "#2D4769"),
            "gray": ("#BDBDBD", "#2D2D2D", "#3D3D3D"),
        }
        fg, bg, bd = palettes.get(tone, palettes["gray"])
        self.mode_pill.setText(text)
        self.mode_pill.setStyleSheet(
            f"background:{bg};color:{fg};border:1px solid {bd};border-radius:10px;padding:2px 9px;font-size:11px;font-weight:650;"
        )

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        if self.active_screen == "Home" and self._right_panel_mode == "context":
            self._right_panel.setVisible(self.width() >= 1180)

    def open_tutorial(self, fragment: Optional[str] = None) -> None:
        if not fragment:
            if self.workspace_mode == "fennec":
                fragment = f"fennec-{self.active_screen.lower()}"
            else:
                fragment = f"neon-{self.active_neon_module.lower()}"
        if self.tutorial_path.is_file():
            url = QUrl.fromLocalFile(str(self.tutorial_path.resolve()))
            url.setFragment(fragment)
            if not QDesktopServices.openUrl(url):
                QMessageBox.information(
                    self,
                    "Fennec Tutorial",
                    f"Open the interactive tutorial directly at:\n{self.tutorial_path}",
                )
        else:
            self.navigate("Help")
            self.toast("Tutorial HTML not yet built — showing in-app Help screen")

    def closeEvent(self, event: Any) -> None:
        ctrls = self._latest_health.get("operator_policy", {}).get("controls", {})
        active_fennec = int(self._latest_health.get("active_workers", 0))
        persistent = bool(ctrls.get("persistent_mode", False))
        active_neon = self._neon_host.get_active_job_count() if self._neon_host else 0

        is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        if not is_offscreen:
            if active_fennec > 0 and persistent:
                ans = QMessageBox.question(
                    self,
                    "Close Fennec Desktop (Persistent Mode Active)",
                    f"{active_fennec} Fennec worker(s) are running in Persistent Mode.\n\n"
                    "Closing this window will NOT stop them — they will keep running safely in the background "
                    "and reconnect automatically when you reopen Fennec Desktop.\n\nClose window now?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.Yes,
                )
                if ans != QMessageBox.Yes:
                    event.ignore()
                    return
            elif active_fennec > 0 and not persistent:
                ans = QMessageBox.question(
                    self,
                    "Active Fennec Workers",
                    f"{active_fennec} Fennec worker(s) are active (Persistent Mode is OFF).\n"
                    "Stop workers and close Fennec Desktop?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if ans != QMessageBox.Yes:
                    event.ignore()
                    return
            elif active_neon > 0:
                ans = QMessageBox.question(
                    self,
                    "Active Local Tools Jobs",
                    f"{active_neon} Neon Local Tools job(s) are running. Stop them and exit?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if ans != QMessageBox.Yes:
                    event.ignore()
                    return

        self.shutdown_clean()
        event.accept()

    def shutdown_clean(self) -> None:
        try:
            self._toast_timer.stop()
        except Exception:
            pass
        if self._neon_host is not None:
            self._neon_host.shutdown()
        self.runner.wait_all(3000)
        self.prefs.close()


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="fennec-desktop", description="Fennec Harness Windows Desktop Control Plane")
    p.add_argument("--fennec-root", type=str, default=None, help="Path to trusted Fennec Harness repository root")
    p.add_argument("--state-dir", type=str, default=None, help="Path for isolated UI preferences & Neon Local Tools state")
    p.add_argument("--fennec-python", type=str, default=None, help="Python executable for Fennec bridge/engine workers")
    p.add_argument("--neon-source", type=str, default=None, help="Path to original Neon outputs folder for Local Tools workspace")
    p.add_argument("--tutorial-path", type=str, default=None, help="Path to Fennec-Tutorial.html")
    p.add_argument("--allow-multi", action="store_true", help="Skip single-instance QLockFile check (useful for isolated tests)")
    p.add_argument("--smoke-exit-ms", type=int, default=0, help="Auto-close cleanly after N milliseconds (for automated launch verification)")
    return p.parse_args(argv)


def ensure_windows_fonts_loaded() -> None:
    if os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen":
        return
    fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for fname in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "segoeuii.ttf", "consola.ttf"):
        fp = fonts_dir / fname
        if fp.is_file():
            QFontDatabase.addApplicationFont(str(fp))


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    app = QApplication.instance() or QApplication(sys.argv)
    ensure_windows_fonts_loaded()
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setApplicationName("Fennec")

    root_path = Path(args.fennec_root).resolve() if args.fennec_root else discover_default_fennec_root()
    state_dir = Path(args.state_dir).resolve() if args.state_dir else ((root_path / "desktop_state") if root_path else (Path.home() / ".fennec_desktop"))
    state_dir.mkdir(parents=True, exist_ok=True)

    lock: Optional[QLockFile] = None
    if not args.allow_multi:
        lock = QLockFile(str(state_dir / "fennec_desktop.lock"))
        lock.setStaleLockTime(0)
        if not lock.tryLock(100):
            QMessageBox.information(
                None,
                "Fennec",
                "Fennec Desktop is already running for this workspace. Switch to its window with Alt+Tab.",
            )
            return 0

    win = FennecMainWindow(
        fennec_root=root_path,
        state_dir=state_dir,
        fennec_python=args.fennec_python,
        neon_source_dir=Path(args.neon_source).resolve() if args.neon_source else None,
        tutorial_path=Path(args.tutorial_path).resolve() if args.tutorial_path else None,
    )

    screen = app.primaryScreen()
    if screen is not None:
        avail = screen.availableGeometry()
        if avail.width() < 1120 or avail.height() < 780:
            win.showMaximized()
        else:
            win.resize(min(1340, avail.width() - 60), min(860, avail.height() - 68))
            win.move(avail.center() - win.rect().center())
            win.show()
    else:
        win.show()

    if args.smoke_exit_ms > 0:
        QTimer.singleShot(args.smoke_exit_ms, win.close)

    rc = app.exec()
    if lock is not None:
        lock.unlock()
    return int(rc)


if __name__ == "__main__":
    raise SystemExit(main())
