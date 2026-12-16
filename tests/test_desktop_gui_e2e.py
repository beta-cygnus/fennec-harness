"""End-to-end PySide6 GUI acceptance, isolation, Neon 10-module regression,
and performance measurement test suite for Fennec Desktop.

Run with:
  QT_QPA_PLATFORM=offscreen neon-env\\Scripts\\python.exe tests\\test_desktop_gui_e2e.py

Zero paid API calls. Never mutates original Neon files or production Fennec state.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any, Dict, List

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QPushButton

from fennec_desktop.app import FENNEC_SCREEN_ORDER, FennecMainWindow, ensure_windows_fonts_loaded
from fennec_desktop.neon_workspace import DEFAULT_NEON_SOURCE, NEON_MODULES
from fennec_desktop.theme import STYLE


class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def get_process_memory_mb() -> Dict[str, float]:
    """Read exact current and peak working-set RAM (MB) via 64-bit Windows K32GetProcessMemoryInfo."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.K32GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
        wintypes.DWORD,
    ]
    kernel32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
    proc = kernel32.GetCurrentProcess()
    counters = _PROCESS_MEMORY_COUNTERS()
    counters.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
    ok = kernel32.K32GetProcessMemoryInfo(proc, ctypes.byref(counters), counters.cb)
    if not ok:
        return {"working_set_mb": 0.0, "peak_working_set_mb": 0.0}
    return {
        "working_set_mb": round(counters.WorkingSetSize / (1024 * 1024), 2),
        "peak_working_set_mb": round(counters.PeakWorkingSetSize / (1024 * 1024), 2),
    }


def sha256_file(p: Path) -> str:
    if not p.is_file():
        return "MISSING"
    h = hashlib.sha256()
    h.update(p.read_bytes())
    return h.hexdigest()


def pump(app: QApplication, sec: float = 0.8) -> float:
    """Process Qt events and return max observed event-loop tick jitter (ms)."""
    max_tick_ms = 0.0
    end = time.perf_counter() + sec
    last = time.perf_counter()
    while time.perf_counter() < end:
        app.processEvents()
        now = time.perf_counter()
        dt_ms = (now - last) * 1000.0
        if dt_ms > max_tick_ms:
            max_tick_ms = dt_ms
        last = now
        time.sleep(0.015)
    return round(max_tick_ms, 2)


def make_disposable_fennec_repo(base_tmp: Path) -> Path:
    dst = base_tmp / "fennec_repo_disposable"
    dst.mkdir(parents=True, exist_ok=True)
    for rel in ("FENNEC.md", "control", "config", "benchmarks", "experiments"):
        src_p = REPO_ROOT / rel
        if src_p.is_dir():
            shutil.copytree(src_p, dst / rel)
        elif src_p.is_file():
            shutil.copy2(src_p, dst / rel)
    # Copy src/ so out-of-process bridge runs inside disposable repo cleanly
    shutil.copytree(REPO_ROOT / "src", dst / "src")
    (dst / "state").mkdir(exist_ok=True)
    return dst


def run_all_gui_tests() -> Dict[str, Any]:
    app = QApplication.instance() or QApplication(sys.argv)
    ensure_windows_fonts_loaded()
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)

    report: Dict[str, Any] = {"checks": {}, "performance": {}, "passed": True}

    # Record pre-test fingerprints of original Neon files so we PROVE zero mutations
    orig_neon_routes = DEFAULT_NEON_SOURCE / "routes.json"
    orig_neon_db = DEFAULT_NEON_SOURCE.parent / "work" / "neon-state" / "desktop.sqlite3"
    pre_routes_hash = sha256_file(orig_neon_routes)
    pre_db_hash = sha256_file(orig_neon_db)
    pre_db_mtime = orig_neon_db.stat().st_mtime if orig_neon_db.is_file() else 0.0

    tmp_root = Path(tempfile.mkdtemp(prefix="fennec_gui_e2e_"))
    try:
        # ------------------------------------------------------------------
        # 1. Measure Clean Startup Time, Idle RAM & UI Responsiveness
        # ------------------------------------------------------------------
        state_dir_clean = tmp_root / "clean_ui_state"
        t0 = time.perf_counter()
        win = FennecMainWindow(fennec_root=REPO_ROOT, state_dir=state_dir_clean)
        win.resize(1310, 860)
        win.show()
        startup_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        max_jitter_ms = pump(app, 2.0)
        mem_idle = get_process_memory_mb()
        report["performance"]["startup_ms"] = startup_ms
        report["performance"]["idle_ram_mb"] = mem_idle["working_set_mb"]
        report["performance"]["ui_responsiveness_max_tick_ms"] = max_jitter_ms

        # First launch lands safely on Home with Offline default
        assert win.active_screen == "Home"
        assert "OFFLINE" in win.mode_pill.text().upper()
        assert win.prefs.get("walkthrough_dismissed", False) is False
        report["checks"]["first_launch_safe_offline"] = "PASS"

        # ------------------------------------------------------------------
        # 2. Real Sanitized Run Reconciliation + History Comparison + Sealed View Check
        # ------------------------------------------------------------------
        win.navigate("History")
        pump(app, 2.0)
        hist = win.screens["History"]
        assert len(hist._runs) >= 2, "Expected real runs from repository"
        run_ids = [r["run_id"] for r in hist._runs]
        assert "retrieval_live_finalists_gpt-6.2-astra" in run_ids
        assert "evolve-b09cc7f278" in run_ids
        report["checks"]["real_sanitized_run_loaded"] = "PASS"

        # Evaluation Screen -> Sealed Human-Only View MUST NOT contain winner-selection or tuning buttons
        win.navigate("Evaluation")
        pump(app, 1.5)
        ev_scr = win.screens["Evaluation"]
        sealed_tab_idx = ev_scr.tabs.count() - 1
        sealed_widget = ev_scr.tabs.widget(sealed_tab_idx)
        sealed_buttons = [b.text().lower() for b in sealed_widget.findChildren(QPushButton)]
        forbidden_words = ("select winner", "promote", "tune", "branch", "send to optimizer", "launch")
        for btxt in sealed_buttons:
            for fw in forbidden_words:
                assert fw not in btxt, f"Sealed human-only tab has forbidden action button: {btxt}"
        report["checks"]["sealed_human_only_zero_tuning_buttons"] = "PASS"

        # ------------------------------------------------------------------
        # 3. Keyboard Shortcuts (Ctrl+1..0, F5, F1 target) & Compact/Desktop Layout Scaling
        # ------------------------------------------------------------------
        for idx, expected_key in enumerate(FENNEC_SCREEN_ORDER):
            win._shortcut_index(idx)
            app.processEvents()
            assert win.active_screen == expected_key, f"Shortcut index {idx} expected {expected_key}, got {win.active_screen}"

        # Compact 1000x660 and Full 1310x860 sizing without crashes
        win.navigate("Home")
        for w, h in ((1000, 660), (1310, 860)):
            win.resize(w, h)
            pump(app, 0.3)
            assert win.width() == w and win.height() == h
        report["checks"]["keyboard_nav_and_scaling"] = "PASS"

        # ------------------------------------------------------------------
        # 4. Disconnected Engine & Explicitly Labeled Fixture State
        # ------------------------------------------------------------------
        empty_folder = tmp_root / "not_a_fennec_repo"
        empty_folder.mkdir()
        win.set_fennec_root(empty_folder)
        pump(app, 0.8)
        assert win.adapter.project_root is None
        assert "DISCONNECTED" in win.mode_pill.text().upper() or "FIXTURE" in win.mode_pill.text().upper()
        # Reconnect back cleanly
        win.set_fennec_root(REPO_ROOT)
        pump(app, 1.2)
        assert win.adapter.is_configured()
        report["checks"]["disconnected_fixture_and_reconnect"] = "PASS"

        # ------------------------------------------------------------------
        # 5. All 10 Original Neon Modules Regression + Strict Note Isolation
        # ------------------------------------------------------------------
        win.switch_workspace("neon")
        pump(app, 0.6)
        assert win._neon_host is not None and win._neon_host.available is True
        for mod in NEON_MODULES:
            win.navigate_neon(mod)
            pump(app, 0.12)
            assert win._neon_host.current_module == mod

        # Insert a private local note inside Neon's isolated DB and verify it NEVER leaks into Fennec
        sentinel = "NEON_PRIVATE_NOTE_ISOLATION_SENTINEL_77412"
        assert win._neon_host.add_local_note("Private Note", sentinel) is True
        sim_payload = json.dumps(win.adapter.call("sim", timeout=20.0))
        eval_payload = json.dumps(win.adapter.call("evaluation", timeout=20.0))
        probe_payload = json.dumps(
            win.adapter.call(
                "retrieval_probe",
                {"dataset": "banking77", "query_text": "Private Note", "profile": "lexical_optimized", "top_k": 4},
                timeout=25.0,
            )
        )
        assert sentinel not in sim_payload
        assert sentinel not in eval_payload
        assert sentinel not in probe_payload
        report["checks"]["neon_10_modules_regression_and_isolation"] = "PASS"

        win.shutdown_clean()
        win.close()
        app.processEvents()

        # ------------------------------------------------------------------
        # 6. Full Offline Replay + Draft Branch + Close & Reopen Persistence (Disposable Repo, $0 Spend)
        # ------------------------------------------------------------------
        disp_repo = make_disposable_fennec_repo(tmp_root)
        disp_state = tmp_root / "disp_ui_state"

        win_a = FennecMainWindow(fennec_root=disp_repo, state_dir=disp_state)
        win_a.resize(1310, 860)
        win_a.show()
        pump(app, 1.5)

        # Branch a run into a safe offline draft in Builder & save it
        win_a.navigate(
            "Builder",
            load_spec={
                "track": "AgentHarness",
                "provider": "offline_replay",
                "model_id": "offline-replay-v1",
                "sim_mode": "full",
                "rounds": 1,
                "proposals": 1,
                "rollouts": 1,
                "workers": 1,
                "seed": 20261214,
            },
            note="Branched offline test",
        )
        pump(app, 1.2)
        bscr = win_a.screens["Builder"]
        spec_now = bscr.current_spec()
        assert spec_now["provider"] == "offline_replay"
        win_a.prefs.save_draft("draft-e2e-branch", "Branched Offline Replay", spec_now)

        # Run real offline replay ($0) through Fennec bridge with explicit idempotent command_id
        cmd_id = "gui-e2e-offline-cmd-001"
        launch_res = win_a.adapter.call(
            "launch",
            {"spec": spec_now, "command_id": cmd_id, "wait_for_completion": True},
            timeout=90.0,
        )
        assert launch_res.get("launched") is True, f"Offline launch failed: {launch_res}"
        assert launch_res.get("run", {}).get("status") == "completed", f"Offline run did not complete cleanly: {launch_res}"
        mem_peak = get_process_memory_mb()
        report["performance"]["peak_replay_gui_ram_mb"] = mem_peak["peak_working_set_mb"]

        # Duplicate launch with SAME command_id must be deduplicated cleanly
        dup_res = win_a.adapter.call("launch", {"spec": spec_now, "command_id": cmd_id}, timeout=20.0)
        assert dup_res.get("launched") is False and dup_res.get("duplicate_blocked") is True

        # Verify ZERO paid spend & ZERO metered reservations in disposable repo budget ledger
        mb = win_a.adapter.call("models_budgets", timeout=15.0)
        ledger = mb["api_budget_ledger"]
        assert float(ledger["used_total_usd"]) == 0.0
        assert float(ledger["settled_usd"]) == 0.0
        assert float(ledger["reserved_open_usd"]) == 0.0
        assert all(float(r.get("actual_usd", 0.0)) == 0.0 and float(r.get("reserved_usd", 0.0)) == 0.0 for r in ledger.get("recent_reservations", []))

        # Close and reopen window against same state_dir -> confirm draft & artifacts persist cleanly
        win_a.shutdown_clean()
        win_a.close()
        app.processEvents()

        win_b = FennecMainWindow(fennec_root=disp_repo, state_dir=disp_state)
        pump(app, 1.2)
        reopened_drafts = win_b.prefs.list_drafts()
        assert any(d["draft_id"] == "draft-e2e-branch" for d in reopened_drafts)
        reopened_runs = win_b.adapter.call("runs", timeout=20.0).get("runs", [])
        assert len(reopened_runs) >= 1
        win_b.shutdown_clean()
        win_b.close()
        app.processEvents()
        report["checks"]["offline_replay_branch_reopen_zero_spend"] = "PASS"

        # ------------------------------------------------------------------
        # 7. Prove Original Neon Install & User Data Remain 100% Untouched
        # ------------------------------------------------------------------
        post_routes_hash = sha256_file(orig_neon_routes)
        post_db_hash = sha256_file(orig_neon_db)
        post_db_mtime = orig_neon_db.stat().st_mtime if orig_neon_db.is_file() else 0.0
        assert post_routes_hash == pre_routes_hash, "Original Neon routes.json was modified!"
        assert post_db_hash == pre_db_hash, "Original Neon desktop.sqlite3 was modified!"
        assert post_db_mtime == pre_db_mtime, "Original Neon desktop.sqlite3 mtime changed!"
        report["checks"]["original_neon_untouched_sha256"] = "PASS"

    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

    perf_path = REPO_ROOT / "docs" / "desktop_perf_measurements.json"
    perf_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    run_all_gui_tests()
