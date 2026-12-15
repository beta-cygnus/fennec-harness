"""CLI entrypoint implementing all required Fennec Harness commands:
doctor, run, research, benchmark, evolve, resume, status, pause, rollback, export, reproduce, profile, serve.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fennec_harness.amdahl import run_amdahl_pilot
from fennec_harness.budget import BudgetManager
from fennec_harness.config import load_effective_config, load_owner_limits, stable_hash
from fennec_harness.control import is_paused, set_pause, utc_now_iso, verify_control_integrity
from fennec_harness.env_loader import load_dotenv_file
from fennec_harness.evaluator import compare_paired_runs, execute_suite
from fennec_harness.harness import AgentHarness
from fennec_harness.http_api import create_app_server
from fennec_harness.providers import build_provider, list_providers
from fennec_harness.research_poller import poll_research_sources
from fennec_harness.rsi import EvolutionCoordinator
from fennec_harness.scheduler_core import build_checkpoint, run_wake_cycle
from fennec_harness.scorecard import publish_scorecard
from fennec_harness.sim import SelfImprovementMemory
from fennec_harness.storage import SQLiteStateStore
from fennec_harness.suites import JsonBenchmarkSuite, verify_split_disjointness


def _project_root(arg_root: Optional[str]) -> Path:
    if arg_root:
        return Path(arg_root).resolve()
    cwd = Path.cwd()
    if (cwd / "FENNEC.md").exists():
        return cwd.resolve()
    return Path(__file__).resolve().parents[2]


def _build_runtime(root: Path, preset: Optional[str] = None, provider_override: Optional[str] = None, model_override: Optional[str] = None):
    load_dotenv_file(root / ".env")
    overrides: Dict[str, Any] = {}
    if provider_override or model_override:
        overrides["roles"] = {"task_solver": {}}
        if provider_override:
            overrides["roles"]["task_solver"]["provider"] = provider_override
        if model_override:
            overrides["roles"]["task_solver"]["model_id"] = model_override
        elif provider_override == "azure_openai" and os.environ.get("AZURE_OPENAI_DEPLOYMENT"):
            overrides["roles"]["task_solver"]["model_id"] = os.environ["AZURE_OPENAI_DEPLOYMENT"]
    cfg, cfg_hash, migration_notes = load_effective_config(root, preset=preset, run_overrides=overrides or None)
    owner_limits = load_owner_limits(root)
    store = SQLiteStateStore(root / "state" / "fennec_state.db", project_root=root)
    budget = BudgetManager(store, cfg["budgets"])
    sim = SelfImprovementMemory(store, archive_jsonl_path=root / "experiments" / "sim_archive.jsonl")
    solver_role = cfg["roles"]["task_solver"]
    provider = build_provider(solver_role["provider"], cfg["providers"])
    harness = AgentHarness(
        provider=provider,
        model_id=solver_role["model_id"],
        temperature=float(solver_role.get("temperature", 0.0)),
        max_output_tokens=int(solver_role.get("max_output_tokens", 1024)),
        budget_manager=budget,
        config_hash=cfg_hash,
        family_overrides=cfg.get("task_family_overrides", {}),
    )
    return cfg, cfg_hash, migration_notes, owner_limits, store, budget, sim, harness


def cmd_doctor(args: argparse.Namespace) -> int:
    root = _project_root(args.project_root)
    cfg, cfg_hash, notes, owner_limits, store, budget, sim, harness = _build_runtime(root, preset=args.preset)
    integrity = verify_control_integrity(root)
    disjoint_ok, disjoint_info = verify_split_disjointness(
        root / cfg["experiment"]["evolve_suite_path"],
        root / cfg["experiment"]["validation_suite_path"],
    )
    env_keys = {
        k: ("SET" if os.environ.get(k) else "UNSET")
        for k in [
            "AZURE_OPENAI_API_KEY",
            "AZURE_OPENAI_ENDPOINT",
            "AZURE_OPENAI_DEPLOYMENT",
            "AZURE_OPENAI_API_VERSION",
            "AZURE_AI_FOUNDRY_API_KEY",
            "GEMINI_API_KEY",
            "GOOGLE_API_KEY",
            "OPENAI_API_KEY",
        ]
    }
    git_head = None
    try:
        out = subprocess.check_output(["git", "-C", str(root), "rev-parse", "--short", "HEAD"], stderr=subprocess.DEVNULL, text=True).strip()
        git_head = out
    except Exception:
        git_head = "no_commits_yet"

    report = {
        "status": "ok" if (integrity["ok"] and disjoint_ok) else "degraded",
        "timestamp_utc": utc_now_iso(),
        "project_root": str(root),
        "platform": {"system": platform.system(), "release": platform.release(), "python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version},
        "git_head": git_head,
        "tools_on_path": {t: bool(shutil.which(t)) for t in ["git", "uv", "docker", "ollama"]},
        "config_hash": cfg_hash,
        "migration_notes": notes,
        "db_schema_version": store.schema_version(),
        "control_integrity": integrity,
        "split_isolation": disjoint_info,
        "registered_providers": list_providers(),
        "active_solver_provider": harness.provider.name,
        "active_solver_capabilities": harness.provider.capabilities().to_dict(),
        "env_credentials_presence": env_keys,
        "budget_summary": budget.remaining_summary(),
        "roles_recorded": cfg["roles"],
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["status"] == "ok" else 1


def cmd_run(args: argparse.Namespace) -> int:
    root = _project_root(args.project_root)
    cfg, cfg_hash, _, _, store, _, _, harness = _build_runtime(
        root, preset=args.preset, provider_override=args.provider, model_override=args.model
    )
    suite = JsonBenchmarkSuite(root / cfg["experiment"]["evolve_suite_path"])
    tasks = suite.load_tasks(split="evolve")
    selected = [t for t in tasks if t.task_id == args.task_id] if args.task_id else tasks[:1]
    if not selected:
        raise SystemExit(f"Task {args.task_id!r} not found in evolve suite.")
    head = store.get_lineage_pointer("experimental_head")
    harness_cfg = head["harness_config"] if (head and not args.use_seed) else cfg["harness_defaults"]
    run_id = f"single-{uuid.uuid4().hex[:8]}"
    trace = harness.run_task(selected[0], harness_cfg, rollout_index=0, run_id=run_id, seed=int(cfg["experiment"]["seed"]))
    store.record_rollout(trace)
    print(json.dumps(trace.to_dict(), indent=2, ensure_ascii=False))
    return 0


def cmd_benchmark(args: argparse.Namespace) -> int:
    root = _project_root(args.project_root)
    cfg, cfg_hash, _, _, store, _, _, harness = _build_runtime(
        root, preset=args.preset, provider_override=args.provider, model_override=args.model
    )
    split = args.split
    allow_sealed = split == "validation_sealed" and bool(args.independent_gate)
    suite_path = root / (cfg["experiment"]["validation_suite_path"] if split == "validation_sealed" else cfg["experiment"]["evolve_suite_path"])
    suite = JsonBenchmarkSuite(suite_path)
    tasks = suite.load_tasks(split=split, allow_sealed=allow_sealed)
    head = store.get_lineage_pointer("experimental_head")
    harness_cfg = head["harness_config"] if (head and not args.use_seed) else cfg["harness_defaults"]
    workers = min(int(args.workers), int(cfg["budgets"]["max_parallel_workers"]))
    rollouts = int(args.rollouts or cfg["experiment"]["rollouts_per_task"])
    run_id = f"bench-{split}-{uuid.uuid4().hex[:8]}"
    _, summary = execute_suite(harness, tasks, harness_cfg, rollouts, run_id, int(cfg["experiment"]["seed"]), workers=workers, store=store)
    print(json.dumps({"run_id": run_id, "split": split, "summary": summary}, indent=2, ensure_ascii=False))
    return 0


def cmd_evolve(args: argparse.Namespace) -> int:
    root = _project_root(args.project_root)
    cfg, cfg_hash, _, owner_limits, store, budget, sim, harness = _build_runtime(
        root, preset=args.preset, provider_override=args.provider, model_override=args.model
    )
    paused, reason = is_paused(root)
    if paused:
        print(json.dumps({"status": "paused_by_stop_flag", "reason": reason}, indent=2))
        return 2
    suite = JsonBenchmarkSuite(root / cfg["experiment"]["evolve_suite_path"])
    tasks = suite.load_tasks(split="evolve")
    rounds = int(args.rounds or cfg["experiment"]["default_rounds_per_experiment"])
    proposals = int(args.proposals or cfg["experiment"]["proposals_per_round"])
    rollouts = int(args.rollouts or cfg["experiment"]["rollouts_per_task"])
    workers = min(int(args.workers), int(cfg["budgets"]["max_parallel_workers"]))
    sim_mode = args.sim_mode or cfg["experiment"].get("sim_mode", "full")

    coord = EvolutionCoordinator(root, store, sim, harness, cfg, owner_limits)
    report = coord.run_evolution(
        evolve_tasks=tasks,
        initial_harness_cfg=cfg["harness_defaults"],
        rounds=rounds,
        proposals_per_round=proposals,
        rollouts_per_task=rollouts,
        sim_mode=sim_mode,
        workers=workers,
        exercise_fixtures_round1=not args.no_fixtures,
    )
    amdahl_path = root / "experiments" / "runs" / "latest_amdahl_profile.json"
    amdahl_rep = json.loads(amdahl_path.read_text(encoding="utf-8")) if amdahl_path.exists() else None
    ckpt = build_checkpoint(root, store, budget, last_completed_job=report["run_id"], next_action="review_scorecard_or_queue_next_experiment")
    store.save_checkpoint(ckpt)
    scorecard_paths = publish_scorecard(root, report, amdahl_rep, sim.load_all("full"), store.list_proposal_audit(), ckpt)
    print(json.dumps({"run_id": report["run_id"], "evaluation_mode": report["evaluation_mode"], "seed_success": report["seed_summary"]["verified_success_rate"], "final_success": report["final_summary"]["verified_success_rate"], "paired_overall": report["overall_vs_seed_paired"]["overall"], "scorecards": scorecard_paths}, indent=2, ensure_ascii=False))
    return 0


def cmd_profile(args: argparse.Namespace) -> int:
    root = _project_root(args.project_root)
    cfg, _, _, _, store, _, _, harness = _build_runtime(root, preset=args.preset)
    suite = JsonBenchmarkSuite(root / cfg["experiment"]["evolve_suite_path"])
    tasks = suite.load_tasks(split="evolve")
    head = store.get_lineage_pointer("experimental_head")
    harness_cfg = head["harness_config"] if head else cfg["harness_defaults"]
    out_path = root / "experiments" / "runs" / "latest_amdahl_profile.json"
    report = run_amdahl_pilot(
        harness=harness,
        tasks=tasks,
        harness_cfg=harness_cfg,
        max_parallel_workers=int(cfg["budgets"]["max_parallel_workers"]),
        rollouts_per_task=int(args.rollouts or 1),
        seed=int(cfg["experiment"]["seed"]),
        output_path=out_path,
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def cmd_research(args: argparse.Namespace) -> int:
    root = _project_root(args.project_root)
    result = poll_research_sources(root, force=args.force, timeout_seconds=float(args.timeout))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    root = _project_root(args.project_root)
    cfg, cfg_hash, _, _, store, budget, sim, _ = _build_runtime(root, preset=args.preset)
    paused, reason = is_paused(root)
    status = {
        "timestamp_utc": utc_now_iso(),
        "config_hash": cfg_hash,
        "paused": paused,
        "pause_reason": reason,
        "active_lease": store.get_lease(),
        "experimental_head": store.get_lineage_pointer("experimental_head"),
        "stable_pointer": store.get_lineage_pointer("stable_pointer"),
        "pending_jobs": len(store.list_jobs(status="pending")),
        "completed_jobs": len(store.list_jobs(status="completed")),
        "quarantined_jobs": len(store.list_jobs(status="quarantined")),
        "sim_problem_records": len(sim.load_all("full")),
        "audit_proposals": len(store.list_proposal_audit()),
        "budget": budget.remaining_summary(),
        "latest_checkpoint": store.load_latest_checkpoint(),
    }
    print(json.dumps(status, indent=2, ensure_ascii=False))
    return 0


def cmd_pause(args: argparse.Namespace) -> int:
    root = _project_root(args.project_root)
    res = set_pause(root, paused=not args.unpause, reason=args.reason or ("operator_unpaused" if args.unpause else "operator_paused"))
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


def cmd_resume(args: argparse.Namespace) -> int:
    root = _project_root(args.project_root)
    if args.clear_pause:
        set_pause(root, paused=False, reason="resumed_by_operator")
    cfg, _, _, owner_limits, store, budget, sim, harness = _build_runtime(root, preset=args.preset)
    suite = JsonBenchmarkSuite(root / cfg["experiment"]["evolve_suite_path"])
    tasks = suite.load_tasks(split="evolve")

    def handle_benchmark(payload: Dict[str, Any]) -> Dict[str, Any]:
        head = store.get_lineage_pointer("experimental_head")
        h_cfg = head["harness_config"] if head else cfg["harness_defaults"]
        _, summ = execute_suite(harness, tasks, h_cfg, int(payload.get("rollouts", 1)), f"wake-bench-{uuid.uuid4().hex[:6]}", int(cfg["experiment"]["seed"]), workers=1, store=store)
        return {"verified_success_rate": summ["verified_success_rate"], "harness_hash": summ["harness_hash"]}

    def handle_research(payload: Dict[str, Any]) -> Dict[str, Any]:
        return poll_research_sources(root, force=False, timeout_seconds=5.0)

    def handle_evolve(payload: Dict[str, Any]) -> Dict[str, Any]:
        coord = EvolutionCoordinator(root, store, sim, harness, cfg, owner_limits)
        rep = coord.run_evolution(
            evolve_tasks=tasks,
            initial_harness_cfg=cfg["harness_defaults"],
            rounds=int(payload.get("rounds", 1)),
            proposals_per_round=int(payload.get("proposals", 2)),
            rollouts_per_task=int(payload.get("rollouts", 2)),
            workers=1,
            exercise_fixtures_round1=False,
        )
        return {"run_id": rep["run_id"], "final_success": rep["final_summary"]["verified_success_rate"]}

    res = run_wake_cycle(
        project_root=root,
        store=store,
        budget_manager=budget,
        job_handlers={"benchmark": handle_benchmark, "research": handle_research, "evolve": handle_evolve},
        work_minutes_limit=int(cfg["schedule"]["work_minutes_per_wake"]),
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


def cmd_rollback(args: argparse.Namespace) -> int:
    root = _project_root(args.project_root)
    cfg, _, _, _, store, budget, _, _ = _build_runtime(root)
    rolled = store.rollback_lineage(pointer_name=args.pointer, target_hash=args.to_hash, reason=args.reason)
    if not rolled:
        print(json.dumps({"status": "noop", "message": "No earlier lineage revision available to roll back to."}, indent=2))
        return 1
    ckpt = build_checkpoint(root, store, budget, last_completed_job=f"rollback:{rolled['harness_hash'][:12]}", next_action="verify_rolled_back_incumbent")
    store.save_checkpoint(ckpt)
    print(json.dumps({"status": "rolled_back", "pointer": args.pointer, "restored_harness_hash": rolled["harness_hash"], "checkpoint_id": ckpt["checkpoint_id"]}, indent=2))
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    root = _project_root(args.project_root)
    store = SQLiteStateStore(root / "state" / "fennec_state.db", project_root=root)
    out_dir = Path(args.output_dir) if args.output_dir else (root / "experiments" / "exports")
    tables = [args.table] if args.table else ["rollouts", "experiments", "sim_records", "sim_attempts", "proposal_audit_log", "lineage", "checkpoints", "jobs"]
    counts = {t: store.export_jsonl(t, str(out_dir / f"{t}.jsonl")) for t in tables}
    print(json.dumps({"output_dir": str(out_dir), "exported_rows": counts}, indent=2))
    return 0


def cmd_reproduce(args: argparse.Namespace) -> int:
    root = _project_root(args.project_root)
    run_file = root / "experiments" / "runs" / f"{args.run_id}.json"
    if not run_file.exists():
        print(json.dumps({"status": "not_found", "expected_path": str(run_file)}, indent=2))
        return 1
    orig = json.loads(run_file.read_text(encoding="utf-8"))
    cfg, cfg_hash, _, _, store, _, _, harness = _build_runtime(root, provider_override=orig["provider"], model_override=orig["model_id"])
    suite = JsonBenchmarkSuite(root / cfg["experiment"]["evolve_suite_path"])
    tasks = suite.load_tasks(split="evolve")
    rollouts = int(orig["final_summary"]["total_rollouts"] // max(1, orig["final_summary"]["unique_tasks"]))
    _, replayed_summary = execute_suite(
        harness,
        tasks,
        orig["final_harness_cfg"],
        rollouts_per_task=rollouts,
        run_id=f"repro-{args.run_id}",
        seed=int(cfg["experiment"]["seed"]),
        workers=1,
        store=None,
    )
    exact_match = (
        replayed_summary["verified_success_rate"] == orig["final_summary"]["verified_success_rate"]
        and replayed_summary["harness_hash"] == orig["final_harness_hash"]
    )
    print(
        json.dumps(
            {
                "status": "reproduced_exact" if exact_match else "reproduced_with_variance",
                "original_run_id": args.run_id,
                "original_config_hash": orig["config_hash"],
                "current_config_hash": cfg_hash,
                "harness_hash": orig["final_harness_hash"],
                "original_verified_success": orig["final_summary"]["verified_success_rate"],
                "replayed_verified_success": replayed_summary["verified_success_rate"],
                "exact_match": exact_match,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0 if exact_match else 2


def cmd_list_models(args: argparse.Namespace) -> int:
    root = _project_root(args.project_root)
    cfg, _, _, _, _, _, _, _ = _build_runtime(root, preset=args.preset)
    prov = build_provider(args.provider, cfg["providers"])
    if not hasattr(prov, "list_models"):
        print(json.dumps({"provider": args.provider, "models": [], "note": "provider does not implement list_models"}, indent=2))
        return 0
    models = prov.list_models(timeout_seconds=float(args.timeout))
    print(json.dumps({"provider": args.provider, "count": len(models), "models": models}, indent=2, ensure_ascii=False))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    root = _project_root(args.project_root)
    srv = create_app_server(root, host=args.host, port=int(args.port))
    print(json.dumps({"status": "serving", "url": f"http://{args.host}:{args.port}"}))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="fennec-harness", description="Gemini 4 Neon continual agent harness CLI")
    p.add_argument("--project-root", default=None, help="Path to fennec-harness project root")
    p.add_argument("--preset", default=None, help="Config preset: offline | quick | balanced | thorough | paper_scale")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="Probe environment, credentials presence, control integrity, and split isolation")

    p_run = sub.add_parser("run", help="Run a single task rollout")
    p_run.add_argument("--task-id", default=None)
    p_run.add_argument("--provider", default=None)
    p_run.add_argument("--model", default=None)
    p_run.add_argument("--use-seed", action="store_true")

    p_bench = sub.add_parser("benchmark", help="Score a benchmark suite")
    p_bench.add_argument("--split", default="evolve", choices=["evolve", "validation_sealed"])
    p_bench.add_argument("--independent-gate", action="store_true", help="Required flag to read validation_sealed")
    p_bench.add_argument("--workers", type=int, default=1)
    p_bench.add_argument("--rollouts", type=int, default=None)
    p_bench.add_argument("--provider", default=None)
    p_bench.add_argument("--model", default=None)
    p_bench.add_argument("--use-seed", action="store_true")

    p_ev = sub.add_parser("evolve", help="Run SIM-backed CRSI rounds on evolve tasks")
    p_ev.add_argument("--rounds", type=int, default=None)
    p_ev.add_argument("--proposals", type=int, default=None)
    p_ev.add_argument("--rollouts", type=int, default=None)
    p_ev.add_argument("--workers", type=int, default=1)
    p_ev.add_argument("--sim-mode", default=None, choices=["full", "diagnoses_only", "none", "compressed_variant"])
    p_ev.add_argument("--provider", default=None)
    p_ev.add_argument("--model", default=None)
    p_ev.add_argument("--no-fixtures", action="store_true")

    p_prof = sub.add_parser("profile", help="Run Amdahl's Law scaling pilot and generate routing table")
    p_prof.add_argument("--rollouts", type=int, default=1)

    p_res = sub.add_parser("research", help="Poll public literature sources with 48h overlap & gap tracking")
    p_res.add_argument("--force", action="store_true")
    p_res.add_argument("--timeout", type=float, default=8.0)

    sub.add_parser("status", help="Show lineage, queue, lease, budget, SIM, and checkpoint status")

    p_pause = sub.add_parser("pause", help="Set or clear the durable coordinator stop flag")
    p_pause.add_argument("--unpause", action="store_true")
    p_pause.add_argument("--reason", default=None)

    p_resume = sub.add_parser("resume", help="Execute one bounded coordinator wake cycle from durable queue/checkpoint")
    p_resume.add_argument("--clear-pause", action="store_true")

    p_rb = sub.add_parser("rollback", help="Roll back lineage pointer to previous or specified harness hash")
    p_rb.add_argument("--pointer", default="experimental_head", choices=["experimental_head", "stable_pointer"])
    p_rb.add_argument("--to-hash", default=None)
    p_rb.add_argument("--reason", default="operator_rollback")

    p_exp = sub.add_parser("export", help="Export SQLite state tables to portable JSONL files")
    p_exp.add_argument("--table", default=None)
    p_exp.add_argument("--output-dir", default=None)

    p_rep = sub.add_parser("reproduce", help="Deterministically replay a prior experiment run and verify match")
    p_rep.add_argument("--run-id", required=True)

    p_lm = sub.add_parser("list-models", help="Discover deployed models on an authorized provider endpoint")
    p_lm.add_argument("--provider", default="azure_openai")
    p_lm.add_argument("--timeout", type=float, default=15.0)

    p_srv = sub.add_parser("serve", help="Start lightweight local HTTP API server")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8765)

    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        "doctor": cmd_doctor,
        "run": cmd_run,
        "benchmark": cmd_benchmark,
        "evolve": cmd_evolve,
        "profile": cmd_profile,
        "research": cmd_research,
        "status": cmd_status,
        "pause": cmd_pause,
        "resume": cmd_resume,
        "rollback": cmd_rollback,
        "export": cmd_export,
        "reproduce": cmd_reproduce,
        "list-models": cmd_list_models,
        "serve": cmd_serve,
    }
    return dispatch[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
