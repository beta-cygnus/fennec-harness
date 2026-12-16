"""Fennec lab, governance, and help screens (5-10):
5. SIM Explorer (with separate Proposal Audit Log & isolation banners)
6. Retrieval Lab (installed channels, live authorized query probe, fallback labeling, swap/disable/rollback)
7. Evaluation (4-arm CRSI comparison, retrieval isolation, distinct human-only sealed scorecards)
8. Models, Budgets & Resources (requested vs verified roles, API ledger vs manual quotas, CPU/RAM/VRAM, low-memory preset)
9. Automation, Evolution-Proof Operator Controls & Recovery
10. Help & Guided Offline Walkthrough
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from fennec_desktop.theme import (
    AMBER,
    COBALT,
    CRIMSON,
    ExpandableSection,
    INK,
    MUTE,
    SafeComboBox,
    SafeDoubleSpinBox,
    SafeSpinBox,
    SimpleBarChart,
    TEAL,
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
)


# =============================================================================
# 5. SIM Explorer Screen
# =============================================================================


class SIMExplorerScreen(QWidget):
    def __init__(self, app_ctx: Any) -> None:
        super().__init__()
        self.ctx = app_ctx
        self._data: Dict[str, Any] = {}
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
                    make_label("Self-Improvement Memory (SIM) Explorer", 24, INK, 700),
                    hint("Optimizer-only root-cause diagnoses and chronological edit attempts. Strictly isolated from task solvers and Neon local notes."),
                    gap=3,
                ),
                1,
                badge("OPTIMIZER-ONLY", "blue"),
                btn("Refresh", self.refresh, "button", "Refresh"),
            )
        )

        ly.addWidget(
            card(
                hrow(
                    badge("ISOLATION VERIFIED", "good"),
                    make_label("Solver prompts, TaskMemory, exports, and caches CANNOT read SIM. Local Neon notes NEVER enter SIM automatically. Rejected edits live in the separate Proposal Audit Log.", 12.5, INK, 550, wrap=True),
                    1,
                ),
                pad=12,
                gap=4,
                style_name="offlinebanner",
            )
        )

        self.tabs = QTabWidget()

        # Tab 1: SIM Problems & Chronological Attempts
        tab_sim = QWidget()
        t1 = make_layout(True, 10, 12)
        self.sim_tree = QTreeWidget()
        self.sim_tree.setHeaderLabels(["Diagnosis / Attempt", "Store / Arm", "Policy Model", "Passed", "Fixed / Regressed", "Cost"])
        self.sim_tree.header().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.sim_tree.setMinimumHeight(240)
        self.sim_tree.itemSelectionChanged.connect(self._on_sim_selected)
        self.sim_detail = QPlainTextEdit()
        self.sim_detail.setReadOnly(True)
        self.sim_detail.setMinimumHeight(165)
        self.open_ev_btn = btn("Open Linked Evidence File", self._open_evidence, "link")
        t1.addWidget(self.sim_tree)
        t1.addLayout(hrow(heading("Selected SIM Record / Attempt Details"), 1, self.open_ev_btn))
        t1.addWidget(self.sim_detail)
        tab_sim.setLayout(t1)

        # Tab 2: Separate Proposal Audit Log (Rejected & Screened-Out)
        tab_audit = QWidget()
        t2 = make_layout(True, 10, 12)
        t2.addWidget(hint("Unchosen, rejected, and RRSI-screened-out proposals stay strictly in `proposal_audit_log` so failed shortcuts never pollute SIM."))
        self.audit_table = QTableWidget(0, 6)
        self.audit_table.setHorizontalHeaderLabels(["Manifest ID", "Store", "Round", "Status", "Reasons", "Timestamp"])
        self.audit_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.audit_table.setMinimumHeight(240)
        self.audit_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.audit_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.audit_table.itemSelectionChanged.connect(self._on_audit_selected)
        self.audit_detail = QPlainTextEdit()
        self.audit_detail.setReadOnly(True)
        self.audit_detail.setMinimumHeight(150)
        t2.addWidget(self.audit_table)
        t2.addWidget(self.audit_detail)
        tab_audit.setLayout(t2)

        self.tabs.addTab(tab_sim, "SIM Root-Cause Problems")
        self.tabs.addTab(tab_audit, "Separate Proposal Audit Log (Rejected / Screened Out)")
        ly.addWidget(self.tabs)

        ly.addStretch(1)
        page.setLayout(ly)
        scroll.setWidget(page)
        self._selected_evidence: Optional[str] = None

    def refresh(self) -> None:
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("sim", timeout=20.0),
            self._render,
            lambda err: self.sim_detail.setPlainText(f"SIM read error: {err}"),
        )

    def _render(self, data: Dict[str, Any]) -> None:
        self._data = data or {}
        self.sim_tree.clear()
        probs = data.get("problems", [])
        self.tabs.setTabText(0, f"SIM Root-Cause Problems ({len(probs)})")
        if not probs:
            self.sim_detail.setPlainText(data.get("error") or "No SIM records found yet. Run an offline evolution replay to populate SIM.")
        for p in probs:
            atts = p.get("attempts", [])
            parent = QTreeWidgetItem(
                [
                    f"[{p.get('problem_id','')}] {short_text(p.get('diagnosis',''), 64)}",
                    p.get("source_store", ""),
                    atts[-1].get("policy_version", "") if atts else "—",
                    f"{len(atts)} attempts",
                    "",
                    "",
                ]
            )
            parent.setData(0, Qt.UserRole, p)
            for a in atts:
                child = QTreeWidgetItem(
                    [
                        f"  Round {a.get('round')} · patch {str(a.get('patch_hash',''))[:10]}",
                        a.get("domain", ""),
                        a.get("policy_version", ""),
                        f"{a.get('passed')}/{a.get('total')}",
                        f"+{len(a.get('fixed_ids',[]))} fixed / -{len(a.get('regressed_ids',[]))} reg / {len(a.get('missed_ids',[]))} miss",
                        f"${float(a.get('cost', 0.0)):.4f}",
                    ]
                )
                child.setData(0, Qt.UserRole, a)
                parent.addChild(child)
            self.sim_tree.addTopLevelItem(parent)
            parent.setExpanded(True)

        audits = data.get("proposal_audit_log", [])
        self.tabs.setTabText(1, f"Separate Proposal Audit Log ({len(audits)})")
        self.audit_table.setRowCount(len(audits))
        for i, a in enumerate(audits):
            vals = [
                a.get("manifest_id", ""),
                a.get("source_store", ""),
                str(a.get("round", "")),
                a.get("status", ""),
                ", ".join(a.get("reasons", [])),
                str(a.get("timestamp_utc", ""))[:19],
            ]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                it.setData(Qt.UserRole, a)
                self.audit_table.setItem(i, c, it)

    def _on_sim_selected(self) -> None:
        items = self.sim_tree.selectedItems()
        if not items:
            return
        obj = items[0].data(0, Qt.UserRole) or {}
        self._selected_evidence = obj.get("evidence_uri")
        self.sim_detail.setPlainText(json.dumps(obj, indent=2, ensure_ascii=False))

    def _on_audit_selected(self) -> None:
        row = self.audit_table.currentRow()
        if row < 0:
            return
        it = self.audit_table.item(row, 0)
        if it:
            self.audit_detail.setPlainText(json.dumps(it.data(Qt.UserRole), indent=2, ensure_ascii=False))

    def _open_evidence(self) -> None:
        if not self._selected_evidence or not self.ctx.adapter.project_root:
            return
        p = self.ctx.adapter.project_root / self._selected_evidence
        if p.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
        else:
            QMessageBox.information(self, "Evidence Path", f"Referenced evidence URI:\n{p}")


# =============================================================================
# 6. Retrieval Lab Screen
# =============================================================================


class RetrievalLabScreen(QWidget):
    def __init__(self, app_ctx: Any) -> None:
        super().__init__()
        self.ctx = app_ctx
        self._status: Dict[str, Any] = {}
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
                    make_label("Retrieval Lab", 24, INK, 700),
                    hint("Inspect installed lexical & local ONNX dense channels, run authorized train_memory probes, compare profiles, and roll back safely."),
                    gap=3,
                ),
                1,
                btn("Rollback Champion", self._rollback_champion, "button"),
                btn("Disable Dense (Low-Mem)", self._disable_dense, "button"),
                btn("Refresh", self.refresh, "button", "Refresh"),
            )
        )

        # Channels & Champion Status Card
        self.channels_box = card(heading("Installed Channels, Versions & Champion State"), hint("Loading retrieval status…"), pad=16, gap=8)
        ly.addWidget(self.channels_box)

        # Interactive Authorized Query Probe
        self.ds_combo = SafeComboBox()
        self.ds_combo.addItems(["banking77", "symptom2disease", "ledgar_legal", "qnli_source", "scitail", "financial_phrasebank", "ag_news", "go_emotions", "tweeteval_hate", "amazon5"])
        self.prof_combo = SafeComboBox()
        self.prof_combo.addItems(["hybrid_word_dense", "lexical_optimized", "legacy_bm25_char4", "dense_only", "hybrid_all", "lexical_word_only", "lexical_char_only"])
        self.topk_spin = SafeSpinBox()
        self.topk_spin.setRange(1, 10)
        self.topk_spin.setValue(4)
        self.query_edit = QLineEdit("I think I see a withdraw I did not make.")
        self.sim_fallback_chk = QCheckBox("Simulate missing dense weights (verify FALLBACK / DEGRADED label)")

        self.fallback_banner = QLabel("")
        self.fallback_banner.setWordWrap(True)
        self.fallback_banner.setVisible(False)
        self.fallback_banner.setStyleSheet("background:#FCEEEF;border:1px solid #E8C0C6;color:#9E2F40;padding:10px;border-radius:10px;font-weight:700;")

        self.probe_meta = hint("Queries search ONLY authorized per-dataset `train_memory` records. Diagnostic scores never leak into solver prompts.")
        self.hits_table = QTableWidget(0, 5)
        self.hits_table.setHorizontalHeaderLabels(["Rank", "Stable ID", "Fused Score", "Per-Channel Scores", "Per-Channel Ranks"])
        self.hits_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.hits_table.setMinimumHeight(150)
        self.hits_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.prompt_preview = QPlainTextEdit()
        self.prompt_preview.setReadOnly(True)
        self.prompt_preview.setMaximumHeight(130)

        ly.addWidget(
            card(
                hrow(heading("Live Scoped Retrieval Probe (Authorized train_memory Only)"), 1, btn("Swap Active Champion to Selected Profile", self._swap_profile, "button"), btn("Run Probe ($0)", self._run_probe, "primary", "Play")),
                hrow(
                    labeled_field("Dataset", self.ds_combo),
                    labeled_field("Profile", self.prof_combo),
                    labeled_field("Top K", self.topk_spin),
                ),
                labeled_field("Unlabeled Query Text", self.query_edit),
                self.sim_fallback_chk,
                self.fallback_banner,
                self.probe_meta,
                self.hits_table,
                labeled_field("Prompt-Safe Rendered Block (Zero Diagnostic Metadata)", self.prompt_preview),
                pad=16,
                gap=8,
            )
        )

        # Matched Evolve Comparison Table (Lexical vs Dense vs Hybrid)
        self.comp_table = QTableWidget(0, 7)
        self.comp_table.setHorizontalHeaderLabels(["Profile", "Stage", "Evolve kNN-Acc", "Evolve Hit@K", "Live gpt-6.2-astra Acc", "Retrieval p95 (ms)", "Degraded"])
        self.comp_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.comp_table.setMinimumHeight(160)
        self.comp_table.setEditTriggers(QTableWidget.NoEditTriggers)
        ly.addWidget(card(heading("Measured Lexical vs Dense vs Hybrid Comparison (Matched Evolve Cases)"), self.comp_table, pad=16, gap=8))

        ly.addStretch(1)
        page.setLayout(ly)
        scroll.setWidget(page)

    def refresh(self) -> None:
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("retrieval_status", timeout=25.0),
            self._render_status,
            lambda err: self.probe_meta.setText(f"Retrieval status error: {err}"),
        )

    def _render_status(self, data: Dict[str, Any]) -> None:
        self._status = data or {}
        cl = self.channels_box.layout()
        while cl.count() > 1:
            it = cl.takeAt(1)
            if it.widget():
                it.widget().deleteLater()
            elif it.layout():
                while it.layout().count():
                    sub = it.layout().takeAt(0)
                    if sub.widget():
                        sub.widget().deleteLater()

        if data.get("is_fixture"):
            cl.addWidget(hint(data.get("error", "Disconnected")))
            return

        champ = (data.get("champion_state") or {}).get("active") or {}
        prev = (data.get("champion_state") or {}).get("previous") or {}
        cl.addLayout(
            hrow(
                badge(f"ACTIVE CHAMPION: {champ.get('candidate_id', champ.get('profile_name', data.get('configured_active_profile')))}", "good"),
                badge(f"ROLLBACK READY: {prev.get('candidate_id', prev.get('profile_name', 'none'))}", "gray"),
                badge(f"FALLBACK: {data.get('fallback_profile', 'lexical_optimized')}", "blue"),
                make_label(f"Disk Index: {float(data.get('disk_bytes', 0)) / 1024.0:.1f} KB", 12.5, MUTE, 600),
                1,
            )
        )
        cl.addWidget(hint(data.get("isolation_note", "")))
        cl.addWidget(hr())
        for cname, cinfo in data.get("channels", {}).items():
            st = cinfo.get("status", "unknown")
            tone = "good" if st == "available" else ("gold" if "disabled" in st else "gray")
            det = hint(cinfo.get("detail", ""))
            row_ch = hrow(make_label(cname, 13, INK, 650), badge(st.upper(), tone), det)
            row_ch.setStretch(2, 1)
            cl.addLayout(row_ch)

        # Populate matched comparison table from Phase 2 offline + live finalists
        rows: List[List[str]] = []
        p2_full = (data.get("phase2_summary") or {}).get("full_evolve_results") or {}
        live_fin = (data.get("live_finalists_summary") or {}).get("finalists") or {}
        for key, label_stage in [
            ("legacy_bm25_char4", "Phase 0 Legacy Baseline"),
            ("lexical_word_only", "Phase 1 Tuned Word BM25F"),
            ("lexical_optimized", "Phase 1 Frozen Lexical Champion"),
            ("dense_only_balanced_q2", "Phase 2 Local ONNX Dense-Only"),
            ("hybrid_word_dense_minmax", "Phase 2 Hybrid (Word BM25F + Dense) ★"),
            ("hybrid_all_balanced_q2", "Phase 2 Hybrid All-3 (Balanced q=2)"),
        ]:
            off = p2_full.get(key) or {}
            lv = live_fin.get(key) or {}
            if not off and not lv:
                continue
            rows.append(
                [
                    key,
                    label_stage,
                    f"{off['macro_knn_acc_pct']:.2f}%" if "macro_knn_acc_pct" in off else "—",
                    f"{off['macro_hit_at_k_pct']:.2f}%" if "macro_hit_at_k_pct" in off else "—",
                    f"{lv['micro_accuracy_pct']:.2f}% ({lv['passed']}/{lv['total']})" if "micro_accuracy_pct" in lv else "Not run live",
                    f"{lv.get('retrieval_p95_ms', off.get('p95_ms', 0.0)):.2f}",
                    str(lv.get("degraded_count", off.get("degraded_count", 0))),
                ]
            )
        self.comp_table.setRowCount(len(rows))
        for i, rv in enumerate(rows):
            for c, val in enumerate(rv):
                self.comp_table.setItem(i, c, QTableWidgetItem(val))

    def _run_probe(self) -> None:
        payload = {
            "dataset": self.ds_combo.currentText(),
            "query_text": self.query_edit.text().strip(),
            "profile_name": self.prof_combo.currentText(),
            "top_k": int(self.topk_spin.value()),
            "simulate_missing_dense": self.sim_fallback_chk.isChecked(),
        }
        self.probe_meta.setText("Running scoped retrieval probe off GUI thread…")
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("retrieval_probe", payload, timeout=45.0),
            self._show_probe,
            lambda err: self.probe_meta.setText(f"Probe error: {err}"),
        )

    def _show_probe(self, res: Dict[str, Any]) -> None:
        if not res.get("ok"):
            self.probe_meta.setText(res.get("error", "Probe failed"))
            return
        if res.get("degraded_fallback"):
            self.fallback_banner.setText(
                f"FALLBACK / DEGRADED RESULT — Requested '{res['requested_profile']}' fell back to '{res['fallback_profile']}' "
                f"(reason: {res.get('fallback_reason')}). Never report fallback output as dense performance."
            )
            self.fallback_banner.setVisible(True)
        else:
            self.fallback_banner.setVisible(False)

        self.probe_meta.setText(
            f"Profile: {res['requested_profile']}  ·  Tokens: {res['estimated_tokens']}  ·  Latency: {res['total_ms']} ms  ·  "
            f"Route weights: {res['route']['channel_weights']}  ·  Index versions: {res['index_versions']}  ·  "
            f"RAM: {res['memory_summary'].get('process_ram_mb', 0)} MB"
        )
        cands = res.get("candidates", [])
        self.hits_table.setRowCount(len(cands))
        for i, c in enumerate(cands):
            vals = [str(c["rank"]), c["stable_id"], f"{c['fused_score']:.4f}", json.dumps(c["channel_scores"]), json.dumps(c["channel_ranks"])]
            for col_i, v in enumerate(vals):
                self.hits_table.setItem(i, col_i, QTableWidgetItem(v))
        self.prompt_preview.setPlainText(res.get("prompt_block") or "(Abstained — 0 exemplars rendered)")

    def _swap_profile(self) -> None:
        prof = self.prof_combo.currentText()
        if QMessageBox.question(self, "Swap Retrieval Profile", f"Atomically swap active retrieval champion to '{prof}'? Previous champion stays saved for rollback.", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.run_cli(["retrieval", "swap", "--profile", prof], timeout=20.0),
            lambda r: (self.ctx.toast(f"Swapped to {prof}" if r[0] == 0 else r[2]), self.refresh()),
            lambda err: QMessageBox.warning(self, "Swap Error", err),
        )

    def _disable_dense(self) -> None:
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.run_cli(["retrieval", "disable", "--channel", "dense_vector"], timeout=20.0),
            lambda r: (self.ctx.toast("Dense disabled -> lexical_optimized" if r[0] == 0 else r[2]), self.refresh()),
            lambda err: QMessageBox.warning(self, "Disable Error", err),
        )

    def _rollback_champion(self) -> None:
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.run_cli(["retrieval", "rollback", "--scope", "champion"], timeout=20.0),
            lambda r: (self.ctx.toast("Rolled back retrieval champion" if r[0] == 0 else r[1]), self.refresh()),
            lambda err: QMessageBox.warning(self, "Rollback Error", err),
        )


# =============================================================================
# 7. Evaluation & Human-Only Sealed Scorecards Screen
# =============================================================================


class EvaluationScreen(QWidget):
    def __init__(self, app_ctx: Any) -> None:
        super().__init__()
        self.ctx = app_ctx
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
                    make_label("Evaluation & Sealed Scorecards", 24, INK, 700),
                    hint("Compare 4-arm CRSI transfer under matched budgets separately from retrieval-evolution studies. Sealed scorecards are strictly human-only."),
                    gap=3,
                ),
                1,
                btn("Refresh", self.refresh, "button", "Refresh"),
            )
        )

        self.tabs = QTabWidget()

        # Tab 1: Fixed-Retrieval 4-Arm CRSI Memory Comparison
        tab1 = QWidget()
        t1 = make_layout(True, 12, 14)
        self.arms_chart_box = card(heading("4-Arm CRSI Transfer — Held-Out Accuracy After Optimization (Fixed Baseline Retrieval)"), hint("Loading…"), pad=14)
        self.arms_table = QTableWidget(0, 7)
        self.arms_table.setHorizontalHeaderLabels(["Arm", "SIM Mode", "Before", "After", "Gain", "95% Paired CI", "Stage Spend"])
        self.arms_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.arms_table.setMinimumHeight(165)
        self.arms_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.arms_note = hint("")
        t1.addWidget(self.arms_chart_box)
        t1.addWidget(self.arms_table)
        t1.addWidget(self.arms_note)
        tab1.setLayout(t1)

        # Tab 2: Retrieval Isolation Study (Frozen Prompts & Rubrics)
        tab2 = QWidget()
        t2 = make_layout(True, 12, 14)
        self.ret_study_note = hint("")
        self.ret_table = QTableWidget(0, 7)
        self.ret_table.setHorizontalHeaderLabels(["Finalist", "Live Accuracy", "Gain vs Legacy", "Paired 95% CI", "Worst Dataset", "Live Cost", "Gate"])
        self.ret_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.ret_table.setMinimumHeight(180)
        self.ret_table.setEditTriggers(QTableWidget.NoEditTriggers)
        t2.addWidget(self.ret_study_note)
        t2.addWidget(self.ret_table)
        tab2.setLayout(t2)

        # Tab 3: Distinct Human-Only Sealed Scorecards View (ZERO tuning/promotion buttons!)
        tab3 = QWidget()
        t3 = make_layout(True, 12, 14)
        self.sealed_banner = card(
            hrow(badge("HUMAN-ONLY SEALED VIEW", "purple"), badge("NO TUNING / NO OPTIMIZER ACCESS", "bad"), make_label("Read-only confirmation scorecards", 14, "#4b2b75", 700), 1),
            hint("Held-out examples, labels, and traces are blocked from Builder, Optimizer, SIM, and Search. No button here may select a winner or create a tuning prompt."),
            pad=13,
            gap=5,
            style_name="sealedcard",
        )
        self.scorecard_combo = SafeComboBox()
        self.scorecard_combo.currentIndexChanged.connect(self._show_selected_scorecard)
        self.scorecard_md = QPlainTextEdit()
        self.scorecard_md.setReadOnly(True)
        self.scorecard_md.setMinimumHeight(340)
        t3.addWidget(self.sealed_banner)
        t3.addLayout(hrow(make_label("Published Scorecard:", 13, MUTE, 650), self.scorecard_combo, 1))
        t3.addWidget(self.scorecard_md)
        tab3.setLayout(t3)

        self.tabs.addTab(tab1, "4-Arm CRSI Transfer (Fixed Retrieval)")
        self.tabs.addTab(tab2, "Retrieval Isolation / Evolution")
        self.tabs.addTab(tab3, "Human-Only Sealed Scorecards")
        ly.addWidget(self.tabs)

        ly.addStretch(1)
        page.setLayout(ly)
        scroll.setWidget(page)
        self._scorecards: List[Dict[str, Any]] = []

    def refresh(self) -> None:
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("evaluation", timeout=20.0),
            self._render,
            lambda err: self.arms_note.setText(f"Evaluation read error: {err}"),
        )

    def _render(self, data: Dict[str, Any]) -> None:
        if not data or data.get("is_fixture"):
            self.arms_note.setText(data.get("error", "Disconnected"))
            return
        crsi = data.get("fixed_retrieval_crsi_study") or {}
        arms = crsi.get("arms") or {}
        cl = self.arms_chart_box.layout()
        while cl.count() > 1:
            it = cl.takeAt(1)
            if it.widget():
                it.widget().deleteLater()
        if arms:
            bars = []
            for k, title in [("cold_start", "Cold Start"), ("harness_transfer", "Harness Transfer"), ("problem_only", "Problem-Only"), ("full_sim", "Full SIM")]:
                a = arms.get(k)
                if not a:
                    continue
                after = float(a.get("held_out_after_pct", 0.0))
                bars.append((k, after, title, f"{after:.2f}% ({a.get('held_out_gain_pts', 0):+.2f} pts)", TEAL if k == "full_sim" else COBALT))
            cl.addWidget(SimpleBarChart(bars, max_val=100.0))

        self.arms_table.setRowCount(len(arms))
        for i, (k, a) in enumerate(arms.items()):
            ci = a.get("held_out_paired_ci95") or {}
            ci_txt = f"[{ci.get('ci95_low',0)*100:+.1f}, {ci.get('ci95_high',0)*100:+.1f}]" if ci else "—"
            vals = [k, str(a.get("sim_mode", "")), f"{a.get('held_out_before_pct',0):.2f}%", f"{a.get('held_out_after_pct',0):.2f}%", f"{a.get('held_out_gain_pts',0):+.2f} pts", ci_txt, f"${float(a.get('stage_cost_usd',0)):.4f}"]
            for c, v in enumerate(vals):
                self.arms_table.setItem(i, c, QTableWidgetItem(v))
        self.arms_note.setText(crsi.get("note", ""))

        # Retrieval isolation tab
        rs = data.get("retrieval_isolation_study") or {}
        self.ret_study_note.setText(f"{rs.get('note', '')}  ·  Policy: {rs.get('policy_model_verified', '—')}  ·  Promoted: {rs.get('promoted_champion_id', '—')}")
        fins = rs.get("finalists") or {}
        conts = rs.get("contrasts_vs_legacy") or {}
        self.ret_table.setRowCount(len(fins))
        for i, (fid, f) in enumerate(fins.items()):
            c = conts.get(fid)
            ci_s = "baseline" if not c else f"[{c['paired_ci95']['ci95_low']*100:+.2f}, {c['paired_ci95']['ci95_high']*100:+.2f}]"
            w = c["worst_dataset_regression"] if c else None
            worst_s = "—" if not w else f"{w['dataset']} ({w['diff_pts']:+.1f})"
            vals = [fid, f"{f['micro_accuracy_pct']:.2f}% ({f['passed']}/{f['total']})", "baseline" if not c else f"{c['gain_pts_vs_legacy']:+.2f} pts", ci_s, worst_s, f"${f['cost_usd']:.4f}", "baseline" if not c else ("PASS" if c["meets_promotion_gate"] else "experimental")]
            for col_i, v in enumerate(vals):
                self.ret_table.setItem(i, col_i, QTableWidgetItem(v))

        # Human-only sealed scorecards
        self._scorecards = list(data.get("sealed_scorecards_human_only", []))
        self.scorecard_combo.blockSignals(True)
        self.scorecard_combo.clear()
        for sc in self._scorecards:
            tag_s = "[SEALED HUMAN-ONLY] " if sc.get("contains_sealed_results") else "[EVOLVE SCORECARD] "
            self.scorecard_combo.addItem(tag_s + sc["name"])
        self.scorecard_combo.blockSignals(False)
        self._show_selected_scorecard()

    def _show_selected_scorecard(self) -> None:
        idx = self.scorecard_combo.currentIndex()
        if 0 <= idx < len(self._scorecards):
            self.scorecard_md.setPlainText(self._scorecards[idx]["markdown"])


# =============================================================================
# 8. Models, Budgets & Resources Screen
# =============================================================================


class ModelsBudgetsScreen(QWidget):
    def __init__(self, app_ctx: Any) -> None:
        super().__init__()
        self.ctx = app_ctx
        self._data: Dict[str, Any] = {}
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

        self.low_mem_btn = btn("Toggle Low-Memory Preset (1 Worker, Lexical-Only)", self._toggle_low_mem, "button", "Shield")
        ly.addLayout(
            hrow(
                vcol(
                    make_label("Models, Budgets & Resources", 24, INK, 700),
                    hint("Requested vs verified provider identities, atomic SQLite API spend ledger, and live PC compute caps."),
                    gap=3,
                ),
                1,
                self.low_mem_btn,
                btn("Refresh", self.refresh, "button", "Refresh"),
            )
        )

        # Roles Table
        self.roles_table = QTableWidget(0, 7)
        self.roles_table.setHorizontalHeaderLabels(["Role", "Owner", "Provider", "Requested Model", "Verified Model", "Status", "Handoff Needed?"])
        self.roles_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.roles_table.setMinimumHeight(195)
        self.roles_table.setEditTriggers(QTableWidget.NoEditTriggers)
        ly.addWidget(
            card(
                heading("Role Bindings (Requested vs Verified Reported Separately — Aliases Are Never Proof of Identity)"),
                self.roles_table,
                hint("Outer coordinator stays Gemini 4 Neon (host session) per owner override; inner optimizer (proposer/selector) is verified live on Azure gpt-6.2-sol-2026-11-17."),
                pad=16,
                gap=8,
            )
        )

        # Budget Ledger Card (Estimated / Reserved / Settled / Remaining Separate!)
        self.budget_summary = make_label("", 15, INK, 700, wrap=True)
        self.budget_sub_note = hint("")
        self.res_table = QTableWidget(0, 7)
        self.res_table.setHorizontalHeaderLabels(["Reservation ID", "Run ID", "Status", "Reserved ($)", "Settled ($)", "In / Out Toks", "Created (UTC)"])
        self.res_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.res_table.setMinimumHeight(175)
        self.res_table.setEditTriggers(QTableWidget.NoEditTriggers)
        ly.addWidget(
            card(
                hrow(heading("Authoritative API Spending Ledger (SQLite WAL)"), 1, badge("HARD CEILINGS: $2.50/run · $25/day", "bad")),
                self.budget_summary,
                self.budget_sub_note,
                self.res_table,
                pad=16,
                gap=8,
            )
        )

        # Host Resources Card
        self.res_info = make_label("", 13.5, INK, 550, wrap=True)
        ly.addWidget(card(heading("Host Compute, RAM, GPU VRAM & Concurrency Limits"), self.res_info, pad=16, gap=8))

        ly.addStretch(1)
        page.setLayout(ly)
        scroll.setWidget(page)

    def refresh(self) -> None:
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("models_budgets", timeout=20.0),
            self._render,
            lambda err: self.budget_summary.setText(f"Read error: {err}"),
        )

    def _render(self, data: Dict[str, Any]) -> None:
        self._data = data or {}
        if data.get("is_fixture"):
            self.budget_summary.setText(data.get("error", "Disconnected"))
            return
        roles = data.get("roles", {})
        self.roles_table.setRowCount(len(roles))
        for i, (rname, r) in enumerate(roles.items()):
            vals = [
                rname,
                str(r.get("owned_by", "")),
                str(r.get("provider", "")),
                str(r.get("requested_model_id", "")),
                str(r.get("verified_model_id") or "UNVERIFIED"),
                str(r.get("verification_status", "")),
                "HOST HANDOFF REQUIRED" if r.get("handoff_required") else "No",
            ]
            for c, v in enumerate(vals):
                self.roles_table.setItem(i, c, QTableWidgetItem(v))

        b = data.get("api_budget_ledger", {})
        self.budget_summary.setText(
            f"UTC Day {b.get('utc_day')}  |  Open Reserved: ${b.get('reserved_open_usd', 0.0):.4f}  |  "
            f"Settled: ${b.get('settled_usd', 0.0):.4f}  |  Remaining Today: ${b.get('remaining_day_usd', 0.0):.4f} / ${b.get('daily_cap_usd', 25.0):.2f}  |  "
            f"Per-Run Cap: ${b.get('per_run_cap_usd', 2.5):.2f}  |  Day Calls: {b.get('day_calls', 0)}"
        )
        self.budget_sub_note.setText(data.get("manual_subscription_note", ""))
        recs = b.get("recent_reservations", [])
        self.res_table.setRowCount(len(recs))
        for i, x in enumerate(recs):
            vals = [
                str(x.get("reservation_id", "")),
                str(x.get("run_id", "")),
                str(x.get("status", "")),
                f"${float(x.get('reserved_usd', 0.0)):.4f}",
                f"${float(x.get('actual_usd', 0.0)):.4f}",
                f"{x.get('actual_input_tokens', 0)} / {x.get('actual_output_tokens', 0)}",
                str(x.get("created_utc", ""))[:19],
            ]
            for c, v in enumerate(vals):
                self.res_table.setItem(i, c, QTableWidgetItem(v))

        hr_info = data.get("host_resources", {})
        gpu = hr_info.get("gpu") or {}
        rl = data.get("resource_limits", {})
        low_m = bool(rl.get("low_memory_safe_mode", False))
        self.low_mem_btn.setText("Disable Low-Memory Preset" if low_m else "Enable Low-Memory Preset (1 Worker, Lexical-Only)")
        gpu_txt = f"{gpu.get('name')} ({gpu.get('vram_free_mb')} / {gpu.get('vram_total_mb')} MiB free)" if gpu.get("available") else "None detected"
        self.res_info.setText(
            f"CPU: {hr_info.get('cpu_logical')} logical cores  ·  "
            f"RAM: {hr_info.get('ram_avail_gb')} GB available / {hr_info.get('ram_total_gb')} GB total ({hr_info.get('ram_used_pct', 0):.0f}% used)\n"
            f"GPU VRAM: {gpu_txt}\n"
            f"Configured Caps: max_parallel_workers={rl.get('max_parallel_workers')}, max_wall_run={rl.get('max_wall_seconds_per_run')}s, "
            f"max_wall_task={rl.get('max_wall_seconds_per_task')}s, Low-Memory Safe Mode={'ON' if low_m else 'OFF'}"
        )

    def _toggle_low_mem(self) -> None:
        cur = bool((self._data.get("resource_limits") or {}).get("low_memory_safe_mode", False))
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("set_control", {"key": "low_memory_safe_mode", "value": not cur}),
            lambda _: (self.ctx.toast("Low-Memory Safe Mode " + ("OFF" if cur else "ON")), self.refresh()),
            lambda err: QMessageBox.warning(self, "Control Error", err),
        )


# =============================================================================
# 9. Automation, Evolution-Proof Operator Controls & Recovery Screen
# =============================================================================


class AutomationControlsScreen(QWidget):
    def __init__(self, app_ctx: Any) -> None:
        super().__init__()
        self.ctx = app_ctx
        self._data: Dict[str, Any] = {}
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
                    make_label("Automation, Operator Controls & Recovery", 24, INK, 700),
                    hint("Researched agent control-plane safeguards (Persistent Mode, Circuit Breaker, Observer Lock, Dry-Run, Kill Switch) — strictly uneditable by evolution."),
                    gap=3,
                ),
                1,
                badge("PROTECTED · UNEDITABLE BY EVOLUTION", "bad"),
                btn("Reconnect / Refresh", self.refresh, "button", "Refresh"),
            )
        )

        # Evolution-Proof Operator Controls Card (concise checkbox titles + wrapped hints so compact mode has zero overflow)
        self.chk_persistent = QCheckBox("Persistent Mode — background workers survive closing the UI")
        self.chk_observer = QCheckBox("Read-Only Observer Lock — blocks launches, swaps, and mutations")
        self.chk_dry_run = QCheckBox("Dry-Run / Shadow Preview Mode — validate diffs with zero spend")
        self.chk_hitl = QCheckBox("Require Live Approval Gate (HITL) — mandatory cost confirmation")
        self.chk_low_mem = QCheckBox("Low-Memory Safe Mode — 1 worker, lazy loading, lexical-only")
        self.chk_redact = QCheckBox("Audit Redaction && Zero-Leak Export Guard (LOCKED ON)")
        self.chk_redact.setChecked(True)
        self.chk_redact.setEnabled(False)

        self.spin_cb_fail = SafeSpinBox()
        self.spin_cb_fail.setRange(1, 20)
        self.spin_cb_fail.setValue(3)
        self.spin_hourly = SafeDoubleSpinBox()
        self.spin_hourly.setRange(0.0, 25.0)
        self.spin_hourly.setDecimals(2)
        self.spin_hourly.setValue(5.0)
        self.spin_ram = SafeSpinBox()
        self.spin_ram.setRange(50, 96)
        self.spin_ram.setValue(88)

        self.cb_status_lbl = make_label("Circuit Breaker: CLOSED", 13.5, TEAL, 700)

        ctrl_card = card(
            hrow(heading("Evolution-Proof Runtime Safeguards (control/operator_policy.json)"), 1, btn("Reset Circuit Breaker", self._reset_breaker), btn("Apply Controls", self._save_controls, "primary", "Shield")),
            self.chk_persistent,
            self.chk_observer,
            self.chk_dry_run,
            self.chk_hitl,
            self.chk_low_mem,
            self.chk_redact,
            hr(),
            hrow(
                labeled_field("Circuit Breaker Max Failures", self.spin_cb_fail, "Trips OPEN and pauses dispatch after N consecutive worker errors."),
                labeled_field("Hourly Spend Velocity Cap ($/hr)", self.spin_hourly, "Additional velocity guard inside the $25/UTC day owner ceiling."),
                labeled_field("Host RAM Watchdog (%)", self.spin_ram, "Blocks heavy dense/multi-worker launch when host RAM exceeds this percent."),
            ),
            hrow(self.cb_status_lbl, 1, btn("Graceful Pause / Resume", self._toggle_pause), btn("Emergency Kill Switch", self._kill_all, "killswitch", "Stop")),
            pad=16,
            gap=8,
        )
        ly.addWidget(ctrl_card)

        # Scheduler, Checkpoints & Jobs Card
        self.sched_info = hint("")
        self.ckpt_view = QPlainTextEdit()
        self.ckpt_view.setReadOnly(True)
        self.ckpt_view.setMaximumHeight(160)
        self.jobs_table = QTableWidget(0, 5)
        self.jobs_table.setHorizontalHeaderLabels(["Job ID", "Type", "Status", "Attempts", "Last Error"])
        self.jobs_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.jobs_table.setMinimumHeight(130)
        self.jobs_table.setEditTriggers(QTableWidget.NoEditTriggers)
        ly.addWidget(
            card(
                hrow(heading("Scheduler Ownership, Durable Checkpoint & Queue"), 1, badge("RECURRING SCHEDULES OFF BY DEFAULT", "gray")),
                self.sched_info,
                labeled_field("Latest Recovery Checkpoint (state/latest_checkpoint.json)", self.ckpt_view),
                self.jobs_table,
                pad=16,
                gap=8,
            )
        )

        ly.addStretch(1)
        page.setLayout(ly)
        scroll.setWidget(page)

    def refresh(self) -> None:
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("automation", timeout=20.0),
            self._render,
            lambda err: self.sched_info.setText(f"Automation read error: {err}"),
        )

    def _render(self, data: Dict[str, Any]) -> None:
        self._data = data or {}
        if data.get("is_fixture"):
            self.sched_info.setText(data.get("error", "Disconnected"))
            return
        op = data.get("operator_policy") or {}
        c = op.get("controls") or {}
        cb = op.get("circuit_breaker") or {}
        self.chk_persistent.setChecked(bool(c.get("persistent_mode", False)))
        self.chk_observer.setChecked(bool(c.get("read_only_observer_mode", False)))
        self.chk_dry_run.setChecked(bool(c.get("dry_run_mode", False)))
        self.chk_hitl.setChecked(bool(c.get("require_live_approval_gate", True)))
        self.chk_low_mem.setChecked(bool(c.get("low_memory_safe_mode", False)))
        self.spin_cb_fail.setValue(int(c.get("circuit_breaker_max_consecutive_failures", 3)))
        self.spin_hourly.setValue(float(c.get("max_spend_usd_per_hour", 5.0)))
        self.spin_ram.setValue(int(c.get("ram_watchdog_max_pct", 88)))

        st = str(cb.get("state", "CLOSED"))
        self.cb_status_lbl.setText(f"Circuit Breaker: {st}  (consecutive failures: {cb.get('consecutive_failures', 0)}, reason: {cb.get('last_trip_reason') or 'none'})  ·  Engine Paused: {data.get('paused')}")
        self.cb_status_lbl.setStyleSheet(f"color:{CRIMSON if st == 'OPEN' else TEAL};font-size:13.5px;font-weight:700;")

        self.sched_info.setText(
            f"Authoritative Scheduler Owner: {data.get('scheduler_authoritative_owner')}\n"
            f"Recurring Runs Enabled: {data.get('recurring_runs_enabled')}  ·  Startup Services Enabled: {data.get('startup_services_enabled')}  ·  "
            f"Cron template: {(data.get('schedule_config') or {}).get('cron_utc', '0 * * * *')} (prepared, unactivated)"
        )
        self.ckpt_view.setPlainText(json.dumps(data.get("latest_checkpoint") or {}, indent=2, ensure_ascii=False))
        jobs = data.get("recent_jobs", [])
        self.jobs_table.setRowCount(len(jobs))
        for i, j in enumerate(jobs):
            vals = [str(j.get("job_id")), str(j.get("job_type")), str(j.get("status")), f"{j.get('attempts')}/{j.get('max_attempts')}", str(j.get("last_error") or "")]
            for col_i, v in enumerate(vals):
                self.jobs_table.setItem(i, col_i, QTableWidgetItem(v))

    def _save_controls(self) -> None:
        updates = [
            ("persistent_mode", self.chk_persistent.isChecked()),
            ("read_only_observer_mode", self.chk_observer.isChecked()),
            ("dry_run_mode", self.chk_dry_run.isChecked()),
            ("require_live_approval_gate", self.chk_hitl.isChecked()),
            ("low_memory_safe_mode", self.chk_low_mem.isChecked()),
            ("circuit_breaker_max_consecutive_failures", int(self.spin_cb_fail.value())),
            ("max_spend_usd_per_hour", float(self.spin_hourly.value())),
            ("ram_watchdog_max_pct", int(self.spin_ram.value())),
        ]

        def _apply() -> Dict[str, Any]:
            last = {}
            for k, v in updates:
                last = self.ctx.adapter.call("set_control", {"key": k, "value": v})
            return last

        self.ctx.runner.submit(
            _apply,
            lambda _: (self.ctx.toast("Saved evolution-proof operator controls"), self.refresh()),
            lambda err: QMessageBox.warning(self, "Save Error", err),
        )

    def _reset_breaker(self) -> None:
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("reset_breaker"),
            lambda _: (self.ctx.toast("Circuit breaker reset to CLOSED"), self.refresh()),
            lambda err: QMessageBox.warning(self, "Reset Error", err),
        )

    def _toggle_pause(self) -> None:
        paused = bool(self._data.get("paused", False))
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("pause", {"paused": not paused, "reason": "automation_screen_toggle"}),
            lambda _: (self.ctx.toast("Resumed" if paused else "Paused"), self.refresh()),
            lambda err: QMessageBox.warning(self, "Pause Error", err),
        )

    def _kill_all(self) -> None:
        if QMessageBox.question(self, "Emergency Kill Switch", "Pause engine and terminate all active Fennec workers now?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.ctx.runner.submit(
            lambda: self.ctx.adapter.call("emergency_stop", {"reason": "automation_kill_switch"}),
            lambda _: (self.ctx.toast("Emergency stop engaged"), self.refresh()),
            lambda err: QMessageBox.warning(self, "Kill Switch Error", err),
        )


# =============================================================================
# 10. Help & Guided Offline Walkthrough Screen
# =============================================================================


class HelpScreen(QWidget):
    def __init__(self, app_ctx: Any) -> None:
        super().__init__()
        self.ctx = app_ctx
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
                    make_label("Help, Field Guide & Glossary", 24, INK, 700),
                    hint("Press F1 on any screen to open the matching interactive lesson in Fennec-Tutorial.html."),
                    gap=3,
                ),
                1,
                btn("Open Interactive Tutorial (F1)", self.ctx.open_tutorial, "primary", "Help"),
            )
        )

        ly.addWidget(
            card(
                heading("1. Safe 3-Minute Offline Walkthrough ($0 Spend)"),
                hint(
                    "Step 1 — Home: Confirm Connected (WAL v1) and Budget Remaining. Notice whether Persistent Mode is OFF (runs stop on close) or ON (runs continue detached).\n"
                    "Step 2 — Run History: Click any real run (e.g., `retrieval_live_finalists_gpt-6.2-astra` or `evolve-b09cc7f278`), inspect its patches, then select two runs and click Compare to see diffs & confounders.\n"
                    "Step 3 — Branch & Replay Offline: Click 'Clone / Branch into Builder', review the $0 preview, and click Launch Experiment. Close and reopen the app — your draft and completed artifacts stay intact with zero duplicate dispatch!"
                ),
                hrow(btn("Go to Home", lambda: self.ctx.navigate("Home")), btn("Go to Run History", lambda: self.ctx.navigate("History")), btn("Go to Builder", lambda: self.ctx.navigate("Builder")), 1),
                pad=16,
                gap=8,
            )
        )

        ly.addWidget(
            card(
                heading("2. Actions That Spend Money vs Free Local Actions"),
                hint(
                    "• FREE ($0): Inspecting runs, comparing iterations, browsing SIM/Audit logs, running Retrieval Lab probes (local CPU ONNX), launching `offline_replay` experiments, swapping/rolling back profiles, toggling operator controls.\n"
                    "• METERED (SPENDS API BUDGET): Selecting `azure_openai` in Experiment Builder and approving the HITL Live Spend modal. Always reserves worst-case cost atomically inside $2.50/run and $25/UTC day before calling Azure."
                ),
                pad=16,
                gap=6,
            )
        )

        ly.addWidget(
            card(
                heading("3. Common Failure Recovery"),
                hint(
                    "• Disconnected Root: Click Home → Select Fennec Root and pick your repository containing FENNEC.md and control/owner_limits.json.\n"
                    "• Dense Retrieval Fallback: If local ONNX weights are missing or Low-Memory Mode is enabled, Fennec falls back to `lexical_optimized` and displays a red FALLBACK / DEGRADED badge.\n"
                    "• Circuit Breaker OPEN: Go to Automation → inspect the trip reason, resolve the root cause, and click Reset Circuit Breaker + Resume Engine.\n"
                    "• Bad Retrieval Swap: Click Retrieval Lab → Rollback Champion (1-click atomic revert to previous validated champion)."
                ),
                pad=16,
                gap=6,
            )
        )

        glossary_sec = ExpandableSection("4. Plain-English Glossary (SIM, Evolve vs Held-Out, 4-Scope Governance, Persistent Mode)", expanded=True)
        for term, defn in [
            ("SIM (Self-Improvement Memory)", "Structured SQLite memory read ONLY by the optimizer to remember diagnoses and prior patch attempts. Solvers can never read SIM."),
            ("Evolve vs Sealed Held-Out", "Evolve data is used for tuning and patch selection. Sealed held-out data is locked away for human-only final scorecards."),
            ("4-Scope Mutation Registry", "Separates per_query routing, per_iteration bounded diffs (<=4 keys), between_series rebuilds, and protected owner controls."),
            ("Persistent Mode", "Evolution-proof operator toggle letting launched workers survive closing the desktop window and reconnect safely by run_id."),
            ("Circuit Breaker", "Automatic safety tripwire pausing execution after N consecutive worker errors to stop runaway token burn."),
        ]:
            glossary_sec.body_layout.addWidget(make_label(f"{term}:", 13, INK, 650))
            glossary_sec.body_layout.addWidget(hint(defn))
        ly.addWidget(glossary_sec)

        ly.addStretch(1)
        page.setLayout(ly)
        scroll.setWidget(page)

    def refresh(self) -> None:
        pass
