"""End-to-end Track A runner: Yu et al. Public Text-Classification CRSI Transfer Study.

Runs:
  Stage 0: Smoke check (1 example) or Source RSI on 3 public source datasets -> (H_S, M_S)
  Stage 1: 4 Matched Target CRSI Arms on 7 Yu et al. Table 4 public target datasets:
           - Cold Start       (H_0, none)
           - Harness Transfer (H_S, none)
           - Problem-Only     (H_S, diagnoses_only)
           - Full SIM         (H_S, full)
Each arm gets an isolated SQLite SIM store seeded identically from M_S so arms never leak into one another.
"""

from __future__ import annotations

import argparse
import copy
import json
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from fennec_harness.budget import BudgetManager
from fennec_harness.config import load_effective_config
from fennec_harness.control import atomic_write_json, utc_now_iso
from fennec_harness.env_loader import load_dotenv_file
from fennec_harness.evaluator import clustered_paired_bootstrap_ci
from fennec_harness.llm_sim_optimizer import LLMProposer, run_text_cls_rsi_stage
from fennec_harness.providers.azure_openai import AzureOpenAIProvider
from fennec_harness.sim import SelfImprovementMemory
from fennec_harness.storage import SQLiteStateStore
from fennec_harness.text_cls_harness import BM25ExampleRetriever, SEED_NO_MEMORY, TextClsEvaluator


MODEL_PRICING: Dict[str, Dict[str, Any]] = {
    "gpt-6.2-astra": {
        "cost_per_1k_input_usd": 0.0080,
        "cost_per_1k_output_usd": 0.0400,
        "supports_reasoning_effort": True,
        "reasoning_effort": "low",
        "max_output_tokens": 160,
    },
    "gpt-6.2-sol": {
        # Conservative upper bound until exact Azure billing meter is verified on live response
        "cost_per_1k_input_usd": 0.0100,
        "cost_per_1k_output_usd": 0.0400,
        "supports_reasoning_effort": True,
        "reasoning_effort": "low",
        "max_output_tokens": 1600,
    },
    "gpt-5.4-mini": {
        "cost_per_1k_input_usd": 0.00085,
        "cost_per_1k_output_usd": 0.00500,
        "supports_reasoning_effort": False,
        "reasoning_effort": None,
        "max_output_tokens": 160,
    },
    "claude-fable-5-2": {
        "cost_per_1k_input_usd": 0.0080,
        "cost_per_1k_output_usd": 0.0400,
        "supports_reasoning_effort": False,
        "reasoning_effort": None,
        "max_output_tokens": 160,
    },
}


def _load_split(suite_dir: Path, split: str) -> List[Dict[str, Any]]:
    data = json.loads((suite_dir / f"{split}.json").read_text(encoding="utf-8"))
    return list(data["examples"])


def _make_provider(model_id: str) -> tuple[AzureOpenAIProvider, Dict[str, Any]]:
    meta = MODEL_PRICING.get(model_id, {"cost_per_1k_input_usd": 0.008, "cost_per_1k_output_usd": 0.040, "supports_reasoning_effort": False, "reasoning_effort": None, "max_output_tokens": 160})
    prov = AzureOpenAIProvider(
        {
            "api_style": "auto",
            "metered": True,
            "default_model": model_id,
            "cost_per_1k_input_usd": meta["cost_per_1k_input_usd"],
            "cost_per_1k_output_usd": meta["cost_per_1k_output_usd"],
            "supports_reasoning_effort": meta["supports_reasoning_effort"],
        }
    )
    return prov, meta


def _clone_sim(source_sim: SelfImprovementMemory, dest_db_path: Path, project_root: Path, archive_path: Path) -> tuple[SQLiteStateStore, SelfImprovementMemory]:
    if dest_db_path.exists():
        dest_db_path.unlink()
    store = SQLiteStateStore(dest_db_path, project_root=project_root)
    sim = SelfImprovementMemory(store, archive_jsonl_path=archive_path)
    for rec in source_sim.load_all(mode="full"):
        for att in rec["attempts"]:
            sim.append_attempt(
                diagnosis=rec["diagnosis"],
                attempt=att,
                opened_round=rec["opened_round"],
                source_run=rec["source_run"],
                aliases=rec.get("aliases", []),
            )
    return store, sim


def render_track_a_scorecard(study: Dict[str, Any], out_md: Path) -> None:
    src = study["source_rsi"]
    arms = study["target_arms"]
    comps = study["paired_comparisons"]
    lines = [
        f"# Track A Live Public-Benchmark Scorecard — `{study['policy_model']}`",
        "",
        f"- **Generated (UTC):** `{study['timestamp_utc']}`",
        f"- **Evaluation Mode:** `live_model_evaluation` (`is_functional_simulation: false`)",
        f"- **Policy Model:** requested=`{study['policy_model']}` | verified=`{study.get('verified_policy_model') or 'unverified'}` (frozen weights)",
        f"- **Optimizer (Proposer/Selector):** requested=`{study['optimizer_model']}` | verified=`{study.get('verified_optimizer_model') or 'unverified'}`",
        f"- **Outer Coordinator:** `{study.get('coordinator_model', 'gemini-4-neon')}` (host session)",
        f"- **Budget / Search Scale:** `{study['rounds']}` rounds × `{study['k_proposals']}` proposals/round | Source: `{study['source_counts']}` | Target: `{study['target_counts']}`",
        f"- **Total Live Study Spend:** `${study['total_study_cost_usd']:.4f}` (Daily cap: `$25.00`)",
        "",
        "## 1. Source RSI (3 Public Datasets: Symptom2Disease, LexGLUE LEDGAR, QNLI)",
        "",
        f"- **Seed (`NoMemory`) Held-Out:** `{src['held_out_before_pct']:.2f}%` → **Evolved (`H_S`) Held-Out:** `{src['held_out_after_pct']:.2f}%` (`{src['held_out_gain_pts']:+.2f}` pts, 95% CI `[{src['held_out_paired_ci95']['ci95_low']*100:+.2f}, {src['held_out_paired_ci95']['ci95_high']*100:+.2f}]` pts, spend `${src['total_stage_cost_usd']:.4f}`)",
        "",
        "## 2. Target 4-Arm CRSI Transfer (7 Public Yu et al. Table 4 Datasets)",
        "",
        "| Condition | Starting Harness | SIM Mode | Held-Out Before | Held-Out After | Target Gain | 95% Paired CI (After-Before) | Source Retention | Stage Spend (USD) |",
        "| --- | --- | --- | ---: | ---: | ---: | --- | ---: | ---: |",
    ]
    for arm_key, label in [
        ("cold_start", "Cold Start"),
        ("harness_transfer", "Harness Transfer"),
        ("problem_only", "Problem-Only Memory"),
        ("full_sim", "Full SIM"),
    ]:
        a = arms[arm_key]
        ci = a["held_out_paired_ci95"]
        ret = f"{a['source_retention_after_pct']:.2f}%" if a.get("source_retention_after_pct") is not None else "—"
        start_h = "H_0 (NoMemory)" if arm_key == "cold_start" else "H_S (Source Evolved)"
        lines.append(
            f"| **{label}** | `{start_h}` | `{a['sim_mode']}` | {a['held_out_before_pct']:.2f}% | **{a['held_out_after_pct']:.2f}%** | {a['held_out_gain_pts']:+.2f} pts | [{ci['ci95_low']*100:+.2f}, {ci['ci95_high']*100:+.2f}] | {ret} | ${a['total_stage_cost_usd']:.4f} |"
        )

    lines.extend([
        "",
        "## 3. Head-to-Head Paired Contrasts on Target Held-Out (Clustered 95% Bootstrap CI)",
        "",
        "| Comparison | Mean Diff (pts) | 95% Bootstrap CI (pts) | Clusters (n) |",
        "| --- | ---: | --- | ---: |",
    ])
    for name, c in comps.items():
        lines.append(f"| `{name}` | {c['mean_diff']*100:+.2f} | [{c['ci95_low']*100:+.2f}, {c['ci95_high']*100:+.2f}] | {c['n_clusters']} |")

    lines.extend([
        "",
        "## 4. Reference Comparison Against Yu et al. (`arXiv:2611.18856v2` Table 5, NoMemory Text Cls)",
        "",
        "| System / Policy | Benchmark Scope | Cold Start (After) | Harness Transfer (After) | Problem-Only (After) | Full SIM (After) | Full SIM vs HT |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
        "| **Yu et al. Table 5 (`Gemini 3.8 Flash`)** | 3 src → 8 target (`500` held-out × 5 rollouts, 10 rounds) | 72.00% | 71.00% | 73.40% | **73.60%** | +2.60 pts |",
        f"| **This Run (`{study['policy_model']}`)** | 3 src → 7 target (`{study['target_counts']['held_out']}` held-out × 1 rollout, `{study['rounds']}` rounds) | {arms['cold_start']['held_out_after_pct']:.2f}% | {arms['harness_transfer']['held_out_after_pct']:.2f}% | {arms['problem_only']['held_out_after_pct']:.2f}% | **{arms['full_sim']['held_out_after_pct']:.2f}%** | {arms['full_sim']['held_out_after_pct'] - arms['harness_transfer']['held_out_after_pct']:+.2f} pts |",
        "",
        "> **Methodological note:** External Yu et al. Table 5 numbers use Gemini 3.8 Flash on 500 held-out examples over 10 rounds (`N=10, k=5, 5` rollouts) including SciCite; our Track A study evaluates `gpt-6.2-astra` on 42 disjoint public held-out examples across 7 of those 8 datasets over 3 rounds (`N=3, k=2`) under the `$25/day` cap. Compare internal 4-arm paired differences directly; treat cross-paper absolutes as external reference context only.",
        "",
        "## 5. Per-Dataset Held-Out Accuracy (Final Retained Harnesses)",
        "",
        "| Dataset | Cold Start | Harness Transfer | Problem-Only | Full SIM |",
        "| --- | ---: | ---: | ---: | ---: |",
    ])
    ds_names = sorted(arms["full_sim"]["held_out_after_per_dataset"].keys())
    for ds in ds_names:
        row_vals = [f"{arms[k]['held_out_after_per_dataset'].get(ds, {}).get('accuracy_pct', 0.0):.1f}%" for k in ["cold_start", "harness_transfer", "problem_only", "full_sim"]]
        lines.append(f"| `{ds}` | {row_vals[0]} | {row_vals[1]} | {row_vals[2]} | **{row_vals[3]}** |")

    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="Run Track A Public Text-Classification CRSI Study")
    ap.add_argument("--project-root", required=True)
    ap.add_argument("--policy-model", default="gpt-6.2-astra")
    ap.add_argument("--optimizer-model", default="gpt-6.2-sol")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--proposals", type=int, default=2)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--smoke-only", action="store_true")
    args = ap.parse_args()

    root = Path(args.project_root).resolve()
    load_dotenv_file(root / ".env")
    cfg, _, _ = load_effective_config(root)

    # Strictly honor owner limits from control/owner_limits.json (each stage/split uses its own bounded run_id)
    main_store = SQLiteStateStore(root / "state" / "fennec_state.db", project_root=root)
    budget_mgr = BudgetManager(main_store, cfg["budgets"])

    policy_prov, policy_meta = _make_provider(args.policy_model)
    opt_prov, _ = _make_provider(args.optimizer_model)

    pub_dir = root / "benchmarks" / "public_text_cls"
    src_train = _load_split(pub_dir / "source", "train_memory")
    src_ev = _load_split(pub_dir / "source", "evolve")
    src_ho = _load_split(pub_dir / "source", "held_out")
    tgt_train = _load_split(pub_dir / "target", "train_memory")
    tgt_ev = _load_split(pub_dir / "target", "evolve")
    tgt_ho = _load_split(pub_dir / "target", "held_out")

    src_eval = TextClsEvaluator(
        policy_prov, args.policy_model, budget_mgr, BM25ExampleRetriever(src_train),
        max_output_tokens=policy_meta["max_output_tokens"], reasoning_effort=policy_meta["reasoning_effort"],
    )
    tgt_eval = TextClsEvaluator(
        policy_prov, args.policy_model, budget_mgr, BM25ExampleRetriever(tgt_train),
        max_output_tokens=policy_meta["max_output_tokens"], reasoning_effort=policy_meta["reasoning_effort"],
    )
    proposer = LLMProposer(opt_prov, args.optimizer_model, budget_mgr)

    if args.smoke_only:
        res = tgt_eval.evaluate_example(tgt_ev[0], SEED_NO_MEMORY, run_id="tracka-smoke", worker_id="w-1", seed=20261214)
        print(json.dumps({"smoke_result": res, "budget": budget_mgr.remaining_summary()}, indent=2, ensure_ascii=False))
        return 0 if res["error"] is None else 1

    # Stage 0: Source RSI (evolves NoMemory -> H_S and builds Source SIM M_S)
    arm_state_dir = root / "state" / "track_a_arms"
    arm_state_dir.mkdir(parents=True, exist_ok=True)
    src_db = arm_state_dir / f"source_{args.policy_model}.db"
    if src_db.exists():
        src_db.unlink()
    src_store = SQLiteStateStore(src_db, project_root=root)
    src_sim = SelfImprovementMemory(src_store, archive_jsonl_path=root / "experiments" / f"track_a_source_sim_{args.policy_model}.jsonl")

    source_res = run_text_cls_rsi_stage(
        project_root=root,
        stage_name=f"source-{args.policy_model}",
        domain_label="public_text_cls_source_3ds",
        policy_eval=src_eval,
        proposer=proposer,
        store=src_store,
        sim=src_sim,
        evolve_examples=src_ev,
        held_out_examples=src_ho,
        initial_harness=SEED_NO_MEMORY,
        sim_mode="full",
        rounds=args.rounds,
        k_proposals=args.proposals,
        workers=args.workers,
    )
    h_s = source_res["final_harness_cfg"]
    ckpt_path = root / "experiments" / "runs" / f"track_a_{args.policy_model}_partial.json"
    atomic_write_json(ckpt_path, {"source_rsi": source_res, "target_arms": {}})

    # Stage 1: 4 Matched Target CRSI Arms (each with its own isolated SIM clone!)
    # Precompute shared starting H_S evaluation once on target held_out & evolve so the 3 transfer arms
    # share the exact identical starting evaluation without paying 3x!
    shared_hs_ho = tgt_eval.evaluate_split(tgt_ho, h_s, run_id=f"tracka-{args.policy_model}-shared-hs-ho", workers=args.workers, seed=20261214)
    shared_hs_ev = tgt_eval.evaluate_split(tgt_ev, h_s, run_id=f"tracka-{args.policy_model}-shared-hs-ev", workers=args.workers, seed=20261214)
    shared_hs_cost = shared_hs_ho["total_cost_usd"] + shared_hs_ev["total_cost_usd"]

    arm_specs = [
        ("cold_start", SEED_NO_MEMORY, "none", None, None),
        ("harness_transfer", h_s, "none", shared_hs_ho, shared_hs_ev),
        ("problem_only", h_s, "diagnoses_only", shared_hs_ho, shared_hs_ev),
        ("full_sim", h_s, "full", shared_hs_ho, shared_hs_ev),
    ]
    target_arms: Dict[str, Any] = {}
    for arm_key, init_h, sim_mode, pre_ho, pre_ev in arm_specs:
        arm_db = arm_state_dir / f"target_{args.policy_model}_{arm_key}.db"
        arm_arch = root / "experiments" / f"track_a_sim_{args.policy_model}_{arm_key}.jsonl"
        if arm_key in {"problem_only", "full_sim"}:
            arm_store, arm_sim = _clone_sim(src_sim, arm_db, root, arm_arch)
        else:
            if arm_db.exists():
                arm_db.unlink()
            arm_store = SQLiteStateStore(arm_db, project_root=root)
            arm_sim = SelfImprovementMemory(arm_store, archive_jsonl_path=arm_arch)

        arm_res = run_text_cls_rsi_stage(
            project_root=root,
            stage_name=f"target-{args.policy_model}-{arm_key}",
            domain_label="public_text_cls_target_7ds",
            policy_eval=tgt_eval,
            proposer=proposer,
            store=arm_store,
            sim=arm_sim,
            evolve_examples=tgt_ev,
            held_out_examples=tgt_ho,
            initial_harness=init_h,
            sim_mode=sim_mode,
            rounds=args.rounds,
            k_proposals=args.proposals,
            workers=args.workers,
            source_retention_eval=(src_eval, src_ho),
            precomputed_held_out_before=pre_ho,
            precomputed_evolve_r0=pre_ev,
        )
        target_arms[arm_key] = arm_res
        atomic_write_json(ckpt_path, {"source_rsi": source_res, "target_arms": target_arms})

    # Head-to-head paired bootstrap CIs on target held-out
    fs_scores = target_arms["full_sim"]["held_out_after_per_example_scores"]
    paired_comparisons = {
        "Full_SIM_minus_Harness_Transfer": clustered_paired_bootstrap_ci(target_arms["harness_transfer"]["held_out_after_per_example_scores"], fs_scores),
        "Full_SIM_minus_Cold_Start": clustered_paired_bootstrap_ci(target_arms["cold_start"]["held_out_after_per_example_scores"], fs_scores),
        "Full_SIM_minus_Problem_Only": clustered_paired_bootstrap_ci(target_arms["problem_only"]["held_out_after_per_example_scores"], fs_scores),
        "Harness_Transfer_minus_Cold_Start": clustered_paired_bootstrap_ci(target_arms["cold_start"]["held_out_after_per_example_scores"], target_arms["harness_transfer"]["held_out_after_per_example_scores"]),
    }

    total_cost = source_res["total_stage_cost_usd"] + shared_hs_cost + sum(a["total_stage_cost_usd"] for a in target_arms.values())
    study = {
        "schema_version": "1.0.0",
        "study_id": f"track-a-{args.policy_model}",
        "coordinator_model": cfg["roles"]["coordinator"].get("verified_model_id", "gemini-4-neon"),
        "policy_model": args.policy_model,
        "verified_policy_model": tgt_eval.verified_model_id or src_eval.verified_model_id,
        "optimizer_model": args.optimizer_model,
        "verified_optimizer_model": proposer.verified_model_id,
        "rounds": args.rounds,
        "k_proposals": args.proposals,
        "workers": args.workers,
        "source_counts": {"train_memory": len(src_train), "evolve": len(src_ev), "held_out": len(src_ho)},
        "target_counts": {"train_memory": len(tgt_train), "evolve": len(tgt_ev), "held_out": len(tgt_ho)},
        "source_rsi": source_res,
        "target_arms": target_arms,
        "paired_comparisons": paired_comparisons,
        "total_study_cost_usd": round(total_cost, 6),
        "budget_after": budget_mgr.remaining_summary(),
        "timestamp_utc": utc_now_iso(),
    }
    out_json = root / "experiments" / "runs" / f"track_a_{args.policy_model}_complete.json"
    out_md = root / "experiments" / "scorecards" / f"track_a_{args.policy_model}_scorecard.md"
    atomic_write_json(out_json, study)
    render_track_a_scorecard(study, out_md)
    print(json.dumps({
        "study_id": study["study_id"],
        "source_before_after_pct": [source_res["held_out_before_pct"], source_res["held_out_after_pct"]],
        "target_after_pct": {k: v["held_out_after_pct"] for k, v in target_arms.items()},
        "source_retention_pct": {k: v["source_retention_after_pct"] for k, v in target_arms.items()},
        "paired_comparisons": paired_comparisons,
        "total_study_cost_usd": study["total_study_cost_usd"],
        "scorecard_md": str(out_md),
    }, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
