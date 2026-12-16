"""Comprehensive tests for evolution-proof operator controls, versioned JSON bridge,
isolation proofs, failure scenarios, and clean/upgrade persistence.

Strictly offline ($0.00 API spend). Never mutates production state or original Neon files.
"""

from __future__ import annotations

import json
import shutil
import sys
import threading
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from fennec_harness.budget import BudgetExceededError, BudgetManager
from fennec_harness.control import is_paused, screen_candidate_manifest, verify_control_integrity
from fennec_harness.desktop_bridge import BRIDGE_VERSION, FennecHarnessBridge
from fennec_harness.llm_sim_optimizer import screen_text_cls_patch
from fennec_harness.operator_controls import (
    OPERATOR_POLICY_REL,
    load_operator_policy,
    record_worker_outcome,
    update_operator_control,
)
from fennec_harness.retrieval.mutation_registry import MutationRegistry
from fennec_harness.storage import SQLiteStateStore
from fennec_desktop.prefs_store import UIPrefsStore


def _make_disposable_repo(tmp_path: Path) -> Path:
    """Create a lightweight disposable copy of the Fennec repo for safe mutation/failure tests."""
    dst = tmp_path / "fennec_copy"
    dst.mkdir(parents=True, exist_ok=True)
    for rel in ("FENNEC.md", "control", "config", "benchmarks", "experiments"):
        src_p = REPO_ROOT / rel
        dst_p = dst / rel
        if src_p.is_dir():
            shutil.copytree(src_p, dst_p)
        elif src_p.is_file():
            shutil.copy2(src_p, dst_p)
    # Include src/fennec_harness/cli.py marker so _is_valid_root() sees a valid repo
    (dst / "src" / "fennec_harness").mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO_ROOT / "src" / "fennec_harness" / "cli.py", dst / "src" / "fennec_harness" / "cli.py")
    (dst / "state").mkdir(exist_ok=True)
    return dst


# =============================================================================
# 1. Real Sanitized Run Reconciliation (Read-Only on Real Repo)
# =============================================================================


def test_real_sanitized_runs_reconcile_exactly_with_artifacts() -> None:
    bridge = FennecHarnessBridge(REPO_ROOT)
    health = bridge.health_and_capabilities()
    assert health["bridge_version"] == BRIDGE_VERSION
    assert health["connected"] is True
    assert health["schema_compatible"] is True
    assert health["control_integrity"]["ok"] is True

    runs_resp = bridge.list_runs(limit=50)
    runs_by_id = {r["run_id"]: r for r in runs_resp["runs"]}

    # Reconcile real live retrieval finalists run against underlying JSON artifact
    live_id = "retrieval_live_finalists_gpt-6.2-astra"
    assert live_id in runs_by_id
    live_artifact = json.loads(
        (REPO_ROOT / "experiments" / "runs" / "retrieval_live_finalists_gpt-6.2-astra.json").read_text("utf-8")
    )
    winner_key = live_artifact["promoted_champion_id"]
    winner_acc = live_artifact["finalists"][winner_key]["micro_accuracy_pct"]
    assert abs(runs_by_id[live_id]["primary_score_pct"] - winner_acc) < 1e-6
    assert runs_by_id[live_id]["data_origin"] == "measured_live"
    assert runs_by_id[live_id]["sample_count"] == live_artifact["finalists"][winner_key]["total"]
    assert abs(runs_by_id[live_id]["cost_usd"] - live_artifact["total_live_cost_usd"]) < 1e-6

    # Reconcile real AgentHarness evolve run
    ev_id = "evolve-b09cc7f278"
    assert ev_id in runs_by_id
    ev_artifact = json.loads((REPO_ROOT / "experiments" / "runs" / f"{ev_id}.json").read_text("utf-8"))
    expected_ev_score = float(ev_artifact["final_summary"]["verified_success_rate"]) * 100.0
    assert abs(runs_by_id[ev_id]["primary_score_pct"] - expected_ev_score) < 1e-4

    # Side-by-side comparison detects confounders across different tracks/models
    cmp_out = bridge.compare_runs(ev_id, live_id)
    assert cmp_out["ok"] is True
    assert len(cmp_out["confounders"]) >= 1
    assert any("track" in c.lower() or "model" in c.lower() for c in cmp_out["confounders"])


# =============================================================================
# 2. Evolution-Proof Operator Controls Verification
# =============================================================================


def test_operator_controls_are_strictly_uneditable_by_evolution(tmp_path: Path) -> None:
    # 1) control/operator_policy.json is covered by SHA-256 control integrity
    integrity = verify_control_integrity(REPO_ROOT)
    assert integrity["ok"] is True
    assert any("operator_policy.json" in k for k in integrity.get("hashes", {}))

    # 2) MutationRegistry marks all operator control knobs as protected & uneditable
    reg = MutationRegistry()
    protected_keys = [
        "persistent_mode",
        "read_only_observer_mode",
        "dry_run_mode",
        "require_live_approval_gate",
        "circuit_breaker_max_consecutive_failures",
        "max_spend_usd_per_hour",
        "ram_watchdog_max_pct",
        "redact_exports",
        "emergency_kill_switch",
    ]
    protected_set = set(reg.keys_for_scope("protected"))
    for pk in protected_keys:
        assert pk in protected_set, f"{pk} must be in protected scope!"
        spec = reg.get(pk)
        assert spec is not None and spec.scope == "protected"

    # 3) Non-human actor (optimizer/evolution) raises PermissionError when attempting to mutate operator controls
    repo = _make_disposable_repo(tmp_path)
    with pytest.raises(PermissionError):
        update_operator_control(repo, "persistent_mode", True, actor="optimizer")
    with pytest.raises(PermissionError):
        update_operator_control(repo, "max_spend_usd_per_hour", 25.0, actor="evolution_loop")
    with pytest.raises(PermissionError):
        update_operator_control(repo, "redact_exports", False, actor="human_operator")

    # 4) RRSI manifest screener blocks any candidate touching control/operator_policy.json
    limits = json.loads((REPO_ROOT / "control" / "owner_limits.json").read_text("utf-8"))
    manifest = {
        "parent_hash": "abc123",
        "files": [str(OPERATOR_POLICY_REL).replace("\\", "/")],
        "patch": {"verify_final_state": True},
        "root_cause": "try disabling breaker",
        "rationale": "disable circuit_breaker_max_consecutive_failures to run faster",
        "predicted_fixes": ["task-1"],
        "likely_regressions": "none",
        "resource_impact": "neutral",
        "rejection_rule": "reject if regressions > 0",
    }
    passed, reasons = screen_candidate_manifest(manifest, limits)
    assert passed is False
    assert any("protected" in r.lower() or "control" in r.lower() or "operator" in r.lower() for r in reasons)

    # 5) Track A text_cls patch screener blocks any operator-policy key
    tc_manifest = {
        "patch": {"persistent_mode": False, "top_k": 4},
        "root_cause": "edit operator control",
        "rationale": "turn off circuit_breaker_max_consecutive_failures",
    }
    tc_ok, tc_reasons = screen_text_cls_patch(tc_manifest)
    assert tc_ok is False
    assert len(tc_reasons) >= 1


# =============================================================================
# 3. Adverse & Safety Scenarios (Disposable Copy — $0 Spend)
# =============================================================================


def test_offline_preview_dry_run_idempotency_and_zero_paid_spend(tmp_path: Path) -> None:
    repo = _make_disposable_repo(tmp_path)
    bridge = FennecHarnessBridge(repo)

    spec = {
        "track": "AgentHarness",
        "mode": "offline",
        "dataset": "dev_evolve_12",
        "arm": "full_sim",
        "seed": 20261214,
        "rounds": 1,
        "proposals_per_round": 1,
        "rollouts_per_task": 1,
        "retrieval_profile": "lexical_optimized",
    }
    prev = bridge.preview_experiment(spec)
    assert prev["valid"] is True
    assert prev["guardrails_passed"] is True
    assert prev["metered"] is False
    assert float(prev["max_reserved_cost_usd"]) == 0.0

    # Dry-Run shadow mode validates everything cleanly with zero subprocesses & zero spend
    bridge.set_operator_control_cmd("dry_run_mode", True)
    dr = bridge.launch_experiment(spec, command_id="cmd-dry-001")
    assert dr["launched"] is False
    assert dr["dry_run_preview"] is True
    bridge.set_operator_control_cmd("dry_run_mode", False)

    # Pre-seed an idempotency command entry and confirm duplicate launch is blocked cleanly
    bridge.commands_ledger_path.parent.mkdir(parents=True, exist_ok=True)
    bridge.commands_ledger_path.write_text(
        json.dumps({"commands": {"cmd-dup-001": {"run_id": "ui-run-existing", "created_utc": "2026-12-16T00:00:00Z"}}}),
        encoding="utf-8",
    )
    dup = bridge.launch_experiment(spec, command_id="cmd-dup-001")
    assert dup["launched"] is False
    assert dup["duplicate_blocked"] is True

    # Confirm zero paid reservations recorded in budget ledger
    models_b = bridge.get_models_budgets_resources()
    assert float(models_b["api_budget_ledger"]["used_total_usd"]) == 0.0
    assert int(models_b["api_budget_ledger"]["day_calls"]) == 0


def test_observer_lock_circuit_breaker_and_emergency_kill_switch(tmp_path: Path) -> None:
    repo = _make_disposable_repo(tmp_path)
    bridge = FennecHarnessBridge(repo)

    # 1) Read-Only Observer Lock blocks all launches
    upd = bridge.set_operator_control_cmd("read_only_observer_mode", True)
    assert upd["ok"] is True
    blocked = bridge.launch_experiment({"track": "AgentHarness", "mode": "offline"}, command_id="cmd-obs-1")
    assert blocked["launched"] is False
    assert blocked["error"] == "guardrails_blocked"
    assert any("observer" in r.lower() for r in blocked["reasons"])
    bridge.set_operator_control_cmd("read_only_observer_mode", False)

    # 2) Locked redaction control CANNOT be disabled
    red_try = bridge.set_operator_control_cmd("redact_exports", False)
    assert red_try["ok"] is False

    # 3) Circuit breaker trips OPEN after max consecutive failures and blocks dispatch
    bridge.set_operator_control_cmd("circuit_breaker_max_consecutive_failures", 2)
    p1 = record_worker_outcome(repo, succeeded=False, error_reason="worker crashed exit=137")
    assert p1["circuit_breaker"]["state"] == "CLOSED"
    p2 = record_worker_outcome(repo, succeeded=False, error_reason="worker crashed exit=137 again")
    assert p2["circuit_breaker"]["state"] == "OPEN"

    cb_blocked = bridge.launch_experiment({"track": "AgentHarness", "mode": "offline"}, command_id="cmd-cb-1")
    assert cb_blocked["launched"] is False
    assert cb_blocked["error"] == "guardrails_blocked"
    assert any("circuit_breaker" in r.lower() or "paused" in r.lower() for r in cb_blocked["reasons"])

    # Reset breaker restores CLOSED
    rst = bridge.reset_breaker_cmd()
    assert rst["ok"] is True
    assert rst["operator_policy"]["circuit_breaker"]["state"] == "CLOSED"

    # 4) Emergency Kill Switch halts queue (control/stop_flag.json) + latches breaker OPEN
    kill = bridge.emergency_stop_all("operator_test_halt")
    assert kill["ok"] is True
    pol = load_operator_policy(repo)
    assert pol["circuit_breaker"]["state"] == "OPEN"
    paused_now, _ = is_paused(repo)
    assert paused_now is True


def test_exhausted_budget_and_concurrent_atomic_reservations(tmp_path: Path) -> None:
    repo = _make_disposable_repo(tmp_path)
    store = SQLiteStateStore(repo / "state" / "fennec_state.db")
    bm = BudgetManager(
        store,
        {
            "new_spend_usd_per_utc_day": 1.00,
            "max_fraction_of_daily_spend_per_run": 0.60,
            "max_calls_per_run": 100,
        },
    )

    # 5 concurrent threads racing for $0.45 reservations against $1.00 daily cap
    succeeded: list[str] = []
    failed: list[str] = []
    lock = threading.Lock()

    def _worker(i: int) -> None:
        try:
            rid = bm.reserve_max(
                run_id=f"run-{i}",
                worker_id=f"w-{i}",
                metered=True,
                max_cost_usd=0.45,
                max_calls=1,
            )
            with lock:
                succeeded.append(rid)
        except BudgetExceededError as exc:
            with lock:
                failed.append(str(exc))

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # At most 2 reservations of $0.45 ($0.90 <= $1.00) can succeed; remaining 3 MUST fail!
    assert len(succeeded) == 2
    assert len(failed) == 3

    # Reconcile first reservation ($0.40) -> $0.15 remaining -> $0.25 reservation blocked
    bm.reconcile(succeeded[0], actual_usd=0.40, actual_calls=1, actual_input_tokens=100, actual_output_tokens=20)
    with pytest.raises(BudgetExceededError):
        bm.reserve_max(run_id="run-over", worker_id="w-over", metered=True, max_cost_usd=0.25, max_calls=1)


def test_missing_credentials_hitl_gate_and_secret_redaction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _make_disposable_repo(tmp_path)
    for k in ("AZURE_OPENAI_API_KEY", "AZURE_OPENAI_ENDPOINT", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    if (repo / ".env").exists():
        (repo / ".env").unlink()

    bridge = FennecHarnessBridge(repo)
    health = bridge.health_and_capabilities()
    assert health["connected"] is True
    azure_r = health["provider_readiness"].get("azure_openai", {})
    assert azure_r.get("ready") is False

    # Live launch without live_approved & missing credentials MUST be blocked cleanly
    gate_block = bridge.launch_experiment(
        {"track": "TextClsHarness", "mode": "live", "live_approved": False}, command_id="cmd-hitl-1"
    )
    assert gate_block["launched"] is False
    reasons_joined = " ".join(gate_block.get("reasons", [])).lower()
    assert "live_approval_gate" in reasons_joined
    assert "missing_provider_credentials" in reasons_joined

    # Secret redaction check: fake key injected into checkpoint never leaks raw through bridge
    fake_secret = "sk-proj-SUPERSECRETKEY999888777666"
    (repo / "state" / "latest_checkpoint.json").write_text(
        json.dumps({"note": f"api_key={fake_secret}", "ok": True}), encoding="utf-8"
    )
    auto_out = bridge.get_automation_and_controls()
    serialized = json.dumps(auto_out)
    assert fake_secret not in serialized


def test_unavailable_dense_encoder_triggers_explicit_fallback_label() -> None:
    bridge = FennecHarnessBridge(REPO_ROOT)
    res = bridge.run_retrieval_probe(
        dataset="banking77",
        query_text="I think I see a withdraw I did not make.",
        profile_name="hybrid_word_dense",
        top_k=4,
        simulate_missing_dense=True,
    )
    assert res["ok"] is True
    assert res["degraded_fallback"] is True
    assert res["fallback_reason"]
    assert res["fallback_profile"] == "lexical_optimized"
    assert len(res["candidates"]) >= 4
    rendered = res["prompt_block"]
    assert "fused_score" not in rendered
    assert "channel_scores" not in rendered
    assert "problem_id" not in rendered
    assert "SIM" not in rendered


def test_sealed_scorecards_and_sim_isolation_boundaries() -> None:
    bridge = FennecHarnessBridge(REPO_ROOT)
    ev = bridge.get_evaluation_summary()
    assert "sealed_scorecards_human_only" in ev
    assert isinstance(ev["sealed_scorecards_human_only"], list)
    assert len(ev["sealed_scorecards_human_only"]) >= 1
    assert all(sc.get("human_only_read_only") is True for sc in ev["sealed_scorecards_human_only"])
    assert "human-only" in ev.get("isolation_notice", "").lower()

    sim = bridge.get_sim_explorer()
    assert "problems" in sim
    assert "proposal_audit_log" in sim
    assert sim["isolation_guarantees"]["solver_cannot_access_sim"] is True
    assert sim["isolation_guarantees"]["neon_local_notes_isolated"] is True
    assert sim["isolation_guarantees"]["held_out_blocked_from_sim"] is True
    sim_dump = json.dumps(sim["problems"])
    assert "validation_sealed" not in sim_dump
    assert "held_out_label" not in sim_dump


# =============================================================================
# 4. Clean Install & Existing-Data Upgrade for Separate UIPrefsStore
# =============================================================================


def test_ui_prefs_store_clean_install_persistence_and_upgrade(tmp_path: Path) -> None:
    db_path = tmp_path / "fresh_install" / "fennec_ui_prefs.sqlite3"
    assert not db_path.exists()

    store1 = UIPrefsStore(db_path)
    store1.set("walkthrough_dismissed", True)
    store1.save_draft("draft-1", "Safe Offline Branch", {"track": "AgentHarness", "mode": "offline", "seed": 42})
    store1.save_draft("preset-1", "My Offline Preset", {"track": "TextClsHarness", "mode": "offline", "rounds": 2}, is_preset=True)
    store1.close()

    # Reopen against existing DB -> verify all prefs/drafts/presets survive intact
    store2 = UIPrefsStore(db_path)
    assert store2.get("walkthrough_dismissed") is True
    drafts = store2.list_drafts(only_presets=False)
    assert len(drafts) == 1
    assert drafts[0]["draft_id"] == "draft-1"
    assert drafts[0]["spec"]["seed"] == 42
    presets = store2.list_drafts(only_presets=True)
    assert len(presets) == 1
    assert presets[0]["name"] == "My Offline Preset"
    store2.close()
