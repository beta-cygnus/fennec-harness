"""Capture real rendered PySide6 screenshots of Fennec Desktop and produce annotated callout PNGs."""

from __future__ import annotations

import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import List, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from fennec_desktop.app import FennecMainWindow, ensure_windows_fonts_loaded
from fennec_desktop.theme import STYLE


def pump(app: QApplication, sec: float = 1.4) -> None:
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.025)


def annotate_screenshot(
    src_path: Path,
    dst_path: Path,
    banner_title: str,
    callouts: List[Tuple[int, int, int, int, str, str]],
) -> None:
    """Draw crisp numbered callout boxes and legend strip onto a real captured screenshot."""
    orig = QPixmap(str(src_path))
    w, h = orig.width(), orig.height()
    legend_h = 84
    canvas = QPixmap(w, h + legend_h)
    canvas.fill(QColor("#171717"))

    p = QPainter(canvas)
    p.setRenderHint(QPainter.Antialiasing)
    p.drawPixmap(0, 0, orig)

    # Crisp subtle accent colors matching ChatGPT / Codex dark theme
    colors = [
        QColor("#4ADE80"),
        QColor("#60A5FA"),
        QColor("#FBBF24"),
        QColor("#C084FC"),
    ]
    for idx, (rx, ry, rw, rh, num, _desc) in enumerate(callouts):
        col = colors[idx % len(colors)]
        pen = QPen(col, 3.0)
        p.setPen(pen)
        p.setBrush(QColor(col.red(), col.green(), col.blue(), 22))
        p.drawRoundedRect(QRectF(rx, ry, rw, rh), 8, 8)

        # Number pill
        cx, cy = max(14, rx - 8), max(14, ry - 8)
        p.setBrush(col)
        p.setPen(QPen(QColor("#ffffff"), 2))
        p.drawEllipse(QPointF(cx + 12, cy + 12), 13, 13)
        p.setPen(QColor("#ffffff"))
        p.setFont(QFont("Segoe UI", 10, QFont.Bold))
        p.drawText(QRectF(cx - 2, cy - 1, 28, 26), Qt.AlignCenter, num)

    # Bottom annotation legend strip
    p.setPen(QColor("#E8D9B5"))
    p.setFont(QFont("Segoe UI", 11, QFont.Bold))
    p.drawText(QRectF(18, h + 8, w - 36, 22), Qt.AlignLeft | Qt.AlignVCenter, f"ANNOTATED VIEW  •  {banner_title}")

    col_w = max(240, (w - 36) // max(1, len(callouts)))
    p.setFont(QFont("Segoe UI", 9.5, QFont.Medium))
    for idx, (_rx, _ry, _rw, _rh, num, desc) in enumerate(callouts):
        x0 = 18 + idx * col_w
        c = colors[idx % len(colors)]
        p.setBrush(c)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(x0 + 10, h + 49), 9, 9)
        p.setPen(QColor("#ffffff"))
        p.setFont(QFont("Segoe UI", 8.5, QFont.Bold))
        p.drawText(QRectF(x0 + 1, h + 40, 18, 18), Qt.AlignCenter, num)
        p.setPen(QColor("#dbe8f4"))
        p.setFont(QFont("Segoe UI", 9.5, QFont.Normal))
        p.drawText(QRectF(x0 + 25, h + 33, col_w - 32, 42), Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap, desc)

    p.end()
    canvas.save(str(dst_path), "PNG")


def main() -> int:
    out_dir = REPO_ROOT / "docs" / "screenshots"
    out_dir.mkdir(parents=True, exist_ok=True)

    app = QApplication.instance() or QApplication(sys.argv)
    ensure_windows_fonts_loaded()
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)

    tmp = Path(tempfile.mkdtemp(prefix="fennec_shots_"))
    try:
        win = FennecMainWindow(fennec_root=REPO_ROOT, state_dir=tmp)
        win.resize(1340, 860)
        win.show()
        pump(app, 2.0)

        captures = [
            ("Home", "01_home.png", 1.8),
            ("Builder", "02_builder.png", 1.6),
            ("Pipeline", "03_pipeline.png", 1.6),
            ("History", "04_history_compare.png", 2.0),
            ("SIM", "05_sim_explorer.png", 1.6),
            ("Retrieval", "06_retrieval_lab.png", 2.0),
            ("Evaluation", "07_evaluation_sealed.png", 1.6),
            ("Models", "08_models_budgets.png", 1.6),
            ("Automation", "09_automation_controls.png", 1.6),
            ("Help", "10_help.png", 1.0),
        ]

        for screen_key, fname, wait_s in captures:
            if screen_key in ("SIM", "Evaluation", "Models", "Automation"):
                win._set_sidebar_mode("lab")
            elif screen_key in ("Home", "Builder", "Pipeline", "History"):
                win._set_sidebar_mode("fennec")
            win.navigate(screen_key)
            pump(app, wait_s)
            if screen_key == "Home":
                hscr = win.screens["Home"]
                if hasattr(hscr, "_composer_input") and hasattr(hscr, "_on_composer_send"):
                    hscr._composer_input.setText("/status")
                    hscr._on_composer_send()
                    pump(app, 2.0)
            elif screen_key == "Retrieval":
                scr = win.screens["Retrieval"]
                if hasattr(scr, "_run_probe"):
                    scr._run_probe()
                    pump(app, 2.5)
            elif screen_key == "History":
                scr = win.screens["History"]
                if hasattr(scr, "_run_compare"):
                    scr._run_compare()
                    pump(app, 1.5)
            win.grab().save(str(out_dir / fname), "PNG")
            print(f"Captured {fname}")

        # Capture Local tools (Neon) workspace
        win.switch_workspace("neon")
        pump(app, 0.8)
        win.navigate_neon("Overview")
        pump(app, 0.6)
        win.grab().save(str(out_dir / "11_neon_local_tools.png"), "PNG")
        print("Captured 11_neon_local_tools.png")

        # Capture compact desktop layout (1000x660) back on Fennec Home
        win.switch_workspace("fennec")
        win.navigate("Home")
        win.resize(1000, 660)
        pump(app, 1.5)
        win.grab().save(str(out_dir / "12_compact_layout_1000x660.png"), "PNG")
        print("Captured 12_compact_layout_1000x660.png")

        win.shutdown_clean()
        win.close()
        app.processEvents()

        # Produce crisp annotated screenshots for key workflows
        annotate_screenshot(
            out_dir / "01_home.png",
            out_dir / "01_home_annotated.png",
            "Screen 1: 1-for-1 ChatGPT / Codex Obsidian UI — Thread, Floating Context & $0 Composer",
            [
                (8, 8, 222, 42, "1", "Top-left Fennec ▾ dropdown: Fennec | Harness Lab (SIM/Models/Safety) | Local Tools + Ctrl+K Search"),
                (252, 54, 780, 660, "2", "Matte #212121 thread: </> Loop Card, clean benchmark table, Worked › trace & user bubbles"),
                (1080, 54, 248, 410, "3", "Floating Outputs / Subagents / Sources context card (toggleable right split tiles too)"),
                (280, 748, 760, 96, "4", "Two-row Codex composer (+ quick actions, Safe Offline HITL, gpt-6.2-sol · $24.29, white ↑)"),
            ],
        )
        annotate_screenshot(
            out_dir / "02_builder.png",
            out_dir / "02_builder_annotated.png",
            "Screen 2: Experiment Builder (Offline Default + Live Spend Confirmation Gate)",
            [
                (244, 132, 600, 380, "1", "Validated controls: Track, dataset, CRSI arm, seed, rounds, retrieval profile"),
                (854, 132, 420, 380, "2", "Exact validated config preview, parent diff, estimated calls & max reserved USD"),
                (244, 526, 1030, 130, "3", "Offline-by-default launch, Save Draft / Named Preset, atomic idempotent command ID"),
            ],
        )
        annotate_screenshot(
            out_dir / "04_history_compare.png",
            out_dir / "04_history_compare_annotated.png",
            "Screen 4: Run History & Parent/Child Comparison",
            [
                (244, 128, 1030, 74, "1", "Filter bar by run ID, track, model, dataset, outcome & config hash"),
                (244, 212, 1030, 286, "2", "Interactive score chart reconciling real measured vs simulated runs (click bar to inspect)"),
                (244, 514, 1030, 260, "3", "Immutable Run Archive table with origin, delta, sample n, cost & side-by-side compare below"),
            ],
        )
        annotate_screenshot(
            out_dir / "06_retrieval_lab.png",
            out_dir / "06_retrieval_lab_annotated.png",
            "Screen 6: Retrieval Lab (Word BM25 + Char 4/5-Gram + Local CPU ONNX Dense)",
            [
                (244, 152, 1030, 250, "1", "Installed lexical + local ONNX channels, champion state, rollback & disk footprint"),
                (244, 416, 1030, 240, "2", "Live $0 authorized train_memory query probe with simulated fallback test toggle"),
                (244, 668, 1030, 168, "3", "Per-channel scores, ranks, fused score & prompt-safe output (zero diagnostic leak)"),
            ],
        )
        annotate_screenshot(
            out_dir / "07_evaluation_sealed.png",
            out_dir / "07_evaluation_sealed_annotated.png",
            "Screen 7: Evaluation & Distinct Human-Only Sealed Scorecards",
            [
                (244, 126, 1030, 240, "1", "4-arm CRSI & retrieval benchmark comparison under matched budgets"),
                (244, 378, 1030, 340, "2", "Distinct purple Human-Only Sealed Scorecards view — zero winner-select or tuning buttons"),
            ],
        )
        annotate_screenshot(
            out_dir / "09_automation_controls.png",
            out_dir / "09_automation_controls_annotated.png",
            "Screen 9: Automation & Evolution-Proof Operator Controls (Locked in control/)",
            [
                (244, 146, 1030, 284, "1", "Evolution-proof toggles (Persistent, Observer, Dry-Run, HITL, Low-Mem, Locked Redaction)"),
                (244, 434, 1030, 96, "2", "Circuit breaker threshold, hourly spend velocity cap, RAM watchdog & Emergency Kill Switch"),
                (244, 544, 1030, 280, "3", "Single-owner scheduler (OFF by default), durable recovery checkpoint & job queue"),
            ],
        )
        annotate_screenshot(
            out_dir / "11_neon_local_tools.png",
            out_dir / "11_neon_local_tools_annotated.png",
            "Local Tools Workspace: All 10 Original Neon Modules Side-by-Side (Isolated)",
            [
                (10, 64, 202, 540, "1", "All 10 original Neon modules preserved cleanly in the unified sidebar"),
                (224, 52, 1084, 48, "2", "Isolation banner: side-by-side state DB; original neon-state untouched; no auto-leak to SIM"),
                (234, 110, 1060, 680, "3", "Authentic Neon Overview, Router, Providers, Headroom Benchmarks & Local Memory"),
            ],
        )
        print("All annotated screenshots generated successfully.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
