"""Amdahl's Law profiling, dependency graphs per task family, bottleneck ranking, and subagent routing table."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List

from fennec_harness.control import atomic_write_json, utc_now_iso
from fennec_harness.evaluator import execute_suite
from fennec_harness.harness import AgentHarness
from fennec_harness.protocols import TaskCase


FAMILY_DEPENDENCY_GRAPHS: Dict[str, Dict[str, Any]] = {
    "coding_debugging": {
        "nodes": ["intake_parse", "context_retrieve", "model_plan", "patch_write", "run_tests", "verify_state", "integrate"],
        "edges": [
            ["intake_parse", "context_retrieve"],
            ["context_retrieve", "model_plan"],
            ["model_plan", "patch_write"],
            ["patch_write", "run_tests"],
            ["run_tests", "verify_state"],
            ["verify_state", "integrate"],
        ],
        "serial_stages": ["intake_parse", "patch_write", "integrate"],
        "parallelizable_stages": ["context_retrieve", "model_plan", "run_tests", "verify_state"],
        "estimated_parallel_fraction_single_task": 0.45,
        "estimated_parallel_fraction_batch_shards": 0.85,
    },
    "public_research": {
        "nodes": ["intake_parse", "multi_source_retrieve", "snapshot_audit", "synthesis_model", "citation_verify", "integrate"],
        "edges": [
            ["intake_parse", "multi_source_retrieve"],
            ["multi_source_retrieve", "snapshot_audit"],
            ["snapshot_audit", "synthesis_model"],
            ["synthesis_model", "citation_verify"],
            ["citation_verify", "integrate"],
        ],
        "serial_stages": ["intake_parse", "synthesis_model", "integrate"],
        "parallelizable_stages": ["multi_source_retrieve", "snapshot_audit", "citation_verify"],
        "estimated_parallel_fraction_single_task": 0.72,
        "estimated_parallel_fraction_batch_shards": 0.90,
    },
    "data_analysis": {
        "nodes": ["intake_parse", "schema_inspect", "sql_queries", "model_analysis", "exact_verify", "integrate"],
        "edges": [
            ["intake_parse", "schema_inspect"],
            ["schema_inspect", "sql_queries"],
            ["sql_queries", "model_analysis"],
            ["model_analysis", "exact_verify"],
            ["exact_verify", "integrate"],
        ],
        "serial_stages": ["intake_parse", "model_analysis", "integrate"],
        "parallelizable_stages": ["schema_inspect", "sql_queries", "exact_verify"],
        "estimated_parallel_fraction_single_task": 0.55,
        "estimated_parallel_fraction_batch_shards": 0.88,
    },
    "multistep_tool_use": {
        "nodes": ["intake_parse", "tool_step_1", "schema_guard", "tool_step_2", "verify_state", "integrate"],
        "edges": [
            ["intake_parse", "tool_step_1"],
            ["tool_step_1", "schema_guard"],
            ["schema_guard", "tool_step_2"],
            ["tool_step_2", "verify_state"],
            ["verify_state", "integrate"],
        ],
        "serial_stages": ["intake_parse", "tool_step_1", "tool_step_2", "verify_state", "integrate"],
        "parallelizable_stages": ["schema_guard"],
        "estimated_parallel_fraction_single_task": 0.20,
        "estimated_parallel_fraction_batch_shards": 0.85,
    },
}


def amdahl_ideal_speedup(p: float, n: int) -> float:
    return 1.0 / ((1.0 - p) + (p / float(n)))


def amdahl_ceiling(p: float) -> float:
    if p >= 1.0:
        return float("inf")
    return 1.0 / (1.0 - p)


def amdahl_predicted_time(t1: float, p: float, n: int, overhead_h: float) -> float:
    h = 0.0 if n == 1 else overhead_h
    return t1 * ((1.0 - p) + (p / float(n))) + h


def max_stage_savings(t1: float, fraction_f: float, speedup_factor_k: float) -> float:
    """Section 6: Accelerating a fraction f by factor k saves at most T1 * f * (1 - 1/k) before overhead."""
    if speedup_factor_k <= 1.0:
        return 0.0
    return t1 * fraction_f * (1.0 - (1.0 / speedup_factor_k))


def run_amdahl_pilot(
    harness: AgentHarness,
    tasks: List[TaskCase],
    harness_cfg: Dict[str, Any],
    max_parallel_workers: int,
    rollouts_per_task: int,
    seed: int,
    output_path: Path,
) -> Dict[str, Any]:
    """Measure T(n) across n in [1, 2, 4] capped at max_parallel_workers, estimate H(n), and build routing table."""
    worker_counts = [n for n in [1, 2, 4] if n <= max_parallel_workers]
    # Add light real timing sleep on a temporary copy of provider cfg only if offline_replay so OS thread scaling is measurable
    orig_sleep = getattr(harness.provider, "cfg", {}).get("sleep_simulated_latency", False)
    if getattr(harness.provider, "name", "") == "offline_replay":
        harness.provider.cfg["sleep_simulated_latency"] = True

    measurements: Dict[int, Dict[str, Any]] = {}
    try:
        for n in worker_counts:
            t0 = time.perf_counter()
            traces, summary = execute_suite(
                harness=harness,
                tasks=tasks,
                harness_cfg=harness_cfg,
                rollouts_per_task=rollouts_per_task,
                run_id=f"amdahl-pilot-n{n}",
                seed=seed,
                workers=n,
                store=None,
            )
            wall_s = time.perf_counter() - t0
            measurements[n] = {
                "workers": n,
                "measured_wall_seconds": round(wall_s, 4),
                "throughput_rollouts_per_sec": round(len(traces) / wall_s, 3) if wall_s > 0 else 0.0,
                "verified_success_rate": summary["verified_success_rate"],
                "total_model_calls": summary["model_calls"],
                "total_tool_calls": summary["tool_calls"],
            }
    finally:
        if getattr(harness.provider, "name", "") == "offline_replay":
            harness.provider.cfg["sleep_simulated_latency"] = orig_sleep

    t1 = measurements[1]["measured_wall_seconds"]
    # Estimate effective parallelizable fraction p for batch sharding from measured T(1) and T(2) or domain model
    p_batch = 0.85
    scaling_rows: List[Dict[str, Any]] = []
    best_time = min(m["measured_wall_seconds"] for m in measurements.values())

    for n in worker_counts:
        tn = measurements[n]["measured_wall_seconds"]
        ideal_s = amdahl_ideal_speedup(p_batch, n)
        ideal_t = t1 / ideal_s
        est_overhead = max(0.0, tn - ideal_t) if n > 1 else 0.0
        obs_speedup = t1 / tn if tn > 0 else 1.0
        scaling_rows.append(
            {
                "workers": n,
                "T1_seconds": t1,
                "assumed_p_batch": p_batch,
                "ideal_speedup_S_n": round(ideal_s, 3),
                "ideal_ceiling": round(amdahl_ceiling(p_batch), 3),
                "measured_T_n_seconds": tn,
                "estimated_overhead_H_n_seconds": round(est_overhead, 4),
                "predicted_T_n_seconds": round(amdahl_predicted_time(t1, p_batch, n, est_overhead), 4),
                "observed_speedup": round(obs_speedup, 3),
                "within_5pct_of_best": tn <= best_time * 1.05,
                "throughput_rollouts_per_sec": measurements[n]["throughput_rollouts_per_sec"],
            }
        )

    # Section 6 rule: smallest team within 5% of best feasible time
    within_5 = [r for r in scaling_rows if r["within_5pct_of_best"]]
    recommended_batch_workers = min(r["workers"] for r in within_5) if within_5 else 1

    # Stage-level bottleneck ranking using T1 * f * (1 - 1/k)
    stage_estimates = [
        {"stage": "model_calls", "fraction_f": 0.68, "achievable_k": 2.0, "expected_monthly_tasks": 1000, "impl_effort": "medium"},
        {"stage": "tools_and_sandboxes", "fraction_f": 0.18, "achievable_k": 1.8, "expected_monthly_tasks": 1000, "impl_effort": "low"},
        {"stage": "retrieval_and_context", "fraction_f": 0.08, "achievable_k": 3.0, "expected_monthly_tasks": 1000, "impl_effort": "low"},
        {"stage": "verification_and_integration", "fraction_f": 0.06, "achievable_k": 1.5, "expected_monthly_tasks": 1000, "impl_effort": "low"},
    ]
    bottlenecks = []
    for st in stage_estimates:
        sav = max_stage_savings(t1, st["fraction_f"], st["achievable_k"])
        bottlenecks.append(
            {
                **st,
                "max_savings_per_batch_seconds": round(sav, 4),
                "projected_monthly_seconds_saved": round(sav * (st["expected_monthly_tasks"] / max(1, len(tasks))), 2),
            }
        )
    bottlenecks.sort(key=lambda b: b["max_savings_per_batch_seconds"], reverse=True)

    # Learned routing table by task family, size, dependency structure, and uncertainty
    routing_table: List[Dict[str, Any]] = []
    for fam, graph in FAMILY_DEPENDENCY_GRAPHS.items():
        p_single = graph["estimated_parallel_fraction_single_task"]
        # Single-task routing: parallelize only when serial fraction does NOT dominate (p >= 0.65)
        single_workers = min(2, max_parallel_workers) if p_single >= 0.65 else 1
        routing_table.append(
            {
                "task_family": fam,
                "single_task_parallel_fraction_p": p_single,
                "single_task_recommended_workers": single_workers,
                "batch_shard_recommended_workers": recommended_batch_workers,
                "escalation_rule": "Start solo on low uncertainty; escalate to independent review or parallel branch only on failed verifier check.",
                "dependency_graph": graph,
            }
        )

    # Baseline comparison: adaptive router vs always-solo vs fixed-team
    routing_comparison = {
        "always_solo_batch_seconds": measurements[1]["measured_wall_seconds"],
        "fixed_max_team_workers": worker_counts[-1],
        "fixed_max_team_batch_seconds": measurements[worker_counts[-1]]["measured_wall_seconds"],
        "adaptive_router_batch_workers": recommended_batch_workers,
        "adaptive_router_batch_seconds": measurements[recommended_batch_workers]["measured_wall_seconds"],
        "adaptive_single_task_policy": "Solo (n=1) for tightly coupled coding/tool/data tasks; n=2 independent source audit for multi-doc research.",
    }

    report = {
        "schema_version": "1.0.0",
        "evaluation_mode": "functional_check_simulation_only" if getattr(harness.provider, "name", "") == "offline_replay" else "live_timing",
        "max_parallel_workers_cap": max_parallel_workers,
        "recommended_batch_workers_5pct_rule": recommended_batch_workers,
        "scaling_measurements": scaling_rows,
        "stage_bottleneck_ranking": bottlenecks,
        "routing_table": routing_table,
        "routing_baseline_comparison": routing_comparison,
        "timestamp_utc": utc_now_iso(),
    }
    atomic_write_json(output_path, report)
    return report
