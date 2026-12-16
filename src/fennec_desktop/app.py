"""Main dual-workspace Windows desktop application for Fennec Harness.

Visual Architecture (Warm Paper-and-Stone Editorial Aesthetic — CardBOT / Claude / Codex Desktop style):
- Seamless slim top strip (`fennec // fennec-harness / <view>   [status pill] [Refresh] [Inspector] [Controls]`)
- Warm oat-stone left rail (`#EFECE4`):
  - Segmented workspace switcher (`Fennec` | `Local tools`)
  - Agents / Threads list (`L lead`, `A astra-policy`, `M mini-agent`, `R retrieval-lab`) + `+ New experiment` pill
  - Quiet Workbench navigation for all 10 Fennec screens (or all 10 isolated Neon Local Tools modules)
- Centered editorial canvas (`#F6F3EC`) + optional collapsible right Inspector Drawer (`#F2EFE8`)

Guardrails Preserved 100%:
- Never writes directly into Fennec's SQLite WAL DB or budget tables from GUI widgets.
- All bridge/CLI work runs off the GUI thread via `AsyncTaskRunner`.
- Monotonic `root_generation` rejects stale async replies on root switch.
- Persistent Mode close-guard explains clearly whether closing the UI keeps detached workers alive.
- Single-instance `QLockFile`, `Ctrl+1..0`, `F1` contextual tutorial, `F5` refresh.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Support direct script invocation under Python `-I` (isolated mode), which ignores PYTHONPATH
_SRC_DIR = str(Path(__file__).resolve().parents[1])
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from PySide6.QtCore import QLockFile, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QFontDatabase, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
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
from fennec_desktop.screens_core import AGENT_PROFILES, BuilderScreen, HistoryScreen, HomeScreen, PipelineScreen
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
    card,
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

FENNEC_NAV_ITEMS: List[Tuple[str, str, str]] = [
    ("Home", "Thread & Home", "Home"),
    ("Builder", "Experiment Builder", "Builder"),
    ("Pipeline", "Live Pipeline", "Pipeline"),
    ("History", "Runs & Diffs", "History"),
    ("SIM", "SIM Explorer", "SIM"),
    ("Retrieval", "Retrieval Lab", "Retrieval"),
    ("Evaluation", "Evaluation & Sealed", "Evaluation"),
    ("Models", "Models & Budgets", "Models"),
    ("Automation", "Controls & Safety", "Automation"),
    ("Help", "Help & Guide", "Help"),
]

FENNEC_SCREEN_ORDER: List[str] = [k for k, _, _ in FENNEC_NAV_ITEMS]

NEON_NAV_GROUPS: List[Tuple[str, List[str]]] = [
    ("LOCAL WORKSPACE", ["Overview", "Router", "Providers", "Agents", "Workflows"]),
    ("LOCAL LAB", ["Research", "Evolution", "Benchmarks", "Memory"]),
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


class _AgentRailRow(QFrame):
    """Clickable CardBOT-style agent row with circular avatar, title, role chip, and live subtitle."""

    def __init__(
        self,
        agent_key: str,
        letter: str,
        bg: str,
        fg: str,
        name: str,
        tag_txt: str,
        subtitle: str,
        on_click: Any,
    ) -> None:
        super().__init__()
        self.agent_key = agent_key
        self._on_click = on_click
        self._selected = False
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("agentrow")

        ly = hrow(gap=9)
        ly.setContentsMargins(8, 7, 8, 7)
        ly.addWidget(avatar_badge(letter, bg, fg, 28))

        tag_lbl = make_label(tag_txt, 10, "#6E665C", 600)
        tag_lbl.setStyleSheet(
            "background:#E6E0D3;color:#5D554B;border-radius:6px;padding:1px 6px;font-size:10px;font-weight:600;"
        )
        self.sub_lbl = make_label(short_text(subtitle, 26), 11.5, MUTE, 400)
        ly.addLayout(
            vcol(
                hrow(make_label(name, 13, INK, 650), tag_lbl, 1, gap=6),
                self.sub_lbl,
                gap=1,
            ),
            1,
        )
        self.setLayout(ly)
        self.set_selected(False)

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        if selected:
            self.setStyleSheet("QFrame#agentrow{background:#E0D9CA;border-radius:10px;}")
        else:
            self.setStyleSheet("QFrame#agentrow{background:transparent;border-radius:10px;} QFrame#agentrow:hover{background:#E7E2D7;}")

    def mousePressEvent(self, event: Any) -> None:
        self._on_click(self.agent_key)
        super().mousePressEvent(event)


class FennecMainWindow(QMainWindow):
    """Unified warm editorial Fennec + Local tools (Neon) desktop control plane."""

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
        self.setWindowTitle("fennec // harness desktop")
        self.setWindowIcon(QIcon(fennec_logo_pixmap(64)))
        self.setMinimumSize(980, 640)
        self.resize(1320, 860)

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

        self.workspace_mode: str = "fennec"  # "fennec" | "neon"
        self.active_screen: str = "Home"
        self.active_neon_module: str = "Overview"
        self.active_agent_key: str = "lead"
        self.root_generation: int = 0
        self._latest_health: Dict[str, Any] = {}
        self._fennec_nav_btns: Dict[str, QPushButton] = {}
        self._neon_nav_btns: Dict[str, QPushButton] = {}
        self._agent_rows: Dict[str, _AgentRailRow] = {}
        self._neon_host: Optional[NeonLocalToolsHost] = None
        self._shortcuts: List[QShortcut] = []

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
        shell = QVBoxLayout(central)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        # ---- Top Slim Editorial Header Strip (`fennec // fennec-harness / <view>   [status] [Refresh] [Inspector] [Controls]`) ----
        brand_mark = QLabel()
        brand_mark.setPixmap(fennec_logo_pixmap(22))
        self.brand_lbl = make_label("fennec //", 13.5, AMBER, 700, mono=True)
        self.root_btn = btn("", self._choose_fennec_root_dialog, "link")
        self.root_btn.setStyleSheet(
            "QPushButton{background:transparent;border:0;color:#6E665C;font-family:'Cascadia Mono','Consolas',monospace;font-size:12.5px;font-weight:600;padding:2px 6px;border-radius:6px;}"
            "QPushButton:hover{background:#E6E1D5;color:#24211E;}"
        )
        self.ws_crumb_prefix = make_label("/", 13, "#B5AC9E", 600)
        self.crumb_lbl = make_label("Thread & Home", 13.5, INK, 700)
        self.toast_lbl = make_label("", 12, TEAL, 600)
        self.mode_pill = badge("OFFLINE SAFE $0", "good")
        self.refresh_btn = btn("", self.refresh_current, "pill", "Refresh")
        self.refresh_btn.setToolTip("Refresh current view (F5)")
        self.inspector_btn = btn("", self._toggle_inspector, "pill", "PanelRight")
        self.inspector_btn.setToolTip("Toggle right status inspector drawer")
        self.settings_btn = btn("controls", lambda: self.navigate("Automation"), "pill", "SettingsGear")
        self.settings_btn.setToolTip("Open evolution-proof Operator Controls & Safety (Ctrl+9)")

        top_bar = hrow(
            brand_mark,
            self.brand_lbl,
            self.root_btn,
            self.ws_crumb_prefix,
            self.crumb_lbl,
            1,
            self.toast_lbl,
            self.mode_pill,
            self.refresh_btn,
            self.inspector_btn,
            self.settings_btn,
            gap=8,
        )
        top_bar.setContentsMargins(14, 7, 14, 7)
        top_frame = wrap_frame(top_bar, "bar")
        top_frame.setFixedHeight(44)
        shell.addWidget(top_frame)

        # ---- Main 3-Pane Body (Left Stone Rail | Center Workspace Stack | Optional Right Inspector Drawer) ----
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        # 1) Left Warm Oat-Stone Rail (`244px`)
        side = make_layout(True, 6, (10, 12, 10, 10))

        # Segmented Workspace Switcher (`Fennec` | `Local tools`)
        ws_track = QFrame()
        ws_track.setStyleSheet("QFrame{background:#E6E1D6;border-radius:10px;}")
        ws_row = QHBoxLayout(ws_track)
        ws_row.setContentsMargins(3, 3, 3, 3)
        ws_row.setSpacing(3)

        self.ws_fennec_btn = QPushButton("Fennec")
        self.ws_fennec_btn.setObjectName("wstab")
        self.ws_fennec_btn.setCheckable(True)
        self.ws_fennec_btn.setChecked(True)
        self.ws_fennec_btn.setCursor(Qt.PointingHandCursor)
        self.ws_fennec_btn.clicked.connect(lambda: self.switch_workspace("fennec"))

        self.ws_neon_btn = QPushButton("Local tools")
        self.ws_neon_btn.setObjectName("wstab")
        self.ws_neon_btn.setCheckable(True)
        self.ws_neon_btn.setCursor(Qt.PointingHandCursor)
        self.ws_neon_btn.clicked.connect(lambda: self.switch_workspace("neon"))

        ws_row.addWidget(self.ws_fennec_btn, 1)
        ws_row.addWidget(self.ws_neon_btn, 1)
        side.addWidget(ws_track)

        # Scrollable Rail Content Stack (0 = Fennec Agents + Workbench, 1 = Neon 10 Modules)
        self.nav_stack = QStackedWidget()
        self.nav_stack.setStyleSheet("background: transparent;")

        # --- Fennec Rail Page ---
        f_scroll = QScrollArea()
        f_scroll.setWidgetResizable(True)
        f_scroll.setFrameShape(QFrame.NoFrame)
        f_scroll.setStyleSheet("background: transparent;")
        f_inner = QWidget()
        f_inner.setStyleSheet("background: transparent;")
        f_ly = make_layout(True, 3, (0, 4, 0, 4))

        # Agents section (`Agents · 4/4` modeled directly on `Bots · 3/8`)
        f_ly.addLayout(
            hrow(
                make_label("Agents", 11.5, "#6E665C", 700),
                make_label("· 4/4", 11.5, "#9A9184", 500, mono=True),
                1,
                gap=4,
            )
        )
        agent_defaults = [
            ("lead", "optimizer", "idle · gpt-6.2-sol"),
            ("astra", "69.05%", "frozen · gpt-6.2-astra"),
            ("mini", "100.0%", "frozen · gpt-5.4-mini"),
            ("retrieval", "local", "BM25F + ONNX bge-small"),
        ]
        for akey, tag_txt, sub_txt in agent_defaults:
            ap = AGENT_PROFILES[akey]
            row_w = _AgentRailRow(akey, ap["letter"], ap["bg"], ap["fg"], ap["name"], tag_txt, sub_txt, self._select_agent)
            self._agent_rows[akey] = row_w
            f_ly.addWidget(row_w)
        self._agent_rows["lead"].set_selected(True)

        f_ly.addSpacing(4)
        add_btn = btn("+  new experiment", lambda: self.navigate("Builder"), "addbot")
        add_btn.setFixedHeight(32)
        f_ly.addWidget(add_btn)

        f_ly.addSpacing(8)
        f_ly.addWidget(hr())
        f_ly.addSpacing(4)
        f_ly.addWidget(make_label("Workbench", 11.5, "#6E665C", 700))

        for key, title, ic in FENNEC_NAV_ITEMS:
            b = btn(f"  {title}", lambda _=False, k=key: self.navigate(k), "navbutton")
            b.setCheckable(True)
            b.setFixedHeight(32)
            b.setIconSize(QSize(15, 15))
            b.setIcon(svg_icon(ic, "#6E665C", 15))
            self._fennec_nav_btns[key] = b
            f_ly.addWidget(b)

        f_ly.addStretch(1)
        f_inner.setLayout(f_ly)
        f_scroll.setWidget(f_inner)

        # --- Neon Local Tools Rail Page ---
        n_scroll = QScrollArea()
        n_scroll.setWidgetResizable(True)
        n_scroll.setFrameShape(QFrame.NoFrame)
        n_scroll.setStyleSheet("background: transparent;")
        n_inner = QWidget()
        n_inner.setStyleSheet("background: transparent;")
        n_ly = make_layout(True, 2, (0, 4, 0, 4))
        for group_title, names in NEON_NAV_GROUPS:
            n_ly.addSpacing(6)
            n_ly.addWidget(make_label(group_title, 10.5, "#7E766B", 700))
            n_ly.addSpacing(2)
            for name in names:
                b = btn(f"  {name}", lambda _=False, m=name: self.navigate_neon(m), "navbutton")
                b.setCheckable(True)
                b.setFixedHeight(32)
                b.setIconSize(QSize(15, 15))
                b.setIcon(svg_icon(name, "#6E665C", 15))
                self._neon_nav_btns[name] = b
                n_ly.addWidget(b)
        n_ly.addStretch(1)
        n_inner.setLayout(n_ly)
        n_scroll.setWidget(n_inner)

        self.nav_stack.addWidget(f_scroll)
        self.nav_stack.addWidget(n_scroll)
        side.addWidget(self.nav_stack, 1)

        # Rail Footer: F1 Guide & Quiet Health Status
        side.addWidget(hr())
        self.tutorial_nav_btn = btn("  Field guide  ·  F1", self.open_tutorial, "navbutton")
        self.tutorial_nav_btn.setFixedHeight(30)
        self.tutorial_nav_btn.setIcon(svg_icon("Help", "#6E665C", 14))
        side.addWidget(self.tutorial_nav_btn)

        self.sidebar_status_lbl = make_label("● connecting…", 11, MUTE, 600, wrap=True, mono=True)
        side.addWidget(self.sidebar_status_lbl)

        nav_frame = wrap_frame(side, "nav")
        nav_frame.setFixedWidth(244)
        body.addWidget(nav_frame)

        # 2) Center Workspace Stack
        self.workspace_stack = QStackedWidget()
        self.fennec_pages_stack = QStackedWidget()
        self.workspace_stack.addWidget(self.fennec_pages_stack)

        self._neon_slot = QWidget()
        self._neon_slot_layout = QVBoxLayout(self._neon_slot)
        self._neon_slot_layout.setContentsMargins(0, 0, 0, 0)
        self.workspace_stack.addWidget(self._neon_slot)
        body.addWidget(self.workspace_stack, 1)

        # 3) Optional Right Collapsible Inspector Drawer (collapsed by default for airy editorial canvas)
        self._inspector_frame = self._build_inspector_drawer()
        self._inspector_frame.setVisible(False)
        body.addWidget(self._inspector_frame)

        shell.addLayout(body, 1)
        self._update_root_button()

    def _build_inspector_drawer(self) -> QFrame:
        ly = make_layout(True, 10, (14, 14, 14, 14))
        ly.addLayout(
            hrow(
                make_label("Live Inspector", 13.5, INK, 700),
                1,
                btn("×", self._toggle_inspector, "link"),
            )
        )
        ly.addWidget(hr())

        self._insp_conn = make_label("Checking connection…", 12, MUTE, 500, wrap=True)
        self._insp_budget_lbl = make_label("UTC Budget: $0.00 / $25.00", 12, INK, 600, mono=True)
        self._insp_budget_bar = QProgressBar()
        self._insp_budget_bar.setRange(0, 1000)
        self._insp_budget_bar.setValue(0)
        self._insp_budget_bar.setTextVisible(False)
        self._insp_safety = make_label("Persistent: OFF\nObserver: OFF\nBreaker: CLOSED", 11.5, MUTE, 500, wrap=True, mono=True)

        ly.addWidget(card(make_label("ENGINE", 10.5, MUTE, 700), self._insp_conn, pad=12, gap=5))
        ly.addWidget(card(make_label("AUTHORITATIVE BUDGET", 10.5, MUTE, 700), self._insp_budget_lbl, self._insp_budget_bar, pad=12, gap=6))
        ly.addWidget(card(make_label("EVOLUTION-PROOF GUARDS", 10.5, MUTE, 700), self._insp_safety, btn("Manage controls", lambda: self.navigate("Automation"), "pill"), pad=12, gap=6))
        ly.addWidget(
            card(
                make_label("QUICK JUMPS", 10.5, MUTE, 700),
                btn("Runs & Diffs", lambda: self.navigate("History"), "pill", "History"),
                btn("Retrieval Lab ($0)", lambda: self.navigate("Retrieval"), "pill", "Retrieval"),
                btn("SIM Explorer", lambda: self.navigate("SIM"), "pill", "SIM"),
                btn("Sealed Scorecards", lambda: self.navigate("Evaluation"), "pill", "Evaluation"),
                pad=12,
                gap=6,
            )
        )
        ly.addStretch(1)
        f = wrap_frame(ly, "inspector")
        f.setFixedWidth(264)
        return f

    def _toggle_inspector(self) -> None:
        self._inspector_frame.setVisible(not self._inspector_frame.isVisible())

    def _select_agent(self, agent_key: str) -> None:
        self.active_agent_key = agent_key
        for k, rw in self._agent_rows.items():
            rw.set_selected(k == agent_key)
        home_scr = self.screens.get("Home")
        if isinstance(home_scr, HomeScreen):
            home_scr.set_agent_focus(agent_key)
        self.navigate("Home", refresh=False)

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
        sc_f1 = QShortcut(QKeySequence("F1"), self)
        sc_f1.activated.connect(self.open_tutorial)
        self._shortcuts.append(sc_f1)

        sc_f5 = QShortcut(QKeySequence("F5"), self)
        sc_f5.activated.connect(self.refresh_current)
        self._shortcuts.append(sc_f5)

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
        self.ws_fennec_btn.setChecked(self.workspace_mode == "fennec")
        self.ws_neon_btn.setChecked(self.workspace_mode == "neon")

        if self.workspace_mode == "fennec":
            self.nav_stack.setCurrentIndex(0)
            self.workspace_stack.setCurrentIndex(0)
            self.brand_lbl.setText("fennec //")
            self.navigate(self.active_screen, refresh=refresh_active)
        else:
            host = self.ensure_neon_mounted()
            self.nav_stack.setCurrentIndex(1)
            self.workspace_stack.setCurrentIndex(1)
            self.brand_lbl.setText("local-tools //")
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
            self.ws_fennec_btn.setChecked(True)
            self.ws_neon_btn.setChecked(False)
            self.nav_stack.setCurrentIndex(0)
            self.workspace_stack.setCurrentIndex(0)
            self.brand_lbl.setText("fennec //")

        self.active_screen = screen_key
        idx = FENNEC_SCREEN_ORDER.index(screen_key)
        self.fennec_pages_stack.setCurrentIndex(idx)

        label_map = {k: title for k, title, _ in FENNEC_NAV_ITEMS}
        icon_map = {k: ic for k, _, ic in FENNEC_NAV_ITEMS}
        self.crumb_lbl.setText(label_map.get(screen_key, screen_key))

        for k, b in self._fennec_nav_btns.items():
            checked = k == screen_key
            b.setChecked(checked)
            b.setIcon(svg_icon(icon_map[k], INK if checked else "#6E665C", 15))

        scr = self.screens[screen_key]
        if screen_key == "Builder" and load_spec is not None and isinstance(scr, BuilderScreen):
            scr.load_spec(load_spec, banner_note=note)
        elif screen_key == "History" and focus_run_id and isinstance(scr, HistoryScreen):
            scr.focus_run(focus_run_id)
        elif refresh and hasattr(scr, "refresh"):
            scr.refresh()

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
            self.crumb_lbl.setText(module_name)
        for name, b in self._neon_nav_btns.items():
            checked = name == module_name
            b.setChecked(checked)
            b.setIcon(svg_icon(name, INK if checked else "#6E665C", 15))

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
        self.toast_lbl.setText(short_text(text, 48))
        self._toast_timer.start(5000)

    def _update_root_button(self) -> None:
        if self.adapter.project_root:
            self.root_btn.setText(short_text(self.adapter.project_root.name, 20))
            self.root_btn.setToolTip(f"Connected Fennec root: {self.adapter.project_root} (click to switch)")
        else:
            self.root_btn.setText("disconnected")
            self.root_btn.setToolTip("Disconnected — click to choose a Fennec harness checkout")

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
        self._update_root_button()
        self.refresh_current()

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

        # Update right inspector drawer telemetry
        self._insp_conn.setText(
            f"{'Connected · WAL v' + str(health.get('db_schema_version', '?')) if connected else 'Disconnected (Fixture)'}\n"
            f"Control SHA-256: {'Verified' if (health.get('control_integrity') or {}).get('ok') else 'Check'}\n"
            f"Workers: {workers} active / {health.get('queued_jobs', 0)} queued"
        )
        self._insp_budget_lbl.setText(f"${budget_used:.4f} / ${budget_cap:.2f}  (${budget_rem:.2f} left)")
        self._insp_budget_bar.setValue(min(1000, int((budget_used / budget_cap) * 1000)))
        self._insp_safety.setText(
            f"Persistent:  {'ON' if ctrls.get('persistent_mode') else 'OFF'}\n"
            f"Observer:    {'ON' if ctrls.get('read_only_observer_mode') else 'OFF'}\n"
            f"Dry-Run:     {'ON' if ctrls.get('dry_run_mode') else 'OFF'}\n"
            f"Breaker:     {cb.get('state', 'CLOSED')}"
        )

        if not connected:
            self.sidebar_status_lbl.setText("● disconnected (fixture)")
            self.sidebar_status_lbl.setStyleSheet("font-family:'Cascadia Mono','Consolas',monospace;color:#A63A4B;font-size:11px;font-weight:600;background:transparent;")
            self._set_mode_pill("DISCONNECTED FIXTURE", "warn")
            return

        if cb.get("state") == "OPEN" or ctrls.get("emergency_kill_switch"):
            self.sidebar_status_lbl.setText("● halted · safety lock")
            self.sidebar_status_lbl.setStyleSheet("font-family:'Cascadia Mono','Consolas',monospace;color:#A63A4B;font-size:11px;font-weight:700;background:transparent;")
            self._set_mode_pill("SAFETY HALT", "bad")
        elif ctrls.get("read_only_observer_mode"):
            self.sidebar_status_lbl.setText(f"● observer · ${budget_rem:.2f} left")
            self.sidebar_status_lbl.setStyleSheet("font-family:'Cascadia Mono','Consolas',monospace;color:#2E567E;font-size:11px;font-weight:600;background:transparent;")
            self._set_mode_pill("READ-ONLY OBSERVER", "blue")
        elif ctrls.get("persistent_mode"):
            self.sidebar_status_lbl.setText(f"● persistent · {workers} active · ${budget_rem:.2f}")
            self.sidebar_status_lbl.setStyleSheet("font-family:'Cascadia Mono','Consolas',monospace;color:#2F7D57;font-size:11px;font-weight:600;background:transparent;")
            self._set_mode_pill("PERSISTENT MODE", "good")
        else:
            self.sidebar_status_lbl.setText(f"● idle · {workers} active · ${budget_rem:.2f} left")
            self.sidebar_status_lbl.setStyleSheet("font-family:'Cascadia Mono','Consolas',monospace;color:#2F7D57;font-size:11px;font-weight:600;background:transparent;")
            self._set_mode_pill("OFFLINE SAFE $0", "good")

    def _set_mode_pill(self, text: str, tone: str) -> None:
        palettes = {
            "good": ("#246645", "#E4F2EA", "#C3E2CF"),
            "warn": ("#8D560F", "#F9EED8", "#E6D0A7"),
            "bad": ("#9E2F40", "#FAE8EA", "#EBC2C8"),
            "blue": ("#2E567E", "#E6EFF7", "#C6D9EC"),
            "gray": ("#615A50", "#ECE7DC", "#DCD5C8"),
        }
        fg, bg, bd = palettes.get(tone, palettes["gray"])
        self.mode_pill.setText(text)
        self.mode_pill.setStyleSheet(
            f"background:{bg};color:{fg};border:1px solid {bd};border-radius:10px;padding:2px 9px;font-size:11px;font-weight:650;"
        )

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
    """Register Windows Segoe UI / Consolas fonts explicitly when running under Qt offscreen QPA."""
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
    app.setApplicationName("Fennec Desktop")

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
                "Fennec Desktop",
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
            win.resize(min(1320, avail.width() - 60), min(860, avail.height() - 68))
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
