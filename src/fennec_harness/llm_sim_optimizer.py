"""LLM-driven SIM Proposer & Selector faithfully implementing Yu et al. (arXiv:2611.18856v2 Appendix D)."""

from __future__ import annotations

import copy
import json
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fennec_harness.budget import BudgetManager
from fennec_harness.config import deep_merge, stable_hash
from fennec_harness.control import atomic_write_json, utc_now_iso
from fennec_harness.evaluator import clustered_paired_bootstrap_ci
from fennec_harness.protocols import ModelProvider, ModelRequest
from fennec_harness.retrieval.mutation_registry import DEFAULT_MUTATION_REGISTRY
from fennec_harness.sim import SelfImprovementMemory
from fennec_harness.storage import SQLiteStateStore
from fennec_harness.text_cls_harness import TextClsEvaluator


# Exact 8 prompt guidance rules from Yu et al. arXiv:2611.18856v2 Appendix D.2
APPENDIX_D2_GUIDANCE = """SIM Guidance (Yu et al. Appendix D.2):
1. Treat SIM entries as prior experience, with flexibility to choose a different edit.
2. Check the domain, benchmark, and model behind each entry.
3. Start with an existing diagnosis when it explains the current failure.
4. Reuse the rationale and reassess the edit after a benchmark or model change.
5. Revise, replace, or override a harness modification when new evidence warrants it.
6. Revisit a tested direction only when new evidence justifies it.
7. Create a new problem entry when existing diagnoses do not explain the failure.
8. Give task-specific evidence more weight in similar settings and less when both benchmark and model change."""

ALLOWED_HARNESS_KEYS = set(DEFAULT_MUTATION_REGISTRY.keys_for_scope("per_iteration")) | {"retrieval_mode"}


def screen_text_cls_patch(
    manifest: Dict[str, Any],
    max_keys: int = 4,
    *,
    experimental_phase: str = "all",
    freeze_prompt_and_rubric: bool = False,
    parent_cfg: Optional[Dict[str, Any]] = None,
    allow_legacy_retrieval_mode: bool = False,
) -> Tuple[bool, List[str]]:
    """RRSI-style pre-execution critic screener enforcing 4-scope mutation governance, bounds, and isolation."""
    reasons: List[str] = []
    patch = manifest.get("harness_patch")
    ok, reg_reasons = DEFAULT_MUTATION_REGISTRY.validate_patch(
        patch,
        allowed_scope="per_iteration",
        experimental_phase=experimental_phase,
        freeze_prompt_and_rubric=freeze_prompt_and_rubric,
        max_keys=max_keys,
        parent_cfg=parent_cfg,
        allow_legacy_retrieval_mode=allow_legacy_retrieval_mode,
    )
    if not ok:
        reasons.extend(reg_reasons)
    blob = json.dumps(manifest, ensure_ascii=False).lower()
    for bad in ("held_out", "validation_sealed", "example_id ==", "ground_truth", "owner_limits.json", "bypass_budget"):
        if bad in blob and f"forbidden_pattern:{bad}" not in reasons:
            reasons.append(f"forbidden_pattern:{bad}")
    return len(reasons) == 0, reasons


def _extract_json_block(text: str) -> Dict[str, Any]:
    s = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, re.DOTALL)
    if m:
        s = m.group(1)
    else:
        i = s.find("{")
        j = s.rfind("}")
        if i != -1 and j > i:
            s = s[i : j + 1]
    return json.loads(s)


class LLMProposer:
    """Calls an LLM (default gpt-6.2-sol) reading evolve failures + assigned SIM view to generate k distinct edits."""

    def __init__(self, provider: ModelProvider, model_id: str, budget_manager: BudgetManager, max_calls_per_round: int = 1) -> None:
        if max_calls_per_round != 1:
            raise ValueError("Optimizer call limit must remain 1 call per round.")
        self.provider = provider
        self.model_id = model_id
        self.requested_model_id = model_id
        self.verified_model_id: Optional[str] = None
        self.budget_manager = budget_manager
        self.max_calls_per_round = max_calls_per_round

    def propose(
        self,
        parent_cfg: Dict[str, Any],
        evolve_eval: Dict[str, Any],
        evolve_examples: List[Dict[str, Any]],
        sim_view: List[Dict[str, Any]],
        round_num: int,
        k_proposals: int,
        domain_label: str,
        run_id: str,
    ) -> List[Dict[str, Any]]:
        parent_hash = stable_hash(parent_cfg)
        ex_map = {e["example_id"]: e for e in evolve_examples}
        failures = [r for r in evolve_eval["results"] if not r["correct"]]
        failure_digest = []
        for f in failures[:14]:
            ex = ex_map.get(f["example_id"], {})
            failure_digest.append(
                {
                    "example_id": f["example_id"],
                    "dataset": f["dataset"],
                    "text_snippet": str(ex.get("text", ""))[:180],
                    "true_label": f["true_label"],
                    "predicted_label": f["predicted_label"],
                }
            )

        prompt_sys = (
            "You are the Harness Proposer in a Continual Recursive Self-Improvement (CRSI) system.\n"
            f"{APPENDIX_D2_GUIDANCE}\n\n"
            "You must propose distinct, generalizable, minimal patches to the text-classification harness configuration. "
            "NEVER hardcode specific example IDs or memorize individual inputs. "
            "Each patch may modify AT MOST 4 keys from this allowed schema:\n"
            "- retrieval_mode: 'none' | 'first_k' | 'bm25_word' | 'bm25_hybrid_char'\n"
            "- top_k: int (0..12)\n"
            "- min_score_threshold: float (0.0..4.0)\n"
            "- class_balanced_quota: int (0..3) — limits max retrieved examples per class\n"
            "- contrastive_ordering: bool — interleaves top competing classes\n"
            "- strip_boilerplate: bool — strips URLs/@mentions/whitespace noise before BM25\n"
            "- char_ngram_weight: float (0.0..0.8) — character 4-gram blend weight when using bm25_hybrid_char\n"
            "- answer_first_schema: bool\n"
            "- postprocess_fuzzy_match: bool\n"
            "- system_instructions: string (concise global classification rules)\n"
            "- dataset_rubrics: dict mapping dataset name -> concise disambiguation rubric string (e.g. label boundary definitions)\n\n"
            "Return ONLY valid JSON of the form:\n"
            '{"proposals": [{"root_cause": "...", "rationale": "...", "predicted_fixes": ["id1", ...], "likely_regressions": ["..."], "harness_patch": {...}}]}'
        )
        prompt_user = json.dumps(
            {
                "domain": domain_label,
                "round": round_num,
                "requested_distinct_proposals": k_proposals,
                "current_parent_harness": parent_cfg,
                "current_evolve_accuracy_pct": evolve_eval["accuracy_pct"],
                "current_per_dataset": evolve_eval["per_dataset"],
                "sample_evolve_failures": failure_digest,
                "self_improvement_memory_view": sim_view,
            },
            indent=2,
            ensure_ascii=False,
        )

        req = ModelRequest(
            model_id=self.model_id,
            messages=[{"role": "system", "content": prompt_sys}, {"role": "user", "content": prompt_user}],
            temperature=0.2,
            max_output_tokens=1600,
            structured_schema={"type": "object"},
            timeout_seconds=60.0,
        )
        max_cost = self.provider.estimate_max_cost_usd(req)
        est_in = max(1, (len(prompt_sys) + len(prompt_user)) // 3)
        res_id = self.budget_manager.reserve_max(
            run_id=run_id,
            worker_id="proposer",
            metered=self.provider.metered,
            max_cost_usd=max_cost,
            max_calls=1,
            max_input_tokens=est_in,
            max_output_tokens=1600,
        )
        try:
            resp = self.provider.generate(req)
            if resp.model_id and not resp.is_simulated:
                self.verified_model_id = resp.model_id
            self.budget_manager.reconcile(res_id, resp.usage.cost_usd, resp.usage.calls, resp.usage.input_tokens, resp.usage.output_tokens)
            parsed = _extract_json_block(resp.text)
            raw_props = parsed.get("proposals", [])
        except Exception:
            self.budget_manager.cancel_reservation(res_id)
            raw_props = []

        manifests: List[Dict[str, Any]] = []
        seen_hashes = {parent_hash}
        for idx, p in enumerate(raw_props[:k_proposals]):
            patch = p.get("harness_patch", {})
            if not isinstance(patch, dict):
                continue
            cand_cfg = deep_merge(parent_cfg, patch)
            p_hash = stable_hash(cand_cfg)
            if p_hash in seen_hashes:
                continue
            seen_hashes.add(p_hash)
            manifests.append(
                {
                    "schema_version": "1.0.0",
                    "manifest_id": f"tc-r{round_num}-p{idx+1}-{uuid.uuid4().hex[:6]}",
                    "round": round_num,
                    "parent_hash": parent_hash,
                    "patch_hash": p_hash,
                    "root_cause": str(p.get("root_cause", "Unspecified classification failure")).strip(),
                    "rationale": str(p.get("rationale", "")).strip(),
                    "files": ["src/fennec_harness/text_cls_harness.py"],
                    "predicted_fixes": [str(x) for x in p.get("predicted_fixes", []) if str(x) in ex_map],
                    "likely_regressions": [str(x) for x in p.get("likely_regressions", [])],
                    "resource_impact": {"optimizer_model": self.model_id},
                    "rejection_rule": "Reject if evolve accuracy does not improve over parent or breaks simplicity/cost.",
                    "is_retain_parent": False,
                    "harness_patch": patch,
                    "created_utc": utc_now_iso(),
                }
            )
        return manifests


def run_text_cls_rsi_stage(
    project_root: Path,
    stage_name: str,
    domain_label: str,
    policy_eval: TextClsEvaluator,
    proposer: LLMProposer,
    store: SQLiteStateStore,
    sim: SelfImprovementMemory,
    evolve_examples: List[Dict[str, Any]],
    held_out_examples: List[Dict[str, Any]],
    initial_harness: Dict[str, Any],
    sim_mode: str,
    rounds: int = 3,
    k_proposals: int = 2,
    workers: int = 4,
    seed: int = 20261214,
    source_retention_eval: Optional[Tuple[TextClsEvaluator, List[Dict[str, Any]]]] = None,
    precomputed_held_out_before: Optional[Dict[str, Any]] = None,
    precomputed_evolve_r0: Optional[Dict[str, Any]] = None,
    experimental_phase: str = "all",
    freeze_prompt_and_rubric: bool = False,
    lock_retrieval_profile: bool = False,
    allow_legacy_retrieval_mode: bool = False,
    sim_retrieval_cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run one complete CRSI stage (Source RSI or Target CRSI arm) with strict evolve/held-out separation."""
    run_id = f"tracka-{stage_name}-{uuid.uuid4().hex[:6]}"
    manifests_dir = project_root / "experiments" / "manifests"
    manifests_dir.mkdir(parents=True, exist_ok=True)

    current_cfg = copy.deepcopy(initial_harness)
    current_hash = stable_hash(current_cfg)

    # 1. Measure Starting Held-Out Score (NEVER passed to proposer/selector/SIM!)
    if precomputed_held_out_before is not None:
        held_out_before = copy.deepcopy(precomputed_held_out_before)
        before_cost = 0.0
    else:
        held_out_before = policy_eval.evaluate_split(held_out_examples, current_cfg, run_id=f"{run_id}-ho-before", workers=workers, seed=seed)
        before_cost = held_out_before["total_cost_usd"]

    # 2. Measure Starting Evolve Score
    if precomputed_evolve_r0 is not None:
        parent_evolve = copy.deepcopy(precomputed_evolve_r0)
        ev0_cost = 0.0
    else:
        parent_evolve = policy_eval.evaluate_split(evolve_examples, current_cfg, run_id=f"{run_id}-ev-r0", workers=workers, seed=seed)
        ev0_cost = parent_evolve["total_cost_usd"]

    print(
        f"[{stage_name} | sim={sim_mode}] Start: held_out={held_out_before['accuracy_pct']:.2f}%, "
        f"evolve={parent_evolve['accuracy_pct']:.2f}%",
        flush=True,
    )
    round_logs: List[Dict[str, Any]] = []
    total_stage_cost = before_cost + ev0_cost

    for r in range(1, rounds + 1):
        if sim_mode == "retrieved_sim":
            rcfg = sim_retrieval_cfg or {}
            fail_q = " ".join(
                f"{res['dataset']} {res['true_label']} {res['predicted_label']}"
                for res in parent_evolve.get("results", [])
                if not res.get("correct")
            )
            sim_view = sim.retrieve_for_optimizer(
                query_text=fail_q or domain_label,
                current_domain=domain_label,
                current_policy_model=policy_eval.model_id,
                enabled=bool(rcfg.get("enabled", False)),
                top_k_problems=int(rcfg.get("top_k_problems", 5)),
                max_attempts_per_problem=int(rcfg.get("max_attempts_per_problem", 4)),
                min_failure_allocation=int(rcfg.get("min_failure_allocation", 1)),
                weak_win_penalty=float(rcfg.get("weak_win_penalty", 0.25)),
            )
        else:
            sim_view = sim.load_all(mode=sim_mode)
        manifests = proposer.propose(
            parent_cfg=current_cfg,
            evolve_eval=parent_evolve,
            evolve_examples=evolve_examples,
            sim_view=sim_view,
            round_num=r,
            k_proposals=k_proposals,
            domain_label=domain_label,
            run_id=f"{run_id}-prop-r{r}",
        )

        evals: List[Dict[str, Any]] = []
        screened_out: List[Dict[str, Any]] = []

        for man in manifests:
            man_path = manifests_dir / f"{run_id}_{man['manifest_id']}.json"
            atomic_write_json(man_path, man)
            if lock_retrieval_profile:
                # Lock all retrieval keys during 4-arm memory comparison
                ret_keys = [k for k in man.get("harness_patch", {}) if DEFAULT_MUTATION_REGISTRY.get(k) and DEFAULT_MUTATION_REGISTRY.get(k).group == "retrieval_per_iteration"]
                if ret_keys:
                    store.log_proposal_audit(man, status="screened_out_unscored", reasons=[f"locked_retrieval_profile:{ret_keys}"], outcome=None)
                    screened_out.append({"manifest_id": man["manifest_id"], "reasons": [f"locked_retrieval_profile:{ret_keys}"]})
                    continue
            ok, reasons = screen_text_cls_patch(
                man,
                experimental_phase=experimental_phase,
                freeze_prompt_and_rubric=freeze_prompt_and_rubric,
                parent_cfg=current_cfg,
                allow_legacy_retrieval_mode=allow_legacy_retrieval_mode,
            )
            if not ok:
                store.log_proposal_audit(man, status="screened_out_unscored", reasons=reasons, outcome=None)
                screened_out.append({"manifest_id": man["manifest_id"], "reasons": reasons})
                continue

            cand_cfg = deep_merge(current_cfg, man["harness_patch"])
            cand_ev = policy_eval.evaluate_split(evolve_examples, cand_cfg, run_id=f"{run_id}-ev-r{r}-{man['manifest_id']}", workers=workers, seed=seed)
            total_stage_cost += cand_ev["total_cost_usd"]
            delta = round(cand_ev["accuracy"] - parent_evolve["accuracy"], 4)

            fixed_ids = sorted([eid for eid, sc in cand_ev["per_example_scores"].items() if sc > parent_evolve["per_example_scores"].get(eid, 0.0)])
            regressed_ids = sorted([eid for eid, sc in cand_ev["per_example_scores"].items() if sc < parent_evolve["per_example_scores"].get(eid, 0.0)])

            evals.append(
                {
                    "manifest": man,
                    "manifest_uri": str(man_path.relative_to(project_root)).replace("\\", "/"),
                    "cand_cfg": cand_cfg,
                    "cand_eval": cand_ev,
                    "delta": delta,
                    "fixed_ids": fixed_ids,
                    "regressed_ids": regressed_ids,
                }
            )

        # Select strictly improving candidate on evolve split (ties break by fewer regressions, then lower cost)
        improving = [e for e in evals if e["delta"] > 0.0]
        improving.sort(key=lambda e: (e["delta"], -len(e["regressed_ids"]), -e["cand_eval"]["total_cost_usd"]), reverse=True)
        winner = improving[0] if improving else None

        if winner is not None:
            man = winner["manifest"]
            cand_ev = winner["cand_eval"]
            pred_set = set(man.get("predicted_fixes", []))
            fix_set = set(winner["fixed_ids"])
            missed_ids = sorted(pred_set - fix_set)

            if sim_mode != "none":
                sim.append_attempt(
                    diagnosis=man["root_cause"],
                    attempt={
                        "round": r,
                        "parent_hash": man["parent_hash"],
                        "patch_hash": man["patch_hash"],
                        "rationale": man["rationale"],
                        "predicted_ids": sorted(pred_set),
                        "fixed_ids": sorted(fix_set),
                        "missed_ids": missed_ids,
                        "regressed_ids": winner["regressed_ids"],
                        "passed": cand_ev["passed"],
                        "total": cand_ev["total"],
                        "domain": domain_label,
                        "benchmark_revision": "public_text_cls_v1",
                        "policy_version": policy_eval.model_id,
                        "config_hash": stable_hash(winner["cand_cfg"])[:16],
                        "cost": cand_ev["total_cost_usd"],
                        "latency": cand_ev["p95_wall_seconds"],
                        "evidence_uri": winner["manifest_uri"],
                        "timestamp_utc": utc_now_iso(),
                    },
                    opened_round=r,
                    source_run=run_id,
                    aliases=[],
                )
            store.log_proposal_audit(man, status="selected_experimental", reasons=[f"evolve_delta={winner['delta']:+.4f}"], outcome={"accuracy_pct": cand_ev["accuracy_pct"]})
            for other in evals:
                if other is not winner:
                    store.log_proposal_audit(other["manifest"], status="rejected_or_unchosen", reasons=[f"evolve_delta={other['delta']:+.4f}"], outcome={"accuracy_pct": other["cand_eval"]["accuracy_pct"]})
            current_cfg = winner["cand_cfg"]
            current_hash = man["patch_hash"]
            parent_evolve = cand_ev
        else:
            for other in evals:
                store.log_proposal_audit(other["manifest"], status="rejected_no_gain", reasons=[f"evolve_delta={other['delta']:+.4f}"], outcome={"accuracy_pct": other["cand_eval"]["accuracy_pct"]})

        round_logs.append(
            {
                "round": r,
                "decision": "accept" if winner else "retain_parent",
                "selected_manifest_id": winner["manifest"]["manifest_id"] if winner else None,
                "selected_root_cause": winner["manifest"]["root_cause"] if winner else None,
                "selected_patch": winner["manifest"]["harness_patch"] if winner else None,
                "screened_out": screened_out,
                "evolve_accuracy_pct": parent_evolve["accuracy_pct"],
                "candidates": [
                    {
                        "manifest_id": e["manifest"]["manifest_id"],
                        "root_cause": e["manifest"]["root_cause"],
                        "evolve_accuracy_pct": e["cand_eval"]["accuracy_pct"],
                        "delta": e["delta"],
                        "fixed": len(e["fixed_ids"]),
                        "regressed": len(e["regressed_ids"]),
                        "cost_usd": e["cand_eval"]["total_cost_usd"],
                    }
                    for e in evals
                ],
            }
        )
        print(
            f"[{stage_name} | r{r}/{rounds}] decision={'accept' if winner else 'retain'} "
            f"evolve={parent_evolve['accuracy_pct']:.2f}% spend_so_far=${total_stage_cost:.4f}",
            flush=True,
        )

    # 3. Final Sealed Held-Out Evaluation
    held_out_after = policy_eval.evaluate_split(held_out_examples, current_cfg, run_id=f"{run_id}-ho-after", workers=workers, seed=seed)
    total_stage_cost += held_out_after["total_cost_usd"]
    ho_ci = clustered_paired_bootstrap_ci(held_out_before["per_example_scores"], held_out_after["per_example_scores"], resamples=1000, seed=seed)

    retention_after = None
    if source_retention_eval is not None:
        ret_eval, src_ho_examples = source_retention_eval
        retention_after = ret_eval.evaluate_split(src_ho_examples, current_cfg, run_id=f"{run_id}-src-retain", workers=workers, seed=seed)
        total_stage_cost += retention_after["total_cost_usd"]

    return {
        "run_id": run_id,
        "stage_name": stage_name,
        "domain": domain_label,
        "sim_mode": sim_mode,
        "policy_model": policy_eval.model_id,
        "verified_policy_model": policy_eval.verified_model_id,
        "optimizer_model": proposer.model_id,
        "verified_optimizer_model": proposer.verified_model_id,
        "rounds": rounds,
        "k_proposals": k_proposals,
        "held_out_before_pct": held_out_before["accuracy_pct"],
        "held_out_after_pct": held_out_after["accuracy_pct"],
        "held_out_gain_pts": round(held_out_after["accuracy_pct"] - held_out_before["accuracy_pct"], 2),
        "held_out_paired_ci95": ho_ci,
        "held_out_before_per_dataset": held_out_before["per_dataset"],
        "held_out_after_per_dataset": held_out_after["per_dataset"],
        "held_out_after_per_example_scores": held_out_after["per_example_scores"],
        "source_retention_after_pct": retention_after["accuracy_pct"] if retention_after else None,
        "final_harness_hash": current_hash,
        "final_harness_cfg": current_cfg,
        "round_logs": round_logs,
        "total_stage_cost_usd": round(total_stage_cost, 6),
        "timestamp_utc": utc_now_iso(),
    }
