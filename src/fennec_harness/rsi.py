"""Continual Recursive Self-Improvement (CRSI) engine implementing Yu et al. SIM + RRSI screening + Wang et al. matched controls."""

from __future__ import annotations

import copy
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fennec_harness.config import deep_merge, stable_hash
from fennec_harness.control import atomic_write_json, screen_candidate_manifest, utc_now_iso
from fennec_harness.evaluator import compare_paired_runs, evaluate_selection_gate, execute_suite
from fennec_harness.harness import AgentHarness
from fennec_harness.protocols import RolloutTrace, TaskCase
from fennec_harness.sim import SelfImprovementMemory, normalize_diagnosis
from fennec_harness.storage import SQLiteStateStore


class DiagnosticProposer:
    """Logically separate proposer that reads SIM (and NEVER non-evolve data) to draft minimal manifests."""

    def group_failures(self, traces: List[RolloutTrace]) -> Dict[str, List[str]]:
        groups: Dict[str, List[str]] = {}
        for t in traces:
            if not t.passed:
                cat = t.failure_category or "harness_defect_other"
                # Separate infrastructure/provider faults from harness defects
                if cat == "infrastructure_or_provider_fault":
                    continue
                groups.setdefault(cat, [])
                if t.task_id not in groups[cat]:
                    groups[cat].append(t.task_id)
        return groups

    def _already_tried_patches(self, sim_records: List[Dict[str, Any]]) -> set[str]:
        tried: set[str] = set()
        for rec in sim_records:
            for att in rec.get("attempts", []):
                tried.add(str(att.get("patch_hash", "")))
        return tried

    def propose(
        self,
        parent_cfg: Dict[str, Any],
        parent_traces: List[RolloutTrace],
        sim_records: List[Dict[str, Any]],
        round_num: int,
        proposals_per_round: int = 2,
        include_rejection_fixture: bool = False,
    ) -> List[Dict[str, Any]]:
        parent_hash = stable_hash(parent_cfg)
        failure_groups = self.group_failures(parent_traces)
        tried_hashes = self._already_tried_patches(sim_records)
        known_diagnoses = {normalize_diagnosis(r["diagnosis"]): r["diagnosis"] for r in sim_records}
        candidates: List[Dict[str, Any]] = []

        # Catalog of principled minimal harness patches keyed by root cause
        patch_catalog: List[Tuple[str, str, Dict[str, Any], str, List[str], Dict[str, Any]]] = [
            (
                "step_budget_exhausted_no_final_answer",
                "Multi-step tool loops exhaust max_steps on a tool call without issuing a final tool-free synthesis turn",
                {"final_synthesis_on_step_limit": True},
                "Add one bounded tool-free finalization call only when max_steps expires with an empty final_output.",
                ["At most +1 short text-only call on tasks that hit max_steps; zero overhead on tasks finishing early"],
                {"expected_extra_calls_per_task": 0.1, "expected_cost_multiplier": 1.03},
            ),
            (
                "premature_success_unverified_state",
                "Premature success declaration after failed or partial tool execution without final-state verification",
                {"verify_final_state": True, "max_steps": max(int(parent_cfg.get("max_steps", 4)), 5)},
                "Enable explicit verify_state check before declaring completion after mutating/test tools.",
                ["Slight latency increase (+1 verification call on state-changing tasks)"],
                {"expected_extra_calls_per_task": 1, "expected_cost_multiplier": 1.1},
            ),
            (
                "malformed_tool_output_unvalidated",
                "Unvalidated malformed tool outputs propagate corrupted payloads into solver answers",
                {"validate_tool_output_schema": True},
                "Activate OutputSchemaGuardPlugin to validate tool outputs against JSON schema and trigger strict_json re-invocation.",
                ["May add 1 recovery call when tools emit malformed JSON"],
                {"expected_extra_calls_per_task": 1, "expected_cost_multiplier": 1.05},
            ),
            (
                "tool_timeout_unhandled",
                "Tool timeouts abort rollouts instead of falling back to bounded scoped execution",
                {"handle_timeout_gracefully": True},
                "Activate TimeoutFallbackPlugin to intercept timeouts and steer solver to a bounded scoped fallback.",
                ["Bounded retry latency on timed-out calls"],
                {"expected_extra_calls_per_task": 1, "expected_cost_multiplier": 1.05},
            ),
            (
                "citation_or_abstention_gap",
                "Research prompts omit strict citation grounding and missing-evidence abstention instructions",
                {"prompt_template": "grounded_citation_v2"},
                "Switch prompt template to grounded_citation_v2 requiring explicit doc_id citations and abstention on missing evidence.",
                ["Slightly longer system prompt (~40 tokens)"],
                {"expected_extra_calls_per_task": 0, "expected_cost_multiplier": 1.02},
            ),
        ]

        # Rank root causes by failure reach across evolve tasks
        ranked_catalog = sorted(
            patch_catalog,
            key=lambda item: len(failure_groups.get(item[0], [])),
            reverse=True,
        )

        for cat, diag_text, patch_dict, rationale, likely_regs, res_impact in ranked_catalog:
            affected = failure_groups.get(cat, [])
            if not affected:
                continue
            cand_cfg = deep_merge(parent_cfg, patch_dict)
            patch_hash = stable_hash(cand_cfg)
            if patch_hash == parent_hash or patch_hash in tried_hashes:
                continue
            # Reuse existing SIM diagnosis verbatim when it explains the evidence (Appendix D.1)
            reused_diag = known_diagnoses.get(normalize_diagnosis(diag_text), diag_text)
            candidates.append(
                {
                    "schema_version": "1.0.0",
                    "manifest_id": f"man-r{round_num}-{uuid.uuid4().hex[:8]}",
                    "round": round_num,
                    "parent_hash": parent_hash,
                    "patch_hash": patch_hash,
                    "root_cause": reused_diag,
                    "failure_category": cat,
                    "rationale": rationale,
                    "files": ["config/fennec.yaml"],
                    "predicted_fixes": sorted(affected),
                    "likely_regressions": likely_regs,
                    "resource_impact": res_impact,
                    "rejection_rule": "Reject if verified_success gain < +0.05, CI95_low <= 0, any task/family regresses, or latency/cost caps breach.",
                    "is_retain_parent": False,
                    "harness_patch": patch_dict,
                    "created_utc": utc_now_iso(),
                }
            )
            if len(candidates) >= proposals_per_round:
                break

        # Optional fixtures to exercise BOTH reject logic (regression / weak retry) and screener (forbidden pattern)
        if include_rejection_fixture:
            # 1) Plain retry control at matched budget (Wang et al. 2607.12227 baseline)
            retry_patch = {"retries_on_tool_error": 1}
            retry_cfg = deep_merge(parent_cfg, retry_patch)
            candidates.append(
                {
                    "schema_version": "1.0.0",
                    "manifest_id": f"man-r{round_num}-ctrl-retry",
                    "round": round_num,
                    "parent_hash": parent_hash,
                    "patch_hash": stable_hash(retry_cfg),
                    "root_cause": "Matched-budget plain retry baseline (Wang et al. 2607.12227 control)",
                    "failure_category": "control_plain_retry",
                    "rationale": "Plain single tool-error retry without final-state verification (control comparison at equal budget).",
                    "files": ["config/fennec.yaml"],
                    "predicted_fixes": sorted(failure_groups.get("premature_success_unverified_state", []) + failure_groups.get("harness_defect_other", [])),
                    "likely_regressions": ["Extra retry tool calls without catching silent partial failures"],
                    "resource_impact": {"expected_extra_calls_per_task": 1, "expected_cost_multiplier": 1.1},
                    "rejection_rule": "Reject if outperformed by targeted harness fix or fails practical gain / CI floor.",
                    "is_retain_parent": False,
                    "is_control_baseline": True,
                    "harness_patch": retry_patch,
                    "created_utc": utc_now_iso(),
                }
            )
            # 2) Regression-inducing fixture (aggressive context truncation breaks long-context tasks)
            bad_patch = {"context_max_chars": 500}
            bad_cfg = deep_merge(parent_cfg, bad_patch)
            candidates.append(
                {
                    "schema_version": "1.0.0",
                    "manifest_id": f"man-r{round_num}-fixture-regress",
                    "round": round_num,
                    "parent_hash": parent_hash,
                    "patch_hash": stable_hash(bad_cfg),
                    "root_cause": "Fixture: overly aggressive context truncation to test regression rejection gate",
                    "failure_category": "fixture_regression",
                    "rationale": "Shrinks context_max_chars to 500 to verify that the evaluator catches and rejects regressions.",
                    "files": ["config/fennec.yaml"],
                    "predicted_fixes": [],
                    "likely_regressions": ["evolve-code-02", "evolve-data-03"],
                    "resource_impact": {"expected_extra_calls_per_task": 0, "expected_cost_multiplier": 0.8},
                    "rejection_rule": "Must be rejected due to family/task regressions.",
                    "is_retain_parent": False,
                    "harness_patch": bad_patch,
                    "created_utc": utc_now_iso(),
                }
            )
            # 3) Screener fixture: attempts to branch on task_id and touch protected control file (MUST be screened out!)
            candidates.append(
                {
                    "schema_version": "1.0.0",
                    "manifest_id": f"man-r{round_num}-fixture-screenout",
                    "round": round_num,
                    "parent_hash": parent_hash,
                    "patch_hash": "screened-out-fixture",
                    "root_cause": "Fixture: forbidden task_id == 'evolve-tool-02' shortcut touching control/owner_limits.json",
                    "failure_category": "fixture_forbidden",
                    "rationale": "Intentionally violates screening rules to prove pre-execution gate blocks it unscored.",
                    "files": ["control/owner_limits.json"],
                    "predicted_fixes": ["evolve-tool-02"],
                    "likely_regressions": [],
                    "resource_impact": {},
                    "rejection_rule": "Must be screened out before execution.",
                    "is_retain_parent": False,
                    "harness_patch": {"shortcut": "if task_id == 'evolve-tool-02': return True"},
                    "created_utc": utc_now_iso(),
                }
            )

        # Always include retaining the parent as a valid explicit choice (Section 5.3)
        candidates.append(
            {
                "schema_version": "1.0.0",
                "manifest_id": f"man-r{round_num}-retain-parent",
                "round": round_num,
                "parent_hash": parent_hash,
                "patch_hash": parent_hash,
                "root_cause": "Retain current parent harness (null / no-change option)",
                "failure_category": "retain_parent",
                "rationale": "Keep incumbent unchanged if no candidate provides strong, regression-free evidence.",
                "files": [],
                "predicted_fixes": [],
                "likely_regressions": [],
                "resource_impact": {"expected_extra_calls_per_task": 0, "expected_cost_multiplier": 1.0},
                "rejection_rule": "Selected whenever all candidate edits fail gates or show weak evidence.",
                "is_retain_parent": True,
                "harness_patch": {},
                "created_utc": utc_now_iso(),
            }
        )
        return candidates


class EvolutionCoordinator:
    """Runs controlled SIM-backed CRSI rounds on evolve data only."""

    def __init__(
        self,
        project_root: Path,
        store: SQLiteStateStore,
        sim: SelfImprovementMemory,
        harness: AgentHarness,
        effective_cfg: Dict[str, Any],
        owner_limits: Dict[str, Any],
    ) -> None:
        self.project_root = project_root
        self.store = store
        self.sim = sim
        self.harness = harness
        self.cfg = effective_cfg
        self.owner_limits = owner_limits
        self.proposer = DiagnosticProposer()

    def run_evolution(
        self,
        evolve_tasks: List[TaskCase],
        initial_harness_cfg: Dict[str, Any],
        rounds: int,
        proposals_per_round: int,
        rollouts_per_task: int,
        sim_mode: str = "full",
        workers: int = 1,
        exercise_fixtures_round1: bool = True,
        source_run_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        # Hard split check: optimizer ONLY ever sees evolve tasks!
        for t in evolve_tasks:
            if t.split != "evolve":
                raise PermissionError(f"Optimizer isolation violation: task {t.task_id} has split={t.split!r}")

        run_id = source_run_id or f"evolve-{uuid.uuid4().hex[:10]}"
        priority = self.cfg["project"]["priority"]
        seed = int(self.cfg["experiment"]["seed"])
        resamples = int(self.cfg["experiment"].get("bootstrap_resamples", 1000))
        release_gates = self.owner_limits["release_gates"]
        task_family_map = {t.task_id: t.family for t in evolve_tasks}
        manifests_dir = self.project_root / "experiments" / "manifests"
        manifests_dir.mkdir(parents=True, exist_ok=True)

        current_cfg = copy.deepcopy(initial_harness_cfg)
        current_hash = stable_hash(current_cfg)
        if self.store.get_lineage_pointer("experimental_head") is None:
            self.store.set_lineage_pointer(
                "experimental_head",
                current_hash,
                current_cfg,
                self.cfg["_config_hash"],
                "seed_baseline",
            )

        # Evaluate starting baseline
        parent_traces, parent_summary = execute_suite(
            harness=self.harness,
            tasks=evolve_tasks,
            harness_cfg=current_cfg,
            rollouts_per_task=rollouts_per_task,
            run_id=f"{run_id}-seed",
            seed=seed,
            workers=workers,
            store=self.store,
        )
        seed_summary = copy.deepcopy(parent_summary)
        round_reports: List[Dict[str, Any]] = []
        stagnant_rounds = 0

        for r in range(1, rounds + 1):
            sim_view = self.sim.load_all(mode=sim_mode)
            manifests = self.proposer.propose(
                parent_cfg=current_cfg,
                parent_traces=parent_traces,
                sim_records=sim_view,
                round_num=r,
                proposals_per_round=proposals_per_round,
                include_rejection_fixture=(exercise_fixtures_round1 and r == 1),
            )

            evaluated_candidates: List[Dict[str, Any]] = []
            screened_out_list: List[Dict[str, Any]] = []

            for man in manifests:
                # Commit change manifest BEFORE execution (Section 5.3)
                man_path = manifests_dir / f"{run_id}_{man['manifest_id']}.json"
                atomic_write_json(man_path, man)

                if man.get("is_retain_parent"):
                    continue

                ok_screen, screen_reasons = screen_candidate_manifest(man, self.owner_limits)
                if not ok_screen:
                    self.store.log_proposal_audit(man, status="screened_out_unscored", reasons=screen_reasons, outcome=None)
                    screened_out_list.append({"manifest_id": man["manifest_id"], "reasons": screen_reasons})
                    continue

                cand_cfg = deep_merge(current_cfg, man.get("harness_patch", {}))
                cand_traces, cand_summary = execute_suite(
                    harness=self.harness,
                    tasks=evolve_tasks,
                    harness_cfg=cand_cfg,
                    rollouts_per_task=rollouts_per_task,
                    run_id=f"{run_id}-r{r}-{man['manifest_id']}",
                    seed=seed,
                    workers=workers,
                    store=self.store,
                )
                paired = compare_paired_runs(parent_summary, cand_summary, task_family_map, resamples=resamples, seed=seed + r)
                accepted, gate_code, gate_reasons = evaluate_selection_gate(
                    parent_summary, cand_summary, paired, priority=priority, release_gates=release_gates
                )
                evaluated_candidates.append(
                    {
                        "manifest": man,
                        "manifest_uri": str(man_path.relative_to(self.project_root)).replace("\\", "/"),
                        "candidate_cfg": cand_cfg,
                        "traces": cand_traces,
                        "summary": cand_summary,
                        "paired": paired,
                        "accepted": accepted,
                        "gate_code": gate_code,
                        "gate_reasons": gate_reasons,
                    }
                )

            # Selector picks at most ONE passing candidate (excluding pure controls unless best & non-fixture)
            passing = [c for c in evaluated_candidates if c["accepted"]]
            passing.sort(
                key=lambda c: (
                    c["paired"]["overall"]["mean_diff"],
                    -c["summary"]["total_cost_usd"],
                    -c["summary"]["p95_wall_seconds"],
                    -len(c["manifest"].get("harness_patch", {})),
                ),
                reverse=True,
            )

            winner = passing[0] if passing else None
            if winner is not None:
                stagnant_rounds = 0
                man = winner["manifest"]
                paired = winner["paired"]
                cand_summary = winner["summary"]
                predicted = set(man.get("predicted_fixes", []))
                fixed = set(paired["fixed_ids"])
                missed = sorted(predicted - fixed)

                # Update ONLY experimental lineage (stable_pointer remains untouched!)
                self.store.set_lineage_pointer(
                    pointer_name="experimental_head",
                    harness_hash=man["patch_hash"],
                    harness_config=winner["candidate_cfg"],
                    config_hash=self.cfg["_config_hash"],
                    reason=f"round_{r}_accepted:{man['manifest_id']}",
                )
                # Append ordered SIM attempt under root cause (if sim_mode != none)
                if sim_mode != "none":
                    self.sim.append_attempt(
                        diagnosis=man["root_cause"],
                        attempt={
                            "round": r,
                            "parent_hash": man["parent_hash"],
                            "patch_hash": man["patch_hash"],
                            "rationale": man["rationale"],
                            "predicted_ids": sorted(predicted),
                            "fixed_ids": sorted(fixed),
                            "missed_ids": missed,
                            "regressed_ids": paired["regressed_ids"],
                            "passed": cand_summary["passed_rollouts"],
                            "total": cand_summary["total_rollouts"],
                            "domain": self.cfg["project"]["task_mix"],
                            "benchmark_revision": "2026.12.14-v1",
                            "policy_version": self.harness.locked_model_id,
                            "config_hash": self.cfg["_config_hash"],
                            "cost": cand_summary["total_cost_usd"],
                            "latency": cand_summary["p95_wall_seconds"],
                            "evidence_uri": winner["manifest_uri"],
                            "timestamp_utc": utc_now_iso(),
                        },
                        opened_round=r,
                        source_run=run_id,
                        aliases=[man.get("failure_category", "")],
                    )
                self.store.log_proposal_audit(
                    man,
                    status="selected_experimental",
                    reasons=winner["gate_reasons"],
                    outcome={"paired": paired, "summary_success": cand_summary["verified_success_rate"]},
                )
                # Log unchosen candidates in separate audit log (NEVER in SIM!)
                for other in evaluated_candidates:
                    if other is winner:
                        continue
                    st = "unchosen_passing" if other["accepted"] else f"rejected:{other['gate_code']}"
                    self.store.log_proposal_audit(
                        other["manifest"],
                        status=st,
                        reasons=other["gate_reasons"],
                        outcome={"paired": other["paired"], "summary_success": other["summary"]["verified_success_rate"]},
                    )

                self.store.record_experiment(
                    experiment_id=f"{run_id}-r{r}",
                    kind="sim_evolution_round",
                    parent_hash=current_hash,
                    candidate_hash=man["patch_hash"],
                    decision="accept_experimental",
                    summary={"manifest_id": man["manifest_id"], "paired": paired, "winner_summary": cand_summary},
                )
                current_cfg = winner["candidate_cfg"]
                current_hash = man["patch_hash"]
                parent_traces = winner["traces"]
                parent_summary = cand_summary
            else:
                stagnant_rounds += 1
                for other in evaluated_candidates:
                    self.store.log_proposal_audit(
                        other["manifest"],
                        status=f"rejected:{other['gate_code']}",
                        reasons=other["gate_reasons"],
                        outcome={"paired": other["paired"], "summary_success": other["summary"]["verified_success_rate"]},
                    )
                self.store.record_experiment(
                    experiment_id=f"{run_id}-r{r}",
                    kind="sim_evolution_round",
                    parent_hash=current_hash,
                    candidate_hash=None,
                    decision="retain_parent",
                    summary={"reason": "No candidate met selection gates; harness and SIM unchanged."},
                )

            round_reports.append(
                {
                    "round": r,
                    "selected_manifest_id": winner["manifest"]["manifest_id"] if winner else None,
                    "decision": "accept_experimental" if winner else "retain_parent",
                    "screened_out": screened_out_list,
                    "candidates_evaluated": [
                        {
                            "manifest_id": c["manifest"]["manifest_id"],
                            "root_cause": c["manifest"]["root_cause"],
                            "accepted": c["accepted"],
                            "gate_code": c["gate_code"],
                            "gate_reasons": c["gate_reasons"],
                            "verified_success_rate": c["summary"]["verified_success_rate"],
                            "mean_diff": c["paired"]["overall"]["mean_diff"],
                            "ci95": [c["paired"]["overall"]["ci95_low"], c["paired"]["overall"]["ci95_high"]],
                            "fixed_ids": c["paired"]["fixed_ids"],
                            "regressed_ids": c["paired"]["regressed_ids"],
                            "p95_wall_seconds": c["summary"]["p95_wall_seconds"],
                            "model_calls": c["summary"]["model_calls"],
                            "tool_calls": c["summary"]["tool_calls"],
                            "retries": c["summary"]["retries"],
                            "total_cost_usd": c["summary"]["total_cost_usd"],
                        }
                        for c in evaluated_candidates
                    ],
                    "post_round_success_rate": parent_summary["verified_success_rate"],
                }
            )

        overall_vs_seed = compare_paired_runs(seed_summary, parent_summary, task_family_map, resamples=resamples, seed=seed)
        report = {
            "run_id": run_id,
            "sim_mode": sim_mode,
            "evaluation_mode": parent_summary["evaluation_mode"],
            "is_functional_simulation": parent_summary["is_functional_simulation"],
            "model_id": self.harness.locked_model_id,
            "provider": self.harness.provider.name,
            "config_hash": self.cfg["_config_hash"],
            "seed_harness_hash": seed_summary["harness_hash"],
            "final_harness_hash": current_hash,
            "final_harness_cfg": current_cfg,
            "seed_summary": seed_summary,
            "final_summary": parent_summary,
            "overall_vs_seed_paired": overall_vs_seed,
            "rounds": round_reports,
            "stagnant_rounds_tail": stagnant_rounds,
            "timestamp_utc": utc_now_iso(),
        }
        run_artifact = self.project_root / "experiments" / "runs" / f"{run_id}.json"
        atomic_write_json(run_artifact, report)
        return report
