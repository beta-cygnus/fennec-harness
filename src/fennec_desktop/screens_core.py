"""Core Fennec workspace screens (1-4):
1. Home & Connection
2. Experiment Builder
3. Live Pipeline
4. Run History & Comparison
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from fennec_desktop.theme import (
    AMBER,
    AgentMessageBubble,
    COBALT,
    CRIMSON,
    ExpandableSection,
    GREEN,
    INK,
    MUTE,
    MeshBanner,
    PipelineFlowCanvas,
    SafeComboBox,
    SafeDoubleSpinBox,
    SafeSpinBox,
    SimpleBarChart,
    StepDisclosure,
    TEAL,
    UserActionBubble,
    add_items,
    avatar_badge,
    badge,
    btn,
    card,
    heading,
    hint,
    hr,
    hrow,
    labeled_field,
    make_label,
    make_layout,
    origin_badge,
    short_text,
    vcol,
    wrap_frame,
)


def _open_local_path(path_str: str) -> None:
    if path_str and Path(path_str).exists():
        QDesktopServices.openUrl(QUrl.fromLocalFile(path_str))


# =============================================================================
# 1. Home & Agent Thread Stream (CardBOT / Claude / Codex Desktop Style)
# =============================================================================

AGENT_PROFILES: Dict[str, Dict[str, str]] = {
    "lead": {
        "letter": "L",
        "bg": "#CBE0F5",
        "fg": "#27496D",
        "name": "lead",
        "role_tag": "optimizer · gpt-6.2-sol",
        "meta": "gemini-4-neon (host) · optimizer: gpt-6.2-sol · track-a + agent",
        "placeholder": "Message lead (/status, /budget, /replay, /sim, or any retrieval query — $0 offline)…",
    },
    "astra": {
        "letter": "A",
        "bg": "#CDE6D6",
        "fg": "#215739",
        "name": "astra-policy",
        "role_tag": "frozen · gpt-6.2-astra",
        "meta": "TextClsHarness · frozen solver: gpt-6.2-astra · champion: hybrid_word_dense_minmax",
        "placeholder": "Probe Track A retrieval on banking77 (e.g. 'I see a withdrawal I did not make') — $0 local…",
    },
    "mini": {
        "letter": "M",
        "bg": "#DDD5F0",
        "fg": "#47346E",
        "name": "mini-agent",
        "role_tag": "frozen · gpt-5.4-mini",
        "meta": "AgentHarness · multi-step tool solver · latest verified: 100.0% (32/32)",
        "placeholder": "Run /replay ($0 offline) or /status to check AgentHarness runs…",
    },
    "retrieval": {
        "letter": "R",
        "bg": "#F2DFC2",
        "fg": "#7C4C10",
        "name": "retrieval-lab",
        "role_tag": "local onnx · bge-small",
        "meta": "word BM25F + char 4/5-gram + local CPU ONNX bge-small-en-v1.5 (zero remote embed)",
        "placeholder": "Type any unlabeled query to run a live $0 local hybrid retrieval probe…",
    },
}


class HomeScreen(QWidget):
    """Calm, thread-first Fennec agent stream with collapsible run traces & live $0 command composer."""

    def __init__(self, app_ctx: Any) -> None:
        super().__init__()
        self.ctx = app_ctx
        self._health: Dict[str, Any] = {}
        self._recent_runs: List[Dict[str, Any]] = []
        self._agent_key: str = "lead"
        self._session_messages: List[Dict[str, Any]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- Centered Agent Header Strip (like CardBOT `[L] lead / ● idle · ...`) ----
        self._header_wrap = QFrame()
        self._header_wrap.setStyleSheet("QFrame{background:#F6F3EC;border-bottom:1px solid #EAE4D8;}")
        hl = make_layout(True, 0, (20, 10, 20, 10))
        self._agent_header_row = hrow(1)
        self._agent_av = avatar_badge("L", "#CBE0F5", "#27496D", 32)
        self._agent_title_lbl = make_label("lead", 15, INK, 700)
        self._agent_meta_lbl = make_label("● connecting…", 12, MUTE, 400, mono=True)
        self._agent_header_row.addWidget(self._agent_av)
        self._agent_header_row.addSpacing(4)
        self._agent_header_row.addLayout(vcol(self._agent_title_lbl, self._agent_meta_lbl, gap=1))
        self._agent_header_row.addStretch(1)
        hl.addLayout(self._agent_header_row)
        self._header_wrap.setLayout(hl)
        root.addWidget(self._header_wrap)

        # ---- Main Scrollable Editorial Thread Canvas ----
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        root.addWidget(self._scroll, 1)

        # ---- Persistent Bottom Pill Composer (`— Message lead   [↑]`) ----
        comp_outer = QFrame()
        comp_outer.setStyleSheet("QFrame{background:#F6F3EC;border-top:1px solid #EAE4D8;}")
        cl = make_layout(True, 5, (24, 10, 24, 12))

        comp_row_wrap = hrow(1)
        composer_frame = QFrame()
        composer_frame.setObjectName("composer")
        composer_frame.setMaximumWidth(820)
        composer_frame.setMinimumWidth(460)
        cf_ly = hrow(gap=8)
        cf_ly.setContentsMargins(12, 6, 8, 6)

        self._comp_mode_chip = make_label("$0 local", 11, "#246645", 650, mono=True)
        self._comp_mode_chip.setStyleSheet(
            "background:#E4F2EA;color:#246645;border:1px solid #C3E2CF;border-radius:10px;padding:2px 8px;font-family:'Cascadia Mono','Consolas',monospace;font-size:11px;font-weight:650;"
        )
        self._composer_input = QLineEdit()
        self._composer_input.setObjectName("composerinput")
        self._composer_input.setPlaceholderText(AGENT_PROFILES["lead"]["placeholder"])
        self._composer_input.returnPressed.connect(self._on_composer_send)

        self._send_btn = btn("", self._on_composer_send, "sendbtn", "Send")
        self._send_btn.setToolTip("Run safe $0 local command or retrieval probe (Enter)")

        cf_ly.addWidget(self._comp_mode_chip)
        cf_ly.addWidget(self._composer_input, 1)
        cf_ly.addWidget(self._send_btn)
        composer_frame.setLayout(cf_ly)
        comp_row_wrap.addWidget(composer_frame, 10)
        comp_row_wrap.addStretch(1)
        cl.addLayout(comp_row_wrap)

        hint_row = hrow(
            1,
            make_label(
                "$0 local commands:  /status  ·  /budget  ·  /replay  ·  /probe <text>  ·  /sim  ·  /compare",
                11,
                MUTE,
                400,
                mono=True,
            ),
            1,
        )
        cl.addLayout(hint_row)
        comp_outer.setLayout(cl)
        root.addWidget(comp_outer)

        self.render_loading()

    def set_agent_focus(self, agent_key: str) -> None:
        if agent_key not in AGENT_PROFILES:
            agent_key = "lead"
        self._agent_key = agent_key
        prof = AGENT_PROFILES[agent_key]
        self._agent_av.setText(prof["letter"])
        self._agent_av.setStyleSheet(
            f"background:{prof['bg']};color:{prof['fg']};border-radius:16px;font-size:14px;font-weight:700;border:none;"
        )
        self._agent_title_lbl.setText(prof["name"])
        self._composer_input.setPlaceholderText(prof["placeholder"])
        if self._health:
            self._render_data({"health": self._health, "runs": self._recent_runs})

    def render_loading(self) -> None:
        page = QWidget()
        page.setObjectName("page")
        outer = hrow(1)
        col = QWidget()
        col.setMaximumWidth(820)
        ly = make_layout(True, 14, (20, 22, 20, 24))
        ly.addWidget(
            AgentMessageBubble(
                avatar_letter="L",
                title="Connecting to Fennec Harness…",
                body_paragraphs=["Reading trusted repository state, SQLite WAL ledger, control hashes, and recent runs off the GUI thread."],
                footer_meta="offline read-only · $0.00",
            )
        )
        ly.addStretch(1)
        col.setLayout(ly)
        outer.addWidget(col, 10)
        outer.addStretch(1)
        page.setLayout(outer)
        self._scroll.setWidget(page)

    def refresh(self) -> None:
        gen = getattr(self.ctx, "root_generation", 0)

        def _fetch() -> Dict[str, Any]:
            h = self.ctx.adapter.call("health", timeout=25.0)
            r = self.ctx.adapter.call("runs", {"limit": 8}, timeout=25.0)
            return {"health": h, "runs": r.get("runs", []) if isinstance(r, dict) else []}

        def _accept(bundle: Dict[str, Any]) -> None:
            if getattr(self.ctx, "root_generation", 0) != gen:
                return
            self._render_data(bundle)

        self.ctx.runner.submit(
            _fetch,
            _accept,
            lambda err: _accept({"health": {"connected": False, "error": err}, "runs": []}),
        )

    def _render_data(self, bundle: Dict[str, Any]) -> None:
        data = (bundle.get("health") if isinstance(bundle, dict) and "health" in bundle else bundle) or {}
        runs = bundle.get("runs", self._recent_runs) if isinstance(bundle, dict) else self._recent_runs
        self._health = data
        self._recent_runs = list(runs or [])

        connected = bool(data.get("connected", False))
        hero_s = data.get("hero_summary", {})
        budget = data.get("budget", {})
        op = data.get("operator_policy", {})
        ctrls = op.get("controls", {})
        cb = op.get("circuit_breaker", {})

        used = float(budget.get("used_total_usd", 0.0))
        rem = float(budget.get("remaining_day_usd", 25.0))
        cap = float(budget.get("daily_cap_usd", 25.0))
        workers = int(data.get("active_workers", 0))
        p_on = bool(ctrls.get("persistent_mode", False))
        ro_on = bool(ctrls.get("read_only_observer_mode", False))

        # Update centered agent identity bar
        prof = AGENT_PROFILES.get(self._agent_key, AGENT_PROFILES["lead"])
        state_word = "disconnected" if not connected else ("halted" if cb.get("state") == "OPEN" else ("working" if workers > 0 else "idle"))
        dot_color = CRIMSON if state_word in ("disconnected", "halted") else (AMBER if state_word == "working" else TEAL)
        self._agent_meta_lbl.setText(f"● {state_word} · {prof['meta']} · ${rem:.2f} / ${cap:.0f} left")
        self._agent_meta_lbl.setStyleSheet(
            f"font-family:'Cascadia Mono','Consolas',monospace;color:{MUTE};font-size:11.5px;background:transparent;border:0;"
        )

        # Build centered editorial thread column (max-width 820px)
        page = QWidget()
        page.setObjectName("page")
        center_row = hrow(1)
        col_w = QWidget()
        col_w.setMaximumWidth(820)
        ly = make_layout(True, 12, (16, 14, 16, 20))

        # Thread Controls Strip (`[ Main ▾ ]` on left, `[ + New experiment ]` + `[ Replay offline ($0) ]` on right)
        thread_combo = SafeComboBox()
        thread_combo.addItem("Main · All Harness Activity", "lead")
        thread_combo.addItem("Astra · Track A Retrieval & Policy", "astra")
        thread_combo.addItem("Mini · AgentHarness Tool Runs", "mini")
        thread_combo.addItem("Retrieval · Local ONNX & BM25F", "retrieval")
        idx_c = thread_combo.findData(self._agent_key)
        if idx_c >= 0:
            thread_combo.setCurrentIndex(idx_c)
        thread_combo.currentIndexChanged.connect(lambda _i, c=thread_combo: self.set_agent_focus(str(c.currentData() or "lead")))

        ly.addLayout(
            hrow(
                thread_combo,
                badge("PERSISTENT" if p_on else "OFFLINE SAFE $0", "blue" if p_on else "good"),
                1,
                btn("Replay offline ($0)", self._quick_offline_replay, "pill", "Play"),
                btn("+ New experiment", lambda: self.ctx.navigate("Builder"), "primary"),
                gap=8,
            )
        )

        # Safe First-Launch Offline Walkthrough Banner (quiet parchment green strip)
        if not self.ctx.prefs.get("walkthrough_dismissed", False):
            ly.addWidget(
                card(
                    hrow(
                        badge("SAFE OFFLINE WALKTHROUGH", "good"),
                        make_label("First launch lands safely in $0 offline mode.", 13, INK, 650, wrap=True),
                        1,
                        btn("Guided tour (F1)", self.ctx.open_tutorial, "link"),
                        btn("Dismiss", self._dismiss_walkthrough, "link"),
                    ),
                    hint(
                        "Inspect real runs below, click 'Compare diff' on any run, or type /probe <query> or /replay in the composer below ($0 spend). Live metered API calls are always gated."
                    ),
                    pad=13,
                    gap=5,
                    style_name="offlinebanner",
                )
            )

        # Explicit Disconnected Warning Card if repo missing
        if not connected:
            err = data.get("error") or ("Missing files: " + ", ".join(data.get("missing_required_files", [])))
            ly.addWidget(
                card(
                    hrow(
                        badge("DISCONNECTED", "bad"),
                        badge("FIXTURE PREVIEW", "purple"),
                        make_label("No valid Fennec harness checkout connected", 13.5, CRIMSON, 700, wrap=True),
                        1,
                        btn("Select Fennec Root…", self._pick_root, "primary", "Folder"),
                    ),
                    hint(f"Details: {err}. Select your Fennec checkout folder to enable live reads & $0 offline replay."),
                    pad=13,
                    gap=5,
                    style_name="dangerbanner",
                )
            )

        # ---- Real Historical Runs Rendered as Quiet Collapsible Steps + Warm Agent Bubbles ----
        filtered_runs = self._runs_for_agent(self._recent_runs, self._agent_key)
        for run in reversed(filtered_runs[:3]):
            rid = str(run.get("run_id", "unknown"))
            track = str(run.get("track", "Harness"))
            model = str(run.get("model_id", "unknown"))
            score = run.get("primary_score_pct")
            delta = run.get("delta_vs_parent_pts")
            cost = float(run.get("cost_usd", 0.0))
            wall = run.get("wall_seconds")
            n_samp = run.get("sample_count")
            origin = str(run.get("data_origin", "measured_offline"))
            ts_short = str(run.get("timestamp_utc", ""))[:16].replace("T", " ")

            score_txt = f"{score:.2f}%" if isinstance(score, (int, float)) else "n/a"
            delta_txt = f" ({delta:+.2f} pts vs parent)" if isinstance(delta, (int, float)) else ""
            wall_txt = f"{float(wall):.1f}s" if isinstance(wall, (int, float)) and float(wall) > 0 else "recorded"

            step_summary = f"Worked {wall_txt} · {track} · n={n_samp or '?'} · {score_txt}{delta_txt}"
            step_detail = (
                f"run_id:       {rid}\n"
                f"track/model:  {track}  /  {model}\n"
                f"dataset:      {run.get('dataset', '—')}\n"
                f"config_hash:  {str(run.get('config_hash', '—'))[:18]}   parent: {str(run.get('parent_hash', '—'))[:14]}\n"
                f"cost_usd:     ${cost:.4f}   origin: {origin}\n"
                f"artifact:     {run.get('artifact_path', '—')}"
            )
            ly.addWidget(StepDisclosure(step_summary, step_detail, expanded=False))

            av_key = "astra" if track == "TextClsHarness" else "mini"
            av_p = AGENT_PROFILES[av_key]
            bullets = [
                f"Verified score: {score_txt}{delta_txt} across n={n_samp or '?'} tasks on {run.get('dataset', 'benchmark')}.",
                f"Outcome: {run.get('outcome', 'completed')}  ·  Spend: ${cost:.4f}  ·  Immutable artifact archived on disk.",
            ]
            footer = f"{ts_short}  ·  {wall_txt}  ·  ${cost:.4f}  ·  {model}  ·  {origin}"
            ly.addWidget(
                AgentMessageBubble(
                    avatar_letter=av_p["letter"],
                    avatar_bg=av_p["bg"],
                    avatar_fg=av_p["fg"],
                    title=f"Completed run · {short_text(rid, 46)}",
                    bullets=bullets,
                    footer_meta=footer,
                    origin=origin,
                    action_buttons=[
                        btn("Inspect & Compare", lambda r_id=rid: self.ctx.navigate("History", focus_run_id=r_id), "pill"),
                        btn(
                            "Open artifact",
                            lambda p_str=str(run.get("artifact_path", "")): _open_local_path(p_str),
                            "link",
                        ),
                    ],
                )
            )

        # ---- Quiet Centered `Today` Divider (like CardBOT screenshot) ----
        div_row = hrow(hr(), make_label("Today", 11.5, MUTE, 600), hr(), gap=12)
        div_row.setStretch(0, 1)
        div_row.setStretch(2, 1)
        ly.addLayout(div_row)

        # ---- Current Live Harness Status Bubble (always accurate to real bridge state) ----
        latest_id = hero_s.get("latest_run_id") or "No completed run yet"
        latest_sc = hero_s.get("last_score_pct")
        latest_sc_str = f"{latest_sc:.2f}%" if isinstance(latest_sc, (int, float)) else "—"
        status_bullets = [
            f"Engine: {'Connected · SQLite WAL v' + str(data.get('db_schema_version', '?')) if connected else 'Disconnected (Fixture Mode)'}  ·  Control SHA-256: {'Verified' if (data.get('control_integrity') or {}).get('ok') else 'Check'}",
            f"Budget (UTC): ${used:.4f} spent / ${cap:.2f} daily cap (${rem:.4f} remaining · per-run cap ${budget.get('per_run_cap_usd', 2.5):.2f} · {budget.get('day_calls', 0)} calls)",
            f"Workers & Safety: {workers} active / {data.get('queued_jobs', 0)} queued · Circuit Breaker {cb.get('state', 'CLOSED')} · Persistent Mode {'ON (survives close)' if p_on else 'OFF (stops on close)'}" + (" · OBSERVER LOCK" if ro_on else ""),
            f"Latest verified result: {latest_id} ({latest_sc_str})  ·  Next: {short_text(hero_s.get('next_action', 'Ready for offline replay or inspection'), 82)}",
        ]
        ly.addWidget(
            AgentMessageBubble(
                avatar_letter=prof["letter"],
                avatar_bg=prof["bg"],
                avatar_fg=prof["fg"],
                title=f"Quick status — {prof['name']} is {state_word}.",
                body_paragraphs=["Everything on disk is verified and isolated. Pick an action below or message me in the composer (all composer commands run locally at $0)."],
                bullets=status_bullets,
                footer_meta=f"bridge v{data.get('bridge_version', '?')}  ·  config {str(data.get('config_hash', '—'))[:12]}  ·  closing UI: {'workers continue' if p_on else 'prompts if active'}",
                origin=hero_s.get("data_origin", "measured_live" if connected else "fixture"),
                action_buttons=[
                    btn("Open latest run", self._open_latest_run, "pill", "History"),
                    btn("Retrieval Lab", lambda: self.ctx.navigate("Retrieval"), "pill", "Retrieval"),
                    btn("Operator Controls", lambda: self.ctx.navigate("Automation"), "pill", "Shield"),
                ],
            )
        )

        # ---- Interactive Session Messages Added Via Composer ----
        for msg in self._session_messages[-12:]:
            if msg["role"] == "user":
                ly.addWidget(UserActionBubble(msg["text"], msg.get("ts", ""), msg.get("status", "replied")))
            else:
                if msg.get("step_summary"):
                    ly.addWidget(StepDisclosure(msg["step_summary"], msg.get("step_detail", ""), expanded=False))
                ly.addWidget(
                    AgentMessageBubble(
                        avatar_letter=msg.get("letter", prof["letter"]),
                        avatar_bg=msg.get("bg", prof["bg"]),
                        avatar_fg=msg.get("fg", prof["fg"]),
                        title=msg.get("title", ""),
                        body_paragraphs=msg.get("paragraphs", ()),
                        bullets=msg.get("bullets", ()),
                        footer_meta=msg.get("footer", ""),
                        origin=msg.get("origin"),
                    )
                )

        # ---- Collapsible Technical Diagnostics (collapsed by default for calm minimal canvas) ----
        tech = ExpandableSection("Technical Diagnostics, Interpreter, Providers & Artifact Paths", expanded=not connected)
        root_row = hrow(
            make_label("Trusted Fennec Root:", 12.5, MUTE, 650),
            make_label(str(data.get("project_root", "")), 12.5, INK, 500, wrap=True, mono=True),
            1,
            btn("Select Root…", self._pick_root, "pill", "Folder"),
            btn("Recheck", self.refresh, "pill", "Refresh"),
        )
        tech.body_layout.addLayout(root_row)
        tech.body_layout.addWidget(hr())
        tech.body_layout.addWidget(
            hint(
                f"Bridge v{data.get('bridge_version', '?')}  ·  Harness Python: {data.get('interpreter', '—')} (Python {data.get('python_version', '—')})  ·  "
                f"Lease: {(data.get('lease') or {}).get('owner_id', 'none')}"
            )
        )
        prov_map = data.get("provider_readiness", {})
        if prov_map:
            tech.body_layout.addWidget(make_label("Provider Readiness (secret values are never read or displayed):", 12.5, INK, 650))
            for pk, pv in prov_map.items():
                r_p = hrow(
                    make_label(pk, 12.5, INK, 600, mono=True),
                    badge("READY" if pv.get("ready") else "UNAVAILABLE", "good" if pv.get("ready") else "gray"),
                    badge("METERED" if pv.get("metered") else "FREE / LOCAL", "gold" if pv.get("metered") else "blue"),
                    hint(pv.get("note", "")),
                )
                r_p.setStretch(3, 1)
                tech.body_layout.addLayout(r_p)
        art_paths = data.get("artifact_paths", {})
        if art_paths:
            tech.body_layout.addWidget(hr())
            for ak, ap in art_paths.items():
                tech.body_layout.addLayout(
                    hrow(
                        make_label(ak, 12, MUTE, 600, mono=True),
                        make_label(ap, 12, INK, 400, mono=True),
                        1,
                        btn("Open", lambda p=ap: _open_local_path(p), "link"),
                    )
                )
        ly.addWidget(tech)

        ly.addStretch(1)
        col_w.setLayout(ly)
        center_row.addWidget(col_w, 10)
        center_row.addStretch(1)
        page.setLayout(center_row)
        self._scroll.setWidget(page)

        # Scroll down cleanly when new session messages were appended
        if self._session_messages:
            QTimer.singleShot(30, lambda: self._scroll.verticalScrollBar().setValue(self._scroll.verticalScrollBar().maximum()))

        self.ctx.on_health_updated(data)

    @staticmethod
    def _runs_for_agent(runs: List[Dict[str, Any]], agent_key: str) -> List[Dict[str, Any]]:
        if agent_key == "astra":
            sub = [r for r in runs if r.get("track") == "TextClsHarness"]
            return sub or runs
        if agent_key == "mini":
            sub = [r for r in runs if r.get("track") == "AgentHarness"]
            return sub or runs
        if agent_key == "retrieval":
            sub = [r for r in runs if "retrieval" in str(r.get("run_id", "")).lower() or "lexical" in str(r.get("run_id", "")).lower() or "phase2" in str(r.get("run_id", "")).lower()]
            return sub or runs
        return runs

    def _on_composer_send(self) -> None:
        raw = self._composer_input.text().strip()
        if not raw:
            return
        self._composer_input.clear()
        ts = time.strftime("%H:%M")
        self._session_messages.append({"role": "user", "text": raw, "ts": ts, "status": "running…"})
        self._render_data({"health": self._health, "runs": self._recent_runs})
        self._send_btn.setEnabled(False)

        low = raw.lower()
        t0 = time.perf_counter()

        def _finish_reply(reply_msg: Dict[str, Any]) -> None:
            self._send_btn.setEnabled(True)
            if self._session_messages and self._session_messages[-1]["role"] == "user":
                self._session_messages[-1]["status"] = "replied"
            self._session_messages.append({"role": "agent", **reply_msg})
            self._render_data({"health": self._health, "runs": self._recent_runs})

        if low in ("/compare", "compare"):
            _finish_reply({"title": "Opening Run History & Side-by-Side Comparison", "paragraphs": ["Switched to Runs & Diffs so you can inspect parent/child JSON patches and confounder warnings."], "footer": f"{ts} · $0.00 · local ui"})
            self.ctx.navigate("History")
            return

        if low in ("/help", "help", "?"):
            _finish_reply(
                {
                    "title": "Available $0 Local Thread Commands",
                    "bullets": [
                        "/status (or 'hi') — live health, active workers, Persistent Mode, and remaining UTC budget.",
                        "/budget — exact SQLite API ledger, per-run caps, and verified role bindings.",
                        "/replay — launches a safe $0 offline AgentHarness replay immediately.",
                        "/probe <text> (or any plain question) — runs a live $0 local ONNX + BM25F retrieval probe on banking77.",
                        "/sim — summarizes optimizer-only SIM root causes and separate rejected Proposal Audit Log.",
                        "/compare — jumps to side-by-side parent/child comparison.",
                    ],
                    "footer": f"{ts} · $0.00 · zero network",
                }
            )
            return

        if low in ("/replay", "replay"):
            self._send_btn.setEnabled(True)
            if self._session_messages and self._session_messages[-1]["role"] == "user":
                self._session_messages[-1]["status"] = "dispatched"
            self._quick_offline_replay()
            return

        if low in ("/status", "status", "hi", "hello", "hey"):
            def _run_status() -> Dict[str, Any]:
                return self.ctx.adapter.call("health", timeout=20.0)

            def _done_status(h: Dict[str, Any]) -> None:
                dt = time.perf_counter() - t0
                b = h.get("budget", {})
                hs = h.get("hero_summary", {})
                op = (h.get("operator_policy") or {}).get("controls", {})
                _finish_reply(
                    {
                        "step_summary": f"Checked engine health in {dt:.2f}s · 1 read-only SQLite call",
                        "step_detail": f"root: {h.get('project_root')}\nconfig_hash: {h.get('config_hash')}\ncontrol_integrity: {(h.get('control_integrity') or {}).get('ok')}",
                        "title": "Quick status check",
                        "body_paragraphs": [],
                        "paragraphs": [f"Harness is {'connected and ready' if h.get('connected') else 'disconnected (fixture mode)'}."],
                        "bullets": [
                            f"Latest verified run: {hs.get('latest_run_id', 'none')} ({hs.get('last_score_pct', '—')}%).",
                            f"UTC spend: ${float(b.get('used_total_usd', 0.0)):.4f} / ${float(b.get('daily_cap_usd', 25.0)):.2f} (${float(b.get('remaining_day_usd', 0.0)):.4f} remaining).",
                            f"Persistent Mode: {'ON' if op.get('persistent_mode') else 'OFF'} · Observer Lock: {'ON' if op.get('read_only_observer_mode') else 'OFF'} · Active workers: {h.get('active_workers', 0)}.",
                        ],
                        "footer": f"{ts} · {dt:.2f}s · $0.00 · read-only bridge",
                        "origin": "measured_offline",
                    }
                )

            self.ctx.runner.submit(_run_status, _done_status, lambda e: _finish_reply({"title": "Status error", "paragraphs": [e], "footer": f"{ts} · error"}))
            return

        if low in ("/budget", "budget"):
            def _done_budget(mb: Dict[str, Any]) -> None:
                dt = time.perf_counter() - t0
                led = mb.get("api_budget_ledger", {})
                roles = mb.get("roles", {})
                role_lines = [f"{rn}: requested={rv.get('requested_model_id')} · verified={rv.get('verified_model_id')} ({rv.get('verification_status')})" for rn, rv in roles.items()]
                _finish_reply(
                    {
                        "step_summary": f"Audited SQLite budget ledger in {dt:.2f}s · read-only",
                        "step_detail": json.dumps(led, indent=2)[:700],
                        "title": f"Budget Ledger · ${float(led.get('remaining_day_usd', 0.0)):.4f} remaining today",
                        "bullets": [
                            f"Settled: ${float(led.get('settled_usd', 0.0)):.4f}  ·  Open reserved: ${float(led.get('reserved_open_usd', 0.0)):.4f}  ·  Caps: ${float(led.get('per_run_cap_usd', 2.5)):.2f}/run, ${float(led.get('daily_cap_usd', 25.0)):.2f}/day.",
                            *role_lines[:5],
                        ],
                        "footer": f"{ts} · {dt:.2f}s · $0.00 · authoritative ledger",
                    }
                )

            self.ctx.runner.submit(
                lambda: self.ctx.adapter.call("models_budgets", timeout=20.0),
                _done_budget,
                lambda e: _finish_reply({"title": "Budget read error", "paragraphs": [e], "footer": f"{ts} · error"}),
            )
            return

        if low in ("/sim", "sim"):
            def _done_sim(s: Dict[str, Any]) -> None:
                dt = time.perf_counter() - t0
                probs = s.get("problems", [])
                aud = s.get("proposal_audit_log", [])
                _finish_reply(
                    {
                        "step_summary": f"Scanned isolated SIM archive in {dt:.2f}s",
                        "step_detail": "Solver prompts, TaskMemory, and Neon local notes remain strictly isolated from SIM.",
                        "title": f"SIM Archive · {len(probs)} root-cause problems · {len(aud)} audited rejected/screened proposals",
                        "bullets": [
                            f"{p.get('problem_id', 'problem')}: {short_text(p.get('diagnosis', ''), 95)} ({len(p.get('attempts', []))} attempts)"
                            for p in probs[:4]
                        ] or ["No SIM root-cause entries recorded yet."],
                        "footer": f"{ts} · {dt:.2f}s · $0.00 · optimizer-only view",
                    }
                )

            self.ctx.runner.submit(
                lambda: self.ctx.adapter.call("sim", timeout=20.0),
                _done_sim,
                lambda e: _finish_reply({"title": "SIM read error", "paragraphs": [e], "footer": f"{ts} · error"}),
            )
            return

        # Default or `/probe <query>`: Run genuine $0 local hybrid ONNX + BM25F retrieval probe!
        query_text = raw[6:].strip() if low.startswith("/probe") else raw
        if not query_text:
            query_text = "I think I see a withdraw I did not make."

        def _run_probe() -> Dict[str, Any]:
            return self.ctx.adapter.call(
                "retrieval_probe",
                {"dataset": "banking77", "query_text": query_text, "profile_name": "hybrid_word_dense", "top_k": 4},
                timeout=30.0,
            )

        def _done_probe(res: Dict[str, Any]) -> None:
            dt = time.perf_counter() - t0
            if not res.get("ok"):
                _finish_reply({"title": "Local retrieval probe unavailable", "paragraphs": [str(res.get("error", "Disconnected"))], "footer": f"{ts} · {dt:.2f}s"})
                return
            cands = res.get("candidates", [])[:4]
            bullets = [
                f"#{c.get('rank')}  {c.get('stable_id')}  (fused {c.get('fused_score'):.4f} · channels: {c.get('channel_scores')})"
                for c in cands
            ]
            fb_note = f"FALLBACK DEGRADED -> {res.get('fallback_profile')} ({res.get('fallback_reason')})" if res.get("degraded_fallback") else "Healthy hybrid (word BM25F + local CPU ONNX bge-small-en-v1.5)"
            _finish_reply(
                {
                    "letter": "R",
                    "bg": "#F2DFC2",
                    "fg": "#7C4C10",
                    "step_summary": f"Retrieved top-{len(cands)} from banking77 train_memory in {res.get('total_ms', dt * 1000):.1f} ms · {res.get('estimated_tokens', 0)} est. tokens",
                    "step_detail": f"query: {query_text}\nroute_weights: {(res.get('route') or {}).get('channel_weights')}\nindex_versions: {res.get('index_versions')}\nstatus: {fb_note}",
                    "title": f"Local Retrieval Probe · {fb_note}",
                    "paragraphs": [f"Query: \"{short_text(query_text, 110)}\"  (authorized train_memory only; zero held-out access)"],
                    "bullets": bullets,
                    "footer": f"{ts} · {res.get('total_ms', 0):.1f} ms · {res.get('estimated_tokens', 0)} tok · $0.00 local ONNX",
                    "origin": "fallback" if res.get("degraded_fallback") else "measured_offline",
                }
            )

        self.ctx.runner.submit(_run_probe, _done_probe, lambda e: _finish_reply({"title": "Probe error", "paragraphs": [e], "footer": f"{ts} · error"}))

    def _dismiss_walkthrough(self) -> None:
        self.ctx.prefs.set("walkthrough_dismissed", True)
        self._render_data({"health": self._health, "runs": self._recent_runs})

    def _pick_root(self) -> None:
        start = str(self.ctx.adapter.project_root or Path.home())
        folder = QFileDialog.getExistingDirectory(self, "Select Trusted Fennec Harness Repository Root", start)
        if folder:
            self.ctx.set_fennec_root(Path(folder))

    def _open_latest_run(self) -> None:
        rid = (self._health.get("hero_summary") or {}).get("latest_run_id")
        self.ctx.navigate("History", focus_run_id=rid)

    def _quick_offline_replay(self) -> None:
        if not self.ctx.adapter.is_configured():
            QMessageBox.information(self, "Fennec", "Select a valid Fennec repository root first to run an offline replay.")
            return
        spec = {
            "track": "AgentHarness",
            "provider": "offline_replay",
            "model_id": "offline-replay-v1",
            "rounds": 1,
            "proposals": 2,
            "rollouts": 1,
            "workers": 1,
            "seed": 20261214,
            "sim_mode": "full",
        }
        cid = f"quick-offline-{uuid.uuid4().hex[:10]}"
        self.ctx.toast("Launching $0 offline replay…")

        def _done(res: Dict[str, Any]) -> None:
            if res.get("launched"):
                self.ctx.toast(f"Offline replay started: {res['run']['run_id']}")
                self.ctx.navigate("Pipeline")
            elif res.get("dry_run_preview"):
                QMessageBox.information(self, "Dry-Run Mode Active", "Dry-run mode validated the offline replay without launching. Disable Dry-Run in Automation to execute.")
            else:
                QMessageBox.warning(self, "Launch Blocked", f"Could not start offline replay:\n{res.get('error')} {res.get('reasons', '')}")

        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("launch", {**spec, "command_id": cid}, timeout=20.0),
            _done,
            lambda err: QMessageBox.warning(self, "Error", err),
        )


# =============================================================================
# 2. Experiment Builder Screen
# =============================================================================


class BuilderScreen(QWidget):
    def __init__(self, app_ctx: Any) -> None:
        super().__init__()
        self.ctx = app_ctx
        self._last_preview: Dict[str, Any] = {}
        self._pending_command_id: str = f"cmd-{uuid.uuid4().hex[:10]}"
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)

        page = QWidget()
        page.setObjectName("page")
        ly = make_layout(True, 15, (24, 20, 24, 24))

        ly.addLayout(
            hrow(
                vcol(
                    make_label("Experiment Builder", 24, INK, 700),
                    hint("Configure a validated experiment from a template, saved draft, or parent run. Defaults safely to $0 offline replay."),
                    gap=3,
                ),
                1,
                btn("Save Draft", self._save_draft),
                btn("Save Preset", self._save_preset),
                btn("Preview Config & Cost", self.refresh_preview, "button", "Refresh"),
                btn("Launch Experiment", self._launch, "primary", "Play"),
            )
        )

        # Template / Draft Loader Row
        self.draft_combo = SafeComboBox()
        self.draft_combo.setMinimumWidth(260)
        load_row = card(
            hrow(
                make_label("Start from Template or Saved Draft:", 13, INK, 650),
                self.draft_combo,
                btn("Load Selected", self._load_selected_draft),
                btn("Reset to Safe Offline Default", self._reset_defaults, "link"),
                1,
            ),
            hint("Drafts and presets are stored strictly in Fennec Desktop's separate UI preferences DB, never mutating live harness state."),
            pad=13,
            gap=6,
        )
        ly.addWidget(load_row)

        # Main Form Grid
        form_card = QFrame()
        form_card.setObjectName("card")
        fl = make_layout(True, 12, 18)
        fl.addWidget(heading("1. Workload, Track & Provider Binding"))

        self.track_combo = SafeComboBox()
        self.track_combo.addItems(["AgentHarness", "TextClsHarness"])
        self.provider_combo = SafeComboBox()
        self.provider_combo.addItems(["offline_replay", "azure_openai"])
        self.model_combo = SafeComboBox()
        self.model_combo.setEditable(True)
        self.dataset_combo = SafeComboBox()
        self.dataset_combo.setEnabled(False)  # strictly authorized evolve only!

        r1 = hrow(
            labeled_field("Track", self.track_combo, "AgentHarness = 16 tool-use coding/research/SQL tasks; TextClsHarness = 10 public text classification datasets."),
            labeled_field("Execution Mode / Provider", self.provider_combo, "Defaults to $0 offline_replay. Selecting azure_openai requires explicit cost/destination review."),
            labeled_field("Frozen Policy Model", self.model_combo, "Held fixed inside each controlled comparison."),
            labeled_field("Authorized Split (Sealed Blocked)", self.dataset_combo, "Only evolve data may enter optimization; sealed held-out splits cannot be selected here."),
        )
        fl.addLayout(r1)

        self.arm_combo = SafeComboBox()
        self.arm_combo.addItems(["full", "diagnoses_only", "none"])
        self.retrieval_combo = SafeComboBox()
        self.retrieval_combo.addItems(["hybrid_word_dense", "lexical_optimized", "legacy_bm25_char4", "dense_only", "hybrid_all", "lexical_word_only", "lexical_char_only"])
        self.effort_combo = SafeComboBox()
        self.effort_combo.addItems(["low", "medium", "high"])
        self.opt_model_label = QLineEdit("gpt-6.2-sol")
        self.opt_model_label.setReadOnly(True)

        self.track_a_row_widget = QWidget()
        ta_row = hrow(
            labeled_field("Retrieval Profile (Track A)", self.retrieval_combo, "Choose a versioned retrieval profile (locked during 4-arm memory studies)."),
            labeled_field("Inner Optimizer (Protected Binding)", self.opt_model_label, "Verified Azure gpt-6.2-sol (1 call/round; uneditable by evolution)."),
            labeled_field("Reasoning Effort (Policy)", self.effort_combo, "Negotiated per provider; hidden when unsupported."),
            gap=10,
        )
        self.track_a_row_widget.setLayout(ta_row)
        fl.addWidget(self.track_a_row_widget)

        self.seed_spin = SafeSpinBox()
        self.seed_spin.setRange(1, 999999999)
        self.seed_spin.setValue(20261214)
        self.rounds_spin = SafeSpinBox()
        self.rounds_spin.setRange(1, 10)
        self.rounds_spin.setValue(2)
        self.props_spin = SafeSpinBox()
        self.props_spin.setRange(1, 5)
        self.props_spin.setValue(2)
        self.rollouts_spin = SafeSpinBox()
        self.rollouts_spin.setRange(1, 5)
        self.rollouts_spin.setValue(1)
        self.workers_spin = SafeSpinBox()
        self.workers_spin.setRange(1, 4)
        self.workers_spin.setValue(1)

        fl.addWidget(hr())
        fl.addWidget(heading("2. Search Budget, Seed & Resource Caps"))
        fl.addLayout(
            hrow(
                labeled_field("CRSI Memory Arm", self.arm_combo, "full = Full SIM; diagnoses_only = Problem-Only; none = Cold Start / Harness Transfer."),
                labeled_field("Seed", self.seed_spin, "Fixed seed ensures paired comparisons across parent and candidate."),
                labeled_field("Rounds (1–10)", self.rounds_spin, "Number of optimization rounds."),
                labeled_field("Candidates / Round (1–5)", self.props_spin, "Distinct patches screened per round."),
                labeled_field("Rollouts / Task (1–5)", self.rollouts_spin, "Repeated rollouts per evolve task."),
                labeled_field("Parallel Workers (1–4)", self.workers_spin, "Capped by owner_limits.json (and clamped to 1 in Low-Memory Safe Mode)."),
            )
        )

        # Bounded per-iteration override editor (strictly checked against MutationRegistry)
        fl.addWidget(hr())
        fl.addWidget(heading("3. Optional Bounded Per-Iteration Patch Overrides (JSON)"))
        fl.addWidget(
            hint(
                "Only registered `per_iteration` keys (max 4 keys) are accepted. `between_series` reindex keys and `protected` controls "
                "(budgets, splits, models, persistent mode, circuit breakers) are automatically rejected by the harness."
            )
        )
        self.patch_edit = QPlainTextEdit("{}")
        self.patch_edit.setMaximumHeight(82)
        fl.addWidget(self.patch_edit)

        form_card.setLayout(fl)
        ly.addWidget(form_card)

        # Live Preview Card (Validated Config, Diff, Calls, Max Reserved Cost, Stop Conditions)
        self.preview_status_row = hrow(heading("Validated Preview & Cost Estimate"), 1)
        self.preview_summary = hint("Click 'Preview Config & Cost' to validate against owner_limits.json and MutationRegistry.")
        self.preview_json = QPlainTextEdit()
        self.preview_json.setReadOnly(True)
        self.preview_json.setMinimumHeight(180)
        ly.addWidget(card(self.preview_status_row, self.preview_summary, self.preview_json, pad=16, gap=8))

        ly.addStretch(1)
        page.setLayout(ly)
        scroll.setWidget(page)

        self.track_combo.currentTextChanged.connect(self._on_track_or_provider_changed)
        self.provider_combo.currentTextChanged.connect(self._on_track_or_provider_changed)
        self._on_track_or_provider_changed()
        self._reload_draft_list()

    def _on_track_or_provider_changed(self) -> None:
        track = self.track_combo.currentText()
        prov = self.provider_combo.currentText()
        is_track_a = track == "TextClsHarness"
        self.track_a_row_widget.setVisible(is_track_a)
        self.rollouts_spin.setEnabled(not is_track_a)
        self.effort_combo.setVisible(prov != "offline_replay")
        self.dataset_combo.clear()
        self.dataset_combo.addItem("public_text_cls/target/evolve (42 tasks, sealed blocked)" if is_track_a else "benchmarks/evolve_v1 (16 tasks, sealed blocked)")

        self.model_combo.clear()
        if prov == "offline_replay":
            self.model_combo.addItems(["offline-replay-v1"])
        elif is_track_a:
            self.model_combo.addItems(["gpt-6.2-astra", "gpt-5.4-mini"])
        else:
            self.model_combo.addItems(["gpt-5.4-mini", "gpt-6.2-astra"])
        self._pending_command_id = f"cmd-{uuid.uuid4().hex[:10]}"

    def current_spec(self) -> Dict[str, Any]:
        raw_patch = self.patch_edit.toPlainText().strip() or "{}"
        try:
            patch_obj = json.loads(raw_patch)
            if not isinstance(patch_obj, dict):
                patch_obj = {"_parse_error": "Patch must be a JSON object"}
        except Exception as exc:
            patch_obj = {"_parse_error": str(exc)}
        return {
            "track": self.track_combo.currentText(),
            "provider": self.provider_combo.currentText(),
            "model_id": self.model_combo.currentText().strip() or "offline-replay-v1",
            "optimizer_model": self.opt_model_label.text().strip() or "gpt-6.2-sol",
            "sim_mode": self.arm_combo.currentText(),
            "retrieval_profile": self.retrieval_combo.currentText(),
            "reasoning_effort": self.effort_combo.currentText(),
            "seed": int(self.seed_spin.value()),
            "rounds": int(self.rounds_spin.value()),
            "proposals": int(self.props_spin.value()),
            "rollouts": int(self.rollouts_spin.value()),
            "workers": int(self.workers_spin.value()),
            "patch_overrides": patch_obj,
        }

    def load_spec(self, spec: Dict[str, Any], banner_note: str = "") -> None:
        self.track_combo.setCurrentText(str(spec.get("track", "AgentHarness")))
        self.provider_combo.setCurrentText(str(spec.get("provider", "offline_replay")))
        self._on_track_or_provider_changed()
        if spec.get("model_id"):
            self.model_combo.setCurrentText(str(spec["model_id"]))
        if spec.get("sim_mode"):
            self.arm_combo.setCurrentText(str(spec["sim_mode"]))
        if spec.get("retrieval_profile"):
            self.retrieval_combo.setCurrentText(str(spec["retrieval_profile"]))
        if spec.get("seed"):
            self.seed_spin.setValue(int(spec["seed"]))
        if spec.get("rounds"):
            self.rounds_spin.setValue(max(1, min(10, int(spec["rounds"]))))
        if spec.get("proposals"):
            self.props_spin.setValue(max(1, min(5, int(spec["proposals"]))))
        if spec.get("rollouts"):
            self.rollouts_spin.setValue(max(1, min(5, int(spec["rollouts"]))))
        if spec.get("workers"):
            self.workers_spin.setValue(max(1, min(4, int(spec["workers"]))))
        self.patch_edit.setPlainText(json.dumps(spec.get("patch_overrides") or {}, indent=2))
        self._pending_command_id = f"cmd-{uuid.uuid4().hex[:10]}"
        if banner_note:
            self.ctx.toast(banner_note)
        self.refresh_preview()

    def _reset_defaults(self) -> None:
        self.load_spec(
            {"track": "AgentHarness", "provider": "offline_replay", "model_id": "offline-replay-v1", "sim_mode": "full", "seed": 20261214, "rounds": 2, "proposals": 2, "rollouts": 1, "workers": 1, "patch_overrides": {}},
            "Reset to safe $0 offline default",
        )

    def _reload_draft_list(self) -> None:
        self.draft_combo.clear()
        self.draft_combo.addItem("[Template] Safe Offline Dev Replay ($0)", {"_template": "offline_dev"})
        self.draft_combo.addItem("[Template] Track A Offline Hybrid Retrieval Benchmark ($0)", {"_template": "offline_ret"})
        self.draft_combo.addItem("[Template] Low-Memory Safe Offline (1 worker, lexical)", {"_template": "low_mem"})
        for d in self.ctx.prefs.list_drafts():
            prefix = "[Preset] " if d["is_preset"] else "[Draft] "
            self.draft_combo.addItem(prefix + d["name"], d)

    def _load_selected_draft(self) -> None:
        item = self.draft_combo.currentData()
        if not isinstance(item, dict):
            return
        if "_template" in item:
            t = item["_template"]
            if t == "offline_dev":
                self._reset_defaults()
            elif t == "offline_ret":
                self.load_spec({"track": "TextClsHarness", "provider": "offline_replay", "model_id": "offline-replay-v1", "retrieval_profile": "hybrid_word_dense", "rounds": 1, "proposals": 2, "workers": 1})
            elif t == "low_mem":
                self.load_spec({"track": "TextClsHarness", "provider": "offline_replay", "model_id": "offline-replay-v1", "retrieval_profile": "lexical_optimized", "rounds": 1, "proposals": 1, "workers": 1})
            return
        self.load_spec(item["spec"], f"Loaded '{item['name']}'")

    def _save_draft(self) -> None:
        name, ok = QInputDialog.getText(self, "Save Experiment Draft", "Draft name:")
        if ok and name.strip():
            did = f"draft-{uuid.uuid4().hex[:8]}"
            self.ctx.prefs.save_draft(did, name.strip(), self.current_spec(), is_preset=False)
            self._reload_draft_list()
            self.ctx.toast(f"Saved draft '{name.strip()}'")

    def _save_preset(self) -> None:
        name, ok = QInputDialog.getText(self, "Save Named Preset", "Preset name:")
        if ok and name.strip():
            did = f"preset-{uuid.uuid4().hex[:8]}"
            self.ctx.prefs.save_draft(did, name.strip(), self.current_spec(), is_preset=True)
            self._reload_draft_list()
            self.ctx.toast(f"Saved preset '{name.strip()}'")

    def refresh(self) -> None:
        self._reload_draft_list()
        self.refresh_preview()

    def refresh_preview(self) -> None:
        spec = self.current_spec()
        if "_parse_error" in spec.get("patch_overrides", {}):
            self.preview_summary.setText(f"Invalid JSON in patch overrides: {spec['patch_overrides']['_parse_error']}")
            return
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("preview", spec, timeout=20.0),
            self._show_preview,
            lambda err: self.preview_summary.setText(f"Preview error: {err}"),
        )

    def _show_preview(self, res: Dict[str, Any]) -> None:
        self._last_preview = res or {}
        if res.get("is_fixture") or not res.get("command"):
            self.preview_summary.setText(res.get("error", "Connect a Fennec root in Home to validate configs."))
            self.preview_json.setPlainText(json.dumps(res, indent=2))
            return
        valid = bool(res.get("valid"))
        guard_ok = bool(res.get("guardrails_passed"))
        metered = bool(res.get("metered"))
        max_usd = float(res.get("max_reserved_cost_usd", 0.0))
        est_calls = int(res.get("estimated_calls", 0))
        blocks = list(res.get("validation_errors", [])) + list(res.get("guardrail_blocks", []))
        status_txt = (
            f"VALID  ·  {'METERED LIVE' if metered else 'ZERO-SPEND OFFLINE ($0)'}  ·  "
            f"Est. calls: {est_calls:,}  ·  Max reserved cost: ${max_usd:.4f} (Run cap: ${res.get('per_run_cap_usd', 2.5):.2f}, Day rem: ${res.get('budget_remaining_day_usd', 0.0):.4f})  ·  "
            f"Destination: {res.get('data_destination', '')}"
        )
        if blocks:
            status_txt += "\nBlocks / Warnings: " + ", ".join(blocks)
        self.preview_summary.setText(status_txt)
        display = {
            "valid": valid,
            "guardrails_passed": guard_ok,
            "guardrail_blocks": res.get("guardrail_blocks", []),
            "parent_diff": res.get("parent_diff", {}),
            "stop_conditions": res.get("stop_conditions", []),
            "effective_config": res.get("effective_config", {}),
            "exact_cli_command": " ".join(res.get("command", [])),
        }
        self.preview_json.setPlainText(json.dumps(display, indent=2, ensure_ascii=False))

    def _launch(self) -> None:
        spec = self.current_spec()
        if "_parse_error" in spec.get("patch_overrides", {}):
            QMessageBox.warning(self, "Invalid Patch JSON", str(spec["patch_overrides"]["_parse_error"]))
            return
        metered = spec["provider"] != "offline_replay"
        if metered:
            prev = self._last_preview or self.ctx.adapter.call("preview", spec)
            max_cost = float(prev.get("max_reserved_cost_usd", 0.0))
            msg = (
                f"CONFIRM METERED LIVE EXECUTION (HITL Approval Gate)\n\n"
                f"Track: {spec['track']}\n"
                f"Provider & Policy Binding: {spec['provider']} / {spec['model_id']}\n"
                f"Data Destination: {prev.get('data_destination', spec['provider'])}\n"
                f"Estimated Calls: {prev.get('estimated_calls', '?')}\n"
                f"Maximum Reserved Cost: ${max_cost:.4f} (strictly capped by $2.50/run and $25/day)\n\n"
                f"Proceed with this metered run?"
            )
            if QMessageBox.question(self, "Approve Metered Execution", msg, QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
            spec["live_approved"] = True

        cid = self._pending_command_id
        self.ctx.toast("Submitting validated experiment…")

        def _done(res: Dict[str, Any]) -> None:
            if res.get("duplicate_blocked"):
                QMessageBox.information(self, "Duplicate Dispatch Prevented", f"Command ID {cid} was already dispatched (run: {res['existing']['run_id']}). Edit settings or click Preview to create a new dispatch.")
                return
            if res.get("dry_run_preview"):
                QMessageBox.information(self, "Dry-Run Shadow Preview", "Dry-Run Mode is ON: config & guardrails passed without spawning any worker or spending budget.")
                return
            if res.get("launched"):
                self._pending_command_id = f"cmd-{uuid.uuid4().hex[:10]}"
                self.ctx.toast(f"Run started: {res['run']['run_id']}")
                self.ctx.navigate("Pipeline")
            else:
                QMessageBox.warning(self, "Launch Blocked", f"Engine rejected launch:\n{res.get('error')}\n{res.get('reasons', [])}")

        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("launch", {**spec, "command_id": cid}, timeout=25.0),
            _done,
            lambda err: QMessageBox.warning(self, "Launch Error", err),
        )


# =============================================================================
# 3. Live Pipeline Screen
# =============================================================================


class PipelineScreen(QWidget):
    def __init__(self, app_ctx: Any) -> None:
        super().__init__()
        self.ctx = app_ctx
        self._track = "AgentHarness"
        self._event_cursor = 0
        self._events_buf: List[Dict[str, Any]] = []
        self._state: Dict[str, Any] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)

        page = QWidget()
        page.setObjectName("page")
        ly = make_layout(True, 15, (24, 20, 24, 24))

        self.track_combo = SafeComboBox()
        self.track_combo.addItems(["AgentHarness", "TextClsHarness"])
        self.track_combo.currentTextChanged.connect(self._on_track_changed)

        self.pause_btn = btn("Pause Engine", self._toggle_pause, "button")
        self.cancel_btn = btn("Cancel Active Run", self._cancel_active, "danger", "Stop")
        self.kill_btn = btn("Emergency Kill Switch", self._emergency_stop, "killswitch", "Shield")

        ly.addLayout(
            hrow(
                vcol(
                    make_label("Live Pipeline", 24, INK, 700),
                    hint("Click any stage to inspect ownership, timestamps, block/skip reasons, redacted events, and artifacts."),
                    gap=3,
                ),
                1,
                self.track_combo,
                self.pause_btn,
                self.cancel_btn,
                self.kill_btn,
            )
        )

        # Interactive Stage Flow Graph
        self.canvas = PipelineFlowCanvas([])
        self.canvas.stage_selected.connect(self._show_stage_detail)
        self.stage_detail_lbl = hint("Select any stage box above to inspect its exact engine owner and guardrail status.")
        ly.addWidget(card(heading("Verified Execution Graph"), self.canvas, hr(), self.stage_detail_lbl, pad=16, gap=8))

        # In-Flight Behavior & Active Runs Card
        self.inflight_hint = hint("")
        self.runs_table = QTableWidget(0, 6)
        self.runs_table.setHorizontalHeaderLabels(["Run ID", "Track", "Mode", "Status", "Persistent", "Started (UTC)"])
        self.runs_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.runs_table.setMinimumHeight(140)
        self.runs_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.runs_table.setSelectionBehavior(QTableWidget.SelectRows)
        ly.addWidget(
            card(
                hrow(heading("Managed & Reconnected Runs"), 1, btn("Open Selected Log", self._open_selected_log, "link"), btn("Refresh", self.refresh, "button", "Refresh")),
                self.inflight_hint,
                self.runs_table,
                pad=16,
                gap=8,
            )
        )

        # Capped Redacted Event Stream
        self.events_box = QPlainTextEdit()
        self.events_box.setReadOnly(True)
        self.events_box.setMinimumHeight(170)
        ly.addWidget(card(heading("Redacted Telemetry Event Stream (Capped to 80 Events)"), self.events_box, pad=16, gap=8))

        ly.addStretch(1)
        page.setLayout(ly)
        scroll.setWidget(page)

    def _on_track_changed(self, t: str) -> None:
        self._track = t
        self.refresh()

    def refresh(self) -> None:
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("pipeline", {"track": self._track, "event_cursor": self._event_cursor}, timeout=20.0),
            self._apply_state,
            lambda err: self.stage_detail_lbl.setText(f"Pipeline refresh error: {err}"),
        )

    def _apply_state(self, data: Dict[str, Any]) -> None:
        if not data or data.get("is_fixture"):
            self.stage_detail_lbl.setText(data.get("error", "Disconnected — select a trusted Fennec root in Home."))
            return
        self._state = data
        stages = data.get("stages", [])
        self.canvas.set_stages(stages)
        if stages:
            self._show_stage_detail(stages[0])
        self.pause_btn.setText("Resume Engine" if data.get("paused") else "Pause Engine")
        self.inflight_hint.setText(data.get("in_flight_explanation", ""))

        runs = data.get("active_runs", [])
        self.runs_table.setRowCount(len(runs))
        has_running = False
        for i, r in enumerate(runs):
            if r.get("status") == "running":
                has_running = True
            vals = [
                r.get("run_id", ""),
                r.get("track", ""),
                "LIVE" if r.get("metered") else "Offline ($0)",
                str(r.get("status", "")),
                "Yes (Detached)" if r.get("persistent_mode") else "No",
                str(r.get("started_utc", "")),
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                item.setData(Qt.UserRole, r)
                self.runs_table.setItem(i, c, item)
        self.cancel_btn.setEnabled(has_running)

        new_ev = data.get("events", [])
        if new_ev:
            self._event_cursor = int(data.get("event_cursor", self._event_cursor))
            self._events_buf = (self._events_buf + new_ev)[-80:]
        lines = [f"[{e.get('timestamp_utc','')}] #{e.get('id')} {e.get('event_type')}: {json.dumps(e.get('payload',{}), ensure_ascii=False)}" for e in reversed(self._events_buf)]
        self.events_box.setPlainText("\n".join(lines) if lines else "No telemetry events recorded yet.")

    def _show_stage_detail(self, st: Dict[str, Any]) -> None:
        self.stage_detail_lbl.setText(
            f"Stage: {st.get('name')}  |  State: {str(st.get('state','')).upper()}  |  Owner: {st.get('owner')}\n"
            f"Behavior / Guardrail Note: {st.get('reason')}"
        )

    def _toggle_pause(self) -> None:
        paused_now = bool(self._state.get("paused", False))
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("pause", {"paused": not paused_now, "reason": "desktop_pipeline_toggle"}),
            lambda _: (self.ctx.toast("Engine resumed" if paused_now else "Engine paused"), self.refresh()),
            lambda err: QMessageBox.warning(self, "Pause Error", err),
        )

    def _cancel_active(self) -> None:
        runs = [r for r in self._state.get("active_runs", []) if r.get("status") == "running"]
        if not runs:
            return
        rid = runs[0]["run_id"]
        if QMessageBox.question(self, "Cancel Run", f"Terminate active worker {rid} now?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("cancel", {"run_id": rid}),
            lambda _: (self.ctx.toast(f"Cancelled {rid}"), self.refresh()),
            lambda err: QMessageBox.warning(self, "Cancel Error", err),
        )

    def _emergency_stop(self) -> None:
        if QMessageBox.question(
            self,
            "Emergency Kill Switch",
            "Trigger Emergency Kill Switch?\n\nThis pauses control/stop_flag.json and forcefully terminates ALL active managed Fennec worker processes immediately.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("emergency_stop", {"reason": "desktop_emergency_kill_switch"}),
            lambda res: (self.ctx.toast(f"Kill switch engaged ({len(res.get('terminated_runs', []))} stopped)"), self.refresh()),
            lambda err: QMessageBox.warning(self, "Kill Switch Error", err),
        )

    def _open_selected_log(self) -> None:
        row = self.runs_table.currentRow()
        if row < 0:
            return
        item = self.runs_table.item(row, 0)
        if not item:
            return
        rec = item.data(Qt.UserRole) or {}
        _open_local_path(str(rec.get("log_path", "")))


# =============================================================================
# 4. Run History & Comparison Screen
# =============================================================================


class HistoryScreen(QWidget):
    def __init__(self, app_ctx: Any) -> None:
        super().__init__()
        self.ctx = app_ctx
        self._runs: List[Dict[str, Any]] = []
        self._offset = 0
        self._limit = 25
        self._selected_run_detail: Dict[str, Any] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)

        page = QWidget()
        page.setObjectName("page")
        ly = make_layout(True, 15, (24, 20, 24, 24))

        ly.addLayout(
            hrow(
                vcol(
                    make_label("Run History & Side-by-Side Comparison", 24, INK, 700),
                    hint("Historical runs are immutable. Click any chart bar or table row to inspect artifacts, compare parent vs child, or branch a draft."),
                    gap=3,
                ),
                1,
                badge("IMMUTABLE ARCHIVE", "gray"),
                btn("Refresh", self.refresh, "button", "Refresh"),
            )
        )

        # Filters Row
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Filter by run ID, model, dataset, config hash…")
        self.track_filter = SafeComboBox()
        self.track_filter.addItems(["All", "AgentHarness", "TextClsHarness"])
        self.outcome_filter = SafeComboBox()
        self.outcome_filter.addItems(["All", "improved", "promoted_local_experimental", "offline_screened", "retained_parent", "regressed"])
        ly.addWidget(
            card(
                hrow(
                    self.search_edit,
                    self.track_filter,
                    self.outcome_filter,
                    btn("Apply Filters", self.refresh, "primary"),
                ),
                pad=12,
                gap=6,
            )
        )

        # Evidence-Linked Chart Holder
        self.chart_holder = card(heading("Verified Scores by Run (Click a Bar to Open Underlying Artifact)"), hint("Loading runs…"), pad=16, gap=8)
        ly.addWidget(self.chart_holder)

        # Runs Table
        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(["Run ID", "Track", "Origin", "Model", "Score", "Delta", "n", "Cost", "Timestamp"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setMinimumHeight(180)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.itemSelectionChanged.connect(self._on_row_selected)
        self.prev_btn = btn("← Prev", self._prev_page)
        self.next_btn = btn("Next →", self._next_page)
        self.page_lbl = hint("")
        ly.addWidget(
            card(
                hrow(heading("Recorded Runs"), 1, self.page_lbl, self.prev_btn, self.next_btn),
                self.table,
                pad=16,
                gap=8,
            )
        )

        # Selected Run Inspector + Branch to Builder
        self.detail_hdr = heading("Run Inspector — Select a run above")
        self.detail_meta = hint("")
        self.detail_text = QPlainTextEdit()
        self.detail_text.setReadOnly(True)
        self.detail_text.setMinimumHeight(175)
        self.open_art_btn = btn("Open Saved Artifact", self._open_selected_artifact)
        self.branch_btn = btn("Clone / Branch into Builder", self._branch_selected, "primary", "Plus")
        ly.addWidget(card(hrow(self.detail_hdr, 1, self.open_art_btn, self.branch_btn), self.detail_meta, self.detail_text, pad=16, gap=8))

        # Side-by-Side Comparison with Confounder Highlighting
        self.cmp_a = SafeComboBox()
        self.cmp_b = SafeComboBox()
        self.confounder_box = QLabel("")
        self.confounder_box.setWordWrap(True)
        self.confounder_box.setVisible(False)
        self.confounder_box.setStyleSheet("background:#FBF2E1;border:1px solid #E7D0A5;color:#7C4C10;padding:10px;border-radius:10px;font-weight:600;")
        self.cmp_output = QPlainTextEdit()
        self.cmp_output.setReadOnly(True)
        self.cmp_output.setMinimumHeight(175)
        ly.addWidget(
            card(
                heading("Compare Two Runs Side by Side (Parent vs Child / Regression & Confounder Audit)"),
                hrow(
                    labeled_field("Run A (Parent / Baseline)", self.cmp_a),
                    labeled_field("Run B (Child / Challenger)", self.cmp_b),
                    btn("Compare", self._run_compare, "primary"),
                ),
                self.confounder_box,
                self.cmp_output,
                pad=16,
                gap=8,
            )
        )

        ly.addStretch(1)
        page.setLayout(ly)
        scroll.setWidget(page)

    def focus_run(self, run_id: Optional[str]) -> None:
        self.refresh(select_run_id=run_id)

    def refresh(self, select_run_id: Optional[str] = None) -> None:
        payload = {
            "track": self.track_filter.currentText(),
            "outcome": self.outcome_filter.currentText(),
            "query": self.search_edit.text().strip(),
            "offset": self._offset,
            "limit": self._limit,
        }
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("runs", payload, timeout=20.0),
            lambda res: self._render_runs(res, select_run_id),
            lambda err: self.detail_meta.setText(f"Error listing runs: {err}"),
        )

    def _render_runs(self, data: Dict[str, Any], select_run_id: Optional[str] = None) -> None:
        self._runs = list(data.get("runs", []))
        total = int(data.get("total", len(self._runs)))
        self.page_lbl.setText(f"Showing {len(self._runs)} of {total}")
        self.prev_btn.setEnabled(self._offset > 0)
        self.next_btn.setEnabled(self._offset + self._limit < total)

        # Rebuild Evidence-Linked Bar Chart
        cl = self.chart_holder.layout()
        while cl.count() > 1:
            it = cl.takeAt(1)
            if it.widget():
                it.widget().deleteLater()
        if self._runs:
            items = []
            for r in self._runs[:8]:
                sc = float(r.get("primary_score_pct", 0.0))
                n = r.get("sample_count", "?")
                orig = r.get("data_origin", "unknown")
                col = TEAL if orig == "measured_live" else (COBALT if orig == "measured_offline" else AMBER)
                items.append((r["run_id"], sc, r["run_id"], f"{sc:.1f}%  (n={n}, {orig[:8]})", col))
            chart = SimpleBarChart(items, max_val=100.0)
            chart.bar_clicked.connect(self._load_run_detail)
            cl.addWidget(chart)
        else:
            cl.addWidget(hint("No runs match the active filters."))

        self.table.setRowCount(len(self._runs))
        self.cmp_a.clear()
        self.cmp_b.clear()
        for i, r in enumerate(self._runs):
            self.cmp_a.addItem(f"{r['run_id']} ({r['primary_score_pct']:.1f}%)", r["run_id"])
            self.cmp_b.addItem(f"{r['run_id']} ({r['primary_score_pct']:.1f}%)", r["run_id"])
            vals = [
                r["run_id"],
                r["track"],
                r.get("data_origin", ""),
                str(r.get("model_id", "")),
                f"{r.get('primary_score_pct', 0.0):.2f}%",
                f"{r.get('delta_vs_parent_pts', 0.0):+.2f}",
                str(r.get("sample_count", 0)),
                f"${float(r.get('cost_usd', 0.0)):.4f}",
                str(r.get("timestamp_utc", ""))[:19],
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                item.setData(Qt.UserRole, r["run_id"])
                self.table.setItem(i, c, item)

        if len(self._runs) >= 2:
            self.cmp_a.setCurrentIndex(1)
            self.cmp_b.setCurrentIndex(0)

        target_id = select_run_id or (self._runs[0]["run_id"] if self._runs else None)
        if target_id:
            self._load_run_detail(target_id)

    def _prev_page(self) -> None:
        self._offset = max(0, self._offset - self._limit)
        self.refresh()

    def _next_page(self) -> None:
        self._offset += self._limit
        self.refresh()

    def _on_row_selected(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            item = self.table.item(row, 0)
            if item:
                self._load_run_detail(str(item.data(Qt.UserRole)))

    def _load_run_detail(self, run_id: str) -> None:
        if run_id == "fixture-evolve-demo":
            self.detail_hdr.setText("Run Inspector — fixture-evolve-demo (FIXTURE)")
            self.detail_meta.setText("Disconnected offline fixture sample. Connect a Fennec root in Home to inspect real artifacts.")
            self.detail_text.setPlainText(json.dumps({"note": "Offline fixture only"}, indent=2))
            return
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("run_detail", {"run_id": run_id}, timeout=20.0),
            self._show_run_detail,
            lambda err: self.detail_meta.setText(f"Could not read run {run_id}: {err}"),
        )

    def _show_run_detail(self, res: Dict[str, Any]) -> None:
        if not res.get("found"):
            self.detail_meta.setText(res.get("error", "Not found"))
            return
        self._selected_run_detail = res
        s = res["summary"]
        d = res["detail"]
        self.detail_hdr.setText(f"Run Inspector — {s['run_id']}  [{s['data_origin']}]")
        self.detail_meta.setText(
            f"Track: {s['track']}  ·  Model: {s['model_id']}  ·  Seed: {s.get('seed')}  ·  "
            f"Score: {s['seed_score_pct']:.2f}% -> {s['primary_score_pct']:.2f}% ({s['delta_vs_parent_pts']:+.2f} pts, n={s['sample_count']})  ·  "
            f"Cost: ${s['cost_usd']:.4f}  ·  Artifact: {res.get('artifact_path')}"
        )

        # Build concise human-readable digest of rounds/patches/winning rationale + JSON
        lines = []
        if "rounds" in d and isinstance(d["rounds"], list):
            lines.append("=== ITERATION & PATCH DECISIONS ===")
            for rnd in d["rounds"]:
                lines.append(
                    f"Round {rnd.get('round')}: decision={rnd.get('decision')} | selected={rnd.get('selected_manifest_id')} | "
                    f"screened_out={len(rnd.get('screened_out', []))}"
                )
                for c in rnd.get("candidates", []):
                    lines.append(
                        f"  - {c.get('manifest_id')} ({c.get('root_cause')}): patch={json.dumps(c.get('harness_patch', c.get('patch', {})))} "
                        f"| gate={c.get('gate_decision', '')} | delta={c.get('delta', '')} | regressed={c.get('regressed', c.get('regressed_ids', []))}"
                    )
            lines.append("")
        elif "finalists" in d:
            lines.append(f"=== LIVE RETRIEVAL FINALISTS (Promoted: {d.get('promoted_champion_id')}) ===")
            for fid, fval in d["finalists"].items():
                lines.append(f"  - {fid}: acc={fval.get('micro_accuracy_pct')}% ({fval.get('passed')}/{fval.get('total')}) tokens_in={fval.get('mean_input_tokens')} cost=${fval.get('cost_usd'):.4f} ret_p95={fval.get('retrieval_p95_ms')}ms degraded={fval.get('degraded_count')}")
            lines.append("")
        lines.append("=== SANITIZED RUN ARTIFACT SUMMARY ===")
        compact = {k: v for k, v in d.items() if k not in ("results", "example_traces", "tune_results")}
        lines.append(json.dumps(compact, indent=2, ensure_ascii=False)[:14000])
        self.detail_text.setPlainText("\n".join(lines))

    def _open_selected_artifact(self) -> None:
        _open_local_path(str(self._selected_run_detail.get("artifact_path", "")))

    def _branch_selected(self) -> None:
        if not self._selected_run_detail:
            return
        s = self._selected_run_detail["summary"]
        d = self._selected_run_detail["detail"]
        spec = {
            "track": s["track"],
            "provider": "offline_replay",  # always default safely to offline when branching!
            "model_id": "offline-replay-v1",
            "seed": s.get("seed", 20261214),
            "rounds": max(1, min(3, int(s.get("rounds_count") or 2))),
            "proposals": 2,
            "rollouts": 1,
            "workers": 1,
            "retrieval_profile": "hybrid_word_dense" if s["track"] == "TextClsHarness" else "legacy_bm25_char4",
            "patch_overrides": {},
        }
        # Preserve a safe branched draft immediately in separate UI store so restart preserves it!
        self.ctx.prefs.save_draft(f"branch-{s['run_id'][:18]}", f"Branch of {s['run_id']}", spec, is_preset=False)
        self.ctx.navigate("Builder", load_spec=spec, note=f"Branched {s['run_id']} into safe offline draft")

    def _run_compare(self) -> None:
        id_a = self.cmp_a.currentData()
        id_b = self.cmp_b.currentData()
        if not id_a or not id_b:
            return
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("compare", {"run_id_a": id_a, "run_id_b": id_b}, timeout=20.0),
            self._show_compare,
            lambda err: self.cmp_output.setPlainText(f"Comparison error: {err}"),
        )

    def _show_compare(self, res: Dict[str, Any]) -> None:
        if not res.get("ok"):
            self.cmp_output.setPlainText(res.get("error", "Comparison unavailable"))
            return
        confs = res.get("confounders", [])
        if confs:
            self.confounder_box.setText("CONFOUNDER WARNING (Interpret differences cautiously):\n• " + "\n• ".join(confs))
            self.confounder_box.setVisible(True)
        else:
            self.confounder_box.setVisible(False)
        out = {
            "run_a": f"{res['run_a']['run_id']} ({res['run_a']['primary_score_pct']:.2f}%, ${res['run_a']['cost_usd']:.4f})",
            "run_b": f"{res['run_b']['run_id']} ({res['run_b']['primary_score_pct']:.2f}%, ${res['run_b']['cost_usd']:.4f})",
            "score_delta_pts (B - A)": res["score_delta_pts"],
            "cost_delta_usd (B - A)": res["cost_delta_usd"],
            "config_diff": res["config_diff"],
        }
        self.cmp_output.setPlainText(json.dumps(out, indent=2, ensure_ascii=False))
