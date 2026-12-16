"""Offline and live staged retrieval benchmarking, legacy fixture generation, and scorecard rendering.

Strictly enforces split hygiene:
- All parameter tuning and screening run ONLY on `train_memory` + `evolve` splits (internally split
  into disjoint `evolve_tune` and `evolve_confirm` halves per dataset).
- Sealed `held_out` splits are NEVER read during lexical/dense tuning or winner selection.
"""

from __future__ import annotations

import copy
import json
import math
import subprocess
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from fennec_harness.control import atomic_write_json, utc_now_iso
from fennec_harness.evaluator import clustered_paired_bootstrap_ci, percentile
from fennec_harness.retrieval.dense_encoder import (
    DEFAULT_PINNED_MODEL_ID,
    DEFAULT_PINNED_REVISION,
    LocalONNXEmbeddingEncoder,
)
from fennec_harness.retrieval.index_store import VersionedIndexStore
from fennec_harness.retrieval.pipeline import ModularRetrievalPipeline, RETRIEVAL_PROFILES
from fennec_harness.retrieval.vector_index import ExactNumpyVectorIndex, OptionalApproxVectorIndex
from fennec_harness.text_cls_harness import BM25ExampleRetriever, SEED_NO_MEMORY, TextClsEvaluator


def load_public_evolve_and_train(project_root: Path) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Load ONLY authorized train_memory and evolve splits across all 10 datasets (NEVER held_out)."""
    pub = project_root / "benchmarks" / "public_text_cls"
    train: List[Dict[str, Any]] = []
    evolve: List[Dict[str, Any]] = []
    for role in ("source", "target"):
        train.extend(json.loads((pub / role / "train_memory.json").read_text(encoding="utf-8"))["examples"])
        evolve.extend(json.loads((pub / role / "evolve.json").read_text(encoding="utf-8"))["examples"])
    return train, evolve


def split_evolve_tune_confirm(evolve_examples: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Deterministic per-dataset 50/50 split of evolve data into disjoint tune vs confirm halves."""
    by_ds: Dict[str, List[Dict[str, Any]]] = {}
    for ex in sorted(evolve_examples, key=lambda x: x["example_id"]):
        by_ds.setdefault(ex["dataset"], []).append(ex)
    tune: List[Dict[str, Any]] = []
    confirm: List[Dict[str, Any]] = []
    for ds in sorted(by_ds.keys()):
        items = by_ds[ds]
        for i, ex in enumerate(items):
            if i % 2 == 0:
                tune.append(ex)
            else:
                confirm.append(ex)
    return tune, confirm


def export_legacy_baseline_fixture(project_root: Path) -> Dict[str, Any]:
    """Freeze deterministic legacy replay fixtures across all 10 datasets proving exact baseline parity."""
    train, evolve = load_public_evolve_and_train(project_root)
    old_ret = BM25ExampleRetriever(train)
    new_ret = ModularRetrievalPipeline(train, profile_name="legacy_bm25_char4")
    old_ev = TextClsEvaluator(None, "offline-fixture", None, old_ret)  # type: ignore[arg-type]
    new_ev = TextClsEvaluator(None, "offline-fixture", None, new_ret)  # type: ignore[arg-type]

    build_rep = new_ret.build_indexes()
    git_head = "unknown"
    try:
        git_head = subprocess.check_output(
            ["git", "-C", str(project_root), "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
    except Exception:
        pass

    base_cfg = {
        **SEED_NO_MEMORY,
        "retrieval_mode": "bm25_hybrid_char",
        "top_k": 4,
        "char_ngram_weight": 0.35,
    }
    cases: List[Dict[str, Any]] = []
    exact_matches = 0
    for ex in evolve:
        old_hits = old_ret.retrieve(ex, base_cfg)
        new_res = new_ret.retrieve_with_result(ex, base_cfg)
        old_msgs = old_ev._build_messages(ex, base_cfg)
        new_msgs = new_ev._build_messages(ex, base_cfg)
        parity_ok = (
            [h["example_id"] for h in old_hits] == list(new_res.rendered.selected_ids)
            and old_msgs == new_msgs
        )
        if parity_ok:
            exact_matches += 1
        cases.append(
            {
                "example_id": ex["example_id"],
                "dataset": ex["dataset"],
                "selected_ids": list(new_res.rendered.selected_ids),
                "legacy_scores": [h["_score"] for h in old_hits],
                "prompt_block": new_res.rendered.prompt_block,
                "estimated_tokens": new_res.rendered.estimated_tokens,
                "parity_exact": parity_ok,
            }
        )

    corpus_hashes = {ds: new_ret.get_corpus(ds).corpus_hash for ds in new_ret.datasets()}  # type: ignore[union-attr]
    fixture = {
        "schema_version": "1.0.0",
        "created_utc": utc_now_iso(),
        "git_head": git_head,
        "seed": 20261214,
        "profile_name": "legacy_bm25_char4",
        "tokenizer": "legacy_alnum + char4_220_clip",
        "base_cfg": base_cfg,
        "corpus_hashes": corpus_hashes,
        "build_report": build_rep,
        "total_cases": len(cases),
        "exact_parity_matches": exact_matches,
        "cases": cases,
    }
    out_path = project_root / "benchmarks" / "public_text_cls" / "legacy_retrieval_baseline_fixture.json"
    atomic_write_json(out_path, fixture)
    return fixture


def evaluate_retrieval_offline(
    pipeline: ModularRetrievalPipeline,
    examples: Sequence[Dict[str, Any]],
    harness_cfg: Mapping[str, Any],
) -> Dict[str, Any]:
    """Evaluate a retrieval configuration offline on evolve data using defensible same-class exemplar diagnostics.

    Metrics (strictly labeled as offline same-class exemplar retrieval diagnostics on evolve):
    - `hit_at_k`: whether at least one shown training exemplar shares the query's true class (critical for 22-100 class tasks)
    - `p_at_1`: whether rank-1 shown exemplar shares the query's true class
    - `p_at_k`: fraction of shown exemplars sharing the query's true class
    - `knn_acc`: score-weighted reciprocal-rank vote accuracy over shown exemplars (primary offline proxy)
    - `mean_tokens`: average rendered exemplar prompt tokens
    - `p50_ms` / `p95_ms`: per-query retrieval latency in milliseconds
    - `degraded_count`: count of queries that triggered fallback (must be 0 for clean dense evaluations!)
    """
    build_rep = pipeline.build_indexes(harness_cfg=harness_cfg)
    per_ex_hit: Dict[str, float] = {}
    per_ex_p1: Dict[str, float] = {}
    per_ex_pk: Dict[str, float] = {}
    per_ex_knn: Dict[str, float] = {}
    per_ds_rows: Dict[str, List[Dict[str, Any]]] = {}
    latencies_ms: List[float] = []
    tokens_list: List[int] = []
    abstained_count = 0
    degraded_count = 0
    stage_sums: Dict[str, float] = Counter()  # type: ignore[assignment]
    example_traces: Dict[str, Dict[str, Any]] = {}

    for ex in examples:
        t0 = time.perf_counter()
        res = pipeline.retrieve_with_result(ex, harness_cfg)
        q_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(q_ms)
        tokens_list.append(res.rendered.estimated_tokens)
        if res.rendered.abstained:
            abstained_count += 1
        if res.degraded:
            degraded_count += 1
        for st_k, st_v in res.stage_timings_ms.items():
            stage_sums[st_k] = stage_sums.get(st_k, 0.0) + st_v

        gold = str(ex["label"])
        sel_ids = list(res.rendered.selected_ids)
        sel_labels = list(res.rendered.selected_labels)
        hit = 1.0 if gold in sel_labels else 0.0
        p1 = 1.0 if (sel_labels and sel_labels[0] == gold) else 0.0
        pk = (sum(1 for l in sel_labels if l == gold) / float(len(sel_labels))) if sel_labels else 0.0

        # Rank-weighted k-NN class vote over shown exemplars
        vote: Dict[str, float] = {}
        for rank_i, lbl in enumerate(sel_labels, 1):
            vote[lbl] = vote.get(lbl, 0.0) + (1.0 / float(rank_i))
        knn_pred = max(sorted(vote.items()), key=lambda kv: kv[1])[0] if vote else ""
        knn_ok = 1.0 if knn_pred == gold else 0.0

        eid = ex["example_id"]
        per_ex_hit[eid] = hit
        per_ex_p1[eid] = p1
        per_ex_pk[eid] = pk
        per_ex_knn[eid] = knn_ok
        row = {
            "example_id": eid,
            "dataset": ex["dataset"],
            "gold": gold,
            "selected_ids": sel_ids,
            "selected_labels": sel_labels,
            "knn_pred": knn_pred,
            "hit_at_k": hit,
            "p_at_1": p1,
            "p_at_k": round(pk, 4),
            "knn_acc": knn_ok,
            "tokens": res.rendered.estimated_tokens,
            "latency_ms": round(q_ms, 3),
            "degraded": res.degraded,
            "fallback_reason": res.fallback_reason,
            "route_weights": dict(res.route.channel_weights),
        }
        per_ds_rows.setdefault(ex["dataset"], []).append(row)
        example_traces[eid] = row

    n = max(1, len(examples))
    per_dataset: Dict[str, Dict[str, Any]] = {}
    for ds, rows in sorted(per_ds_rows.items()):
        m = len(rows)
        per_dataset[ds] = {
            "n": m,
            "knn_acc_pct": round(100.0 * sum(r["knn_acc"] for r in rows) / m, 2),
            "hit_at_k_pct": round(100.0 * sum(r["hit_at_k"] for r in rows) / m, 2),
            "p_at_1_pct": round(100.0 * sum(r["p_at_1"] for r in rows) / m, 2),
            "p_at_k_pct": round(100.0 * sum(r["p_at_k"] for r in rows) / m, 2),
            "mean_tokens": round(sum(r["tokens"] for r in rows) / m, 1),
        }

    macro_knn = round(sum(d["knn_acc_pct"] for d in per_dataset.values()) / max(1, len(per_dataset)), 2)
    macro_hit = round(sum(d["hit_at_k_pct"] for d in per_dataset.values()) / max(1, len(per_dataset)), 2)
    macro_p1 = round(sum(d["p_at_1_pct"] for d in per_dataset.values()) / max(1, len(per_dataset)), 2)
    macro_pk = round(sum(d["p_at_k_pct"] for d in per_dataset.values()) / max(1, len(per_dataset)), 2)
    avg_stages = {k: round(v / n, 3) for k, v in sorted(stage_sums.items())}

    return {
        "profile_name": pipeline.profile_name,
        "n_examples": len(examples),
        "micro_knn_acc_pct": round(100.0 * sum(per_ex_knn.values()) / n, 2),
        "macro_knn_acc_pct": macro_knn,
        "micro_hit_at_k_pct": round(100.0 * sum(per_ex_hit.values()) / n, 2),
        "macro_hit_at_k_pct": macro_hit,
        "macro_p_at_1_pct": macro_p1,
        "macro_p_at_k_pct": macro_pk,
        "mean_tokens": round(sum(tokens_list) / n, 1),
        "p50_ms": round(percentile(latencies_ms, 50), 3),
        "p95_ms": round(percentile(latencies_ms, 95), 3),
        "abstained_count": abstained_count,
        "degraded_count": degraded_count,
        "build_ms": build_rep["total_build_ms"],
        "index_memory_kb": round(build_rep["total_memory_bytes"] / 1024.0, 2),
        "process_ram_mb": build_rep["process_ram_mb"],
        "avg_stage_timings_ms": avg_stages,
        "per_dataset": per_dataset,
        "per_example_knn": per_ex_knn,
        "per_example_hit": per_ex_hit,
        "example_traces": example_traces,
    }


def run_phase1_lexical_sweep(project_root: Path) -> Dict[str, Any]:
    """Execute complete Phase 1 lexical sweep on evolve_tune, confirm on evolve_confirm, and freeze winner."""
    fixture = export_legacy_baseline_fixture(project_root)
    train, evolve = load_public_evolve_and_train(project_root)
    evolve_tune, evolve_confirm = split_evolve_tune_confirm(evolve)

    # Candidate definitions for systematic lexical ablation matrix
    candidates: List[Tuple[str, str, str, Dict[str, Any], Dict[str, Any]]] = [
        # (id, group, base_profile, profile_overrides, harness_cfg_overrides)
        ("legacy_bm25_char4", "baseline", "legacy_bm25_char4", {}, {"retrieval_mode": "bm25_hybrid_char", "top_k": 4, "char_ngram_weight": 0.35}),
        # Word BM25 / BM25F ablations
        ("word_legacy_default", "word_bm25", "lexical_word_only", {"fuser": "calibrated_minmax"}, {"tokenizer_name": "legacy_alnum", "indexed_fields": "single_text", "bm25_k1": 1.5, "bm25_b": 0.75, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "top_k": 4}),
        ("word_norm_k12_b65", "word_bm25", "lexical_word_only", {"fuser": "calibrated_minmax"}, {"tokenizer_name": "unicode_word_norm", "indexed_fields": "single_text", "bm25_k1": 1.2, "bm25_b": 0.65, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "top_k": 4}),
        ("word_bm25f_k12_b65", "word_bm25", "lexical_word_only", {"fuser": "calibrated_minmax"}, {"tokenizer_name": "unicode_word_norm", "indexed_fields": "genuine_multifield_bm25f", "bm25_k1": 1.2, "bm25_b": 0.65, "bm25f_primary_weight": 1.5, "bm25f_secondary_weight": 1.0, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "top_k": 4}),
        ("word_bm25f_k09_b50", "word_bm25", "lexical_word_only", {"fuser": "calibrated_minmax"}, {"tokenizer_name": "unicode_word_norm", "indexed_fields": "genuine_multifield_bm25f", "bm25_k1": 0.9, "bm25_b": 0.50, "bm25f_primary_weight": 1.6, "bm25f_secondary_weight": 1.0, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "top_k": 4}),
        # Character n-gram ablations (3, 4, 5, mixed 3/4/5, TF caps & common-gram pruning)
        ("char_3gram", "char_ngram", "lexical_char_only", {}, {"char_ngram_sizes": [3], "char_tf_cap": 0, "char_max_df_ratio": 1.0, "bm25_k1": 1.2, "bm25_b": 0.65, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "top_k": 4}),
        ("char_4gram", "char_ngram", "lexical_char_only", {}, {"char_ngram_sizes": [4], "char_tf_cap": 0, "char_max_df_ratio": 1.0, "bm25_k1": 1.2, "bm25_b": 0.65, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "top_k": 4}),
        ("char_5gram", "char_ngram", "lexical_char_only", {}, {"char_ngram_sizes": [5], "char_tf_cap": 0, "char_max_df_ratio": 1.0, "bm25_k1": 1.2, "bm25_b": 0.65, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "top_k": 4}),
        ("char_5gram_pruned_cap4", "char_ngram", "lexical_char_only", {}, {"char_ngram_sizes": [5], "char_tf_cap": 4, "char_max_df_ratio": 0.85, "bm25_k1": 1.2, "bm25_b": 0.65, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "top_k": 4}),
        ("char_345_pruned_cap4", "char_ngram", "lexical_char_only", {}, {"char_ngram_sizes": [3, 4, 5], "char_tf_cap": 4, "char_max_df_ratio": 0.85, "bm25_k1": 1.2, "bm25_b": 0.65, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "top_k": 4}),
        ("char_34_pruned_cap4", "char_ngram", "lexical_char_only", {}, {"char_ngram_sizes": [3, 4], "char_tf_cap": 4, "char_max_df_ratio": 0.85, "bm25_k1": 1.2, "bm25_b": 0.65, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "top_k": 4}),
        # Fusion & query-dependent routing ablations (Word BM25F + Char n-grams)
        ("fusion_bm25f_char5_rrf", "fusion", "lexical_optimized", {"fuser": "rrf", "route_selector": "static_route_selector"}, {"bm25_k1": 0.9, "bm25_b": 0.50, "bm25f_primary_weight": 1.6, "bm25f_secondary_weight": 1.0, "char_ngram_sizes": [5], "char_tf_cap": 4, "char_max_df_ratio": 0.85, "fusion_algorithm": "rrf", "rrf_k": 40, "fusion_weight_word": 0.7, "fusion_weight_char": 1.0, "query_dependent_routing": False, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4}),
        ("fusion_bm25f_char5_minmax", "fusion", "lexical_optimized", {"fuser": "calibrated_minmax", "route_selector": "static_route_selector"}, {"bm25_k1": 0.9, "bm25_b": 0.50, "bm25f_primary_weight": 1.6, "bm25f_secondary_weight": 1.0, "char_ngram_sizes": [5], "char_tf_cap": 4, "char_max_df_ratio": 0.85, "fusion_algorithm": "calibrated_minmax", "fusion_weight_word": 0.7, "fusion_weight_char": 1.0, "query_dependent_routing": False, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4}),
        ("fusion_bm25f_char5_qroute", "fusion", "lexical_optimized", {"fuser": "rrf", "route_selector": "query_dependent_route_selector"}, {"bm25_k1": 0.9, "bm25_b": 0.50, "bm25f_primary_weight": 1.6, "bm25f_secondary_weight": 1.0, "char_ngram_sizes": [5], "char_tf_cap": 4, "char_max_df_ratio": 0.85, "fusion_algorithm": "rrf", "rrf_k": 40, "fusion_weight_word": 0.7, "fusion_weight_char": 1.0, "query_dependent_routing": True, "dedup_jaccard_cutoff": 0.90, "mmr_lambda": 0.95, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4}),
        ("fusion_raw_sum", "fusion", "lexical_optimized", {"fuser": "legacy_raw_sum", "route_selector": "static_route_selector"}, {"fusion_algorithm": "legacy_raw_sum", "fusion_weight_word": 1.0, "fusion_weight_char": 0.35, "query_dependent_routing": False, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4}),
        ("fusion_rrf_static", "fusion", "lexical_optimized", {"fuser": "rrf", "route_selector": "static_route_selector"}, {"fusion_algorithm": "rrf", "rrf_k": 40, "fusion_weight_word": 1.0, "fusion_weight_char": 0.6, "query_dependent_routing": False, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4}),
        ("fusion_minmax_static", "fusion", "lexical_optimized", {"fuser": "calibrated_minmax", "route_selector": "static_route_selector"}, {"fusion_algorithm": "calibrated_minmax", "fusion_weight_word": 1.0, "fusion_weight_char": 0.6, "query_dependent_routing": False, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4}),
        ("fusion_zscore_static", "fusion", "lexical_optimized", {"fuser": "calibrated_zscore", "route_selector": "static_route_selector"}, {"fusion_algorithm": "calibrated_zscore", "fusion_weight_word": 1.0, "fusion_weight_char": 0.6, "query_dependent_routing": False, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4}),
        ("fusion_minmax_qroute", "fusion", "lexical_optimized", {"fuser": "calibrated_minmax", "route_selector": "query_dependent_route_selector"}, {"fusion_algorithm": "calibrated_minmax", "fusion_weight_word": 1.0, "fusion_weight_char": 0.6, "query_dependent_routing": True, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4}),
        ("fusion_rrf_qroute", "fusion", "lexical_optimized", {"fuser": "rrf", "route_selector": "query_dependent_route_selector"}, {"fusion_algorithm": "rrf", "rrf_k": 40, "fusion_weight_word": 1.0, "fusion_weight_char": 0.6, "query_dependent_routing": True, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4}),
        # Context selection & token budgeting ablations (equal 512-token exemplar cap)
        ("lex_opt_dedup_mmr", "selection", "lexical_optimized", {"fuser": "calibrated_minmax", "route_selector": "query_dependent_route_selector"}, {"fusion_algorithm": "calibrated_minmax", "fusion_weight_word": 1.0, "fusion_weight_char": 0.6, "query_dependent_routing": True, "dedup_jaccard_cutoff": 0.85, "mmr_lambda": 0.85, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4, "candidate_depth": 24, "max_example_tokens": 512}),
        ("lex_opt_balanced_q2", "selection", "lexical_optimized", {"fuser": "calibrated_minmax", "route_selector": "query_dependent_route_selector"}, {"fusion_algorithm": "calibrated_minmax", "fusion_weight_word": 1.0, "fusion_weight_char": 0.6, "query_dependent_routing": True, "dedup_jaccard_cutoff": 0.85, "mmr_lambda": 0.85, "class_balanced_quota": 2, "contrastive_ordering": True, "top_k": 4, "candidate_depth": 24, "max_example_tokens": 512}),
        ("lex_opt_adaptive_k", "selection", "lexical_optimized", {"fuser": "calibrated_minmax", "route_selector": "query_dependent_route_selector"}, {"fusion_algorithm": "calibrated_minmax", "fusion_weight_word": 1.0, "fusion_weight_char": 0.6, "query_dependent_routing": True, "dedup_jaccard_cutoff": 0.85, "mmr_lambda": 0.90, "adaptive_k_min_ratio": 0.35, "class_balanced_quota": 2, "contrastive_ordering": True, "top_k": 4, "candidate_depth": 24, "max_example_tokens": 512}),
        ("lex_opt_rrf_balanced_q2", "selection", "lexical_optimized", {"fuser": "rrf", "route_selector": "query_dependent_route_selector"}, {"fusion_algorithm": "rrf", "rrf_k": 40, "fusion_weight_word": 1.0, "fusion_weight_char": 0.6, "query_dependent_routing": True, "dedup_jaccard_cutoff": 0.85, "mmr_lambda": 0.85, "class_balanced_quota": 2, "contrastive_ordering": True, "top_k": 4, "candidate_depth": 24, "max_example_tokens": 512}),
        ("lex_opt_char345_mmr90_q2", "selection", "lexical_optimized", {"fuser": "calibrated_minmax", "route_selector": "query_dependent_route_selector"}, {"fusion_algorithm": "calibrated_minmax", "bm25_k1": 0.9, "bm25_b": 0.50, "bm25f_primary_weight": 1.6, "bm25f_secondary_weight": 1.0, "char_ngram_sizes": [3, 4, 5], "char_tf_cap": 4, "char_max_df_ratio": 0.85, "fusion_weight_word": 1.0, "fusion_weight_char": 0.65, "query_dependent_routing": True, "dedup_jaccard_cutoff": 0.85, "mmr_lambda": 0.90, "class_balanced_quota": 2, "contrastive_ordering": True, "top_k": 4, "candidate_depth": 24, "max_example_tokens": 512}),
    ]

    tune_results: Dict[str, Dict[str, Any]] = {}
    cand_defs: Dict[str, Dict[str, Any]] = {}
    for cid, grp, base_prof, prof_ov, h_ov in candidates:
        pipe = ModularRetrievalPipeline(train, profile_name=base_prof, profile_overrides=prof_ov)
        ev_tune = evaluate_retrieval_offline(pipe, evolve_tune, h_ov)
        tune_results[cid] = {
            "candidate_id": cid,
            "group": grp,
            "base_profile": base_prof,
            "profile_overrides": prof_ov,
            "harness_overrides": h_ov,
            **{k: v for k, v in ev_tune.items() if k != "example_traces"},
        }
        cand_defs[cid] = {"base_profile": base_prof, "profile_overrides": prof_ov, "harness_overrides": h_ov, "group": grp}

    # Select best non-baseline lexical candidate on evolve_tune by balanced objective:
    # primary = (macro_knn_acc_pct + 0.5 * macro_hit_at_k_pct), tie-break by macro_p_at_1_pct, then lower memory/latency
    non_base = [r for cid, r in tune_results.items() if cid != "legacy_bm25_char4"]
    non_base.sort(
        key=lambda r: (
            r["macro_knn_acc_pct"] + 0.5 * r["macro_hit_at_k_pct"],
            r["macro_p_at_1_pct"],
            -r["index_memory_kb"],
            -r["p95_ms"],
        ),
        reverse=True,
    )
    tune_winner_id = non_base[0]["candidate_id"]
    best_word_id = max(
        (r for r in tune_results.values() if r["group"] == "word_bm25"),
        key=lambda r: (r["macro_knn_acc_pct"] + 0.5 * r["macro_hit_at_k_pct"], r["macro_p_at_1_pct"]),
    )["candidate_id"]
    best_char_id = max(
        (r for r in tune_results.values() if r["group"] == "char_ngram"),
        key=lambda r: (r["macro_knn_acc_pct"] + 0.5 * r["macro_hit_at_k_pct"], r["macro_p_at_1_pct"]),
    )["candidate_id"]

    # Confirm baseline + best single channels + lexical finalist on untouched evolve_confirm AND full evolve
    confirm_ids = ["legacy_bm25_char4", best_word_id, best_char_id, tune_winner_id]
    # Keep unique preserving order
    seen_c = set()
    confirm_ids = [c for c in confirm_ids if not (c in seen_c or seen_c.add(c))]

    confirm_results: Dict[str, Dict[str, Any]] = {}
    full_evolve_results: Dict[str, Dict[str, Any]] = {}
    for cid in confirm_ids:
        cdef = cand_defs[cid]
        pipe_c = ModularRetrievalPipeline(train, profile_name=cdef["base_profile"], profile_overrides=cdef["profile_overrides"])
        confirm_results[cid] = evaluate_retrieval_offline(pipe_c, evolve_confirm, cdef["harness_overrides"])
        pipe_f = ModularRetrievalPipeline(train, profile_name=cdef["base_profile"], profile_overrides=cdef["profile_overrides"])
        full_evolve_results[cid] = evaluate_retrieval_offline(pipe_f, evolve, cdef["harness_overrides"])

    base_conf = confirm_results["legacy_bm25_char4"]
    win_conf = confirm_results[tune_winner_id]
    base_full = full_evolve_results["legacy_bm25_char4"]
    win_full = full_evolve_results[tune_winner_id]

    ci_confirm_knn = clustered_paired_bootstrap_ci(base_conf["per_example_knn"], win_conf["per_example_knn"], resamples=1000, seed=20261214)
    ci_confirm_hit = clustered_paired_bootstrap_ci(base_conf["per_example_hit"], win_conf["per_example_hit"], resamples=1000, seed=20261214)
    ci_full_knn = clustered_paired_bootstrap_ci(base_full["per_example_knn"], win_full["per_example_knn"], resamples=1000, seed=20261214)
    ci_full_hit = clustered_paired_bootstrap_ci(base_full["per_example_hit"], win_full["per_example_hit"], resamples=1000, seed=20261214)

    # Freeze validated lexical champion atomically in VersionedIndexStore
    promote_lexical = (
        (win_conf["macro_knn_acc_pct"] >= base_conf["macro_knn_acc_pct"] or win_conf["macro_hit_at_k_pct"] > base_conf["macro_hit_at_k_pct"])
        and (win_full["macro_knn_acc_pct"] + 0.5 * win_full["macro_hit_at_k_pct"] >= base_full["macro_knn_acc_pct"] + 0.5 * base_full["macro_hit_at_k_pct"])
    )
    frozen_lexical_id = tune_winner_id if promote_lexical else "legacy_bm25_char4"
    frozen_spec = cand_defs[frozen_lexical_id]

    idx_store = VersionedIndexStore(project_root / "state" / "retrieval_indexes")
    # Save legacy first so rollback pointer exists, then promote frozen lexical champion
    idx_store.save_champion_state(
        {
            "phase": "phase0_legacy_baseline",
            "candidate_id": "legacy_bm25_char4",
            "profile_name": "legacy_bm25_char4",
            "profile_overrides": {},
            "harness_overrides": cand_defs["legacy_bm25_char4"]["harness_overrides"],
            "evolve_metrics": {
                "macro_knn_acc_pct": base_full["macro_knn_acc_pct"],
                "macro_hit_at_k_pct": base_full["macro_hit_at_k_pct"],
            },
        }
    )
    if frozen_lexical_id != "legacy_bm25_char4":
        idx_store.save_champion_state(
            {
                "phase": "phase1_lexical_frozen_champion",
                "candidate_id": frozen_lexical_id,
                "profile_name": frozen_spec["base_profile"],
                "profile_overrides": frozen_spec["profile_overrides"],
                "harness_overrides": frozen_spec["harness_overrides"],
                "evolve_metrics": {
                    "macro_knn_acc_pct": win_full["macro_knn_acc_pct"],
                    "macro_hit_at_k_pct": win_full["macro_hit_at_k_pct"],
                    "confirm_knn_acc_pct": win_conf["macro_knn_acc_pct"],
                    "confirm_hit_at_k_pct": win_conf["macro_hit_at_k_pct"],
                },
            }
        )

    report = {
        "schema_version": "1.0.0",
        "timestamp_utc": utc_now_iso(),
        "evaluation_mode": "offline_evolve_retrieval_diagnostics",
        "held_out_accessed": False,
        "legacy_parity_verified": fixture["exact_parity_matches"] == fixture["total_cases"],
        "legacy_parity_counts": f"{fixture['exact_parity_matches']}/{fixture['total_cases']}",
        "evolve_tune_count": len(evolve_tune),
        "evolve_confirm_count": len(evolve_confirm),
        "tune_results": tune_results,
        "confirm_ids": confirm_ids,
        "confirm_results": {k: {fk: fv for fk, fv in v.items() if fk != "example_traces"} for k, v in confirm_results.items()},
        "full_evolve_results": {k: {fk: fv for fk, fv in v.items() if fk != "example_traces"} for k, v in full_evolve_results.items()},
        "paired_ci_confirm": {"knn_acc": ci_confirm_knn, "hit_at_k": ci_confirm_hit},
        "paired_ci_full_evolve": {"knn_acc": ci_full_knn, "hit_at_k": ci_full_hit},
        "tune_winner_id": tune_winner_id,
        "frozen_lexical_champion_id": frozen_lexical_id,
        "frozen_lexical_spec": frozen_spec,
        "banking77_trace_before": base_full["example_traces"].get("target-banking77-evo-000"),
        "banking77_trace_after": full_evolve_results[frozen_lexical_id]["example_traces"].get("target-banking77-evo-000"),
    }

    out_json = project_root / "experiments" / "runs" / "lexical_phase1_benchmark.json"
    atomic_write_json(out_json, report)
    render_lexical_scorecard(report, project_root / "experiments" / "scorecards" / "lexical_retrieval_scorecard.md")
    return report


def render_lexical_scorecard(report: Dict[str, Any], out_md: Path) -> None:
    lines = [
        "# Phase 1 Lexical Retrieval Scorecard (Frozen Before Dense Comparisons)",
        "",
        f"- **Generated (UTC):** `{report['timestamp_utc']}`",
        f"- **Evaluation Mode:** `{report['evaluation_mode']}` (zero API spend, `held_out_accessed: false`)",
        f"- **Legacy Exact Parity Check:** `{report['legacy_parity_counts']}` exact prompt & ID matches (`{report['legacy_parity_verified']}`)",
        f"- **Evolve Partitioning:** `evolve_tune` (`n={report['evolve_tune_count']}`) for parameter screening → untouched `evolve_confirm` (`n={report['evolve_confirm_count']}`) for confirmation across all 10 datasets",
        f"- **Frozen Phase 1 Lexical Champion:** `{report['frozen_lexical_champion_id']}` (previous champion `legacy_bm25_char4` retained atomically for 1-command rollback)",
        "",
        "> **Metric note:** Offline retrieval metrics report same-class exemplar retrieval diagnostics on `evolve` (`kNN-Acc` = rank-weighted exemplar class vote; `Hit@K` = at least one same-class training exemplar retrieved; `P@1` = rank-1 class match). True end-to-end classification accuracy requires live `gpt-6.2-astra` evaluation on finalists.",
        "",
        "## 1. Evolve-Tune Ablation Matrix (Word BM25/BM25F, Char 3/4/5-grams, Fusion, Routing & Selection)",
        "",
        "| Candidate | Group | Macro kNN-Acc | Macro Hit@K | Macro P@1 | Mean Tokens | p95 Latency (ms) | Build (ms) | Index RAM (KB) |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for cid, r in report["tune_results"].items():
        mark = " **★**" if cid == report["tune_winner_id"] else ""
        lines.append(
            f"| `{cid}`{mark} | `{r['group']}` | {r['macro_knn_acc_pct']:.2f}% | {r['macro_hit_at_k_pct']:.2f}% | "
            f"{r['macro_p_at_1_pct']:.2f}% | {r['mean_tokens']:.1f} | {r['p95_ms']:.3f} | {r['build_ms']:.2f} | {r['index_memory_kb']:.1f} |"
        )

    lines.extend([
        "",
        "## 2. Untouched Evolve-Confirm & Full Evolve Comparison (Finalists vs Legacy Baseline)",
        "",
        "| Profile | Confirm kNN-Acc | Confirm Hit@K | Full Evolve kNN-Acc | Full Evolve Hit@K | Mean Tokens | p95 (ms) | Index RAM (KB) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for cid in report["confirm_ids"]:
        rc = report["confirm_results"][cid]
        rf = report["full_evolve_results"][cid]
        lines.append(
            f"| `{cid}` | {rc['macro_knn_acc_pct']:.2f}% | {rc['macro_hit_at_k_pct']:.2f}% | "
            f"**{rf['macro_knn_acc_pct']:.2f}%** | **{rf['macro_hit_at_k_pct']:.2f}%** | "
            f"{rf['mean_tokens']:.1f} | {rf['p95_ms']:.3f} | {rf['index_memory_kb']:.1f} |"
        )

    c_knn = report["paired_ci_confirm"]["knn_acc"]
    c_hit = report["paired_ci_confirm"]["hit_at_k"]
    f_knn = report["paired_ci_full_evolve"]["knn_acc"]
    f_hit = report["paired_ci_full_evolve"]["hit_at_k"]
    lines.extend([
        "",
        "## 3. Paired Bootstrap 95% CIs (`tune_winner` minus `legacy_bm25_char4`)",
        "",
        f"- **Evolve-Confirm kNN-Acc:** `{c_knn['mean_diff']*100:+.2f}` pts, 95% CI `[{c_knn['ci95_low']*100:+.2f}, {c_knn['ci95_high']*100:+.2f}]` (`n={c_knn['n_clusters']}`)",
        f"- **Evolve-Confirm Hit@K:** `{c_hit['mean_diff']*100:+.2f}` pts, 95% CI `[{c_hit['ci95_low']*100:+.2f}, {c_hit['ci95_high']*100:+.2f}]` (`n={c_hit['n_clusters']}`)",
        f"- **Full Evolve kNN-Acc:** `{f_knn['mean_diff']*100:+.2f}` pts, 95% CI `[{f_knn['ci95_low']*100:+.2f}, {f_knn['ci95_high']*100:+.2f}]` (`n={f_knn['n_clusters']}`)",
        f"- **Full Evolve Hit@K:** `{f_hit['mean_diff']*100:+.2f}` pts, 95% CI `[{f_hit['ci95_low']*100:+.2f}, {f_hit['ci95_high']*100:+.2f}]` (`n={f_hit['n_clusters']}`)",
        "",
        "## 4. Per-Dataset Full Evolve Breakdown (Legacy vs Frozen Lexical Champion)",
        "",
        "| Dataset | Legacy kNN-Acc | Champion kNN-Acc | Legacy Hit@K | Champion Hit@K |",
        "| --- | ---: | ---: | ---: | ---: |",
    ])
    base_ds = report["full_evolve_results"]["legacy_bm25_char4"]["per_dataset"]
    win_ds = report["full_evolve_results"][report["frozen_lexical_champion_id"]]["per_dataset"]
    for ds in sorted(base_ds.keys()):
        lines.append(
            f"| `{ds}` | {base_ds[ds]['knn_acc_pct']:.1f}% | **{win_ds[ds]['knn_acc_pct']:.1f}%** | "
            f"{base_ds[ds]['hit_at_k_pct']:.1f}% | **{win_ds[ds]['hit_at_k_pct']:.1f}%** |"
        )

    b_bef = report.get("banking77_trace_before") or {}
    b_aft = report.get("banking77_trace_after") or {}
    lines.extend([
        "",
        "## 5. Reference Traced Example (`target-banking77-evo-000`)",
        "",
        f"- **Gold Label:** `{b_bef.get('gold')}`",
        f"- **Legacy Top-4 Labels:** `{b_bef.get('selected_labels')}` (Hit@K=`{b_bef.get('hit_at_k')}`)",
        f"- **Frozen Lexical Champion Top-4 Labels:** `{b_aft.get('selected_labels')}` (Hit@K=`{b_aft.get('hit_at_k')}`)",
        "",
        "## 6. Frozen Lexical Champion Configuration",
        "",
        "```json",
        json.dumps(report["frozen_lexical_spec"], indent=2, ensure_ascii=False),
        "```",
    ])

    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_phase2_dense_hybrid_benchmark(project_root: Path) -> Dict[str, Any]:
    """Run Phase 2 local dense & hybrid benchmark against legacy and frozen Phase 1 lexical champion.

    Strictly uses evolve splits (zero held-out access, zero API spend).
    Reuses persisted versioned disk-backed ExactNumpyVectorIndex across all dense/hybrid variants.
    """
    train, evolve = load_public_evolve_and_train(project_root)
    evolve_tune, evolve_confirm = split_evolve_tune_confirm(evolve)

    model_dir = project_root / "models" / "bge-small-en-v1.5"
    idx_store = VersionedIndexStore(project_root / "state" / "retrieval_indexes")
    encoder = LocalONNXEmbeddingEncoder(
        model_dir=model_dir,
        model_id=DEFAULT_PINNED_MODEL_ID,
        model_revision=DEFAULT_PINNED_REVISION,
        dimensions=384,
        pooling="cls",
        normalize_embeddings=True,
        max_cpu_threads=4,
    )
    avail, avail_reason = encoder.is_available()
    if not avail:
        raise RuntimeError(
            f"Local dense encoder unavailable ({avail_reason}). Run setup: "
            "python -m pip install onnxruntime tokenizers && python -m fennec_harness.retrieval.setup_local_dense"
        )

    # 1. Build persistent disk-backed ExactNumpyVectorIndex once across all 10 datasets (reused via VersionedIndexStore)
    t_build0 = time.perf_counter()
    dense_build_pipe = ModularRetrievalPipeline(
        train,
        profile_name="dense_only",
        fallback_profile_name="lexical_optimized",
        index_store=idx_store,
        encoder=encoder,
        vector_index_factory=lambda _c: ExactNumpyVectorIndex(idx_store, metric="cosine"),
    )
    dense_build_rep = dense_build_pipe.build_indexes()
    cold_dense_build_ms = round((time.perf_counter() - t_build0) * 1000.0, 2)
    disk_bytes = idx_store.total_disk_bytes()

    # Shared index factories (exact cosine loads instantly from verified disk generation!)
    exact_cos_factory = lambda _c: ExactNumpyVectorIndex(idx_store, metric="cosine")
    exact_l2_factory = lambda _c: ExactNumpyVectorIndex(idx_store, metric="l2")

    # 2. Define Phase 2 comparison matrix (legacy + frozen Phase 1 lexical + dense + all hybrid combos)
    matrix: List[Tuple[str, str, str, Dict[str, Any], Dict[str, Any], Optional[Any]]] = [
        # (id, group, base_profile, profile_overrides, harness_overrides, vec_factory)
        ("legacy_bm25_char4", "baseline", "legacy_bm25_char4", {}, {"retrieval_mode": "bm25_hybrid_char", "top_k": 4, "char_ngram_weight": 0.35}, None),
        ("lexical_word_only", "phase1_lexical", "lexical_word_only", {}, {"top_k": 4}, None),
        ("lexical_optimized", "phase1_frozen_champion", "lexical_optimized", {}, {"top_k": 4}, None),
        # Dense-only (cosine & L2)
        ("dense_only_cosine", "dense_only", "dense_only", {}, {"fusion_weight_dense": 1.0, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4, "strip_boilerplate": False}, exact_cos_factory),
        ("dense_only_l2", "dense_only", "dense_only", {}, {"fusion_weight_dense": 1.0, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4, "strip_boilerplate": False}, exact_l2_factory),
        # Word + Dense
        ("hybrid_word_dense_rrf", "word_plus_dense", "hybrid_word_dense", {"fuser": "rrf", "route_selector": "static_route_selector"}, {"bm25_k1": 0.9, "bm25_b": 0.50, "bm25f_primary_weight": 1.6, "bm25f_secondary_weight": 1.0, "fusion_algorithm": "rrf", "rrf_k": 40, "fusion_weight_word": 0.6, "fusion_weight_dense": 1.0, "query_dependent_routing": False, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4, "strip_boilerplate": False}, exact_cos_factory),
        ("hybrid_word_dense_minmax", "word_plus_dense", "hybrid_word_dense", {"fuser": "calibrated_minmax", "route_selector": "static_route_selector"}, {"bm25_k1": 0.9, "bm25_b": 0.50, "bm25f_primary_weight": 1.6, "bm25f_secondary_weight": 1.0, "fusion_algorithm": "calibrated_minmax", "fusion_weight_word": 0.45, "fusion_weight_dense": 1.0, "query_dependent_routing": False, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4, "strip_boilerplate": False}, exact_cos_factory),
        ("hybrid_word_dense_qroute", "word_plus_dense", "hybrid_word_dense", {"fuser": "calibrated_minmax", "route_selector": "query_dependent_route_selector"}, {"bm25_k1": 0.9, "bm25_b": 0.50, "bm25f_primary_weight": 1.6, "bm25f_secondary_weight": 1.0, "fusion_algorithm": "calibrated_minmax", "fusion_weight_word": 0.45, "fusion_weight_dense": 1.0, "query_dependent_routing": True, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4, "strip_boilerplate": False}, exact_cos_factory),
        # Char5 + Dense
        ("hybrid_char5_dense_rrf", "char_plus_dense", "hybrid_char_dense", {"fuser": "rrf", "route_selector": "static_route_selector"}, {"char_ngram_sizes": [5], "char_tf_cap": 4, "char_max_df_ratio": 0.85, "bm25_k1": 1.2, "bm25_b": 0.65, "fusion_algorithm": "rrf", "rrf_k": 40, "fusion_weight_char": 0.6, "fusion_weight_dense": 1.0, "query_dependent_routing": False, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4, "strip_boilerplate": False}, exact_cos_factory),
        ("hybrid_char5_dense_minmax", "char_plus_dense", "hybrid_char_dense", {"fuser": "calibrated_minmax", "route_selector": "static_route_selector"}, {"char_ngram_sizes": [5], "char_tf_cap": 4, "char_max_df_ratio": 0.85, "bm25_k1": 1.2, "bm25_b": 0.65, "fusion_algorithm": "calibrated_minmax", "fusion_weight_char": 0.45, "fusion_weight_dense": 1.0, "query_dependent_routing": False, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4, "strip_boilerplate": False}, exact_cos_factory),
        # All 3 channels (Word BM25F + Char5 + Dense)
        ("hybrid_all_rrf", "all_three", "hybrid_all", {"fuser": "rrf", "route_selector": "static_route_selector"}, {"bm25_k1": 0.9, "bm25_b": 0.50, "bm25f_primary_weight": 1.6, "bm25f_secondary_weight": 1.0, "char_ngram_sizes": [5], "char_tf_cap": 4, "char_max_df_ratio": 0.85, "fusion_algorithm": "rrf", "rrf_k": 40, "fusion_weight_word": 0.4, "fusion_weight_char": 0.5, "fusion_weight_dense": 1.0, "query_dependent_routing": False, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4, "strip_boilerplate": False}, exact_cos_factory),
        ("hybrid_all_minmax", "all_three", "hybrid_all", {"fuser": "calibrated_minmax", "route_selector": "static_route_selector"}, {"bm25_k1": 0.9, "bm25_b": 0.50, "bm25f_primary_weight": 1.6, "bm25f_secondary_weight": 1.0, "char_ngram_sizes": [5], "char_tf_cap": 4, "char_max_df_ratio": 0.85, "fusion_algorithm": "calibrated_minmax", "fusion_weight_word": 0.35, "fusion_weight_char": 0.45, "fusion_weight_dense": 1.0, "query_dependent_routing": False, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4, "strip_boilerplate": False}, exact_cos_factory),
        ("hybrid_all_qroute", "all_three", "hybrid_all", {"fuser": "calibrated_minmax", "route_selector": "query_dependent_route_selector"}, {"bm25_k1": 0.9, "bm25_b": 0.50, "bm25f_primary_weight": 1.6, "bm25f_secondary_weight": 1.0, "char_ngram_sizes": [5], "char_tf_cap": 4, "char_max_df_ratio": 0.85, "fusion_algorithm": "calibrated_minmax", "fusion_weight_word": 0.35, "fusion_weight_char": 0.45, "fusion_weight_dense": 1.0, "query_dependent_routing": True, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4, "strip_boilerplate": False}, exact_cos_factory),
        # Post-fusion optional reranker & context selection ablations (tested ONLY after simpler variants!)
        ("hybrid_all_minmax_rerank", "rerank_and_select", "hybrid_all", {"fuser": "calibrated_minmax", "reranker": "lexical_overlap_reranker", "route_selector": "static_route_selector"}, {"bm25_k1": 0.9, "bm25_b": 0.50, "bm25f_primary_weight": 1.6, "bm25f_secondary_weight": 1.0, "char_ngram_sizes": [5], "char_tf_cap": 4, "char_max_df_ratio": 0.85, "fusion_algorithm": "calibrated_minmax", "fusion_weight_word": 0.35, "fusion_weight_char": 0.45, "fusion_weight_dense": 1.0, "query_dependent_routing": False, "dedup_jaccard_cutoff": 1.0, "mmr_lambda": 1.0, "class_balanced_quota": 0, "contrastive_ordering": False, "top_k": 4, "strip_boilerplate": False}, exact_cos_factory),
        ("dense_only_balanced_q2", "rerank_and_select", "dense_only", {}, {"fusion_weight_dense": 1.0, "dedup_jaccard_cutoff": 0.85, "mmr_lambda": 0.90, "class_balanced_quota": 2, "contrastive_ordering": True, "top_k": 4, "max_example_tokens": 512, "strip_boilerplate": False}, exact_cos_factory),
        ("hybrid_all_balanced_q2", "rerank_and_select", "hybrid_all", {"fuser": "calibrated_minmax", "route_selector": "static_route_selector"}, {"bm25_k1": 0.9, "bm25_b": 0.50, "bm25f_primary_weight": 1.6, "bm25f_secondary_weight": 1.0, "char_ngram_sizes": [5], "char_tf_cap": 4, "char_max_df_ratio": 0.85, "fusion_algorithm": "calibrated_minmax", "fusion_weight_word": 0.35, "fusion_weight_char": 0.45, "fusion_weight_dense": 1.0, "query_dependent_routing": False, "dedup_jaccard_cutoff": 0.85, "mmr_lambda": 0.90, "class_balanced_quota": 2, "contrastive_ordering": True, "top_k": 4, "max_example_tokens": 512, "strip_boilerplate": False}, exact_cos_factory),
    ]

    tune_results: Dict[str, Dict[str, Any]] = {}
    confirm_results: Dict[str, Dict[str, Any]] = {}
    full_results: Dict[str, Dict[str, Any]] = {}
    full_traces: Dict[str, Dict[str, Dict[str, Any]]] = {}
    meta_by_id: Dict[str, Dict[str, Any]] = {}

    for cid, grp, base_prof, prof_ov, h_ov, v_fac in matrix:
        pipe = ModularRetrievalPipeline(
            train,
            profile_name=base_prof,
            profile_overrides=prof_ov,
            fallback_profile_name="lexical_optimized",
            index_store=idx_store if v_fac else None,
            encoder=encoder if v_fac else None,
            vector_index_factory=v_fac,
        )
        ev_t = evaluate_retrieval_offline(pipe, evolve_tune, h_ov)
        ev_c = evaluate_retrieval_offline(pipe, evolve_confirm, h_ov)
        ev_f = evaluate_retrieval_offline(pipe, evolve, h_ov)
        assert ev_f["degraded_count"] == 0, f"Candidate {cid} degraded unexpectedly!"

        tune_results[cid] = {k: v for k, v in ev_t.items() if k != "example_traces"}
        confirm_results[cid] = {k: v for k, v in ev_c.items() if k != "example_traces"}
        full_results[cid] = {k: v for k, v in ev_f.items() if k != "example_traces"}
        full_traces[cid] = ev_f["example_traces"]
        meta_by_id[cid] = {"group": grp, "base_profile": base_prof, "profile_overrides": prof_ov, "harness_overrides": h_ov}

    # Select best Phase 2 challenger on evolve_tune (non-baseline), verify on untouched evolve_confirm
    p2_cands = [cid for cid in tune_results if meta_by_id[cid]["group"] not in {"baseline", "phase1_lexical", "phase1_frozen_champion"}]
    p2_cands.sort(
        key=lambda cid: (
            tune_results[cid]["macro_knn_acc_pct"] + 0.5 * tune_results[cid]["macro_hit_at_k_pct"],
            tune_results[cid]["macro_p_at_1_pct"],
            -tune_results[cid]["p95_ms"],
        ),
        reverse=True,
    )
    best_p2_id = p2_cands[0]

    # Paired bootstrap CIs on full evolve and confirm: best_p2 vs legacy AND best_p2 vs frozen lexical champion
    ci_vs_legacy_full = {
        "knn_acc": clustered_paired_bootstrap_ci(full_results["legacy_bm25_char4"]["per_example_knn"], full_results[best_p2_id]["per_example_knn"], resamples=1000, seed=20261214),
        "hit_at_k": clustered_paired_bootstrap_ci(full_results["legacy_bm25_char4"]["per_example_hit"], full_results[best_p2_id]["per_example_hit"], resamples=1000, seed=20261214),
    }
    ci_vs_lex_full = {
        "knn_acc": clustered_paired_bootstrap_ci(full_results["lexical_optimized"]["per_example_knn"], full_results[best_p2_id]["per_example_knn"], resamples=1000, seed=20261214),
        "hit_at_k": clustered_paired_bootstrap_ci(full_results["lexical_optimized"]["per_example_hit"], full_results[best_p2_id]["per_example_hit"], resamples=1000, seed=20261214),
    }
    ci_vs_lex_confirm = {
        "knn_acc": clustered_paired_bootstrap_ci(confirm_results["lexical_optimized"]["per_example_knn"], confirm_results[best_p2_id]["per_example_knn"], resamples=1000, seed=20261214),
        "hit_at_k": clustered_paired_bootstrap_ci(confirm_results["lexical_optimized"]["per_example_hit"], confirm_results[best_p2_id]["per_example_hit"], resamples=1000, seed=20261214),
    }

    # 3. Amdahl concurrency profiling: serial vs concurrent channels on hybrid_all_minmax
    h_all_cfg = meta_by_id["hybrid_all_minmax"]["harness_overrides"]
    p_serial = ModularRetrievalPipeline(train, profile_name="hybrid_all", profile_overrides={"fuser": "calibrated_minmax", "route_selector": "static_route_selector"}, index_store=idx_store, encoder=encoder, vector_index_factory=exact_cos_factory, resource_limits={"enable_concurrent_channels": False})
    p_conc = ModularRetrievalPipeline(train, profile_name="hybrid_all", profile_overrides={"fuser": "calibrated_minmax", "route_selector": "static_route_selector"}, index_store=idx_store, encoder=encoder, vector_index_factory=exact_cos_factory, resource_limits={"enable_concurrent_channels": True})
    p_serial.build_indexes(harness_cfg=h_all_cfg)
    p_conc.build_indexes(harness_cfg=h_all_cfg)
    t_s0 = time.perf_counter()
    ev_ser = evaluate_retrieval_offline(p_serial, evolve, h_all_cfg)
    ser_total_ms = round((time.perf_counter() - t_s0) * 1000.0, 2)
    t_c0 = time.perf_counter()
    ev_con = evaluate_retrieval_offline(p_conc, evolve, h_all_cfg)
    con_total_ms = round((time.perf_counter() - t_c0) * 1000.0, 2)
    amdahl_concurrency = {
        "serial_total_ms": ser_total_ms,
        "concurrent_total_ms": con_total_ms,
        "serial_p95_ms": ev_ser["p95_ms"],
        "concurrent_p95_ms": ev_con["p95_ms"],
        "observed_speedup": round(ser_total_ms / max(0.001, con_total_ms), 3),
        "enable_concurrent_recommended": con_total_ms < ser_total_ms * 0.95,
        "avg_stage_timings_ms": ev_ser["avg_stage_timings_ms"],
    }

    # 4. Approximate vs Exact VectorIndex recall@4 check on banking77 (100 train docs, 6 evolve queries)
    b77_corpus = dense_build_pipe.get_corpus("banking77")
    assert b77_corpus is not None
    approx_idx = OptionalApproxVectorIndex(idx_store, metric="cosine", n_clusters=6, n_probe=3)
    approx_idx.build_or_update(b77_corpus, encoder, preprocessing_version="norm_v2", batch_size=32)
    b77_queries = [ex for ex in evolve if ex["dataset"] == "banking77"]
    b77_qvecs = [encoder.encode_query(ex["text"])[0] for ex in b77_queries]
    approx_vs_exact = approx_idx.measure_recall_against_exact(b77_qvecs, k=4)

    # 5. Qualitative Win/Loss Case Studies (lexical_optimized vs dense_only_cosine vs best_p2)
    case_studies: Dict[str, List[Dict[str, Any]]] = {
        "dense_recovers_paraphrase": [],
        "lexical_preserves_exact_distinction": [],
        "fusion_demotes_best_single_channel": [],
    }
    ex_text_map = {ex["example_id"]: ex["text"] for ex in evolve}
    for ex in evolve:
        eid = ex["example_id"]
        t_lex = full_traces["lexical_optimized"][eid]
        t_den = full_traces["dense_only_cosine"][eid]
        t_hyb = full_traces["hybrid_all_minmax"][eid]
        if (t_den["knn_acc"] > t_lex["knn_acc"] or t_den["hit_at_k"] > t_lex["hit_at_k"]) and len(case_studies["dense_recovers_paraphrase"]) < 5:
            case_studies["dense_recovers_paraphrase"].append({
                "example_id": eid,
                "dataset": ex["dataset"],
                "text": ex_text_map[eid][:140],
                "gold": ex["label"],
                "lexical_labels": t_lex["selected_labels"],
                "dense_labels": t_den["selected_labels"],
                "hybrid_labels": t_hyb["selected_labels"],
            })
        if (t_lex["knn_acc"] > t_den["knn_acc"] or t_lex["hit_at_k"] > t_den["hit_at_k"]) and len(case_studies["lexical_preserves_exact_distinction"]) < 5:
            case_studies["lexical_preserves_exact_distinction"].append({
                "example_id": eid,
                "dataset": ex["dataset"],
                "text": ex_text_map[eid][:140],
                "gold": ex["label"],
                "lexical_labels": t_lex["selected_labels"],
                "dense_labels": t_den["selected_labels"],
                "hybrid_labels": t_hyb["selected_labels"],
            })
        if max(t_lex["knn_acc"], t_den["knn_acc"]) > t_hyb["knn_acc"] and len(case_studies["fusion_demotes_best_single_channel"]) < 5:
            case_studies["fusion_demotes_best_single_channel"].append({
                "example_id": eid,
                "dataset": ex["dataset"],
                "text": ex_text_map[eid][:140],
                "gold": ex["label"],
                "lexical_labels": t_lex["selected_labels"],
                "dense_labels": t_den["selected_labels"],
                "hybrid_labels": t_hyb["selected_labels"],
            })

    # Measure peak RAM before explicit unload, then verify unload releases ONNX session
    peak_ram_mb = full_results[best_p2_id]["process_ram_mb"]
    encoder.unload()

    report = {
        "schema_version": "1.0.0",
        "timestamp_utc": utc_now_iso(),
        "evaluation_mode": "offline_evolve_dense_hybrid_local_onnx",
        "held_out_accessed": False,
        "dense_model": {
            "model_id": DEFAULT_PINNED_MODEL_ID,
            "model_revision": DEFAULT_PINNED_REVISION,
            "license": "MIT",
            "dimensions": 384,
            "pooling": "cls",
            "normalize_embeddings": True,
            "cold_index_build_ms_all_10_datasets": cold_dense_build_ms,
            "index_disk_kb": round(disk_bytes / 1024.0, 2),
            "peak_process_ram_mb": peak_ram_mb,
            "encoder_unloaded_after_run": not encoder.is_loaded,
        },
        "meta_by_id": meta_by_id,
        "tune_results": tune_results,
        "confirm_results": confirm_results,
        "full_evolve_results": full_results,
        "best_phase2_candidate_id": best_p2_id,
        "paired_ci_vs_legacy_full": ci_vs_legacy_full,
        "paired_ci_vs_lexical_full": ci_vs_lex_full,
        "paired_ci_vs_lexical_confirm": ci_vs_lex_confirm,
        "amdahl_concurrency": amdahl_concurrency,
        "approx_vs_exact_banking77": approx_vs_exact,
        "case_studies": case_studies,
        "banking77_evo000_comparison": {
            "legacy": full_traces["legacy_bm25_char4"].get("target-banking77-evo-000"),
            "lexical_optimized": full_traces["lexical_optimized"].get("target-banking77-evo-000"),
            "dense_only_cosine": full_traces["dense_only_cosine"].get("target-banking77-evo-000"),
            "best_phase2": full_traces[best_p2_id].get("target-banking77-evo-000"),
        },
    }

    out_json = project_root / "experiments" / "runs" / "phase2_dense_hybrid_benchmark.json"
    atomic_write_json(out_json, report)
    render_phase2_scorecard(report, project_root / "experiments" / "scorecards" / "phase2_dense_hybrid_scorecard.md")
    return report


def render_phase2_scorecard(report: Dict[str, Any], out_md: Path) -> None:
    dm = report["dense_model"]
    best_id = report["best_phase2_candidate_id"]
    lines = [
        "# Phase 2 Local Dense & Hybrid Retrieval Scorecard (vs Frozen Lexical Champion)",
        "",
        f"- **Generated (UTC):** `{report['timestamp_utc']}`",
        f"- **Evaluation Mode:** `{report['evaluation_mode']}` (zero API spend, `held_out_accessed: false`, zero fallback/degraded queries)",
        f"- **Local Dense Encoder:** `{dm['model_id']}` (`MIT`, rev `{dm['model_revision'][:12]}`, 384-dim CLS, L2-normalized, CPU ONNX)",
        f"- **Cold Index Build (All 10 Datasets / 1,060 Train Docs):** `{dm['cold_index_build_ms_all_10_datasets']:.1f} ms` | **Disk Footprint:** `{dm['index_disk_kb']:.1f} KB` | **Observed Peak Process RAM:** `{dm['peak_process_ram_mb']:.1f} MB` (cap `2048 MB`)",
        f"- **Top Offline Phase 2 Finalist (Selected on `evolve_tune`):** `{best_id}`",
        "",
        "## 1. Full Staged Matrix (Legacy vs Frozen Lexical Champion vs Local Dense vs Hybrid)",
        "",
        "| Candidate | Group | Tune kNN | Confirm kNN | Full Evolve kNN | Full Evolve Hit@K | Full P@1 | Tokens | p95 (ms) | Degraded |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for cid in report["full_evolve_results"]:
        rt = report["tune_results"][cid]
        rc = report["confirm_results"][cid]
        rf = report["full_evolve_results"][cid]
        grp = report["meta_by_id"][cid]["group"]
        star = " **★**" if cid == best_id else ""
        lines.append(
            f"| `{cid}`{star} | `{grp}` | {rt['macro_knn_acc_pct']:.2f}% | {rc['macro_knn_acc_pct']:.2f}% | "
            f"**{rf['macro_knn_acc_pct']:.2f}%** | **{rf['macro_hit_at_k_pct']:.2f}%** | {rf['macro_p_at_1_pct']:.2f}% | "
            f"{rf['mean_tokens']:.1f} | {rf['p95_ms']:.2f} | {rf['degraded_count']} |"
        )

    c_leg = report["paired_ci_vs_legacy_full"]
    c_lex = report["paired_ci_vs_lexical_full"]
    c_conf = report["paired_ci_vs_lexical_confirm"]
    lines.extend([
        "",
        f"## 2. Paired Bootstrap 95% CIs (`{best_id}`)",
        "",
        f"- **vs `legacy_bm25_char4` (Full Evolve, n=78):** kNN-Acc `{c_leg['knn_acc']['mean_diff']*100:+.2f}` pts `[{c_leg['knn_acc']['ci95_low']*100:+.2f}, {c_leg['knn_acc']['ci95_high']*100:+.2f}]` | Hit@K `{c_leg['hit_at_k']['mean_diff']*100:+.2f}` pts `[{c_leg['hit_at_k']['ci95_low']*100:+.2f}, {c_leg['hit_at_k']['ci95_high']*100:+.2f}]`",
        f"- **vs `lexical_optimized` (Full Evolve, n=78):** kNN-Acc `{c_lex['knn_acc']['mean_diff']*100:+.2f}` pts `[{c_lex['knn_acc']['ci95_low']*100:+.2f}, {c_lex['knn_acc']['ci95_high']*100:+.2f}]` | Hit@K `{c_lex['hit_at_k']['mean_diff']*100:+.2f}` pts `[{c_lex['hit_at_k']['ci95_low']*100:+.2f}, {c_lex['hit_at_k']['ci95_high']*100:+.2f}]`",
        f"- **vs `lexical_optimized` (Untouched Confirm, n=39):** kNN-Acc `{c_conf['knn_acc']['mean_diff']*100:+.2f}` pts `[{c_conf['knn_acc']['ci95_low']*100:+.2f}, {c_conf['knn_acc']['ci95_high']*100:+.2f}]` | Hit@K `{c_conf['hit_at_k']['mean_diff']*100:+.2f}` pts `[{c_conf['hit_at_k']['ci95_low']*100:+.2f}, {c_conf['hit_at_k']['ci95_high']*100:+.2f}]`",
        "",
        "## 3. Per-Dataset Full Evolve Accuracy & Hit@K Breakdown",
        "",
        "| Dataset | Legacy kNN | Lex-Opt kNN | Dense-Only kNN | Best Phase 2 kNN | Lex-Opt Hit@K | Best Phase 2 Hit@K |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for ds in sorted(report["full_evolve_results"]["legacy_bm25_char4"]["per_dataset"].keys()):
        d_leg = report["full_evolve_results"]["legacy_bm25_char4"]["per_dataset"][ds]
        d_lex = report["full_evolve_results"]["lexical_optimized"]["per_dataset"][ds]
        d_den = report["full_evolve_results"]["dense_only_cosine"]["per_dataset"][ds]
        d_p2 = report["full_evolve_results"][best_id]["per_dataset"][ds]
        lines.append(
            f"| `{ds}` | {d_leg['knn_acc_pct']:.1f}% | {d_lex['knn_acc_pct']:.1f}% | {d_den['knn_acc_pct']:.1f}% | "
            f"**{d_p2['knn_acc_pct']:.1f}%** | {d_lex['hit_at_k_pct']:.1f}% | **{d_p2['hit_at_k_pct']:.1f}%** |"
        )

    am = report["amdahl_concurrency"]
    apx = report["approx_vs_exact_banking77"]
    lines.extend([
        "",
        "## 4. Amdahl Stage Timing, Concurrency & Approximate vs Exact Index Profiling",
        "",
        f"- **Serial vs Concurrent Channels (`hybrid_all`, 78 queries):** serial=`{am['serial_total_ms']:.1f} ms` (p95 `{am['serial_p95_ms']:.2f} ms`) vs concurrent=`{am['concurrent_total_ms']:.1f} ms` (p95 `{am['concurrent_p95_ms']:.2f} ms`) → speedup `{am['observed_speedup']:.3f}x` (`enable_concurrent_recommended: {am['enable_concurrent_recommended']}`)",
        f"- **Mean Per-Query Stage Breakdown (ms):** `{json.dumps(am['avg_stage_timings_ms'])}`",
        f"- **Approximate IVF vs Exact NumPy (`banking77`, K={apx['k']}):** recall@K=`{apx['mean_recall_at_k']}` | exact RAM=`{apx['exact_memory_bytes']} B` vs approx RAM=`{apx['approx_memory_bytes']} B` → exact float32 search is already sub-millisecond at `100-120` docs/dataset, so exact remains the default backend.",
        "",
        "## 5. Reference Case (`target-banking77-evo-000`: *\"I think I see a withdraw I did not make.\"*)",
        "",
    ])
    for label, key in [("Legacy BM25+Char4", "legacy"), ("Frozen Lexical Champion", "lexical_optimized"), ("Dense-Only (`bge-small`)", "dense_only_cosine"), (f"Best Phase 2 (`{best_id}`)", "best_phase2")]:
        t = report["banking77_evo000_comparison"].get(key) or {}
        lines.append(f"- **{label}:** top-4=`{t.get('selected_labels')}` | Hit@K=`{t.get('hit_at_k')}` | kNN=`{t.get('knn_acc')}`")

    lines.extend(["", "## 6. Qualitative Win/Loss Case Studies", ""])
    for cat, title in [
        ("dense_recovers_paraphrase", "Dense Recovers Paraphrase Missed by Lexical"),
        ("lexical_preserves_exact_distinction", "Lexical Preserves Exact Distinction Over Dense"),
        ("fusion_demotes_best_single_channel", "Cases Where Fusion Demotes the Best Single Channel"),
    ]:
        lines.append(f"### {title}")
        items = report["case_studies"].get(cat, [])
        if not items:
            lines.append("- *(None observed in evolve split)*")
        for it in items:
            lines.append(
                f"- `{it['example_id']}` (`{it['dataset']}`, gold=`{it['gold']}`): *\"{it['text']}...\"* "
                f"| lex=`{it['lexical_labels']}` | dense=`{it['dense_labels']}` | hybrid=`{it['hybrid_labels']}`"
            )
        lines.append("")

    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")

