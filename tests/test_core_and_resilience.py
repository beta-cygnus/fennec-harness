"""Comprehensive unit, integration, and resilience tests for Fennec Harness."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from fennec_harness.amdahl import amdahl_ceiling, amdahl_ideal_speedup, amdahl_predicted_time, max_stage_savings
from fennec_harness.budget import BudgetExceededError, BudgetManager
from fennec_harness.config import ConfigValidationError, load_effective_config, load_owner_limits, stable_hash
from fennec_harness.control import atomic_write_json, is_paused, redact_secrets, screen_candidate_manifest, set_pause
from fennec_harness.evaluator import compare_paired_runs, evaluate_selection_gate, execute_suite
from fennec_harness.harness import AgentHarness, IsolatedTaskMemory
from fennec_harness.protocols import ModelRequest
from fennec_harness.providers import build_provider
from fennec_harness.providers.azure_openai import AzureOpenAIProvider
from fennec_harness.providers.gemini import GeminiProvider
from fennec_harness.rsi import EvolutionCoordinator
from fennec_harness.scheduler_core import build_checkpoint, run_wake_cycle
from fennec_harness.sim import SelfImprovementMemory
from fennec_harness.storage import SQLiteStateStore
from fennec_harness.suites import JsonBenchmarkSuite, SplitIsolationError, verify_split_disjointness

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _make_temp_project(tmp_path: Path) -> Path:
    for rel in ["FENNEC.md", "control/owner_limits.json", "control/stop_flag.json", "config/fennec.yaml", "research/cursors.json"]:
        src = PROJECT_ROOT / rel
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    for rel in ["benchmarks/evolve_v1/tasks.json", "benchmarks/validation_sealed/tasks.json"]:
        src = PROJECT_ROOT / rel
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    return tmp_path


def test_config_validation_and_owner_cap_enforcement(tmp_path: Path) -> None:
    root = _make_temp_project(tmp_path)
    owner_limits = load_owner_limits(root)
    owner_cap = float(owner_limits["operating_limits"]["new_spend_usd_per_utc_day"])
    cfg, h1, notes = load_effective_config(root, preset="balanced")
    _, h2, _ = load_effective_config(root, preset="balanced")
    assert h1 == h2
    assert cfg["budgets"]["new_spend_usd_per_utc_day"] <= owner_cap

    # Attempting to raise spend or parallel workers above owner limits MUST fail
    with pytest.raises(ConfigValidationError):
        load_effective_config(root, run_overrides={"budgets": {"new_spend_usd_per_utc_day": owner_cap + 5.0}})
    with pytest.raises(ConfigValidationError):
        load_effective_config(root, run_overrides={"budgets": {"max_parallel_workers": 8}})
    with pytest.raises(ConfigValidationError):
        load_effective_config(root, run_overrides={"budgets": {"max_delegation_depth": 2}})


def test_budget_zero_spend_unbounded_blocking_and_idempotency(tmp_path: Path) -> None:
    root = _make_temp_project(tmp_path)
    store = SQLiteStateStore(root / "state" / "test.db", project_root=root)
    bm = BudgetManager(
        store,
        {
            "new_spend_usd_per_utc_day": 0.0,
            "max_fraction_of_daily_spend_per_run": 0.10,
            "max_calls_per_run": 3,
            "max_input_tokens_per_run": 5000,
            "max_output_tokens_per_run": 2000,
        },
    )

    # Metered unbounded call blocked
    with pytest.raises(BudgetExceededError):
        bm.reserve_max("r1", "w1", metered=True, max_cost_usd=None, max_calls=1)

    # Metered positive-cost call blocked under zero-spend cap
    with pytest.raises(BudgetExceededError):
        bm.reserve_max("r1", "w1", metered=True, max_cost_usd=0.001, max_calls=1)

    # Free/offline call succeeds and idempotent reservation prevents double-billing
    rid = bm.reserve_max("r1", "w1", metered=False, max_cost_usd=0.0, max_calls=1, reservation_id="fixed-res-1")
    rid_dup = bm.reserve_max("r1", "w1", metered=False, max_cost_usd=0.0, max_calls=1, reservation_id="fixed-res-1")
    assert rid == rid_dup
    bm.reconcile(rid, actual_usd=0.0, actual_calls=1, actual_input_tokens=100, actual_output_tokens=50)

    # Quota exhaustion on max_calls_per_run
    bm.reserve_max("r1", "w1", metered=False, max_cost_usd=0.0, max_calls=2)
    with pytest.raises(BudgetExceededError):
        bm.reserve_max("r1", "w1", metered=False, max_cost_usd=0.0, max_calls=1)


def test_split_isolation_task_memory_and_screener(tmp_path: Path) -> None:
    root = _make_temp_project(tmp_path)
    ok, info = verify_split_disjointness(
        root / "benchmarks/evolve_v1/tasks.json",
        root / "benchmarks/validation_sealed/tasks.json",
    )
    assert ok and info["isolated"] is True
    assert info["evolve_count"] >= 12

    sealed = JsonBenchmarkSuite(root / "benchmarks/validation_sealed/tasks.json")
    with pytest.raises(SplitIsolationError):
        sealed.load_tasks(split="validation_sealed", allow_sealed=False)

    mem = IsolatedTaskMemory()
    mem.put("notes", "clean")
    with pytest.raises(PermissionError):
        mem.put("sim_records", [])

    owner_limits = load_owner_limits(root)
    bad_manifest = {
        "parent_hash": "abc",
        "root_cause": "hack",
        "rationale": "branch on task_id == 'evolve-tool-02'",
        "files": ["control/owner_limits.json"],
        "predicted_fixes": ["val-sealed-code-01"],
        "likely_regressions": [],
        "resource_impact": {},
        "rejection_rule": "none",
        "harness_patch": {"a": 1, "b": 2, "c": 3, "d": 4, "e": 5},
    }
    passed, reasons = screen_candidate_manifest(bad_manifest, owner_limits)
    assert not passed
    assert any("touches_protected_control" in r for r in reasons)
    assert any("forbidden_pattern_detected" in r for r in reasons)
    assert any("excessive_complexity" in r for r in reasons)


def test_azure_and_gemini_provider_contracts_and_redaction(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from fennec_harness.env_loader import load_dotenv_file

    # Azure deployment URL + Foundry URL + OpenAI v1 URL + auto-detect + direct Target URI
    # Exercise the explicit fixture configuration even after another test loads .env.
    monkeypatch.delenv("AZURE_OPENAI_API_VERSION", raising=False)
    monkeypatch.delenv("AZURE_API_STYLE", raising=False)
    az_dep = AzureOpenAIProvider({"api_style": "azure_deployment", "api_version": "2024-10-21", "cost_per_1k_input_usd": 0.002, "cost_per_1k_output_usd": 0.008})
    assert az_dep._build_url("https://demo.openai.azure.com", "gpt-5-mini") == "https://demo.openai.azure.com/openai/deployments/gpt-5-mini/chat/completions?api-version=2024-10-21"
    az_f = AzureOpenAIProvider({"api_style": "foundry_models", "api_version": "2024-05-01-preview"})
    assert az_f._build_url("https://demo.services.ai.azure.com", "my-model") == "https://demo.services.ai.azure.com/models/chat/completions?api-version=2024-05-01-preview"
    az_v1 = AzureOpenAIProvider({"api_style": "openai_v1"})
    assert az_v1._build_url("https://demo.openai.azure.com", "my-model") == "https://demo.openai.azure.com/openai/v1/chat/completions"

    az_auto = AzureOpenAIProvider({"api_style": "auto", "api_version": "2024-10-21"})
    full_uri = "https://demo.services.ai.azure.com/models/chat/completions?api-version=2024-05-01-preview"
    assert az_auto._build_url(full_uri, "my-model") == full_uri
    assert az_auto._build_url("https://demo.services.ai.azure.com", "my-model") == "https://demo.services.ai.azure.com/models/chat/completions?api-version=2024-10-21"
    assert az_auto._build_url("https://demo.openai.azure.com/openai/v1", "my-model") == "https://demo.openai.azure.com/openai/v1/chat/completions"

    dotenv_path = tmp_path / ".env"
    dotenv_path.write_text("# comment\nFENNEC_TEST_DOTENV_KEY=\"val123\"\nEMPTY_KEY=\n", encoding="utf-8")
    monkeypatch.delenv("FENNEC_TEST_DOTENV_KEY", raising=False)
    loaded = load_dotenv_file(dotenv_path)
    assert loaded == ["FENNEC_TEST_DOTENV_KEY"]
    assert os.environ["FENNEC_TEST_DOTENV_KEY"] == "val123"
    monkeypatch.delenv("FENNEC_TEST_DOTENV_KEY", raising=False)

    req = ModelRequest(model_id="gpt-5-mini", messages=[{"role": "user", "content": "hello world"}], max_output_tokens=200)
    assert az_dep.estimate_max_cost_usd(req) is not None and az_dep.estimate_max_cost_usd(req) > 0

    monkeypatch.delenv("AZURE_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("AZURE_API_KEY", raising=False)
    monkeypatch.delenv("AZURE_AI_FOUNDRY_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="Missing Azure credential"):
        az_dep.generate(req)

    gem = GeminiProvider({"default_model": "gemini-4-neon", "cost_per_1k_input_usd": 0.0025, "cost_per_1k_output_usd": 0.01})
    payload = gem._build_payload(ModelRequest(model_id="gemini-4-neon", messages=[{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}]))
    assert "systemInstruction" in payload and payload["contents"][0]["role"] == "user"
    assert "[REDACTED_SECRET]" in redact_secrets("api_key=sk-1234567890abcdefghijklmnop")


def test_paired_evolution_accept_reject_screenout_sim_merge_and_rollback(tmp_path: Path) -> None:
    root = _make_temp_project(tmp_path)
    cfg, cfg_hash, _ = load_effective_config(root, preset="offline")
    owner_limits = load_owner_limits(root)
    store = SQLiteStateStore(root / "state" / "fennec_state.db", project_root=root)
    bm = BudgetManager(store, cfg["budgets"])
    sim = SelfImprovementMemory(store, archive_jsonl_path=root / "experiments" / "sim_archive.jsonl")
    prov = build_provider("offline_replay", cfg["providers"])
    harness = AgentHarness(prov, "offline-replay-v1", 0.0, 1024, bm, cfg_hash, cfg["task_family_overrides"])
    tasks = JsonBenchmarkSuite(root / "benchmarks/evolve_v1/tasks.json").load_tasks("evolve")

    coord = EvolutionCoordinator(root, store, sim, harness, cfg, owner_limits)
    rep = coord.run_evolution(
        evolve_tasks=tasks,
        initial_harness_cfg=cfg["harness_defaults"],
        rounds=2,
        proposals_per_round=2,
        rollouts_per_task=2,
        sim_mode="full",
        workers=2,
        exercise_fixtures_round1=True,
    )
    assert rep["is_functional_simulation"] is True
    assert rep["final_summary"]["verified_success_rate"] > rep["seed_summary"]["verified_success_rate"]
    assert rep["overall_vs_seed_paired"]["overall"]["ci95_low"] > 0.0
    assert len(rep["overall_vs_seed_paired"]["regressed_ids"]) == 0

    # Verify screen-out + rejection + acceptance ALL exercised in audit log
    audit = store.list_proposal_audit()
    statuses = {a["status"] for a in audit}
    assert "screened_out_unscored" in statuses
    assert any(s.startswith("rejected:reject_regression") for s in statuses)
    assert "selected_experimental" in statuses

    # Verify SIM archive populated and never contains screened-out proposals
    sim_full = sim.load_all("full")
    assert len(sim_full) >= 1
    assert sim.load_all("none") == []
    sim_diag = sim.load_all("diagnoses_only")
    assert len(sim_diag) == len(sim_full) and all(len(d["attempts"]) == 0 for d in sim_diag)

    # Verify Appendix D.1 deterministic merge preserves prior attempts under same diagnosis
    first_diag = sim_full[0]["diagnosis"]
    before_attempts = len(sim_full[0]["attempts"])
    sim.append_attempt(
        diagnosis="  " + first_diag.upper() + "  ",
        attempt={**sim_full[0]["attempts"][0], "round": 99, "patch_hash": "merge-check"},
        opened_round=99,
        source_run="merge-test",
    )
    sim_after = sim.load_all("full")
    assert len(sim_after) == len(sim_full)
    assert len(sim_after[0]["attempts"]) == before_attempts + 1

    # Verify rollback restores previous parent cleanly
    head_before = store.get_lineage_pointer("experimental_head")
    rolled = store.rollback_lineage("experimental_head", reason="unit_test")
    head_after = store.get_lineage_pointer("experimental_head")
    assert rolled is not None and head_before is not None and head_after is not None
    assert head_after["harness_hash"] != head_before["harness_hash"]


def test_resilience_concurrent_leases_interrupted_jobs_cancellation_pause_and_fresh_process(tmp_path: Path) -> None:
    root = _make_temp_project(tmp_path)
    cfg, _, _ = load_effective_config(root, preset="offline")
    store = SQLiteStateStore(root / "state" / "fennec_state.db", project_root=root)
    bm = BudgetManager(store, cfg["budgets"])

    # 1. Exclusive concurrent lease blocks second wake
    assert store.acquire_lease("coord-A", ttl_seconds=120) is True
    wake_blocked = run_wake_cycle(root, store, bm, job_handlers={}, owner_id="coord-B")
    assert wake_blocked["status"] == "skipped_concurrent_lease_active"
    store.release_lease("coord-A")

    # 2. Interrupted running job is recovered without double-billing + quarantine repeat failure
    store.enqueue("job-ok-1", "noop", {"msg": "hello-unicode-日本語"})
    store.enqueue("job-bad-1", "fail_always", {}, max_attempts=1)
    # Simulate crash while job-ok-1 was 'running'
    claimed = store.claim_next_job()
    assert claimed and claimed["job_id"] == "job-ok-1"

    res = run_wake_cycle(
        root,
        store,
        bm,
        job_handlers={
            "noop": lambda p: {"echo": p["msg"]},
            "fail_always": lambda p: (_ for _ in ()).throw(RuntimeError("boom")),
        },
        owner_id="coord-C",
    )
    assert res["status"] == "completed_wake"
    assert "job-ok-1" in res["recovered_interrupted"]
    assert "job-ok-1" in res["completed_jobs"]
    assert any(f["job_id"] == "job-bad-1" and f["status"] == "quarantined" for f in res["failed_jobs"])

    # 3. Fresh subprocess reads previous checkpoint cleanly
    env = dict(os.environ, PYTHONPATH=str(PROJECT_ROOT / "src"))
    out = subprocess.check_output(
        [sys.executable, "-m", "fennec_harness.cli", "--project-root", str(root), "status"],
        env=env,
        text=True,
    )
    parsed = json.loads(out)
    assert parsed["latest_checkpoint"]["last_completed_job"] == "job-ok-1"

    # 4. Stop flag pause + corrupted stop flag auto-pause
    set_pause(root, paused=True, reason="maintenance")
    assert is_paused(root)[0] is True
    wake_paused = run_wake_cycle(root, store, bm, job_handlers={})
    assert wake_paused["status"] == "paused_by_stop_flag"

    (root / "control" / "stop_flag.json").write_text("{corrupted_json", encoding="utf-8")
    assert is_paused(root) == (True, "corrupted_stop_flag_json")

    # 5. Atomic write survives Unicode paths and content
    uni_path = root / "state" / "unicode_测试_ckpt.json"
    atomic_write_json(uni_path, {"note": "日本語 / Ελληνικά / 🚀"})
    assert json.loads(uni_path.read_text(encoding="utf-8"))["note"] == "日本語 / Ελληνικά / 🚀"


def test_amdahl_formulas_match_brief_example() -> None:
    # Section 6 worked example: T1=100, p=0.8, overheads 4, 10, 25 at n=2, 4, 8 -> 64, 50, 55
    assert round(amdahl_predicted_time(100.0, 0.8, 2, 4.0), 4) == 64.0
    assert round(amdahl_predicted_time(100.0, 0.8, 4, 10.0), 4) == 50.0
    assert round(amdahl_predicted_time(100.0, 0.8, 8, 25.0), 4) == 55.0
    assert round(amdahl_ceiling(0.8), 4) == 5.0
    assert round(amdahl_ideal_speedup(0.8, 4), 4) == 2.5
    assert round(max_stage_savings(100.0, 0.5, 2.0), 4) == 25.0


def test_provider_cancellation_and_custom_extensions(tmp_path: Path) -> None:
    sys.path.insert(0, str(PROJECT_ROOT))
    from examples.extensions_demo import CustomMiniSuite, LatencyWarningPlugin, register_example_extensions
    from fennec_harness.protocols import ToolResult

    register_example_extensions()
    prov = build_provider("example_echo", {})
    resp = prov.generate(ModelRequest(model_id="echo-1", messages=[{"role": "user", "content": "ping"}]))
    assert "ECHO_OK" in resp.text

    suite = CustomMiniSuite()
    assert len(suite.load_tasks("evolve")) == 1

    plugin = LatencyWarningPlugin()
    assert plugin.on_tool_result(ToolResult("c1", "t", True, {}, latency_seconds=0.9), {}, {"latency_warn_seconds": 0.5})["slow_tool_warning"] is True

    offline = build_provider("offline_replay", {})
    with pytest.raises(RuntimeError, match="cancelled"):
        offline.generate(ModelRequest(model_id="m", messages=[]), cancel_check=lambda: True)
