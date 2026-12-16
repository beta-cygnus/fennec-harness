"""Context selection (adaptive K, abstention, dedup, MMR, class balance, contrastive order)
and strictly scoped, prompt-safe example rendering (zero diagnostic metadata leakage).
"""

from __future__ import annotations

import math
from collections import Counter
from typing import Any, Dict, List, Mapping, Sequence, Set, Tuple

from fennec_harness.retrieval.contracts import (
    FusedCandidate,
    PreparedQuery,
    RenderedExamples,
    ScopedCorpusHandle,
)
from fennec_harness.retrieval.preparation import normalized_word_tokens


def _token_set(text: str) -> Set[str]:
    return set(normalized_word_tokens(text))


def _jaccard(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter == 0:
        return 0.0
    return inter / float(len(a | b))


def estimate_tokens(text: str) -> int:
    """Conservative ~3.5 chars/token estimator so prompt headroom is never understated."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 3.5))


class LegacyContextSelector:
    """Exact replica of original `BM25ExampleRetriever` post-scoring filtering & ordering."""

    name = "legacy_selector"

    def select(
        self,
        query: PreparedQuery,
        candidates: Sequence[FusedCandidate],
        corpus: ScopedCorpusHandle,
        cfg: Mapping[str, Any],
    ) -> Tuple[List[FusedCandidate], bool]:
        top_k = int(cfg.get("top_k", 0))
        if top_k <= 0 or not candidates:
            return [], False

        min_score = float(cfg.get("min_score_threshold", 0.0))
        eligible = [c for c in candidates if c.fused_score >= min_score]
        if not eligible:
            eligible = list(candidates)

        quota = int(cfg.get("class_balanced_quota", 0))
        selected: List[FusedCandidate] = []
        per_class: Counter[str] = Counter()
        for cand in eligible:
            rec = corpus.get_record(cand.stable_id)
            if rec is None:
                continue
            if quota > 0 and per_class[rec.label] >= quota:
                continue
            selected.append(cand)
            per_class[rec.label] += 1
            if len(selected) >= top_k:
                break

        if cfg.get("contrastive_ordering") and len(selected) >= 3:
            buckets: Dict[str, List[FusedCandidate]] = {}
            for item in selected:
                rec = corpus.get_record(item.stable_id)
                lbl = rec.label if rec else ""
                buckets.setdefault(lbl, []).append(item)
            interleaved: List[FusedCandidate] = []
            while any(buckets.values()):
                for lbl in list(buckets.keys()):
                    if buckets[lbl]:
                        interleaved.append(buckets[lbl].pop(0))
            selected = interleaved

        return selected, False


class OptimizedContextSelector:
    """Selection layer with abstention (K=0), adaptive K, near-duplicate suppression, MMR diversity,
    class-balanced train-label quota, contrastive ordering, and token budget enforcement.
    """

    name = "optimized_selector"

    def select(
        self,
        query: PreparedQuery,
        candidates: Sequence[FusedCandidate],
        corpus: ScopedCorpusHandle,
        cfg: Mapping[str, Any],
    ) -> Tuple[List[FusedCandidate], bool]:
        top_k = int(cfg.get("top_k", 4))
        if top_k <= 0:
            return [], True
        if not candidates:
            return [], True

        # 1. Explicit abstention check when top relevance falls strictly below abstain_threshold
        abstain_thresh = float(cfg.get("abstain_threshold", 0.0))
        top_score = candidates[0].fused_score
        if abstain_thresh > 0.0 and top_score < abstain_thresh:
            return [], True

        # 2. Minimum relevance & adaptive K ratio filtering
        min_score = float(cfg.get("min_score_threshold", 0.0))
        adaptive_ratio = float(cfg.get("adaptive_k_min_ratio", 0.0))
        effective_floor = max(min_score, (top_score * adaptive_ratio) if (adaptive_ratio > 0.0 and top_score > 0.0) else 0.0)
        pool = [c for c in candidates if c.fused_score >= effective_floor and corpus.contains(c.stable_id)]
        if not pool:
            if abstain_thresh > 0.0:
                return [], True
            pool = [c for c in candidates if corpus.contains(c.stable_id)][:top_k]

        # Precompute token sets for near-duplicate suppression & MMR diversity
        tok_cache: Dict[str, Set[str]] = {}
        for c in pool:
            rec = corpus.get_record(c.stable_id)
            if rec is not None:
                tok_cache[c.stable_id] = _token_set(rec.text)

        # Normalize pool scores to [0, 1] for MMR trade-off
        s_max = max(c.fused_score for c in pool)
        s_min = min(c.fused_score for c in pool)
        span = s_max - s_min

        def _norm_rel(c: FusedCandidate) -> float:
            if span <= 1e-12:
                return 1.0
            return (c.fused_score - s_min) / span

        dedup_cutoff = float(cfg.get("dedup_jaccard_cutoff", 0.85))
        mmr_lambda = float(cfg.get("mmr_lambda", 1.0))
        quota = int(cfg.get("class_balanced_quota", 0))

        selected: List[FusedCandidate] = []
        remaining = list(pool)
        per_class: Counter[str] = Counter()

        while remaining and len(selected) < top_k:
            best_idx: int = -1
            best_val = -1e18
            for idx, cand in enumerate(remaining):
                rec = corpus.get_record(cand.stable_id)
                if rec is None:
                    continue
                if quota > 0 and per_class[rec.label] >= quota:
                    continue
                cand_toks = tok_cache.get(cand.stable_id, set())
                max_sim = 0.0
                if selected:
                    for prev in selected:
                        sim = _jaccard(cand_toks, tok_cache.get(prev.stable_id, set()))
                        if sim > max_sim:
                            max_sim = sim
                    if dedup_cutoff < 1.0 and max_sim >= dedup_cutoff:
                        continue

                rel = _norm_rel(cand)
                mmr_score = mmr_lambda * rel - (1.0 - mmr_lambda) * max_sim
                # Deterministic tie-break: higher fused_score, then lexicographically smaller stable_id
                if mmr_score > best_val + 1e-12:
                    best_val = mmr_score
                    best_idx = idx
                elif abs(mmr_score - best_val) <= 1e-12 and best_idx >= 0:
                    prev_best = remaining[best_idx]
                    if (cand.fused_score, prev_best.stable_id) > (prev_best.fused_score, cand.stable_id):
                        best_idx = idx
            if best_idx < 0:
                break
            chosen = remaining.pop(best_idx)
            rec = corpus.get_record(chosen.stable_id)
            assert rec is not None
            selected.append(chosen)
            per_class[rec.label] += 1

        # Ordering options (score_desc | score_asc | contrastive_interleaved)
        order_mode = str(cfg.get("example_order", "score_desc"))
        if cfg.get("contrastive_ordering") and order_mode == "score_desc":
            order_mode = "contrastive_interleaved"

        if order_mode == "score_asc":
            selected = list(reversed(selected))
        elif order_mode == "contrastive_interleaved" and len(selected) >= 3:
            buckets: Dict[str, List[FusedCandidate]] = {}
            for item in selected:
                rec = corpus.get_record(item.stable_id)
                lbl = rec.label if rec else ""
                buckets.setdefault(lbl, []).append(item)
            interleaved: List[FusedCandidate] = []
            while any(buckets.values()):
                for lbl in list(buckets.keys()):
                    if buckets[lbl]:
                        interleaved.append(buckets[lbl].pop(0))
            selected = interleaved

        return selected, len(selected) == 0


class PromptSafeExampleRenderer:
    """Resolves ONLY authorized train_memory text and label via `ScopedCorpusHandle`.

    NEVER writes retrieval scores, ranks, channel names, or diagnostic metadata into prompts.
    Enforces strict example token budgets so rubric, schema, and answer headroom are always preserved.
    """

    name = "prompt_safe_example_renderer"

    def render(
        self,
        selected: Sequence[FusedCandidate],
        corpus: ScopedCorpusHandle,
        cfg: Mapping[str, Any],
        abstained: bool = False,
    ) -> RenderedExamples:
        if abstained or not selected:
            return RenderedExamples(
                selected_ids=(),
                selected_labels=(),
                prompt_block="",
                estimated_tokens=0,
                truncated_count=0,
                abstained=True,
            )

        legacy_exact = bool(cfg.get("_legacy_exact_rendering", False))
        per_ex_chars = int(cfg.get("per_example_max_chars", 280))
        max_example_tokens = int(cfg.get("max_example_tokens", 10_000 if legacy_exact else 512))

        header = "\nReference labeled examples (from training memory):"
        lines: List[str] = [header]
        used_tokens = estimate_tokens(header)
        ids: List[str] = []
        labels: List[str] = []
        truncated = 0

        for cand in selected:
            rec = corpus.get_record(cand.stable_id)
            if rec is None:
                continue
            snippet = rec.text.replace("\n", " ")[:per_ex_chars]
            idx_num = len(ids) + 1
            entry_line = f"{idx_num}. Text: {snippet}\n   Label: {rec.label}"
            entry_toks = estimate_tokens(entry_line)
            if not legacy_exact and (used_tokens + entry_toks > max_example_tokens):
                # Try fitting a cleanly trimmed snippet only if meaningful headroom (>= 32 tokens) remains
                rem_tokens = max_example_tokens - used_tokens
                if len(ids) == 0 and rem_tokens >= 20:
                    allow_chars = max(40, int((rem_tokens - 10) * 3.0))
                    snippet = rec.text.replace("\n", " ")[:allow_chars]
                    entry_line = f"{idx_num}. Text: {snippet}\n   Label: {rec.label}"
                    entry_toks = estimate_tokens(entry_line)
                    if used_tokens + entry_toks <= max_example_tokens:
                        lines.append(entry_line)
                        used_tokens += entry_toks
                        ids.append(rec.stable_id)
                        labels.append(rec.label)
                        truncated += 1
                else:
                    truncated += 1
                break

            lines.append(entry_line)
            used_tokens += entry_toks
            ids.append(rec.stable_id)
            labels.append(rec.label)

        if not ids:
            return RenderedExamples(
                selected_ids=(),
                selected_labels=(),
                prompt_block="",
                estimated_tokens=0,
                truncated_count=truncated,
                abstained=True,
            )

        return RenderedExamples(
            selected_ids=tuple(ids),
            selected_labels=tuple(labels),
            prompt_block="\n".join(lines),
            estimated_tokens=used_tokens,
            truncated_count=truncated,
            abstained=False,
        )
