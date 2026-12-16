"""Main dual-workspace Windows desktop application for Fennec Harness.

Workspaces:
1. Fennec (10 screens: Home, Builder, Pipeline, History, SIM, Retrieval, Evaluation, Models, Automation, Help)
2. Local tools (Neon side-by-side: all 10 original Neon modules in isolated state)

Guardrails:
- Never writes directly into Fennec's SQLite WAL DB or budget tables from GUI widgets.
- All bridge/CLI work runs off the GUI thread via `AsyncTaskRunner`.
- Persistent Mode close-guard explains clearly whether closing the UI keeps detached workers alive.
- Single-instance `QLockFile` prevents accidental double-launch conflicts.
- Keyboard navigation (`Ctrl+1..0`, `F1` contextual tutorial, `F5` refresh) and clean desktop/compact scaling.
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
    QPushButton,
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
    GREEN,
    INK,
    MUTE,
    STYLE,
    TEAL,
    badge,
    btn,
    fennec_logo_pixmap,
    hrow,
    make_label,
    make_layout,
    short_text,
    svg_icon,
    vcol,
    wrap_frame,
)

FENNEC_NAV_GROUPS: List[Tuple[str, List[Tuple[str, str, str]]]] = [
    (
        "WORKFLOW",
        [
            ("Home", "Home & Connection", "Home"),
            ("Builder", "Experiment Builder", "Builder"),
            ("Pipeline", "Live Pipeline", "Pipeline"),
            ("History", "Run History", "History"),
        ],
    ),
    (
        "RESEARCH & LAB",
        [
            ("SIM", "SIM Explorer", "SIM"),
            ("Retrieval", "Retrieval Lab", "Retrieval"),
            ("Evaluation", "Evaluation & Sealed", "Evaluation"),
        ],
    ),
    (
        "GOVERNANCE",
        [
            ("Models", "Models & Budgets", "Models"),
            ("Automation", "Automation & Controls", "Automation"),
            ("Help", "Help & Walkthrough", "Help"),
        ],
    ),
]

FENNEC_SCREEN_ORDER: List[str] = [
    "Home",
    "Builder",
    "Pipeline",
    "History",
    "SIM",
    "Retrieval",
    "Evaluation",
    "Models",
    "Automation",
    "Help",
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


class FennecMainWindow(QMainWindow):
    """Unified Fennec + Local tools (Neon) desktop control plane."""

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
        self.setWindowTitle("Fennec  •  Harness Research & Operator Control Plane")
        self.setWindowIcon(QIcon(fennec_logo_pixmap(64)))
        self.setMinimumSize(980, 640)
        self.resize(1310, 860)

        resolved_root = fennec_root if fennec_root is not None else discover_default_fennec_root()
        self.state_dir = Path(state_dir) if state_dir else ((resolved_root / "desktop_state") if resolved_root else (Path.home() / ".fennec_desktop"))
        self.state_dir.mkdir(parents=True, exist_ok=True)

        self.prefs = UIPrefsStore(self.state_dir / "fennec_ui_prefs.sqlite3")
        # Restore last saved Fennec root if none explicitly passed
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
        self.root_generation: int = 0
        self._latest_health: Dict[str, Any] = {}
        self._fennec_nav_btns: Dict[str, QPushButton] = {}
        self._neon_nav_btns: Dict[str, QPushButton] = {}
        self._neon_host: Optional[NeonLocalToolsHost] = None
        self._shortcuts: List[QShortcut] = []

        self._build_chrome()
        self._build_screens()
        self._wire_shortcuts()

        # Toast clear timer
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(lambda: self.toast_lbl.setText(""))

        # Land on safe offline walkthrough / Home screen on first launch
        self.switch_workspace("fennec", refresh_active=not skip_initial_async)

    def _build_chrome(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- Left Sidebar (Unified Dual-Workspace Navigation) ----
        side = make_layout(True, 4, (14, 16, 14, 14))
        logo_lbl = QLabel()
        logo_lbl.setPixmap(fennec_logo_pixmap(38))
        side.addLayout(
            hrow(
                logo_lbl,
                vcol(
                    make_label("Fennec", 20, "#ffffff", 700),
                    make_label("Control Plane", 10.5, "#83b8ad", 600),
                    gap=0,
                ),
                1,
            )
        )
        side.addSpacing(8)

        # Workspace Switcher Tabs: Fennec | Local tools
        self.ws_fennec_btn = QPushButton("Fennec")
        self.ws_fennec_btn.setObjectName("wstab")
        self.ws_fennec_btn.setCheckable(True)
        self.ws_fennec_btn.setChecked(True)
        self.ws_fennec_btn.clicked.connect(lambda: self.switch_workspace("fennec"))

        self.ws_neon_btn = QPushButton("Local tools")
        self.ws_neon_btn.setObjectName("wstab")
        self.ws_neon_btn.setCheckable(True)
        self.ws_neon_btn.clicked.connect(lambda: self.switch_workspace("neon"))

        ws_row = QHBoxLayout()
        ws_row.setSpacing(6)
        ws_row.addWidget(self.ws_fennec_btn, 1)
        ws_row.addWidget(self.ws_neon_btn, 1)
        side.addLayout(ws_row)
        side.addSpacing(6)

        # Stacked navigation menus (page 0 = Fennec 10 screens, page 1 = Neon 10 modules)
        self.nav_stack = QStackedWidget()
        self.nav_stack.setStyleSheet("background: transparent;")

        # Fennec Nav Menu
        f_nav_widget = QWidget()
        f_nav_widget.setStyleSheet("background: transparent;")
        f_ly = make_layout(True, 2, (0, 2, 0, 2))
        for group_title, items in FENNEC_NAV_GROUPS:
            f_ly.addSpacing(7)
            f_ly.addWidget(make_label("   " + group_title, 10.5, "#7e95ab", 700))
            f_ly.addSpacing(2)
            for key, title, ic in items:
                b = btn(f"  {title}", lambda _=False, k=key: self.navigate(k), "navbutton")
                b.setCheckable(True)
                b.setFixedHeight(35)
                b.setIconSize(QSize(17, 17))
                b.setIcon(svg_icon(ic, "#aabed2", 17))
                self._fennec_nav_btns[key] = b
                f_ly.addWidget(b)
        f_ly.addStretch(1)
        f_nav_widget.setLayout(f_ly)

        # Neon Local Tools Nav Menu
        n_nav_widget = QWidget()
        n_nav_widget.setStyleSheet("background: transparent;")
        n_ly = make_layout(True, 2, (0, 2, 0, 2))
        for group_title, names in NEON_NAV_GROUPS:
            n_ly.addSpacing(7)
            n_ly.addWidget(make_label("   " + group_title, 10.5, "#7e95ab", 700))
            n_ly.addSpacing(2)
            for name in names:
                b = btn(f"  {name}", lambda _=False, m=name: self.navigate_neon(m), "navbutton")
                b.setCheckable(True)
                b.setFixedHeight(35)
                b.setIconSize(QSize(17, 17))
                b.setIcon(svg_icon(name, "#aabed2", 17))
                self._neon_nav_btns[name] = b
                n_ly.addWidget(b)
        n_ly.addStretch(1)
        n_nav_widget.setLayout(n_ly)

        self.nav_stack.addWidget(f_nav_widget)
        self.nav_stack.addWidget(n_nav_widget)
        side.addWidget(self.nav_stack, 1)

        # Footer Tutorial & Health Status
        self.tutorial_nav_btn = btn("  Interactive Guide  ·  F1", self.open_tutorial, "navbutton")
        self.tutorial_nav_btn.setFixedHeight(33)
        self.tutorial_nav_btn.setIcon(svg_icon("Help", "#98dbca", 16))
        side.addWidget(self.tutorial_nav_btn)

        self.sidebar_status_lbl = make_label("   ●  Initializing…", 11.5, "#98dbca", 600, wrap=True)
        side.addWidget(self.sidebar_status_lbl)

        nav_frame = wrap_frame(side, "nav")
        nav_frame.setFixedWidth(222)
        outer.addWidget(nav_frame)

        # ---- Right Column (Top Context Bar + Workspace Stack) ----
        right_col = make_layout(True, 0, 0)

        self.ws_crumb_prefix = make_label("Fennec   /", 13.5, MUTE, 500)
        self.crumb_lbl = make_label("Home & Connection", 14, INK, 700)
        self.toast_lbl = make_label("", 12.5, TEAL, 600)
        self.mode_pill = badge("OFFLINE DEFAULT", "good")
        self.root_btn = btn("", self._choose_fennec_root_dialog, "button", "Folder")
        self.refresh_btn = btn("Refresh", self.refresh_current, "button", "Refresh")

        top_bar = hrow(
            self.ws_crumb_prefix,
            self.crumb_lbl,
            1,
            self.toast_lbl,
            self.mode_pill,
            self.root_btn,
            self.refresh_btn,
            gap=10,
        )
        top_bar.setContentsMargins(20, 10, 20, 10)
        right_col.addWidget(wrap_frame(top_bar, "bar"))

        self.workspace_stack = QStackedWidget()
        self.fennec_pages_stack = QStackedWidget()
        self.workspace_stack.addWidget(self.fennec_pages_stack)  # index 0 = Fennec 10 screens

        # Placeholder slot for Neon host (lazy-mounted on first switch or explicit mount)
        self._neon_slot = QWidget()
        self._neon_slot_layout = QVBoxLayout(self._neon_slot)
        self._neon_slot_layout.setContentsMargins(0, 0, 0, 0)
        self.workspace_stack.addWidget(self._neon_slot)  # index 1 = Local tools (Neon)

        right_col.addWidget(self.workspace_stack, 1)
        outer.addLayout(right_col, 1)

        self._update_root_button()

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
        # F1: Contextual Interactive Tutorial
        sc_f1 = QShortcut(QKeySequence("F1"), self)
        sc_f1.activated.connect(self.open_tutorial)
        self._shortcuts.append(sc_f1)

        # F5: Refresh active screen
        sc_f5 = QShortcut(QKeySequence("F5"), self)
        sc_f5.activated.connect(self.refresh_current)
        self._shortcuts.append(sc_f5)

        # Ctrl+1 .. Ctrl+9, Ctrl+0 for Fennec screens 1-10 (or Neon modules 1-10 when in Local tools)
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
        """Mount the isolated Neon Local Tools workspace on demand (avoids slowing startup)."""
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
            self.ws_crumb_prefix.setText("Fennec   /")
            self.navigate(self.active_screen, refresh=refresh_active)
        else:
            host = self.ensure_neon_mounted()
            self.nav_stack.setCurrentIndex(1)
            self.workspace_stack.setCurrentIndex(1)
            self.ws_crumb_prefix.setText("Local tools (Neon)   /")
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
            self.ws_crumb_prefix.setText("Fennec   /")

        self.active_screen = screen_key
        idx = FENNEC_SCREEN_ORDER.index(screen_key)
        self.fennec_pages_stack.setCurrentIndex(idx)

        label_map = {k: title for _, items in FENNEC_NAV_GROUPS for k, title, _ in items}
        icon_map = {k: ic for _, items in FENNEC_NAV_GROUPS for k, _, ic in items}
        self.crumb_lbl.setText(label_map.get(screen_key, screen_key))

        for k, b in self._fennec_nav_btns.items():
            checked = k == screen_key
            b.setChecked(checked)
            b.setIcon(svg_icon(icon_map[k], GREEN if checked else "#aabed2", 17))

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
            b.setIcon(svg_icon(name, GREEN if checked else "#aabed2", 17))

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
        self.toast_lbl.setText(short_text(text, 56))
        self._toast_timer.start(5000)

    def _update_root_button(self) -> None:
        if self.adapter.project_root:
            self.root_btn.setText("  " + short_text(self.adapter.project_root.name, 18))
            self.root_btn.setToolTip(f"Connected Fennec root: {self.adapter.project_root}")
        else:
            self.root_btn.setText("  Select Fennec Root")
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
        budget_rem = float(health.get("budget", {}).get("remaining_day_usd", 0.0))

        if not connected:
            self.sidebar_status_lbl.setText("   ●  Disconnected (Fixture)")
            self.sidebar_status_lbl.setStyleSheet("color:#f6c177;font-size:11.5px;font-weight:600;background:transparent;")
            self._set_mode_pill("DISCONNECTED FIXTURE", "warn")
            return

        if cb.get("state") == "OPEN" or ctrls.get("emergency_kill_switch"):
            self.sidebar_status_lbl.setText("   ●  HALTED (Safety Lock)")
            self.sidebar_status_lbl.setStyleSheet("color:#ff8fa3;font-size:11.5px;font-weight:700;background:transparent;")
            self._set_mode_pill("SAFETY HALT", "bad")
        elif ctrls.get("read_only_observer_mode"):
            self.sidebar_status_lbl.setText(f"   ●  Observer Lock · ${budget_rem:.2f} left")
            self.sidebar_status_lbl.setStyleSheet("color:#8ecae6;font-size:11.5px;font-weight:600;background:transparent;")
            self._set_mode_pill("READ-ONLY OBSERVER", "blue")
        elif ctrls.get("persistent_mode"):
            self.sidebar_status_lbl.setText(f"   ●  Persistent · {workers} active · ${budget_rem:.2f}")
            self.sidebar_status_lbl.setStyleSheet("color:#98dbca;font-size:11.5px;font-weight:600;background:transparent;")
            self._set_mode_pill("PERSISTENT MODE", "good")
        else:
            self.sidebar_status_lbl.setText(f"   ●  Connected · {workers} active · ${budget_rem:.2f}")
            self.sidebar_status_lbl.setStyleSheet("color:#98dbca;font-size:11.5px;font-weight:600;background:transparent;")
            self._set_mode_pill("SAFE OFFLINE DEFAULT", "good")

    def _set_mode_pill(self, text: str, tone: str) -> None:
        palettes = {
            "good": ("#00725f", "#e3f7f2", "#bce9dc"),
            "warn": ("#9c640c", "#fff5db", "#f2d896"),
            "bad": ("#a6223a", "#fdecef", "#f4b9c4"),
            "blue": ("#275599", "#eaf1fc", "#c2d7f5"),
            "gray": ("#57687b", "#edf1f6", "#d8e0e9"),
        }
        fg, bg, bd = palettes.get(tone, palettes["gray"])
        self.mode_pill.setText(text)
        self.mode_pill.setStyleSheet(
            f"background:{bg};color:{fg};border:1px solid {bd};border-radius:10px;padding:3px 9px;font-size:11.5px;font-weight:600;"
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
        # Persistent Mode awareness on window close
        ctrls = self._latest_health.get("operator_policy", {}).get("controls", {})
        active_fennec = int(self._latest_health.get("active_workers", 0))
        persistent = bool(ctrls.get("persistent_mode", False))
        active_neon = self._neon_host.get_active_job_count() if self._neon_host else 0

        # Only prompt interactively if running in interactive desktop mode (skip modal prompt during offscreen automated tests)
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
        """Cleanly halt UI timers, background threads, Neon engine, and UI prefs DB."""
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
            win.resize(min(1310, avail.width() - 60), min(860, avail.height() - 68))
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
