"""Core Fennec workspace screens (1-4):
1. Home & Connection
2. Experiment Builder
3. Live Pipeline
4. Run History & Comparison
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Qt, QUrl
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
    TEAL,
    add_items,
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
# 1. Home & Connection Screen
# =============================================================================


class HomeScreen(QWidget):
    def __init__(self, app_ctx: Any) -> None:
        super().__init__()
        self.ctx = app_ctx
        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(0, 0, 0, 0)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._root_layout.addWidget(self._scroll)
        self._health: Dict[str, Any] = {}
        self.render_loading()

    def render_loading(self) -> None:
        page = QWidget()
        page.setObjectName("page")
        ly = make_layout(True, 14, (24, 20, 24, 24))
        ly.addWidget(card(heading("Connecting to Fennec Harness…"), hint("Checking trusted repository root, SQLite schema, control integrity, and budget ledger off the GUI thread.")))
        ly.addStretch(1)
        page.setLayout(ly)
        self._scroll.setWidget(page)

    def refresh(self) -> None:
        gen = getattr(self.ctx, "root_generation", 0)

        def _accept(res: Dict[str, Any]) -> None:
            if getattr(self.ctx, "root_generation", 0) != gen:
                return
            self._render_data(res)

        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("health", timeout=25.0),
            _accept,
            lambda err: _accept({"connected": False, "error": err}),
        )

    def _render_data(self, data: Dict[str, Any]) -> None:
        self._health = data or {}
        page = QWidget()
        page.setObjectName("page")
        ly = make_layout(True, 16, (24, 20, 24, 24))

        connected = bool(data.get("connected", False))
        hero_s = data.get("hero_summary", {})
        budget = data.get("budget", {})
        op = data.get("operator_policy", {})
        ctrls = op.get("controls", {})
        cb = op.get("circuit_breaker", {})

        # Top Title + Primary Beginner Actions (cleanly fits both compact 1000x660 and desktop 1310x860)
        ly.addWidget(make_label("Home & Connection", 24, INK, 700))
        ly.addWidget(hint("Beginner-friendly overview of your Fennec harness, latest verified run, safety state, and spending."))
        ly.addLayout(
            hrow(
                btn("Replay offline ($0)", self._quick_offline_replay, "primary", "Play"),
                btn("Open latest run", self._open_latest_run, "button", "History"),
                btn("New experiment", lambda: self.ctx.navigate("Builder"), "button", "Plus"),
                1,
                gap=10,
            )
        )

        # Safe First-Launch Offline Walkthrough Banner
        if not self.ctx.prefs.get("walkthrough_dismissed", False):
            wb = card(
                hrow(
                    badge("SAFE OFFLINE WALKTHROUGH", "good"),
                    make_label("First time? Start safely with $0 API spend", 13.5, INK, 650, wrap=True),
                    1,
                    btn("Guided tour (F1)", self.ctx.open_tutorial, "link"),
                    btn("Dismiss", self._dismiss_walkthrough, "link"),
                ),
                hint(
                    "1) Inspect your real completed run via 'Open latest run'   →   "
                    "2) Compare two runs side by side in Run History   →   "
                    "3) Run a $0 offline replay with 'Replay offline ($0)'. Live metered calls are disabled by default and always require explicit confirmation."
                ),
                pad=14,
                gap=6,
                style_name="offlinebanner",
            )
            ly.addWidget(wb)

        # Explicit Disconnected Banner if repo missing
        if not connected:
            err = data.get("error") or ("Missing files: " + ", ".join(data.get("missing_required_files", [])))
            ly.addWidget(
                card(
                    hrow(badge("DISCONNECTED", "bad"), badge("FIXTURE PREVIEW", "purple"), make_label("No valid Fennec harness repository connected", 14, CRIMSON, 700), 1, btn("Select Fennec Root…", self._pick_root, "primary", "Folder")),
                    hint(f"Details: {err}. Select your local Fennec checkout folder to enable live SQLite reads and offline replay. Sample cards below use explicitly labeled offline fixtures."),
                    pad=14,
                    gap=6,
                    style_name="dangerbanner",
                )
            )

        # Hero Card (Beginner Summary: Current Experiment, Stage, Elapsed, Last Iteration, Delta, Spend, Next Action)
        score_val = hero_s.get("last_score_pct")
        score_str = f"{score_val:.2f}%" if isinstance(score_val, (int, float)) else "No score yet"
        delta_val = hero_s.get("delta_vs_parent_pts")
        delta_str = f"{delta_val:+.2f} pts vs parent" if isinstance(delta_val, (int, float)) else "No parent delta"
        elapsed_val = hero_s.get("elapsed_seconds")
        elapsed_str = f"{elapsed_val:.1f}s" if isinstance(elapsed_val, (int, float)) else "—"
        latest_id = hero_s.get("latest_run_id") or "No completed run yet"

        hero_left = vcol(
            hrow(make_label("ACTIVE EXPERIMENT & LATEST ITERATION", 11, "#90d9c5", 700), origin_badge(hero_s.get("data_origin", "missing")), 1, gap=8),
            make_label(f"{short_text(latest_id, 40)}   ·   {score_str}", 19, "#ffffff", 700, wrap=True),
            make_label(
                f"Track: {hero_s.get('latest_track', '—')}  ·  Stage: {hero_s.get('active_stage', 'Idle')}  ·  Elapsed: {elapsed_str}  ·  {delta_str}",
                12.5,
                "#c7dee5",
                wrap=True,
            ),
            make_label(f"Next action: {short_text(hero_s.get('next_action', 'Ready'), 96)}", 12.5, "#9fead2", 600, wrap=True),
            gap=5,
        )
        hero_box = hrow(hero_left, MeshBanner(), gap=12)
        hero_box.setContentsMargins(20, 14, 14, 14)
        hero_box.setStretch(0, 7)
        hero_box.setStretch(1, 2)
        ly.addWidget(wrap_frame(hero_box, "hero"))

        # 4 Key Metric Cards in responsive 2x2 grid (zero horizontal overflow at compact 1000x660 or desktop 1310x860)
        metrics = QGridLayout()
        metrics.setSpacing(12)
        conn_tone = "good" if (connected and data.get("schema_compatible")) else "bad"
        conn_txt = "Connected · WAL v" + str(data.get("db_schema_version", "?")) if connected else "Disconnected"
        m1 = card(
            hrow(make_label("Harness Engine", 12.5, MUTE, 650), 1, badge(conn_txt, conn_tone)),
            make_label("Verified" if (data.get("control_integrity") or {}).get("ok") else "Check Controls", 19, INK, 700),
            hint(short_text(data.get("project_root", "Not selected"), 52)),
            pad=14, gap=4,
        )
        workers_txt = f"{data.get('active_workers', 0)} active  /  {data.get('queued_jobs', 0)} queued"
        m2 = card(
            hrow(make_label("Execution & Queue", 12.5, MUTE, 650), 1, badge("PAUSED" if data.get("paused") else "READY", "gold" if data.get("paused") else "good")),
            make_label(workers_txt, 19, INK, 700),
            hint(f"Quarantined failures: {data.get('quarantined_failures', 0)} · Breaker: {cb.get('state', 'CLOSED')}"),
            pad=14, gap=4,
        )
        used = float(budget.get("used_total_usd", 0.0))
        rem = float(budget.get("remaining_day_usd", 0.0))
        cap = float(budget.get("daily_cap_usd", 25.0))
        m3 = card(
            hrow(make_label("API Spend (UTC Day)", 12.5, MUTE, 650), 1, badge(f"Cap ${cap:.0f}/day", "blue")),
            make_label(f"${used:.4f} used", 19, INK, 700),
            hint(f"${rem:.4f} remaining · Run cap ${budget.get('per_run_cap_usd', 2.5):.2f} · Calls: {budget.get('day_calls', 0)}"),
            pad=14, gap=4,
        )
        p_on = bool(ctrls.get("persistent_mode", False))
        ro_on = bool(ctrls.get("read_only_observer_mode", False))
        m4 = card(
            hrow(make_label("Safety & Persistence", 12.5, MUTE, 650), 1, badge("PERSISTENT" if p_on else "ATTACHED", "blue" if p_on else "gray")),
            make_label("Observer Lock" if ro_on else ("Background Survives" if p_on else "Stops on Close"), 18, INK, 700),
            hint("Evolution-proof controls (Automation tab)"),
            pad=14, gap=4,
        )
        metrics.addWidget(m1, 0, 0)
        metrics.addWidget(m2, 0, 1)
        metrics.addWidget(m3, 1, 0)
        metrics.addWidget(m4, 1, 1)
        metrics.setColumnStretch(0, 1)
        metrics.setColumnStretch(1, 1)
        ly.addLayout(metrics)

        # Explicit Closing Behavior & Quick Status Banner
        ly.addWidget(
            card(
                hrow(
                    badge("CLOSE BEHAVIOR", "blue" if p_on else "gold"),
                    make_label(data.get("closing_ui_behavior", ""), 13, INK, 550, wrap=True),
                    1,
                    btn("Manage controls", lambda: self.ctx.navigate("Automation"), "link"),
                ),
                pad=12, gap=4,
            )
        )

        # Expandable Technical Diagnostics (Collapsed by default for beginners!)
        tech = ExpandableSection("Technical Diagnostics, Interpreter, Providers & Artifact Paths", expanded=not connected)
        root_row = hrow(
            make_label("Trusted Fennec Root:", 13, MUTE, 650),
            make_label(str(data.get("project_root", "")), 13, INK, 500),
            1,
            btn("Select Fennec Root…", self._pick_root, "button", "Folder"),
            btn("Recheck health", self.refresh, "button", "Refresh"),
        )
        tech.body_layout.addLayout(root_row)
        tech.body_layout.addWidget(hr())
        tech.body_layout.addWidget(
            hint(
                f"Bridge v{data.get('bridge_version', '?')}  ·  Harness Python: {data.get('interpreter', '—')} (Python {data.get('python_version', '—')})  ·  "
                f"Config hash: {str(data.get('config_hash', '—'))[:16]}  ·  Lease: {(data.get('lease') or {}).get('owner_id', 'none')}"
            )
        )

        # Provider Readiness (NEVER shows secrets!)
        prov_map = data.get("provider_readiness", {})
        if prov_map:
            tech.body_layout.addWidget(make_label("Provider Readiness (secret values are never read or displayed):", 13, INK, 650))
            for pk, pv in prov_map.items():
                tech.body_layout.addLayout(
                    hrow(
                        make_label(pk, 13, INK, 600),
                        badge("READY" if pv.get("ready") else "UNAVAILABLE", "good" if pv.get("ready") else "gray"),
                        badge("METERED" if pv.get("metered") else "FREE / LOCAL", "gold" if pv.get("metered") else "blue"),
                        hint(pv.get("note", "")),
                        1,
                    )
                )

        # Artifact paths with Open Folder buttons
        art_paths = data.get("artifact_paths", {})
        if art_paths:
            tech.body_layout.addWidget(hr())
            tech.body_layout.addWidget(make_label("Verified Artifact & Storage Paths:", 13, INK, 650))
            for ak, ap in art_paths.items():
                tech.body_layout.addLayout(
                    hrow(
                        make_label(ak, 12.5, MUTE, 600),
                        make_label(ap, 12.5, INK, 400),
                        1,
                        btn("Open", lambda p=ap: _open_local_path(p), "link"),
                    )
                )

        cmds = data.get("available_commands", [])
        if cmds:
            tech.body_layout.addWidget(hr())
            tech.body_layout.addWidget(hint("Available CLI commands: " + ", ".join(cmds)))
        ly.addWidget(tech)

        ly.addStretch(1)
        page.setLayout(ly)
        self._scroll.setWidget(page)
        self.ctx.on_health_updated(data)

    def _dismiss_walkthrough(self) -> None:
        self.ctx.prefs.set("walkthrough_dismissed", True)
        self._render_data(self._health)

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
        self.confounder_box.setStyleSheet("background:#fff6df;border:1px solid #ecc777;color:#7a4d04;padding:9px;border-radius:8px;font-weight:600;")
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
