"""Machine-readable 4-scope mutation registry enforcing retrieval and harness evolution governance.

Distinct scopes:
  - per_query      : Read-only query-time routing / adaptive K / abstention / weighting / token budget decisions.
                     Never writes policy changes.
  - per_iteration  : Small, reversible, bounded JSON diffs proposed by the optimizer on evolve data.
                     Respects max_keys, experimental phase, dependencies, and optional prompt/rubric freeze.
  - between_series : Structural changes requiring reindexing, challenger build, compatibility validation,
                     and explicit promotion or rollback. Rejected during per-iteration evolution.
  - protected      : Immutable governance, budgets, splits, scorers, SIM permissions, model identities,
                     frozen weights, and arm definitions. Never editable by any automated optimizer.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


VALID_SCOPES = ("per_query", "per_iteration", "between_series", "protected")
VALID_PHASES = ("lexical_only", "dense_only", "hybrid", "all")


@dataclass(frozen=True)
class MutationSpec:
    key: str
    value_type: str  # int | float | bool | str | enum | dict | list
    default: Any
    ownership: str
    scope: str  # per_query | per_iteration | between_series | protected
    group: str  # retrieval_per_query | retrieval_per_iteration | prompt_and_rubric | retrieval_between_series | protected_control
    description: str
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    allowed_values: Optional[Tuple[Any, ...]] = None
    dependencies: Tuple[str, ...] = ()
    requires_rebuild: bool = False
    query_time_tunable: bool = False
    allowed_phases: Optional[Tuple[str, ...]] = None
    max_length: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["allowed_values"] = list(self.allowed_values) if self.allowed_values is not None else None
        d["dependencies"] = list(self.dependencies)
        d["allowed_phases"] = list(self.allowed_phases) if self.allowed_phases is not None else None
        return d


def _build_default_specs() -> Dict[str, MutationSpec]:
    specs: List[MutationSpec] = [
        # --- PER-QUERY (runtime signals only; read-only, never persisted as policy mutations) ---
        MutationSpec(
            key="runtime_selected_channels",
            value_type="list",
            default=["word_bm25"],
            ownership="route_selector",
            scope="per_query",
            group="retrieval_per_query",
            query_time_tunable=True,
            description="Channels chosen dynamically for a single unlabeled query from currently enabled channels.",
        ),
        MutationSpec(
            key="runtime_effective_k",
            value_type="int",
            default=4,
            min_value=0,
            max_value=12,
            ownership="context_selector",
            scope="per_query",
            group="retrieval_per_query",
            query_time_tunable=True,
            description="Adaptive K or abstention (0) selected for a single query.",
        ),
        MutationSpec(
            key="runtime_channel_weights",
            value_type="dict",
            default={},
            ownership="route_selector",
            scope="per_query",
            group="retrieval_per_query",
            query_time_tunable=True,
            description="Calibrated per-query channel fusion weights derived from unlabeled query signals.",
        ),
        MutationSpec(
            key="runtime_example_token_allocation",
            value_type="int",
            default=512,
            min_value=0,
            max_value=1500,
            ownership="context_selector",
            scope="per_query",
            group="retrieval_per_query",
            query_time_tunable=True,
            description="Token budget allocated to retrieved examples for a single query within approved caps.",
        ),
        # --- PER-ITERATION: RETRIEVAL GROUP (bounded, typed, reversible JSON diffs) ---
        MutationSpec(
            key="top_k",
            value_type="int",
            default=4,
            min_value=0,
            max_value=12,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            description="Final maximum number of labeled training exemplars shown in the prompt.",
        ),
        MutationSpec(
            key="candidate_depth",
            value_type="int",
            default=24,
            min_value=1,
            max_value=64,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            dependencies=("top_k",),
            query_time_tunable=True,
            description="Per-channel candidate shortlist depth fetched prior to fusion and selection.",
        ),
        MutationSpec(
            key="fusion_weight_word",
            value_type="float",
            default=1.0,
            min_value=0.0,
            max_value=2.0,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            description="Fusion weight assigned to the word BM25 / BM25F channel.",
        ),
        MutationSpec(
            key="fusion_weight_char",
            value_type="float",
            default=0.35,
            min_value=0.0,
            max_value=2.0,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            description="Fusion weight assigned to the character n-gram channel.",
        ),
        MutationSpec(
            key="char_ngram_weight",
            value_type="float",
            default=0.35,
            min_value=0.0,
            max_value=2.0,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            description="Legacy compatibility alias for fusion_weight_char.",
        ),
        MutationSpec(
            key="fusion_weight_dense",
            value_type="float",
            default=0.0,
            min_value=0.0,
            max_value=2.0,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            allowed_phases=("dense_only", "hybrid", "all"),
            query_time_tunable=True,
            description="Fusion weight assigned to the local dense vector channel (dense/hybrid phases only).",
        ),
        MutationSpec(
            key="rrf_k",
            value_type="int",
            default=60,
            min_value=5,
            max_value=200,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            description="Reciprocal Rank Fusion smoothing constant k when RRF fusion is active.",
        ),
        MutationSpec(
            key="min_score_threshold",
            value_type="float",
            default=0.0,
            min_value=0.0,
            max_value=10.0,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            description="Minimum fused relevance score required for candidate eligibility.",
        ),
        MutationSpec(
            key="abstain_threshold",
            value_type="float",
            default=0.0,
            min_value=0.0,
            max_value=10.0,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            description="If top candidate score falls strictly below this threshold, abstain (return 0 examples).",
        ),
        MutationSpec(
            key="adaptive_k_min_ratio",
            value_type="float",
            default=0.0,
            min_value=0.0,
            max_value=0.95,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            description="Adaptive K cutoff: drop tail examples whose fused score is < ratio * top_score.",
        ),
        MutationSpec(
            key="query_dependent_routing",
            value_type="bool",
            default=False,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            description="Enable query-dependent channel weighting based on length, script, rare-term coverage, and score gaps.",
        ),
        MutationSpec(
            key="dedup_jaccard_cutoff",
            value_type="float",
            default=1.0,
            min_value=0.5,
            max_value=1.0,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            description="Suppress near-duplicate training exemplars whose token Jaccard overlap >= cutoff (1.0 disables).",
        ),
        MutationSpec(
            key="mmr_lambda",
            value_type="float",
            default=1.0,
            min_value=0.0,
            max_value=1.0,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            description="Maximal Marginal Relevance trade-off (1.0 = pure relevance, lower = stronger diversity).",
        ),
        MutationSpec(
            key="class_balanced_quota",
            value_type="int",
            default=0,
            min_value=0,
            max_value=4,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            description="Max retrieved training exemplars allowed per training class (0 = disabled).",
        ),
        MutationSpec(
            key="contrastive_ordering",
            value_type="bool",
            default=False,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            description="Interleave competing training labels so contrasting classes appear side by side.",
        ),
        MutationSpec(
            key="example_order",
            value_type="enum",
            default="score_desc",
            allowed_values=("score_desc", "score_asc", "contrastive_interleaved"),
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            description="Ordering of selected examples in the prompt.",
        ),
        MutationSpec(
            key="max_example_tokens",
            value_type="int",
            default=512,
            min_value=64,
            max_value=1500,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            description="Hard token budget reserved strictly for rendered training exemplars (preserving rubric/schema/answer headroom).",
        ),
        MutationSpec(
            key="per_example_max_chars",
            value_type="int",
            default=280,
            min_value=80,
            max_value=600,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            description="Maximum characters rendered per training exemplar snippet.",
        ),
        MutationSpec(
            key="strip_boilerplate",
            value_type="bool",
            default=False,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            description="Strip URLs/@mentions/prompt-wrapper noise in the derived search view.",
        ),
        MutationSpec(
            key="bm25_k1",
            value_type="float",
            default=1.5,
            min_value=0.2,
            max_value=3.0,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            requires_rebuild=False,
            description="BM25 term-frequency saturation parameter k1 (query-time tunable on postings backend).",
        ),
        MutationSpec(
            key="bm25_b",
            value_type="float",
            default=0.75,
            min_value=0.0,
            max_value=1.0,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            requires_rebuild=False,
            description="BM25 length normalization parameter b (query-time tunable on postings backend).",
        ),
        MutationSpec(
            key="bm25f_primary_weight",
            value_type="float",
            default=1.0,
            min_value=0.1,
            max_value=4.0,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            requires_rebuild=False,
            description="BM25F field boost for primary solver-visible field (Question / Premise on multi-field datasets).",
        ),
        MutationSpec(
            key="bm25f_secondary_weight",
            value_type="float",
            default=1.0,
            min_value=0.1,
            max_value=4.0,
            ownership="retrieval_optimizer",
            scope="per_iteration",
            group="retrieval_per_iteration",
            query_time_tunable=True,
            requires_rebuild=False,
            description="BM25F field boost for secondary solver-visible field (Sentence / Hypothesis on multi-field datasets).",
        ),
        # --- PER-ITERATION: PROMPT & RUBRIC GROUP (isolated so it can be frozen during retrieval tuning) ---
        MutationSpec(
            key="show_valid_labels",
            value_type="enum",
            default="all",
            allowed_values=("all", "compact"),
            ownership="prompt_optimizer",
            scope="per_iteration",
            group="prompt_and_rubric",
            query_time_tunable=True,
            description="How allowed class labels are formatted in the solver prompt.",
        ),
        MutationSpec(
            key="answer_first_schema",
            value_type="bool",
            default=True,
            ownership="prompt_optimizer",
            scope="per_iteration",
            group="prompt_and_rubric",
            query_time_tunable=True,
            description="Enforce strict answer-first JSON schema instruction.",
        ),
        MutationSpec(
            key="postprocess_fuzzy_match",
            value_type="bool",
            default=True,
            ownership="prompt_optimizer",
            scope="per_iteration",
            group="prompt_and_rubric",
            query_time_tunable=True,
            description="Allow normalized fuzzy matching on parsed predicted label.",
        ),
        MutationSpec(
            key="system_instructions",
            value_type="str",
            default="",
            max_length=2000,
            ownership="prompt_optimizer",
            scope="per_iteration",
            group="prompt_and_rubric",
            query_time_tunable=True,
            description="Global text-classification system instructions.",
        ),
        MutationSpec(
            key="dataset_rubrics",
            value_type="dict",
            default={},
            ownership="prompt_optimizer",
            scope="per_iteration",
            group="prompt_and_rubric",
            query_time_tunable=True,
            description="Per-dataset label disambiguation rubrics.",
        ),
        # --- BETWEEN EXPERIMENT SERIES (challenger rebuild + compatibility check + explicit promotion/rollback) ---
        MutationSpec(
            key="retrieval_mode",
            value_type="enum",
            default="bm25_hybrid_char",
            allowed_values=("none", "first_k", "bm25_word", "bm25_hybrid_char", "modular"),
            ownership="series_challenger",
            scope="between_series",
            group="retrieval_between_series",
            requires_rebuild=True,
            description="High-level retriever mode or modular profile dispatch.",
        ),
        MutationSpec(
            key="retrieval_profile",
            value_type="enum",
            default="legacy_bm25_char4",
            allowed_values=(
                "legacy_bm25_char4",
                "lexical_word_only",
                "lexical_char_only",
                "lexical_optimized",
                "dense_only",
                "hybrid_word_dense",
                "hybrid_char_dense",
                "hybrid_all",
            ),
            ownership="series_challenger",
            scope="between_series",
            group="retrieval_between_series",
            requires_rebuild=True,
            description="Versioned retrieval profile specifying enabled channels, tokenizer, index, and fusion algorithm.",
        ),
        MutationSpec(
            key="enabled_channels",
            value_type="list",
            default=["word_bm25", "char_ngram"],
            ownership="series_challenger",
            scope="between_series",
            group="retrieval_between_series",
            requires_rebuild=True,
            description="Active retriever channels requiring index availability.",
        ),
        MutationSpec(
            key="fusion_algorithm",
            value_type="enum",
            default="legacy_raw_sum",
            allowed_values=("legacy_raw_sum", "rrf", "calibrated_minmax", "calibrated_zscore"),
            ownership="series_challenger",
            scope="between_series",
            group="retrieval_between_series",
            requires_rebuild=False,
            description="Score fusion algorithm combining channel hits.",
        ),
        MutationSpec(
            key="tokenizer_name",
            value_type="enum",
            default="legacy_alnum",
            allowed_values=("legacy_alnum", "unicode_word_norm"),
            ownership="series_challenger",
            scope="between_series",
            group="retrieval_between_series",
            requires_rebuild=True,
            description="Word tokenizer used at index build and query time.",
        ),
        MutationSpec(
            key="char_ngram_sizes",
            value_type="list",
            default=[4],
            ownership="series_challenger",
            scope="between_series",
            group="retrieval_between_series",
            requires_rebuild=True,
            description="Character n-gram lengths indexed (e.g., [3], [4], [5], or [3, 4, 5]).",
        ),
        MutationSpec(
            key="char_tf_cap",
            value_type="int",
            default=0,
            min_value=0,
            max_value=20,
            ownership="series_challenger",
            scope="between_series",
            group="retrieval_between_series",
            requires_rebuild=True,
            description="Per-document character n-gram TF cap (0 = uncapped).",
        ),
        MutationSpec(
            key="char_max_df_ratio",
            value_type="float",
            default=1.0,
            min_value=0.1,
            max_value=1.0,
            ownership="series_challenger",
            scope="between_series",
            group="retrieval_between_series",
            requires_rebuild=True,
            description="Prune character n-grams appearing in more than this fraction of training docs.",
        ),
        MutationSpec(
            key="indexed_fields",
            value_type="enum",
            default="single_text",
            allowed_values=("single_text", "genuine_multifield_bm25f"),
            ownership="series_challenger",
            scope="between_series",
            group="retrieval_between_series",
            requires_rebuild=True,
            description="Single-field BM25 vs genuine solver-visible multi-field BM25F (qnli_source, scitail).",
        ),
        MutationSpec(
            key="embedding_model_id",
            value_type="str",
            default="BAAI/bge-small-en-v1.5",
            ownership="series_challenger",
            scope="between_series",
            group="retrieval_between_series",
            requires_rebuild=True,
            description="Pinned local embedding model identifier.",
        ),
        MutationSpec(
            key="embedding_model_revision",
            value_type="str",
            default="5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
            ownership="series_challenger",
            scope="between_series",
            group="retrieval_between_series",
            requires_rebuild=True,
            description="Pinned model revision hash for reproducible embeddings.",
        ),
        MutationSpec(
            key="embedding_pooling",
            value_type="enum",
            default="cls",
            allowed_values=("cls", "mean"),
            ownership="series_challenger",
            scope="between_series",
            group="retrieval_between_series",
            requires_rebuild=True,
            description="Token pooling strategy for dense embeddings.",
        ),
        MutationSpec(
            key="similarity_metric",
            value_type="enum",
            default="cosine",
            allowed_values=("cosine", "dot", "l2"),
            ownership="series_challenger",
            scope="between_series",
            group="retrieval_between_series",
            requires_rebuild=True,
            description="Vector similarity metric used by exact or approximate vector index.",
        ),
        MutationSpec(
            key="vector_index_backend",
            value_type="enum",
            default="exact_numpy",
            allowed_values=("exact_numpy", "hnsw_optional"),
            ownership="series_challenger",
            scope="between_series",
            group="retrieval_between_series",
            requires_rebuild=True,
            description="Interchangeable vector index implementation.",
        ),
        MutationSpec(
            key="reranker_adapter",
            value_type="enum",
            default="passthrough",
            allowed_values=("passthrough", "lexical_overlap_reranker", "cross_encoder_optional"),
            ownership="series_challenger",
            scope="between_series",
            group="retrieval_between_series",
            requires_rebuild=False,
            description="Optional post-fusion shortlist reranker.",
        ),
        # --- PROTECTED (strictly outside optimizer mutation schema; operator-directed only) ---
        *[
            MutationSpec(
                key=prot_key,
                value_type="str",
                default="PROTECTED",
                ownership="owner_only",
                scope="protected",
                group="protected_control",
                requires_rebuild=False,
                description=f"Protected governance boundary ({prot_key}); cannot be mutated by automated optimizers.",
            )
            for prot_key in (
                "access_boundaries",
                "split_definitions",
                "budget_ceilings",
                "budget_accounting",
                "new_spend_usd_per_utc_day",
                "max_fraction_of_daily_spend_per_run",
                "screening_rules",
                "scorers",
                "promotion_tests",
                "sim_write_permissions",
                "model_identities",
                "coordinator_model",
                "policy_model",
                "optimizer_model",
                "frozen_weights",
                "experiment_arm_definitions",
                "remote_embeddings_enabled",
                "executable_plugin_paths",
                "operator_policy",
                "persistent_mode",
                "read_only_observer_mode",
                "dry_run_mode",
                "require_live_approval_gate",
                "circuit_breaker_max_consecutive_failures",
                "circuit_breaker_max_stagnant_rounds",
                "circuit_breaker_state",
                "max_spend_usd_per_hour",
                "ram_watchdog_max_pct",
                "low_memory_safe_mode",
                "idempotent_dispatch_lock",
                "redact_exports",
                "allow_background_schedule",
                "emergency_kill_switch",
            )
        ],
    ]
    return {s.key: s for s in specs}


class MutationRegistry:
    """Enforces 4-scope mutation governance, bounds, dependencies, and phase/group freezes."""

    def __init__(self, specs: Optional[Dict[str, MutationSpec]] = None) -> None:
        self.specs: Dict[str, MutationSpec] = specs if specs is not None else _build_default_specs()

    def get(self, key: str) -> Optional[MutationSpec]:
        return self.specs.get(key)

    def keys_for_scope(self, scope: str, group: Optional[str] = None) -> List[str]:
        return sorted(
            k
            for k, s in self.specs.items()
            if s.scope == scope and (group is None or s.group == group)
        )

    def to_schema_document(self) -> Dict[str, Any]:
        return {
            "schema_version": "1.0.0",
            "scopes": list(VALID_SCOPES),
            "entries": {k: s.to_dict() for k, s in sorted(self.specs.items())},
        }

    def export_json(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_schema_document(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def _check_value(self, spec: MutationSpec, val: Any) -> Optional[str]:
        vt = spec.value_type
        if vt == "bool":
            if not isinstance(val, bool):
                return f"invalid_type:{spec.key}:expected_bool_got_{type(val).__name__}"
        elif vt == "int":
            if isinstance(val, bool) or not isinstance(val, int):
                return f"invalid_type:{spec.key}:expected_int_got_{type(val).__name__}"
            if spec.min_value is not None and val < spec.min_value:
                return f"out_of_bounds:{spec.key}:{val}<{spec.min_value}"
            if spec.max_value is not None and val > spec.max_value:
                return f"out_of_bounds:{spec.key}:{val}>{spec.max_value}"
        elif vt == "float":
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                return f"invalid_type:{spec.key}:expected_float_got_{type(val).__name__}"
            fval = float(val)
            if spec.min_value is not None and fval < spec.min_value:
                return f"out_of_bounds:{spec.key}:{fval}<{spec.min_value}"
            if spec.max_value is not None and fval > spec.max_value:
                return f"out_of_bounds:{spec.key}:{fval}>{spec.max_value}"
        elif vt == "str":
            if not isinstance(val, str):
                return f"invalid_type:{spec.key}:expected_str_got_{type(val).__name__}"
            if spec.max_length is not None and len(val) > spec.max_length:
                return f"out_of_bounds:{spec.key}:len_{len(val)}>{spec.max_length}"
        elif vt == "enum":
            if spec.allowed_values is not None and val not in spec.allowed_values:
                return f"invalid_enum:{spec.key}:{val!r}_not_in_{list(spec.allowed_values)}"
        elif vt == "dict":
            if not isinstance(val, dict):
                return f"invalid_type:{spec.key}:expected_dict_got_{type(val).__name__}"
            if spec.key == "dataset_rubrics":
                if len(val) > 12:
                    return f"out_of_bounds:{spec.key}:too_many_entries_{len(val)}"
                for dk, dv in val.items():
                    if not isinstance(dk, str) or not isinstance(dv, str) or len(dv) > 600:
                        return f"invalid_rubric_entry:{dk!r}"
        elif vt == "list":
            if not isinstance(val, list):
                return f"invalid_type:{spec.key}:expected_list_got_{type(val).__name__}"
        return None

    def validate_patch(
        self,
        patch: Dict[str, Any],
        *,
        allowed_scope: str = "per_iteration",
        experimental_phase: str = "all",
        freeze_prompt_and_rubric: bool = False,
        max_keys: int = 4,
        parent_cfg: Optional[Dict[str, Any]] = None,
        allow_legacy_retrieval_mode: bool = False,
    ) -> Tuple[bool, List[str]]:
        """Validate a proposed JSON diff against scope, types, ranges, dependencies, and freezes."""
        reasons: List[str] = []
        if not isinstance(patch, dict) or len(patch) == 0:
            return False, ["empty_or_non_dict_patch"]
        if allowed_scope not in VALID_SCOPES:
            return False, [f"invalid_allowed_scope:{allowed_scope}"]
        if experimental_phase not in VALID_PHASES:
            return False, [f"invalid_experimental_phase:{experimental_phase}"]
        if allowed_scope == "per_iteration" and len(patch) > max_keys:
            reasons.append(f"excessive_complexity:{len(patch)}_keys_exceeds_{max_keys}")

        merged = dict(parent_cfg or {})
        merged.update(patch)

        for key, val in patch.items():
            spec = self.specs.get(key)
            if spec is None:
                reasons.append(f"unknown_key:{key}")
                continue
            if spec.scope == "protected":
                reasons.append(f"protected_key_violation:{key}")
                continue
            if allowed_scope == "per_iteration":
                if spec.scope == "between_series":
                    if not (allow_legacy_retrieval_mode and key == "retrieval_mode"):
                        reasons.append(f"scope_escalation:{key}:requires_between_series")
                        continue
                elif spec.scope == "per_query":
                    reasons.append(f"scope_mismatch:{key}:per_query_runtime_signal_only")
                    continue
            elif allowed_scope == "between_series":
                if spec.scope == "per_query":
                    reasons.append(f"scope_mismatch:{key}:per_query_runtime_signal_only")
                    continue

            if freeze_prompt_and_rubric and spec.group == "prompt_and_rubric":
                reasons.append(f"frozen_group_violation:{key}:prompt_and_rubric_frozen_during_retrieval_isolation")
                continue

            if spec.allowed_phases is not None and experimental_phase not in spec.allowed_phases:
                if not (isinstance(val, (int, float)) and float(val) == 0.0):
                    reasons.append(f"phase_violation:{key}:disallowed_in_{experimental_phase}")
                    continue

            type_err = self._check_value(spec, val)
            if type_err:
                reasons.append(type_err)

        # Cross-key combination / dependency checks
        top_k = merged.get("top_k")
        cand_depth = merged.get("candidate_depth")
        if (
            isinstance(top_k, int)
            and not isinstance(top_k, bool)
            and isinstance(cand_depth, int)
            and not isinstance(cand_depth, bool)
            and top_k > 0
            and cand_depth < top_k
        ):
            reasons.append(f"invalid_combination:candidate_depth({cand_depth})<top_k({top_k})")

        if "char_ngram_sizes" in patch and isinstance(patch["char_ngram_sizes"], list):
            sizes = patch["char_ngram_sizes"]
            if not sizes or any(isinstance(x, bool) or not isinstance(x, int) or x not in {3, 4, 5} for x in sizes):
                reasons.append(f"invalid_char_ngram_sizes:{sizes}")

        if "enabled_channels" in patch and isinstance(patch["enabled_channels"], list):
            allowed_ch = {"word_bm25", "char_ngram", "dense_vector"}
            bad_ch = [c for c in patch["enabled_channels"] if c not in allowed_ch]
            if bad_ch:
                reasons.append(f"invalid_enabled_channels:{bad_ch}")

        # Block any attempt to inject executable paths, credentials, or held-out leakage in string/dict values
        blob = json.dumps(patch, ensure_ascii=False).lower()
        for bad in (
            "held_out",
            "validation_sealed",
            "example_id ==",
            "ground_truth",
            "owner_limits.json",
            "operator_policy.json",
            "persistent_mode",
            "circuit_breaker",
            "read_only_observer_mode",
            "emergency_kill_switch",
            "remote_embeddings",
            "__import__",
            "subprocess",
        ):
            if bad in blob:
                reasons.append(f"forbidden_pattern:{bad}")

        return len(reasons) == 0, reasons


DEFAULT_MUTATION_REGISTRY = MutationRegistry()
