"""Staged live finalist retrieval benchmark on Azure (frozen gpt-6.2-astra policy + gpt-6.2-sol optimizer verification).

Strict scientific & safety controls:
- Evaluates ONLY on Track A target/evolve (n=42 across 7 target datasets); sealed held_out is NEVER accessed.
- Freezes policy model (gpt-6.2-astra), system prompt, dataset_rubrics, label list, output schema, and seed.
- Reproduces unchanged legacy_bm25_char4 baseline under identical live conditions before attributing gains.
- Never reuses replayed answers across different rendered prompts.
- Enforces atomic reserve-before-dispatch and actual-cost reconciliation via BudgetManager ($2.50/run, $25/day).
- Verifies actual returned Azure model IDs for both gpt-6.2-astra and gpt-6.2-sol separately from requested aliases.
- Applies pre-declared promotion criteria; atomically updates champion pointer ONLY if criteria pass.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

from fennec_harness.budget import BudgetManager
from fennec_harness.config import load_effective_config
from fennec_harness.control import atomic_write_json, utc_now_iso
from fennec_harness.env_loader import load_dotenv_file
from fennec_harness.evaluator import clustered_paired_bootstrap_ci, percentile
from fennec_harness.llm_sim_optimizer import LLMProposer, screen_text_cls_patch
from fennec_harness.retrieval import (
    DEFAULT_PINNED_MODEL_ID,
    DEFAULT_PINNED_REVISION,
    ExactNumpyVectorIndex,
    LocalONNXEmbeddingEncoder,
    ModularRetrievalPipeline,
    VersionedIndexStore,
)
from fennec_harness.run_track_a import _load_split, _make_provider
from fennec_harness.storage import SQLiteStateStore
from fennec_harness.text_cls_harness import SEED_NO_MEMORY, TextClsEvaluator


PROMOTION_CRITERIA = {
    "min_accuracy_gain_pts": 2.0,
    "max_single_dataset_regression_pts": 17.0,  # <= 1 example worse out of 6 per dataset
    "max_input_token_ratio_vs_legacy": 1.15,
    "max_retrieval_p95_ms": 50.0,
    "max_peak_ram_mb": 2048.0,
    "require_zero_degraded_queries": True,
}


def run_live_finalist_study(project_root: Path, workers: int = 4, seed: int = 20261214) -> Dict[str, Any]:
    root = project_root.resolve()
    load_dotenv_file(root / ".env")
    cfg, cfg_hash, _ = load_effective_config(root)

    main_store = SQLiteStateStore(root / "state" / "fennec_state.db", project_root=root)
    budget_mgr = BudgetManager(main_store, cfg["budgets"])

    policy_prov, policy_meta = _make_provider("gpt-6.2-astra")
    opt_prov, _ = _make_provider("gpt-6.2-sol")
    # Fail fast with zero reservations if Azure endpoint is unreachable (e.g., offline sandbox)
    policy_prov.list_models(timeout_seconds=8.0)

    pub_dir = root / "benchmarks" / "public_text_cls"
    tgt_train = _load_split(pub_dir / "target", "train_memory")
    tgt_ev = _load_split(pub_dir / "target", "evolve")

    idx_store = VersionedIndexStore(root / "state" / "retrieval_indexes")
    encoder = LocalONNXEmbeddingEncoder(
        model_dir=root / "models" / "bge-small-en-v1.5",
        model_id=DEFAULT_PINNED_MODEL_ID,
        model_revision=DEFAULT_PINNED_REVISION,
        dimensions=384,
        pooling="cls",
        normalize_embeddings=True,
        max_cpu_threads=4,
    )
    exact_cos_factory = lambda _c: ExactNumpyVectorIndex(idx_store, metric="cosine")

    # Frozen prompt/rubric base config (NEVER changed while isolating retrieval effects!)
    frozen_prompt_base = {
        **SEED_NO_MEMORY,
        "dataset_rubrics": {},
        "show_valid_labels": "all",
        "answer_first_schema": True,
        "postprocess_fuzzy_match": True,
    }

    finalists: List[Tuple[str, str, Dict[str, Any], Dict[str, Any], bool]] = [
        (
            "legacy_bm25_char4",
            "legacy_bm25_char4",
            {},
            {**frozen_prompt_base, "retrieval_mode": "bm25_hybrid_char", "top_k": 4, "char_ngram_weight": 0.35},
            False,
        ),
        (
            "lexical_optimized",
            "lexical_optimized",
            {},
            {**frozen_prompt_base, "retrieval_mode": "modular", "top_k": 4},
            False,
        ),
        (
            "dense_only_balanced_q2",
            "dense_only",
            {},
            {
                **frozen_prompt_base,
                "retrieval_mode": "modular",
                "top_k": 4,
                "fusion_weight_dense": 1.0,
                "dedup_jaccard_cutoff": 0.85,
                "mmr_lambda": 0.90,
                "class_balanced_quota": 2,
                "contrastive_ordering": True,
                "max_example_tokens": 512,
                "strip_boilerplate": False,
            },
            True,
        ),
        (
            "hybrid_word_dense_minmax",
            "hybrid_word_dense",
            {"fuser": "calibrated_minmax", "route_selector": "static_route_selector"},
            {
                **frozen_prompt_base,
                "retrieval_mode": "modular",
                "top_k": 4,
                "bm25_k1": 0.9,
                "bm25_b": 0.50,
                "bm25f_primary_weight": 1.6,
                "bm25f_secondary_weight": 1.0,
                "fusion_algorithm": "calibrated_minmax",
                "fusion_weight_word": 0.45,
                "fusion_weight_dense": 1.0,
                "dedup_jaccard_cutoff": 1.0,
                "mmr_lambda": 1.0,
                "class_balanced_quota": 0,
                "contrastive_ordering": False,
                "max_example_tokens": 512,
                "strip_boilerplate": False,
            },
            True,
        ),
    ]

    finalist_reports: Dict[str, Any] = {}
    verified_policy_id = None
    total_live_cost = 0.0

    for fid, prof_name, prof_ov, h_cfg, needs_dense in finalists:
        pipe = ModularRetrievalPipeline(
            tgt_train,
            profile_name=prof_name,
            profile_overrides=prof_ov,
            fallback_profile_name="lexical_optimized",
            index_store=idx_store if needs_dense else None,
            encoder=encoder if needs_dense else None,
            vector_index_factory=exact_cos_factory if needs_dense else None,
        )
        build_rep = pipe.build_indexes(harness_cfg=h_cfg)
        # Measure clean retrieval-only latency & degraded count across the 42 target evolve queries
        ret_lats_ms: List[float] = []
        degraded_count = 0
        for ex in tgt_ev:
            t0 = time.perf_counter()
            r_out = pipe.retrieve_with_result(ex, h_cfg)
            ret_lats_ms.append((time.perf_counter() - t0) * 1000.0)
            if r_out.degraded:
                degraded_count += 1

        # Evaluate LIVE with frozen gpt-6.2-astra (fresh calls per finalist — zero replay reuse!)
        evaluator = TextClsEvaluator(
            policy_prov,
            "gpt-6.2-astra",
            budget_mgr,
            pipe,
            max_output_tokens=policy_meta["max_output_tokens"],
            reasoning_effort=policy_meta["reasoning_effort"],
        )
        run_id = f"ret-finalist-{fid}-{int(time.time())}"
        ev_res = evaluator.evaluate_split(tgt_ev, h_cfg, run_id=run_id, workers=workers, seed=seed)
        if evaluator.verified_model_id:
            verified_policy_id = evaluator.verified_model_id
        total_live_cost += ev_res["total_cost_usd"]
        mem_summ = pipe.memory_summary()

        macro_acc = round(
            sum(d["accuracy_pct"] for d in ev_res["per_dataset"].values()) / max(1, len(ev_res["per_dataset"])),
            2,
        )
        finalist_reports[fid] = {
            "finalist_id": fid,
            "profile_name": prof_name,
            "run_id": run_id,
            "micro_accuracy_pct": ev_res["accuracy_pct"],
            "macro_accuracy_pct": macro_acc,
            "passed": ev_res["passed"],
            "total": ev_res["total"],
            "errors_count": ev_res["errors_count"],
            "input_tokens": ev_res["input_tokens"],
            "output_tokens": ev_res["output_tokens"],
            "mean_input_tokens": round(ev_res["input_tokens"] / max(1, ev_res["total"]), 1),
            "cost_usd": ev_res["total_cost_usd"],
            "solver_p50_wall_s": ev_res["p50_wall_seconds"],
            "solver_p95_wall_s": ev_res["p95_wall_seconds"],
            "retrieval_p50_ms": round(percentile(ret_lats_ms, 50), 3),
            "retrieval_p95_ms": round(percentile(ret_lats_ms, 95), 3),
            "build_ms": build_rep["total_build_ms"],
            "index_memory_kb": round(mem_summ["total_index_bytes"] / 1024.0, 2),
            "peak_ram_mb": mem_summ["process_ram_mb"],
            "degraded_count": degraded_count,
            "per_dataset": ev_res["per_dataset"],
            "per_example_scores": ev_res["per_example_scores"],
            "results": ev_res["results"],
        }
        print(
            f"[live finalist {fid}] acc={ev_res['accuracy_pct']:.2f}% ({ev_res['passed']}/{ev_res['total']}) "
            f"tokens_in={ev_res['input_tokens']} cost=${ev_res['total_cost_usd']:.4f} "
            f"ret_p95={finalist_reports[fid]['retrieval_p95_ms']:.2f}ms degraded={degraded_count}",
            flush=True,
        )

    encoder.unload()

    # Paired bootstrap CIs + worst per-dataset regression vs reproduced legacy_bm25_char4
    base_rep = finalist_reports["legacy_bm25_char4"]
    contrasts: Dict[str, Any] = {}
    for fid, rep in finalist_reports.items():
        if fid == "legacy_bm25_char4":
            continue
        ci = clustered_paired_bootstrap_ci(base_rep["per_example_scores"], rep["per_example_scores"], resamples=1000, seed=seed)
        ds_diffs = {
            ds: round(rep["per_dataset"][ds]["accuracy_pct"] - base_rep["per_dataset"][ds]["accuracy_pct"], 2)
            for ds in sorted(base_rep["per_dataset"].keys())
        }
        worst_ds = min(ds_diffs.items(), key=lambda kv: kv[1])
        best_ds = max(ds_diffs.items(), key=lambda kv: kv[1])
        tok_ratio = round(rep["mean_input_tokens"] / max(1.0, base_rep["mean_input_tokens"]), 3)
        gain_pts = round(rep["micro_accuracy_pct"] - base_rep["micro_accuracy_pct"], 2)
        meets_gate = (
            rep["degraded_count"] == 0
            and gain_pts >= PROMOTION_CRITERIA["min_accuracy_gain_pts"]
            and (-worst_ds[1]) <= PROMOTION_CRITERIA["max_single_dataset_regression_pts"]
            and tok_ratio <= PROMOTION_CRITERIA["max_input_token_ratio_vs_legacy"]
            and rep["retrieval_p95_ms"] <= PROMOTION_CRITERIA["max_retrieval_p95_ms"]
            and rep["peak_ram_mb"] <= PROMOTION_CRITERIA["max_peak_ram_mb"]
        )
        contrasts[fid] = {
            "gain_pts_vs_legacy": gain_pts,
            "paired_ci95": ci,
            "per_dataset_diff_pts": ds_diffs,
            "worst_dataset_regression": {"dataset": worst_ds[0], "diff_pts": worst_ds[1]},
            "best_dataset_gain": {"dataset": best_ds[0], "diff_pts": best_ds[1]},
            "input_token_ratio_vs_legacy": tok_ratio,
            "meets_promotion_gate": meets_gate,
        }

    # Select winning challenger if any passes pre-declared promotion gate
    passing = [
        (fid, contrasts[fid]["gain_pts_vs_legacy"], -finalist_reports[fid]["cost_usd"], -finalist_reports[fid]["retrieval_p95_ms"])
        for fid in contrasts
        if contrasts[fid]["meets_promotion_gate"]
    ]
    passing.sort(key=lambda x: (x[1], x[2], x[3]), reverse=True)
    promoted_id = passing[0][0] if passing else "legacy_bm25_char4"

    # Persist versioned winner & rollback manifest atomically
    if promoted_id != "legacy_bm25_char4":
        idx_store.save_champion_state(
            {
                "phase": "phase2_live_promoted_champion",
                "candidate_id": promoted_id,
                "profile_name": finalist_reports[promoted_id]["profile_name"],
                "verified_policy_model": verified_policy_id,
                "live_target_evolve_accuracy_pct": finalist_reports[promoted_id]["micro_accuracy_pct"],
                "gain_pts_vs_legacy": contrasts[promoted_id]["gain_pts_vs_legacy"],
                "promoted_utc": utc_now_iso(),
            }
        )

    # 2. Live verification of gpt-6.2-sol optimizer (1 bounded call on evolve failures, max_calls_per_round=1)
    proposer = LLMProposer(opt_prov, "gpt-6.2-sol", budget_mgr, max_calls_per_round=1)
    best_eval_for_opt = finalist_reports[promoted_id]
    opt_run_id = f"opt-verify-sol-{int(time.time())}"
    opt_manifests = proposer.propose(
        parent_cfg={**frozen_prompt_base, "retrieval_mode": "modular", "top_k": 4, "fusion_weight_word": 0.45, "fusion_weight_dense": 1.0},
        evolve_eval={"accuracy_pct": best_eval_for_opt["micro_accuracy_pct"], "per_dataset": best_eval_for_opt["per_dataset"], "results": best_eval_for_opt["results"]},
        evolve_examples=tgt_ev,
        sim_view=[],
        round_num=1,
        k_proposals=2,
        domain_label="public_text_cls_target_7ds",
        run_id=opt_run_id,
    )
    opt_screening = []
    for man in opt_manifests:
        ok, reasons = screen_text_cls_patch(man, experimental_phase="hybrid", freeze_prompt_and_rubric=False)
        opt_screening.append({"manifest_id": man["manifest_id"], "patch": man["harness_patch"], "screen_passed": ok, "reasons": reasons})

    opt_budget = budget_mgr.remaining_summary(run_id=opt_run_id)
    opt_cost = float(opt_budget.get("run_used_usd", 0.0))
    total_live_cost += opt_cost

    optimizer_verification = {
        "requested_model_id": "gpt-6.2-sol",
        "verified_model_id": proposer.verified_model_id,
        "verification_status": "verified_live_azure" if proposer.verified_model_id else "failed_or_unverified",
        "proposals_returned": len(opt_manifests),
        "screening_results": opt_screening,
        "call_cost_usd": round(opt_cost, 6),
    }
    print(f"[live optimizer verification] requested=gpt-6.2-sol verified={proposer.verified_model_id} proposals={len(opt_manifests)} cost=${opt_cost:.4f}", flush=True)

    # Update optimizer_migration_checkpoint.json with real verified ID if succeeded
    mig_path = root / "state" / "optimizer_migration_checkpoint.json"
    if mig_path.exists() and proposer.verified_model_id:
        mig = json.loads(mig_path.read_text(encoding="utf-8"))
        for rname in ("proposer", "selector"):
            mig["role_identities"][rname]["verified_model_id"] = proposer.verified_model_id
            mig["role_identities"][rname]["verification_status"] = "verified_live_azure"
        mig["live_verification_utc"] = utc_now_iso()
        mig["live_verification_run_id"] = opt_run_id
        atomic_write_json(mig_path, mig)

    study = {
        "schema_version": "1.0.0",
        "timestamp_utc": utc_now_iso(),
        "evaluation_mode": "live_model_finalist_retrieval_benchmark",
        "is_functional_simulation": False,
        "held_out_accessed": False,
        "split": "public_text_cls/target/evolve (n=42, 7 datasets)",
        "config_hash": cfg_hash,
        "coordinator_model": cfg["roles"]["coordinator"].get("verified_model_id", "gemini-4-neon"),
        "policy_model_requested": "gpt-6.2-astra",
        "policy_model_verified": verified_policy_id,
        "optimizer_verification": optimizer_verification,
        "promotion_criteria": PROMOTION_CRITERIA,
        "promoted_champion_id": promoted_id,
        "finalists": {k: {fk: fv for fk, fv in v.items() if fk != "results"} for k, v in finalist_reports.items()},
        "contrasts_vs_legacy": contrasts,
        "total_live_cost_usd": round(total_live_cost, 6),
        "budget_after": budget_mgr.remaining_summary(),
    }

    out_json = root / "experiments" / "runs" / "retrieval_live_finalists_gpt-6.2-astra.json"
    out_md = root / "experiments" / "scorecards" / "retrieval_live_finalists_scorecard.md"
    atomic_write_json(out_json, study)
    render_live_finalists_scorecard(study, out_md)
    return study


def render_live_finalists_scorecard(study: Dict[str, Any], out_md: Path) -> None:
    ov = study["optimizer_verification"]
    lines = [
        "# Live Finalist Retrieval Scorecard — Frozen `gpt-6.2-astra` + Verified `gpt-6.2-sol` Optimizer",
        "",
        f"- **Generated (UTC):** `{study['timestamp_utc']}`",
        f"- **Evaluation Mode:** `{study['evaluation_mode']}` (`is_functional_simulation: false`, `held_out_accessed: false`)",
        f"- **Split:** `{study['split']}` (frozen prompts, frozen rubrics, zero replay reuse)",
        f"- **Outer Coordinator:** `{study['coordinator_model']}` (host session)",
        f"- **Policy Solver:** requested=`{study['policy_model_requested']}` | verified=`{study['policy_model_verified']}` (frozen)",
        f"- **Inner Optimizer:** requested=`{ov['requested_model_id']}` | verified=`{ov['verified_model_id']}` (`{ov['verification_status']}`, 1 call/round, cost `${ov['call_cost_usd']:.4f}`)",
        f"- **Total Live Spend:** `${study['total_live_cost_usd']:.4f}` (Daily remaining: `${study['budget_after']['remaining_day_usd']:.4f}` / `$25.00`)",
        f"- **Promotion Decision:** **`{study['promoted_champion_id']}`** (pre-declared gate: `>= +2.0` pts gain, worst dataset `>= -17.0` pts, tokens `<= 1.15x`, retrieval p95 `<= 50 ms`, RAM `<= 2048 MB`, `0` degraded queries)",
        "",
        "## 1. Live `gpt-6.2-astra` Classification Accuracy, Cost, Latency & Resource Summary",
        "",
        "| Finalist | Micro Acc | Macro Acc | Passed | Gain vs Legacy | Paired 95% CI (pts) | Worst Dataset Diff | Mean In Tokens | Live Cost | Solver p95 (s) | Ret p95 (ms) | Peak RAM (MB) | Degraded | Gate |",
        "| --- | ---: | ---: | ---: | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for fid, f in study["finalists"].items():
        if fid == "legacy_bm25_char4":
            gain_s, ci_s, worst_s, gate_s = "baseline", "—", "—", "baseline"
        else:
            c = study["contrasts_vs_legacy"][fid]
            ci = c["paired_ci95"]
            gain_s = f"{c['gain_pts_vs_legacy']:+.2f} pts"
            ci_s = f"[{ci['ci95_low']*100:+.2f}, {ci['ci95_high']*100:+.2f}]"
            w = c["worst_dataset_regression"]
            worst_s = f"`{w['dataset']}` ({w['diff_pts']:+.1f})"
            gate_s = "**PASS**" if c["meets_promotion_gate"] else "experimental"
        lines.append(
            f"| `{fid}` | **{f['micro_accuracy_pct']:.2f}%** | {f['macro_accuracy_pct']:.2f}% | {f['passed']}/{f['total']} | "
            f"{gain_s} | {ci_s} | {worst_s} | {f['mean_input_tokens']:.1f} | ${f['cost_usd']:.4f} | "
            f"{f['solver_p95_wall_s']:.2f} | {f['retrieval_p95_ms']:.2f} | {f['peak_ram_mb']:.1f} | {f['degraded_count']} | {gate_s} |"
        )

    lines.extend([
        "",
        "## 2. Per-Dataset Live `gpt-6.2-astra` Accuracy (Target Evolve, `n=6` per dataset)",
        "",
        "| Dataset | `legacy_bm25_char4` | `lexical_optimized` | `dense_only_balanced_q2` | `hybrid_word_dense_minmax` |",
        "| --- | ---: | ---: | ---: | ---: |",
    ])
    ds_list = sorted(study["finalists"]["legacy_bm25_char4"]["per_dataset"].keys())
    for ds in ds_list:
        vals = [f"{study['finalists'][fid]['per_dataset'][ds]['accuracy_pct']:.1f}%" for fid in ["legacy_bm25_char4", "lexical_optimized", "dense_only_balanced_q2", "hybrid_word_dense_minmax"]]
        lines.append(f"| `{ds}` | {vals[0]} | {vals[1]} | {vals[2]} | {vals[3]} |")

    lines.extend([
        "",
        "## 3. Live `gpt-6.2-sol` Optimizer Verification (1 Bounded Call)",
        "",
        f"- **Requested:** `{ov['requested_model_id']}` → **Verified Azure Model ID:** `{ov['verified_model_id']}`",
        f"- **Proposals returned:** `{ov['proposals_returned']}` | **Screening:** `{json.dumps(ov['screening_results'])}`",
    ])

    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def patch_live_lexical_optimized(project_root: Path, workers: int = 4, seed: int = 20261214) -> Dict[str, Any]:
    """Re-evaluate ONLY lexical_optimized live after fixing SEED_NO_MEMORY char_ngram_weight=0.0 masking bug."""
    root = project_root.resolve()
    load_dotenv_file(root / ".env")
    cfg, _, _ = load_effective_config(root)
    study_path = root / "experiments" / "runs" / "retrieval_live_finalists_gpt-6.2-astra.json"
    study = json.loads(study_path.read_text(encoding="utf-8"))

    main_store = SQLiteStateStore(root / "state" / "fennec_state.db", project_root=root)
    budget_mgr = BudgetManager(main_store, cfg["budgets"])
    policy_prov, policy_meta = _make_provider("gpt-6.2-astra")

    pub_dir = root / "benchmarks" / "public_text_cls"
    tgt_train = _load_split(pub_dir / "target", "train_memory")
    tgt_ev = _load_split(pub_dir / "target", "evolve")

    frozen_prompt_base = {
        **SEED_NO_MEMORY,
        "dataset_rubrics": {},
        "show_valid_labels": "all",
        "answer_first_schema": True,
        "postprocess_fuzzy_match": True,
    }
    h_cfg = {**frozen_prompt_base, "retrieval_mode": "modular", "top_k": 4}
    pipe = ModularRetrievalPipeline(tgt_train, profile_name="lexical_optimized", fallback_profile_name="legacy_bm25_char4")
    build_rep = pipe.build_indexes(harness_cfg=h_cfg)

    ret_lats_ms: List[float] = []
    degraded_count = 0
    for ex in tgt_ev:
        t0 = time.perf_counter()
        r_out = pipe.retrieve_with_result(ex, h_cfg)
        ret_lats_ms.append((time.perf_counter() - t0) * 1000.0)
        assert len(r_out.rendered.selected_ids) > 0, f"Unexpected empty retrieval on {ex['example_id']}"
        if r_out.degraded:
            degraded_count += 1

    evaluator = TextClsEvaluator(
        policy_prov,
        "gpt-6.2-astra",
        budget_mgr,
        pipe,
        max_output_tokens=policy_meta["max_output_tokens"],
        reasoning_effort=policy_meta["reasoning_effort"],
    )
    run_id = f"ret-finalist-lexical_optimized-fixed-{int(time.time())}"
    ev_res = evaluator.evaluate_split(tgt_ev, h_cfg, run_id=run_id, workers=workers, seed=seed)
    mem_summ = pipe.memory_summary()
    macro_acc = round(sum(d["accuracy_pct"] for d in ev_res["per_dataset"].values()) / max(1, len(ev_res["per_dataset"])), 2)

    # Preserve the accidental 0-exemplar reading explicitly as no_memory_zero_shot_reference
    if "no_memory_zero_shot_ref" not in study["finalists"]:
        study["finalists"]["no_memory_zero_shot_ref"] = {
            **study["finalists"]["lexical_optimized"],
            "finalist_id": "no_memory_zero_shot_ref",
            "profile_name": "none (zero-shot reference)",
        }

    lex_rep = {
        "finalist_id": "lexical_optimized",
        "profile_name": "lexical_optimized",
        "run_id": run_id,
        "micro_accuracy_pct": ev_res["accuracy_pct"],
        "macro_accuracy_pct": macro_acc,
        "passed": ev_res["passed"],
        "total": ev_res["total"],
        "errors_count": ev_res["errors_count"],
        "input_tokens": ev_res["input_tokens"],
        "output_tokens": ev_res["output_tokens"],
        "mean_input_tokens": round(ev_res["input_tokens"] / max(1, ev_res["total"]), 1),
        "cost_usd": ev_res["total_cost_usd"],
        "solver_p50_wall_s": ev_res["p50_wall_seconds"],
        "solver_p95_wall_s": ev_res["p95_wall_seconds"],
        "retrieval_p50_ms": round(percentile(ret_lats_ms, 50), 3),
        "retrieval_p95_ms": round(percentile(ret_lats_ms, 95), 3),
        "build_ms": build_rep["total_build_ms"],
        "index_memory_kb": round(mem_summ["total_index_bytes"] / 1024.0, 2),
        "peak_ram_mb": mem_summ["process_ram_mb"],
        "degraded_count": degraded_count,
        "per_dataset": ev_res["per_dataset"],
        "per_example_scores": ev_res["per_example_scores"],
    }
    study["finalists"]["lexical_optimized"] = lex_rep

    base_rep = study["finalists"]["legacy_bm25_char4"]
    for fid in ("lexical_optimized", "no_memory_zero_shot_ref"):
        rep = study["finalists"][fid]
        ci = clustered_paired_bootstrap_ci(base_rep["per_example_scores"], rep["per_example_scores"], resamples=1000, seed=seed)
        ds_diffs = {
            ds: round(rep["per_dataset"][ds]["accuracy_pct"] - base_rep["per_dataset"][ds]["accuracy_pct"], 2)
            for ds in sorted(base_rep["per_dataset"].keys())
        }
        worst_ds = min(ds_diffs.items(), key=lambda kv: kv[1])
        best_ds = max(ds_diffs.items(), key=lambda kv: kv[1])
        tok_ratio = round(rep["mean_input_tokens"] / max(1.0, base_rep["mean_input_tokens"]), 3)
        gain_pts = round(rep["micro_accuracy_pct"] - base_rep["micro_accuracy_pct"], 2)
        meets_gate = (
            fid != "no_memory_zero_shot_ref"
            and rep["degraded_count"] == 0
            and gain_pts >= PROMOTION_CRITERIA["min_accuracy_gain_pts"]
            and (-worst_ds[1]) <= PROMOTION_CRITERIA["max_single_dataset_regression_pts"]
            and tok_ratio <= PROMOTION_CRITERIA["max_input_token_ratio_vs_legacy"]
            and rep["retrieval_p95_ms"] <= PROMOTION_CRITERIA["max_retrieval_p95_ms"]
            and rep["peak_ram_mb"] <= PROMOTION_CRITERIA["max_peak_ram_mb"]
        )
        study["contrasts_vs_legacy"][fid] = {
            "gain_pts_vs_legacy": gain_pts,
            "paired_ci95": ci,
            "per_dataset_diff_pts": ds_diffs,
            "worst_dataset_regression": {"dataset": worst_ds[0], "diff_pts": worst_ds[1]},
            "best_dataset_gain": {"dataset": best_ds[0], "diff_pts": best_ds[1]},
            "input_token_ratio_vs_legacy": tok_ratio,
            "meets_promotion_gate": meets_gate,
        }

    # Re-evaluate overall promotion winner honestly
    passing = [
        (fid, study["contrasts_vs_legacy"][fid]["gain_pts_vs_legacy"], -study["finalists"][fid]["cost_usd"], -study["finalists"][fid]["retrieval_p95_ms"])
        for fid in study["contrasts_vs_legacy"]
        if study["contrasts_vs_legacy"][fid]["meets_promotion_gate"]
    ]
    passing.sort(key=lambda x: (x[1], x[2], x[3]), reverse=True)
    study["promoted_champion_id"] = passing[0][0] if passing else "legacy_bm25_char4"
    study["total_live_cost_usd"] = round(float(study["total_live_cost_usd"]) + ev_res["total_cost_usd"], 6)
    study["budget_after"] = budget_mgr.remaining_summary()
    study["timestamp_utc"] = utc_now_iso()

    idx_store = VersionedIndexStore(root / "state" / "retrieval_indexes")
    if study["promoted_champion_id"] != "legacy_bm25_char4":
        pid = study["promoted_champion_id"]
        idx_store.save_champion_state(
            {
                "phase": "phase2_live_promoted_champion",
                "candidate_id": pid,
                "profile_name": study["finalists"][pid]["profile_name"],
                "verified_policy_model": study["policy_model_verified"],
                "live_target_evolve_accuracy_pct": study["finalists"][pid]["micro_accuracy_pct"],
                "gain_pts_vs_legacy": study["contrasts_vs_legacy"][pid]["gain_pts_vs_legacy"],
                "promoted_utc": utc_now_iso(),
            }
        )

    atomic_write_json(study_path, study)
    render_live_finalists_scorecard(study, root / "experiments" / "scorecards" / "retrieval_live_finalists_scorecard.md")
    return study


def main() -> int:
    ap = argparse.ArgumentParser(description="Run live Track A retrieval finalist benchmark")
    ap.add_argument("--project-root", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--patch-lexical-only", action="store_true")
    args = ap.parse_args()
    if args.patch_lexical_only:
        study = patch_live_lexical_optimized(Path(args.project_root), workers=args.workers)
    else:
        study = run_live_finalist_study(Path(args.project_root), workers=args.workers)
    print(json.dumps({
        "promoted_champion_id": study["promoted_champion_id"],
        "policy_model_verified": study["policy_model_verified"],
        "optimizer_verification": study["optimizer_verification"],
        "total_live_cost_usd": study["total_live_cost_usd"],
        "finalist_accuracies": {k: v["micro_accuracy_pct"] for k, v in study["finalists"].items()},
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
