"""Side-by-side host for all 10 original Neon Local Tools modules.

Strict isolation guarantees:
1. NEVER mutates original Neon install (`C:\\Users\\JHNgo\\Documents\\Codex\\2026-12-14\\bu\\outputs`)
   or original Neon user data (`bu\\work\\neon-state`).
2. Redirects `neon.DATA`, `neon.QUOTA`, `neon.HISTORY`, `HEADROOM_WORKSPACE_DIR`, and `routes.json`
   writes into an isolated side-by-side directory under `<state_dir>/neon_local_tools/`.
3. Starts the Neon local queue PAUSED on first initialization so Neon never spawns unrequested
   recurring timers or conflicts with Fennec's authoritative scheduler.
4. Keeps Neon's `desktop.sqlite3` local notes strictly isolated from Fennec SIM, TaskMemory,
   prompts, and exports — notes CANNOT flow into Fennec automatically.
5. Falls back gracefully with a clear integration card if the original Neon directory is absent
   on another machine.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from fennec_desktop.theme import (
    INK,
    MUTE,
    badge,
    btn,
    card,
    heading,
    hint,
    hrow,
    make_label,
    make_layout,
)

NEON_MODULES: List[str] = [
    "Overview",
    "Router",
    "Providers",
    "Agents",
    "Workflows",
    "Research",
    "Evolution",
    "Benchmarks",
    "Memory",
    "Settings",
]

DEFAULT_NEON_SOURCE = Path(r"C:\Users\JHNgo\Documents\Codex\2026-12-14\bu\outputs")


def discover_neon_source(explicit: Optional[str] = None) -> Optional[Path]:
    candidates: List[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_dir = os.environ.get("FENNEC_NEON_SOURCE_DIR")
    if env_dir:
        candidates.append(Path(env_dir))
    candidates.append(DEFAULT_NEON_SOURCE)
    for c in candidates:
        if (c / "neon.py").is_file() and (c / "desktop" / "main.py").is_file() and (c / "routes.json").is_file():
            return c.resolve()
    return None


class NeonLocalToolsHost(QWidget):
    """Embeds all 10 original Neon modules side-by-side inside Fennec Desktop."""

    page_changed = Signal(str)

    def __init__(
        self,
        state_dir: Path,
        neon_source_dir: Optional[Path] = None,
        on_open_tutorial: Optional[Any] = None,
    ) -> None:
        super().__init__()
        self.state_dir = Path(state_dir) / "neon_local_tools"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.isolated_data_dir = self.state_dir / "state"
        self.isolated_data_dir.mkdir(parents=True, exist_ok=True)
        self.isolated_routes_path = self.state_dir / "routes.json"
        self.neon_source_dir = neon_source_dir or discover_neon_source()
        self._on_open_tutorial = on_open_tutorial

        self.available: bool = False
        self.load_error: Optional[str] = None
        self.current_module: str = "Overview"
        self._embedded_win: Any = None
        self._neon_engine: Any = None
        self._neon_mod: Any = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Persistent side-by-side isolation banner
        banner = QFrame()
        banner.setObjectName("offlinebanner")
        bl = make_layout(False, 10, (16, 8, 16, 8))
        bl.addWidget(badge("LOCAL TOOLS (NEON SIDE-BY-SIDE)", "blue"))
        bl.addWidget(
            make_label(
                f"Isolated state: {self.isolated_data_dir}  |  Original Neon install & user data untouched  |  Local notes NEVER enter Fennec SIM automatically.",
                12,
                INK,
                550,
                wrap=True,
            ),
            1,
        )
        banner.setLayout(bl)
        root.addWidget(banner)

        self._body_container = QWidget()
        self._body_layout = QVBoxLayout(self._body_container)
        self._body_layout.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self._body_container, 1)

        self._try_mount_neon()

    def _try_mount_neon(self) -> None:
        if not self.neon_source_dir:
            self.load_error = (
                "Original Neon source directory was not found on this machine. "
                "Set FENNEC_NEON_SOURCE_DIR to your Neon outputs folder to enable the 10 Local Tools modules."
            )
            self._render_unavailable_placeholder()
            return

        try:
            # Copy routes.json into isolated directory if not already copied (never modify original)
            if not self.isolated_routes_path.exists():
                shutil.copy2(self.neon_source_dir / "routes.json", self.isolated_routes_path)

            src_root = str(self.neon_source_dir)
            src_desktop = str(self.neon_source_dir / "desktop")
            if src_root not in sys.path:
                sys.path.insert(0, src_root)
            if src_desktop not in sys.path:
                sys.path.insert(0, src_desktop)

            import neon as neon_mod  # type: ignore

            # Redirect ALL mutable paths in `neon` BEFORE instantiating Engine!
            neon_mod.DATA = self.isolated_data_dir
            neon_mod.QUOTA = self.isolated_data_dir / "windows.json"
            neon_mod.HISTORY = self.isolated_data_dir / "outcomes.jsonl"
            neon_mod.CFG = json.loads(self.isolated_routes_path.read_text("utf8"))
            neon_mod.ROUTES = neon_mod.CFG["routes"]
            os.environ["HEADROOM_WORKSPACE_DIR"] = str(self.isolated_data_dir / "headroom")
            self._neon_mod = neon_mod

            import engine as neon_engine_mod  # type: ignore
            import main as neon_main_mod  # type: ignore

            # Also keep engine's reference synchronized
            neon_engine_mod.n = neon_mod
            neon_main_mod.n = neon_mod

            store = neon_engine_mod.Engine(self.isolated_data_dir)
            # Default Neon queue to paused on initial creation so there are ZERO duplicate auto-timers with Fennec
            if store.get("pause") is None:
                store.set("pause", True)
            self._neon_engine = store

            isolated_routes = self.isolated_routes_path
            host_ref = self

            class EmbeddedNeonWindow(neon_main_mod.Window):
                """Side-by-side Neon Window keeping original routes.json untouched and delegating sidebar/F1."""

                def reload(self) -> None:
                    neon_mod.CFG = json.loads(isolated_routes.read_text("utf8"))
                    neon_mod.ROUTES = neon_mod.CFG["routes"]
                    self.go(self.page)

                def saveCfg(self, cfg: Dict[str, Any]) -> None:
                    msg = (
                        "Update side-by-side Local Tools routing scores? "
                        "Original Neon install routes.json remains untouched. Previous copy is saved under Evolution."
                    )
                    if self.page != "Settings" and self.policyDraft:
                        msg += "\nThis will replace your unsaved routing changes in Settings."
                    if not self.confirm(msg):
                        return
                    old = isolated_routes.read_text("utf8")
                    self.e.log("Configuration", "Routing snapshot", old)
                    temp = isolated_routes.with_suffix(".next")
                    temp.write_text(json.dumps(cfg, indent=2) + "\n", "utf8")
                    temp.replace(isolated_routes)
                    self.policyDraft = None
                    self.reload()
                    self.toast("Side-by-side routing saved")

                def tutorial(self) -> None:
                    if host_ref._on_open_tutorial:
                        host_ref._on_open_tutorial(f"neon-{self.page.lower()}")
                    else:
                        super().tutorial()

                def go(self, name: str, preserve: bool = False) -> None:
                    super().go(name, preserve=preserve)
                    host_ref.current_module = name
                    host_ref.page_changed.emit(name)

            win = EmbeddedNeonWindow(store)
            # Disable duplicate F1 shortcut inside embedded window (Fennec main window owns F1)
            win.tutorialKey.setEnabled(False)
            # Hide Neon's internal left sidebar because Fennec provides the unified dual-workspace sidebar
            nav_frame = win.findChild(QFrame, "nav")
            if nav_frame is not None:
                nav_frame.hide()

            # Keep Neon's original light-mode widget palette crisp & readable inside Fennec's dark shell
            win.setStyleSheet(
                "QMainWindow,QWidget#page,QScrollArea{background:#F5F7FA;color:#162337;}"
                "QFrame#card{background:#FFFFFF;border:1px solid #DFE5ED;border-radius:25px;}"
                "QFrame#bar{background:#FFFFFF;border-bottom:1px solid #E1E6EE;}"
                "QFrame#hero{background:#123146;border-radius:25px;}"
                "QPushButton{background:#FFFFFF;color:#162337;border:1px solid #D4DDE6;border-radius:15px;padding:6px 12px;}"
                "QPushButton#primary{background:#087862;color:#FFFFFF;border:1px solid #087862;}"
                "QPushButton#link{background:transparent;border:0;color:#007660;}"
                "QComboBox::drop-down{border:none;background:transparent;width:24px;}QLineEdit,QPlainTextEdit,QComboBox,QSpinBox{border-radius:16px;background:#FFFFFF;color:#162337;border:1px solid #D4DDE6;}"
            )
            win.setWindowFlags(Qt.Widget)
            self._embedded_win = win
            self._body_layout.addWidget(win, 1)
            self.available = True
        except Exception as exc:
            self.load_error = f"{type(exc).__name__}: {exc}"
            self.available = False
            self._render_unavailable_placeholder()

    def _render_unavailable_placeholder(self) -> None:
        w = QWidget()
        w.setObjectName("page")
        ly = make_layout(True, 14, (24, 24, 24, 24))
        ly.addWidget(
            card(
                hrow(badge("NEON LOCAL TOOLS UNAVAILABLE", "warn"), heading("Standalone Fennec Mode"), 1),
                make_label(self.load_error or "Neon local modules could not be loaded.", 13, INK, 500, wrap=True),
                hint(
                    "Integration point: Place the Neon outputs directory at "
                    "C:\\Users\\JHNgo\\Documents\\Codex\\2026-12-14\\bu\\outputs or set FENNEC_NEON_SOURCE_DIR "
                    "before launching Fennec Desktop. All 10 Fennec screens remain fully functional independently."
                ),
            )
        )
        ly.addStretch(1)
        w.setLayout(ly)
        self._body_layout.addWidget(w, 1)

    def navigate(self, module_name: str) -> bool:
        """Navigate to any of the 10 Neon modules."""
        if module_name not in NEON_MODULES:
            return False
        self.current_module = module_name
        if self.available and self._embedded_win is not None:
            self._embedded_win.go(module_name)
            return True
        return False

    def get_active_job_count(self) -> int:
        if self._neon_engine is not None:
            return len(getattr(self._neon_engine, "active", {}))
        return 0

    def is_queue_paused(self) -> bool:
        if self._neon_engine is not None:
            return bool(self._neon_engine.get("pause", True))
        return True

    def add_local_note(self, title: str, body: str) -> bool:
        """Helper used by isolation tests to record a local Neon note in isolated desktop.sqlite3."""
        if self._neon_engine is not None:
            self._neon_engine.log("Note", title, body)
            return True
        return False

    def shutdown(self) -> None:
        """Stop Neon timers and managed workers cleanly without leaving lingering processes."""
        if self._embedded_win is not None:
            try:
                self._embedded_win.timer.stop()
            except Exception:
                pass
            try:
                self._embedded_win.signalTimer.stop()
            except Exception:
                pass
        if self._neon_engine is not None:
            try:
                self._neon_engine.stop()
            except Exception:
                pass
            self._neon_engine = None
