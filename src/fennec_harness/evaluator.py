"""Independent evaluator, paired statistical comparator (clustered bootstrap 95% CIs), and priority-mode gate."""

from __future__ import annotations

import math
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple

from fennec_harness.config import stable_hash
from fennec_harness.harness import AgentHarness
from fennec_harness.protocols import RolloutTrace, TaskCase
from fennec_harness.storage import SQLiteStateStore


def percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    xs = sorted(values)
    idx = (len(xs) - 1) * (pct / 100.0)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return xs[lo]
    return xs[lo] + (xs[hi] - xs[lo]) * (idx - lo)


def summarize_traces(
    traces: List[RolloutTrace],
    wall_elapsed_seconds: float,
    workers: int = 1,
) -> Dict[str, Any]:
    total = len(traces)
    passed_count = sum(1 for t in traces if t.passed)
    first_attempt_count = sum(1 for t in traces if t.first_attempt_passed)
    latencies = [t.usage.wall_seconds for t in traces]
    total_cost = sum(t.usage.cost_usd for t in traces)
    total_in = sum(t.usage.input_tokens for t in traces)
    total_out = sum(t.usage.output_tokens for t in traces)
    total_calls = sum(t.usage.calls for t in traces)
    total_tool_calls = sum(t.usage.tool_calls for t in traces)
    total_retries = sum(t.usage.retries for t in traces)
    failures = total - passed_count
    is_sim = any(t.is_functional_simulation for t in traces)

    # Group per task (average across rollouts) and per family
    by_task: Dict[str, List[RolloutTrace]] = {}
    by_family: Dict[str, List[RolloutTrace]] = {}
    for t in traces:
        by_task.setdefault(t.task_id, []).append(t)
        by_family.setdefault(t.family, []).append(t)

    per_task_scores = {
        tid: sum(r.score for r in rs) / len(rs) for tid, rs in sorted(by_task.items())
    }
    per_family: Dict[str, Dict[str, Any]] = {}
    for fam, fam_traces in sorted(by_family.items()):
        fam_passed = sum(1 for r in fam_traces if r.passed)
        fam_lats = [r.usage.wall_seconds for r in fam_traces]
        per_family[fam] = {
            "total_rollouts": len(fam_traces),
            "passed_rollouts": fam_passed,
            "verified_success_rate": round(fam_passed / len(fam_traces), 4) if fam_traces else 0.0,
            "p50_wall_seconds": round(percentile(fam_lats, 50), 4),
            "p95_wall_seconds": round(percentile(fam_lats, 95), 4),
            "cost_usd": round(sum(r.usage.cost_usd for r in fam_traces), 6),
        }

    spend_per_success: Optional[float] = None
    zero_success_flag = passed_count == 0
    if passed_count > 0:
        spend_per_success = round(total_cost / passed_count, 6)

    failure_breakdown: Dict[str, int] = {}
    for t in traces:
        if not t.passed:
            cat = t.failure_category or "unknown_failure"
            failure_breakdown[cat] = failure_breakdown.get(cat, 0) + 1

    return {
        "evaluation_mode": "functional_check_simulation_only" if is_sim else "live_model_evaluation",
        "is_functional_simulation": is_sim,
        "harness_hash": traces[0].harness_hash if traces else "",
        "model_id": traces[0].model_id if traces else "",
        "provider": traces[0].provider if traces else "",
        "workers": workers,
        "total_rollouts": total,
        "unique_tasks": len(by_task),
        "passed_rollouts": passed_count,
        "failed_rollouts": failures,
        "zero_successes": zero_success_flag,
        "verified_success_rate": round(passed_count / total, 4) if total else 0.0,
        "first_attempt_success_rate": round(first_attempt_count / total, 4) if total else 0.0,
        "p50_wall_seconds": round(percentile(latencies, 50), 4),
        "p95_wall_seconds": round(percentile(latencies, 95), 4),
        "batch_wall_seconds": round(wall_elapsed_seconds, 4),
        "throughput_rollouts_per_sec": round(total / wall_elapsed_seconds, 3) if wall_elapsed_seconds > 0 else 0.0,
        "input_tokens": total_in,
        "output_tokens": total_out,
        "model_calls": total_calls,
        "tool_calls": total_tool_calls,
        "retries": total_retries,
        "total_cost_usd": round(total_cost, 6),
        "spend_per_verified_success_usd": spend_per_success,
        "failure_breakdown": failure_breakdown,
        "per_family": per_family,
        "per_task_scores": per_task_scores,
    }


def clustered_paired_bootstrap_ci(
    baseline_task_scores: Dict[str, float],
    candidate_task_scores: Dict[str, float],
    resamples: int = 1000,
    seed: int = 20261214,
) -> Dict[str, float]:
    """Paired cluster bootstrap 95% CI over task clusters (each task is one independent cluster)."""
    common_ids = sorted(set(baseline_task_scores.keys()) & set(candidate_task_scores.keys()))
    if not common_ids:
        return {"mean_diff": 0.0, "ci95_low": 0.0, "ci95_high": 0.0, "n_clusters": 0}
    diffs = [candidate_task_scores[tid] - baseline_task_scores[tid] for tid in common_ids]
    n = len(diffs)
    mean_diff = sum(diffs) / n
    rng = random.Random(seed)
    boot_means: List[float] = []
    for _ in range(resamples):
        sample_sum = sum(diffs[rng.randrange(n)] for _ in range(n))
        boot_means.append(sample_sum / n)
    boot_means.sort()
    lo = percentile(boot_means, 2.5)
    hi = percentile(boot_means, 97.5)
    return {
        "mean_diff": round(mean_diff, 4),
        "ci95_low": round(lo, 4),
        "ci95_high": round(hi, 4),
        "n_clusters": n,
    }


def compare_paired_runs(
    baseline_summary: Dict[str, Any],
    candidate_summary: Dict[str, Any],
    task_family_map: Dict[str, str],
    resamples: int = 1000,
    seed: int = 20261214,
) -> Dict[str, Any]:
    """Compute paired diffs, clustered 95% CIs overall & per family, fixed/regressed task IDs, and trade-offs."""
    base_tasks = baseline_summary["per_task_scores"]
    cand_tasks = candidate_summary["per_task_scores"]
    overall_ci = clustered_paired_bootstrap_ci(base_tasks, cand_tasks, resamples=resamples, seed=seed)

    fixed_ids: List[str] = []
    regressed_ids: List[str] = []
    unchanged_pass_ids: List[str] = []
    still_failing_ids: List[str] = []

    for tid in sorted(set(base_tasks.keys()) & set(cand_tasks.keys())):
        b = base_tasks[tid]
        c = cand_tasks[tid]
        if c > b + 1e-9:
            fixed_ids.append(tid)
        elif c < b - 1e-9:
            regressed_ids.append(tid)
        elif c >= 0.999:
            unchanged_pass_ids.append(tid)
        else:
            still_failing_ids.append(tid)

    families = sorted(set(task_family_map.values()))
    per_family_ci: Dict[str, Dict[str, Any]] = {}
    max_family_regression = 0.0
    for fam in families:
        fb = {tid: s for tid, s in base_tasks.items() if task_family_map.get(tid) == fam}
        fc = {tid: s for tid, s in cand_tasks.items() if task_family_map.get(tid) == fam}
        ci = clustered_paired_bootstrap_ci(fb, fc, resamples=resamples, seed=seed + len(fam))
        per_family_ci[fam] = ci
        if ci["mean_diff"] < 0:
            max_family_regression = max(max_family_regression, abs(ci["mean_diff"]))

    base_p95 = max(1e-6, float(baseline_summary["p95_wall_seconds"]))
    cand_p95 = float(candidate_summary["p95_wall_seconds"])
    p95_ratio = round(cand_p95 / base_p95, 4)

    base_cost = float(baseline_summary["total_cost_usd"])
    cand_cost = float(candidate_summary["total_cost_usd"])
    cost_ratio = round((cand_cost / base_cost) if base_cost > 0 else (1.0 if cand_cost == 0 else float("inf")), 4)

    return {
        "overall": overall_ci,
        "per_family": per_family_ci,
        "fixed_ids": fixed_ids,
        "regressed_ids": regressed_ids,
        "unchanged_pass_ids": unchanged_pass_ids,
        "still_failing_ids": still_failing_ids,
        "max_family_regression": round(max_family_regression, 4),
        "tradeoffs": {
            "verified_success_delta": overall_ci["mean_diff"],
            "first_attempt_delta": round(
                candidate_summary["first_attempt_success_rate"] - baseline_summary["first_attempt_success_rate"], 4
            ),
            "p95_latency_ratio": p95_ratio,
            "p95_latency_delta_s": round(cand_p95 - baseline_summary["p95_wall_seconds"], 4),
            "cost_ratio": cost_ratio,
            "cost_delta_usd": round(cand_cost - base_cost, 6),
            "calls_delta": candidate_summary["model_calls"] - baseline_summary["model_calls"],
            "tool_calls_delta": candidate_summary["tool_calls"] - baseline_summary["tool_calls"],
            "retries_delta": candidate_summary["retries"] - baseline_summary["retries"],
        },
    }


def evaluate_selection_gate(
    baseline_summary: Dict[str, Any],
    candidate_summary: Dict[str, Any],
    paired: Dict[str, Any],
    priority: str,
    release_gates: Dict[str, Any],
    stable_gate: bool = False,
) -> Tuple[bool, str, List[str]]:
    """Priority-aware selection decision showing explicit trade-offs without hiding regressions.

    - `stable_gate=True`: enforces strict `ci95_low > 0` for local stable pointer promotion.
    - `stable_gate=False` (experimental lineage): requires `gain >= min_practical_gain`,
      `ci95_low >= 0.0`, `>= 2` fixed tasks, and zero regressions.
    """
    reasons: List[str] = []
    gain = paired["overall"]["mean_diff"]
    ci_low = paired["overall"]["ci95_low"]
    fixed_count = len(paired["fixed_ids"])
    regressed = paired["regressed_ids"]
    max_fam_reg = paired["max_family_regression"]
    min_gain = float(release_gates.get("min_practical_gain", 0.05))
    allowed_fam_reg = float(release_gates.get("max_family_regression", 0.0))
    max_lat_ratio = float(release_gates.get("max_p95_latency_increase_ratio_balanced", 1.25))
    max_cost_ratio = float(release_gates.get("max_cost_increase_ratio_balanced", 1.15))
    quality_floor = float(release_gates.get("min_quality_floor_cost_latency_modes", 0.70))

    if regressed or max_fam_reg > allowed_fam_reg + 1e-9:
        reasons.append(f"rejected_regression:regressed_ids={regressed},max_family_regression={max_fam_reg}")
        return False, "reject_regression", reasons

    ci_ok = (ci_low > 0.0) if stable_gate else (ci_low > 0.0 or (ci_low >= 0.0 and fixed_count >= 2))

    if priority == "balanced":
        if paired["tradeoffs"]["cost_ratio"] > max_cost_ratio:
            reasons.append(f"rejected_cost_cap:cost_ratio={paired['tradeoffs']['cost_ratio']}>{max_cost_ratio}")
            return False, "reject_cost", reasons
        if paired["tradeoffs"]["p95_latency_ratio"] > max_lat_ratio and gain < min_gain * 2:
            reasons.append(f"rejected_latency_cap:p95_ratio={paired['tradeoffs']['p95_latency_ratio']}>{max_lat_ratio}")
            return False, "reject_latency", reasons
        if gain >= min_gain and ci_ok:
            reasons.append(f"accepted_balanced:gain=+{gain:.4f},ci95_low={ci_low:+.4f},fixed={fixed_count},regressions=0")
            return True, "accept", reasons
        # Practical tie-breaker: lower cost then latency when success is preserved
        if abs(gain) < 1e-9 and (
            paired["tradeoffs"]["cost_delta_usd"] < 0 or paired["tradeoffs"]["p95_latency_delta_s"] < -0.002
        ):
            reasons.append("accepted_balanced_tiebreak:equal_success_lower_cost_or_latency")
            return True, "accept", reasons
        reasons.append(f"rejected_weak_evidence:gain={gain:.4f},ci95_low={ci_low:.4f},fixed={fixed_count},min_gain={min_gain}")
        return False, "reject_weak_evidence", reasons

    if priority == "quality":
        if gain >= min_gain and ci_ok:
            reasons.append(f"accepted_quality:gain=+{gain:.4f},ci95_low={ci_low:+.4f},fixed={fixed_count}")
            return True, "accept", reasons
        reasons.append(f"rejected_quality_weak:gain={gain:.4f},ci95_low={ci_low:.4f},fixed={fixed_count}")
        return False, "reject_weak_evidence", reasons

    if priority == "cost":
        if candidate_summary["verified_success_rate"] < quality_floor:
            reasons.append(f"rejected_quality_floor:{candidate_summary['verified_success_rate']}<{quality_floor}")
            return False, "reject_quality_floor", reasons
        if paired["tradeoffs"]["cost_delta_usd"] < 0 or gain >= min_gain:
            reasons.append("accepted_cost_mode")
            return True, "accept", reasons
        reasons.append("rejected_no_cost_or_quality_win")
        return False, "reject_no_gain", reasons

    if priority == "latency":
        if candidate_summary["verified_success_rate"] < quality_floor:
            reasons.append(f"rejected_quality_floor:{candidate_summary['verified_success_rate']}<{quality_floor}")
            return False, "reject_quality_floor", reasons
        if paired["tradeoffs"]["p95_latency_delta_s"] < 0 or gain >= min_gain:
            reasons.append("accepted_latency_mode")
            return True, "accept", reasons
        reasons.append("rejected_no_latency_or_quality_win")
        return False, "reject_no_gain", reasons

    reasons.append(f"unknown_priority:{priority}")
    return False, "reject_invalid_priority", reasons


def execute_suite(
    harness: AgentHarness,
    tasks: List[TaskCase],
    harness_cfg: Dict[str, Any],
    rollouts_per_task: int,
    run_id: str,
    seed: int,
    workers: int = 1,
    store: Optional[SQLiteStateStore] = None,
) -> Tuple[List[RolloutTrace], Dict[str, Any]]:
    """Run all (task, rollout) jobs serially or with bounded worker concurrency."""
    jobs = [(task, r_idx) for task in tasks for r_idx in range(rollouts_per_task)]
    traces: List[RolloutTrace] = []
    t0 = time.perf_counter()

    if workers <= 1:
        for task, r_idx in jobs:
            tr = harness.run_task(
                task=task,
                harness_cfg=harness_cfg,
                rollout_index=r_idx,
                run_id=run_id,
                seed=seed,
                worker_id="worker-1",
            )
            traces.append(tr)
            if store:
                store.record_rollout(tr)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = {
                pool.submit(
                    harness.run_task,
                    task,
                    harness_cfg,
                    r_idx,
                    run_id,
                    seed,
                    f"worker-{(i % workers) + 1}",
                ): (task.task_id, r_idx)
                for i, (task, r_idx) in enumerate(jobs)
            }
            for fut in as_completed(futs):
                tr = fut.result()
                traces.append(tr)
                if store:
                    store.record_rollout(tr)

    traces.sort(key=lambda t: (t.task_id, t.rollout_index))
    elapsed = time.perf_counter() - t0
    summary = summarize_traces(traces, wall_elapsed_seconds=elapsed, workers=workers)
    summary["harness_hash"] = stable_hash(harness_cfg)
    return traces, summary
