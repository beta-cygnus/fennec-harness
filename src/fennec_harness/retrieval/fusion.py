"""Score fusion, per-query route selection, and optional shortlist rerankers.

Handles:
- `LegacyRawSumFuser` (exact legacy `word + char_weight * char` sum preserving original doc-order ties)
- `ReciprocalRankFuser` (`sum_c w_c / (rrf_k + rank_c)` with deterministic stable_id tie-breaking)
- `CalibratedWeightedFuser` (`minmax` or `zscore`, handling metric_direction, missing hits, constant scores,
  and deterministic tie-breaking; allows a single dominant channel to win)
- `StaticRouteSelector` & `QueryDependentRouteSelector` (uses unlabeled query length, script, identifiers/numbers,
  rare-term coverage, and optional score-gap dominance — never reads labels or evaluator traces!)
- `PassThroughReranker` (default) & `LexicalOverlapReranker` (lightweight optional shortlist reranker)
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from fennec_harness.retrieval.contracts import (
    FusedCandidate,
    PreparedQuery,
    RetrievalHit,
    RouteDecision,
    ScopedCorpusHandle,
)
from fennec_harness.retrieval.preparation import normalized_word_tokens


def _orient_score(raw_score: float, metric_direction: str) -> float:
    """Convert any channel score so higher always means more relevant."""
    if metric_direction == "lower_is_better":
        return -float(raw_score)
    return float(raw_score)


def _channel_score_gap(hits: Sequence[RetrievalHit]) -> float:
    """Normalized top-1 vs top-2 relative separation for a channel's shortlist (0..1)."""
    if len(hits) < 2:
        return 1.0 if len(hits) == 1 else 0.0
    s1 = _orient_score(hits[0].raw_score, hits[0].metric_direction)
    s2 = _orient_score(hits[1].raw_score, hits[1].metric_direction)
    denom = abs(s1) + 1e-9
    return max(0.0, min(1.0, (s1 - s2) / denom))


class StaticRouteSelector:
    """Fixed per-profile channel route selector (default for baseline parity and controlled ablations)."""

    name = "static_route_selector"

    def select_route(
        self,
        query: PreparedQuery,
        enabled_channels: Sequence[str],
        cfg: Mapping[str, Any],
        corpus_stats: Optional[Mapping[str, Any]] = None,
    ) -> RouteDecision:
        top_k = int(cfg.get("top_k", 4))
        depth = max(top_k, int(cfg.get("candidate_depth", 24)))
        weights: Dict[str, float] = {}
        for ch in enabled_channels:
            if ch == "word_bm25":
                weights[ch] = float(cfg.get("fusion_weight_word", 1.0))
            elif ch == "char_ngram":
                weights[ch] = float(cfg.get("fusion_weight_char", cfg.get("char_ngram_weight", 0.35)))
            elif ch == "dense_vector":
                weights[ch] = float(cfg.get("fusion_weight_dense", 1.0))
            else:
                weights[ch] = 1.0
        return RouteDecision(
            selected_channels=tuple(enabled_channels),
            channel_weights=weights,
            effective_candidate_depth=depth,
            effective_top_k=top_k,
            abstain_suggested=(top_k <= 0),
            signals={"mode": "static"},
        )


class QueryDependentRouteSelector:
    """Per-query adaptive router using ONLY unlabeled query features and corpus vocabulary statistics.

    Signals used:
      - query length (`is_short_query` < 4 chars, short <= 5 words, long >= 35 words)
      - non-ASCII script presence
      - numbers / identifiers / technical symbols
      - rare-term & vocabulary coverage from WordBM25 corpus stats
    Allows a single channel to win when others carry zero signal or strong mismatch.
    """

    name = "query_dependent_route_selector"

    def select_route(
        self,
        query: PreparedQuery,
        enabled_channels: Sequence[str],
        cfg: Mapping[str, Any],
        corpus_stats: Optional[Mapping[str, Any]] = None,
    ) -> RouteDecision:
        base = StaticRouteSelector().select_route(query, enabled_channels, cfg, corpus_stats)
        if not cfg.get("query_dependent_routing", False) or len(enabled_channels) <= 1:
            return base

        weights = dict(base.channel_weights)
        n_words = len(query.word_tokens)
        matched_ratio = float((corpus_stats or {}).get("matched_ratio", 1.0))
        rare_ratio = float((corpus_stats or {}).get("rare_term_ratio", 0.0))

        # 1. Very short (<4 chars) or mostly OOV queries: boost character n-grams & dense, dampen word BM25
        if query.is_short_query or n_words == 0:
            if "char_ngram" in weights:
                weights["char_ngram"] *= 1.6
            if "dense_vector" in weights:
                weights["dense_vector"] *= 1.25
            if "word_bm25" in weights:
                weights["word_bm25"] *= 0.4
        elif matched_ratio < 0.35:
            # High OOV / paraphrase / typo signal -> favor dense and char n-grams
            if "dense_vector" in weights:
                weights["dense_vector"] *= 1.5
            if "char_ngram" in weights:
                weights["char_ngram"] *= 1.35
            if "word_bm25" in weights:
                weights["word_bm25"] *= 0.65

        # 2. Non-ASCII / multilingual / noisy punctuation -> favor char n-grams and dense
        if query.has_non_ascii:
            if "char_ngram" in weights:
                weights["char_ngram"] *= 1.35
            if "dense_vector" in weights:
                weights["dense_vector"] *= 1.15

        # 3. Exact identifiers, numbers, currency, rare domain jargon -> favor exact word BM25
        if query.has_identifiers_or_numbers or rare_ratio >= 0.40:
            if "word_bm25" in weights:
                weights["word_bm25"] *= 1.30

        # 4. Short conversational intent (<= 8 words, e.g. Banking77 / GoEmotions) -> mild semantic/char boost
        if 1 <= n_words <= 8:
            if "dense_vector" in weights:
                weights["dense_vector"] *= 1.25
            if "char_ngram" in weights:
                weights["char_ngram"] *= 1.10
        elif n_words >= 35:
            # Long legal/news provisions -> exact lexical coverage carries strong signal
            if "word_bm25" in weights:
                weights["word_bm25"] *= 1.20

        # Single-channel dominance check: if matched_ratio == 0 and word_bm25 has no terms, allow other channels to win cleanly
        active_channels = list(enabled_channels)
        if matched_ratio == 0.0 and "word_bm25" in active_channels and len(active_channels) > 1:
            weights["word_bm25"] = 0.0

        return RouteDecision(
            selected_channels=tuple(active_channels),
            channel_weights={k: round(v, 4) for k, v in weights.items()},
            effective_candidate_depth=base.effective_candidate_depth,
            effective_top_k=base.effective_top_k,
            abstain_suggested=base.abstain_suggested,
            signals={
                "mode": "query_dependent",
                "n_words": n_words,
                "is_short_query": query.is_short_query,
                "has_non_ascii": query.has_non_ascii,
                "has_identifiers_or_numbers": query.has_identifiers_or_numbers,
                "matched_ratio": round(matched_ratio, 3),
                "rare_term_ratio": round(rare_ratio, 3),
            },
        )


class LegacyRawSumFuser:
    """Exact replica of original `w + c_weight * c` fusion with original doc-order tie breaking."""

    name = "legacy_raw_sum"

    def __init__(self, doc_order_index: Optional[Mapping[str, int]] = None) -> None:
        self._doc_order = dict(doc_order_index or {})

    def fuse(
        self,
        hits_by_channel: Mapping[str, Sequence[RetrievalHit]],
        weights: Mapping[str, float],
        cfg: Mapping[str, Any],
    ) -> List[FusedCandidate]:
        per_id_scores: Dict[str, Dict[str, float]] = {}
        per_id_ranks: Dict[str, Dict[str, int]] = {}
        per_id_vers: Dict[str, Dict[str, str]] = {}
        combined: Dict[str, float] = {}

        for ch, hits in hits_by_channel.items():
            w = float(weights.get(ch, 1.0))
            for h in hits:
                s = _orient_score(h.raw_score, h.metric_direction)
                per_id_scores.setdefault(h.stable_id, {})[ch] = h.raw_score
                per_id_ranks.setdefault(h.stable_id, {})[ch] = h.rank
                per_id_vers.setdefault(h.stable_id, {})[ch] = h.index_version
                combined[h.stable_id] = combined.get(h.stable_id, 0.0) + w * s

        ordered = sorted(
            combined.items(),
            key=lambda kv: (-kv[1], self._doc_order.get(kv[0], 10**9), kv[0]),
        )
        return [
            FusedCandidate(
                stable_id=sid,
                fused_score=sc,
                rank=r,
                channel_scores=per_id_scores[sid],
                channel_ranks=per_id_ranks[sid],
                index_versions=per_id_vers[sid],
            )
            for r, (sid, sc) in enumerate(ordered, 1)
        ]


class ReciprocalRankFuser:
    """Scale-invariant Reciprocal Rank Fusion (`sum_c w_c / (rrf_k + rank_c)`).

    Deterministic tie-breaking on `stable_id`, handles single-channel inputs and missing hits cleanly.
    Optionally boosts a single dominant channel via score-gap weighting when `query_dependent_routing=True`.
    """

    name = "rrf"

    def fuse(
        self,
        hits_by_channel: Mapping[str, Sequence[RetrievalHit]],
        weights: Mapping[str, float],
        cfg: Mapping[str, Any],
    ) -> List[FusedCandidate]:
        rrf_k = max(1, int(cfg.get("rrf_k", 60)))
        use_gap_boost = bool(cfg.get("query_dependent_routing", False))

        eff_weights: Dict[str, float] = {}
        for ch, hits in hits_by_channel.items():
            w = float(weights.get(ch, 1.0))
            if w <= 0.0 or not hits:
                eff_weights[ch] = 0.0
                continue
            if use_gap_boost and len(hits_by_channel) > 1:
                gap = _channel_score_gap(hits)
                # Reward a sharply separated channel without zeroing out complementary hits
                w = w * (1.0 + 0.5 * gap)
            eff_weights[ch] = w

        # Drop zero-score lexical hits from RRF ranking so noise hits don't pollute top ranks
        per_id_scores: Dict[str, Dict[str, float]] = {}
        per_id_ranks: Dict[str, Dict[str, int]] = {}
        per_id_vers: Dict[str, Dict[str, str]] = {}
        combined: Dict[str, float] = {}

        for ch, hits in hits_by_channel.items():
            w = eff_weights.get(ch, 0.0)
            if w <= 0.0:
                continue
            for h in hits:
                oriented = _orient_score(h.raw_score, h.metric_direction)
                # Skip completely unmatched zero-score BM25/char hits if any positive hits exist
                per_id_scores.setdefault(h.stable_id, {})[ch] = h.raw_score
                per_id_ranks.setdefault(h.stable_id, {})[ch] = h.rank
                per_id_vers.setdefault(h.stable_id, {})[ch] = h.index_version
                if ch in {"word_bm25", "char_ngram"} and oriented <= 0.0:
                    combined.setdefault(h.stable_id, 0.0)
                    continue
                combined[h.stable_id] = combined.get(h.stable_id, 0.0) + (w / float(rrf_k + h.rank))

        ordered = sorted(combined.items(), key=lambda kv: (-kv[1], kv[0]))
        return [
            FusedCandidate(
                stable_id=sid,
                fused_score=sc,
                rank=r,
                channel_scores=per_id_scores[sid],
                channel_ranks=per_id_ranks[sid],
                index_versions=per_id_vers[sid],
            )
            for r, (sid, sc) in enumerate(ordered, 1)
        ]


class CalibratedWeightedFuser:
    """Calibrated weighted score fusion (`minmax` or `zscore`) across heterogeneous score distributions.

    Guards:
      - Orients `lower_is_better` (e.g., L2 distance) to higher-is-better before calibration.
      - Constant-score guard: if all candidates in a channel tie, returns calibrated `1.0` for positive hits
        (or `0.0` for zero hits) instead of NaN / division-by-zero.
      - Missing-hit guard: documents absent from a channel contribute `0.0`, allowing a single strong channel to win.
      - Optional score-gap dominance boost when `query_dependent_routing=True`.
    """

    def __init__(self, mode: str = "minmax") -> None:
        if mode not in {"minmax", "zscore"}:
            raise ValueError(f"Unsupported calibration mode: {mode!r}")
        self.mode = mode
        self.name = f"calibrated_{mode}"

    def _calibrate(self, hits: Sequence[RetrievalHit]) -> Dict[str, float]:
        if not hits:
            return {}
        oriented = [(h.stable_id, _orient_score(h.raw_score, h.metric_direction)) for h in hits]
        vals = [v for _, v in oriented]
        if self.mode == "minmax":
            vmin = min(vals)
            vmax = max(vals)
            span = vmax - vmin
            if span <= 1e-12:
                return {sid: (1.0 if v > 0.0 else 0.0) for sid, v in oriented}
            return {sid: (v - vmin) / span for sid, v in oriented}
        # zscore mapped smoothly into (0, 1) via logistic sigmoid so missing-hit floor 0.0 is consistent
        mean = sum(vals) / len(vals)
        var = sum((v - mean) ** 2 for v in vals) / len(vals)
        std = math.sqrt(var)
        if std <= 1e-12:
            return {sid: (1.0 if v > 0.0 else 0.0) for sid, v in oriented}
        out: Dict[str, float] = {}
        for sid, v in oriented:
            z = max(-8.0, min(8.0, (v - mean) / std))
            out[sid] = 1.0 / (1.0 + math.exp(-z))
        return out

    def fuse(
        self,
        hits_by_channel: Mapping[str, Sequence[RetrievalHit]],
        weights: Mapping[str, float],
        cfg: Mapping[str, Any],
    ) -> List[FusedCandidate]:
        use_gap_boost = bool(cfg.get("query_dependent_routing", False))
        per_id_scores: Dict[str, Dict[str, float]] = {}
        per_id_ranks: Dict[str, Dict[str, int]] = {}
        per_id_vers: Dict[str, Dict[str, str]] = {}
        combined: Dict[str, float] = {}
        total_w = 0.0

        for ch, hits in hits_by_channel.items():
            w = float(weights.get(ch, 1.0))
            if w <= 0.0 or not hits:
                continue
            if use_gap_boost and len(hits_by_channel) > 1:
                w = w * (1.0 + 0.5 * _channel_score_gap(hits))
            cal = self._calibrate(hits)
            # Only add weight mass if channel had any non-zero signal
            if any(v > 0.0 for v in cal.values()):
                total_w += w
            for h in hits:
                per_id_scores.setdefault(h.stable_id, {})[ch] = h.raw_score
                per_id_ranks.setdefault(h.stable_id, {})[ch] = h.rank
                per_id_vers.setdefault(h.stable_id, {})[ch] = h.index_version
                combined[h.stable_id] = combined.get(h.stable_id, 0.0) + w * cal.get(h.stable_id, 0.0)

        norm_denom = total_w if total_w > 1e-12 else 1.0
        ordered = sorted(
            ((sid, sc / norm_denom) for sid, sc in combined.items()),
            key=lambda kv: (-kv[1], kv[0]),
        )
        return [
            FusedCandidate(
                stable_id=sid,
                fused_score=sc,
                rank=r,
                channel_scores=per_id_scores[sid],
                channel_ranks=per_id_ranks[sid],
                index_versions=per_id_vers[sid],
            )
            for r, (sid, sc) in enumerate(ordered, 1)
        ]


class PassThroughReranker:
    """Default zero-overhead pass-through reranker."""

    name = "passthrough"

    def rerank(
        self,
        query: PreparedQuery,
        candidates: Sequence[FusedCandidate],
        corpus: ScopedCorpusHandle,
        cfg: Mapping[str, Any],
    ) -> List[FusedCandidate]:
        return list(candidates)


class LexicalOverlapReranker:
    """Lightweight CPU shortlist reranker rewarding exact bigram/phrase overlap alongside fused score."""

    name = "lexical_overlap_reranker"

    def rerank(
        self,
        query: PreparedQuery,
        candidates: Sequence[FusedCandidate],
        corpus: ScopedCorpusHandle,
        cfg: Mapping[str, Any],
    ) -> List[FusedCandidate]:
        if len(candidates) <= 1:
            return list(candidates)
        shortlist_n = min(len(candidates), max(8, int(cfg.get("top_k", 4)) * 3))
        head = list(candidates[:shortlist_n])
        tail = list(candidates[shortlist_n:])

        q_toks = list(query.word_tokens)
        q_bigrams = {(q_toks[i], q_toks[i + 1]) for i in range(len(q_toks) - 1)} if len(q_toks) >= 2 else set()
        q_set = set(q_toks)
        if not q_set:
            return list(candidates)

        rescored: List[Tuple[float, str, FusedCandidate]] = []
        for cand in head:
            rec = corpus.get_record(cand.stable_id)
            if rec is None:
                rescored.append((cand.fused_score, cand.stable_id, cand))
                continue
            d_toks = normalized_word_tokens(rec.text)
            d_set = set(d_toks)
            d_bigrams = {(d_toks[i], d_toks[i + 1]) for i in range(len(d_toks) - 1)} if len(d_toks) >= 2 else set()
            uni_cov = len(q_set & d_set) / float(len(q_set))
            bi_cov = (len(q_bigrams & d_bigrams) / float(len(q_bigrams))) if q_bigrams else 0.0
            bonus = 0.12 * uni_cov + 0.18 * bi_cov
            new_score = cand.fused_score + bonus
            rescored.append(
                (
                    new_score,
                    cand.stable_id,
                    FusedCandidate(
                        stable_id=cand.stable_id,
                        fused_score=new_score,
                        rank=cand.rank,
                        channel_scores={**cand.channel_scores, "rerank_bonus": round(bonus, 4)},
                        channel_ranks=dict(cand.channel_ranks),
                        index_versions=dict(cand.index_versions),
                    ),
                )
            )

        rescored.sort(key=lambda x: (-x[0], x[1]))
        out: List[FusedCandidate] = []
        for idx, (_, _, c) in enumerate(rescored, 1):
            out.append(
                FusedCandidate(
                    stable_id=c.stable_id,
                    fused_score=c.fused_score,
                    rank=idx,
                    channel_scores=c.channel_scores,
                    channel_ranks=c.channel_ranks,
                    index_versions=c.index_versions,
                )
            )
        offset = len(out)
        for idx, c in enumerate(tail, 1):
            out.append(
                FusedCandidate(
                    stable_id=c.stable_id,
                    fused_score=c.fused_score,
                    rank=offset + idx,
                    channel_scores=c.channel_scores,
                    channel_ranks=c.channel_ranks,
                    index_versions=c.index_versions,
                )
            )
        return out
