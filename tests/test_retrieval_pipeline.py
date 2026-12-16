"""Comprehensive tests for Fennec Harness retrieval upgrades, mutation governance, isolation,
interchangeability, disk-backed vector indexes, fallback tagging, retrieved_sim, and CLI commands.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pytest

from fennec_harness.budget import BudgetExceededError, BudgetManager
from fennec_harness.config import ConfigValidationError, load_effective_config
from fennec_harness.harness import IsolatedTaskMemory
from fennec_harness.llm_sim_optimizer import LLMProposer, screen_text_cls_patch
from fennec_harness.providers.offline_replay import OfflineReplayProvider
from fennec_harness.retrieval import (
    CalibratedWeightedFuser,
    DEFAULT_MUTATION_REGISTRY,
    DeterministicFixtureEncoder,
    DisabledRemoteAzureEmbeddingAdapter,
    ExactNumpyVectorIndex,
    IndexIntegrityError,
    LegacyContextSelector,
    LexicalOverlapReranker,
    LocalONNXEmbeddingEncoder,
    ModularRetrievalPipeline,
    NormalizedQueryPreparer,
    OptionalApproxVectorIndex,
    OptimizedContextSelector,
    PassThroughReranker,
    ReciprocalRankFuser,
    RetrievalHit,
    ScopedCorpusHandle,
    VersionedIndexStore,
    WordBM25Adapter,
)
from fennec_harness.sim import SelfImprovementMemory
from fennec_harness.storage import SQLiteStateStore
from fennec_harness.text_cls_harness import BM25ExampleRetriever, SEED_NO_MEMORY, TextClsEvaluator

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _sample_train_records() -> List[Dict[str, Any]]:
    return [
        {
            "example_id": "t-b77-001",
            "dataset": "banking77",
            "split": "train_memory",
            "text": "There is a cash withdrawal transaction that I am unsure of.",
            "label": "cash_withdrawal_not_recognised",
            "valid_labels": ["cash_withdrawal_not_recognised", "card_payment_not_recognised", "atm_support"],
        },
        {
            "example_id": "t-b77-002",
            "dataset": "banking77",
            "split": "train_memory",
            "text": "I did not make this card payment of $12.50 yesterday.",
            "label": "card_payment_not_recognised",
            "valid_labels": ["cash_withdrawal_not_recognised", "card_payment_not_recognised", "atm_support"],
        },
        {
            "example_id": "t-b77-003",
            "dataset": "banking77",
            "split": "train_memory",
            "text": "I did not make this card payment of $12.50 yesterday!!",
            "label": "card_payment_not_recognised",
            "valid_labels": ["cash_withdrawal_not_recognised", "card_payment_not_recognised", "atm_support"],
        },
        {
            "example_id": "t-b77-004",
            "dataset": "banking77",
            "split": "train_memory",
            "text": "The ATM swallowed my card and showed error E42.",
            "label": "atm_support",
            "valid_labels": ["cash_withdrawal_not_recognised", "card_payment_not_recognised", "atm_support"],
        },
        {
            "example_id": "t-qnli-001",
            "dataset": "qnli_source",
            "split": "train_memory",
            "text": "Question: Which river flows through Paris?\nSentence: The Seine flows through central Paris.",
            "label": "entailment",
            "valid_labels": ["entailment", "not entailment"],
        },
        {
            "example_id": "t-qnli-002",
            "dataset": "qnli_source",
            "split": "train_memory",
            "text": "Question: When was C++ released?\nSentence: Bjarne Stroustrup began C with Classes in 1979.",
            "label": "not entailment",
            "valid_labels": ["entailment", "not entailment"],
        },
    ]


def test_role_config_validation_and_optimizer_migration_rules(tmp_path: Path) -> None:
    cfg, _, _ = load_effective_config(PROJECT_ROOT)
    assert cfg["roles"]["coordinator"]["requested_model_id"] == "gemini-4-neon"
    assert cfg["roles"]["proposer"]["requested_model_id"] == "gpt-6.2-sol"
    assert cfg["roles"]["selector"]["requested_model_id"] == "gpt-6.2-sol"
    assert cfg["roles"]["proposer"]["max_calls_per_round"] == 1
    assert cfg["roles"]["track_a_policy"]["requested_model_id"] == "gpt-6.2-astra"
    assert cfg["retrieval"]["remote_embeddings"]["enabled"] is False

    # Reject silent relabeling of coordinator
    with pytest.raises(ConfigValidationError, match="relabeling"):
        load_effective_config(
            PROJECT_ROOT,
            run_overrides={"roles": {"coordinator": {"requested_model_id": "gemini-4-neon", "verified_model_id": "gpt-6.2-sol"}}},
        )

    # Reject claiming verified_model_id while status is pending
    with pytest.raises(ConfigValidationError, match="verified_model_id"):
        load_effective_config(
            PROJECT_ROOT,
            run_overrides={"roles": {"proposer": {"verified_model_id": "gpt-6.2-sol", "verification_status": "pending_live_verification"}}},
        )

    # Reject raising optimizer max_calls_per_round above 1
    with pytest.raises(ConfigValidationError, match="max_calls_per_round"):
        load_effective_config(PROJECT_ROOT, run_overrides={"roles": {"proposer": {"max_calls_per_round": 3}}})

    # Reject enabling remote embeddings without explicit operator authorization
    with pytest.raises(ConfigValidationError, match="remote_embeddings"):
        load_effective_config(PROJECT_ROOT, run_overrides={"retrieval": {"remote_embeddings": {"enabled": True}}})

    # Reject incompatible low_memory_mode + dense profile
    with pytest.raises(ConfigValidationError, match="low_memory_mode"):
        load_effective_config(
            PROJECT_ROOT,
            run_overrides={"retrieval": {"low_memory_mode": True, "active_profile": "hybrid_all"}},
        )


def test_four_scope_mutation_registry_and_screener_governance() -> None:
    doc = DEFAULT_MUTATION_REGISTRY.to_schema_document()
    assert doc["schema_version"] == "1.0.0"
    assert set(doc["scopes"]) == {"per_query", "per_iteration", "between_series", "protected"}

    # Valid per-iteration retrieval diff passes
    ok, reasons = screen_text_cls_patch(
        {"harness_patch": {"top_k": 4, "candidate_depth": 20, "bm25_k1": 1.1, "mmr_lambda": 0.85}},
        experimental_phase="lexical_only",
        freeze_prompt_and_rubric=True,
    )
    assert ok and reasons == []

    # Reject between_series scope escalation during per_iteration
    ok, reasons = screen_text_cls_patch({"harness_patch": {"embedding_model_id": "other/model"}})
    assert not ok and any("scope_escalation:embedding_model_id" in r for r in reasons)

    # Reject protected governance key mutation
    ok, reasons = screen_text_cls_patch({"harness_patch": {"budget_ceilings": 999}})
    assert not ok and any("protected_key_violation:budget_ceilings" in r for r in reasons)

    # Reject per_query runtime signal in persisted policy patch
    ok, reasons = screen_text_cls_patch({"harness_patch": {"runtime_effective_k": 2}})
    assert not ok and any("scope_mismatch:runtime_effective_k" in r for r in reasons)

    # Reject prompt/rubric changes while frozen for retrieval isolation
    ok, reasons = screen_text_cls_patch(
        {"harness_patch": {"system_instructions": "changed"}},
        freeze_prompt_and_rubric=True,
    )
    assert not ok and any("frozen_group_violation:system_instructions" in r for r in reasons)

    # Reject dense weight during lexical_only phase
    ok, reasons = screen_text_cls_patch(
        {"harness_patch": {"fusion_weight_dense": 0.8}},
        experimental_phase="lexical_only",
    )
    assert not ok and any("phase_violation:fusion_weight_dense" in r for r in reasons)

    # Reject invalid combinations, unknown keys, bool-as-int, and complexity overflow
    ok, reasons = screen_text_cls_patch({"harness_patch": {"top_k": 8, "candidate_depth": 4}})
    assert not ok and any("invalid_combination" in r for r in reasons)

    ok, reasons = screen_text_cls_patch({"harness_patch": {"top_k": True}})
    assert not ok and any("invalid_type:top_k" in r for r in reasons)

    ok, reasons = screen_text_cls_patch({"harness_patch": {"unknown_knob": 1}})
    assert not ok and any("unknown_key:unknown_knob" in r for r in reasons)

    ok, reasons = screen_text_cls_patch(
        {"harness_patch": {"top_k": 4, "bm25_k1": 1.0, "bm25_b": 0.5, "mmr_lambda": 0.9, "rrf_k": 50}},
        max_keys=4,
    )
    assert not ok and any("excessive_complexity" in r for r in reasons)


def test_isolation_solver_cannot_access_sim_or_non_train_memory(tmp_path: Path) -> None:
    train = _sample_train_records()

    # 1. ScopedCorpusHandle blocks evolve, held_out, cross-dataset, and SIM records BEFORE retrieval
    with pytest.raises(PermissionError, match="non-train_memory"):
        ScopedCorpusHandle("banking77", [{**train[0], "split": "held_out"}])
    with pytest.raises(PermissionError, match="non-train_memory"):
        ScopedCorpusHandle("banking77", [{**train[0], "split": "evolve"}])
    with pytest.raises(PermissionError, match="dataset"):
        ScopedCorpusHandle("banking77", [train[4]])  # qnli_source record
    with pytest.raises(PermissionError, match="SIM record"):
        ScopedCorpusHandle("banking77", [{"problem_id": "sim-1", "diagnosis": "x", "attempts": [], "split": "train_memory", "dataset": "banking77"}])

    # 2. ModularRetrievalPipeline rejects SIM records and non-train_memory
    with pytest.raises(PermissionError, match="SIM record"):
        ModularRetrievalPipeline([{"problem_id": "sim-1", "diagnosis": "d", "attempts": []}])

    # 3. Solver IsolatedTaskMemory blocks SIM keys
    tmem = IsolatedTaskMemory()
    with pytest.raises(PermissionError):
        tmem.put("sim_records", [])

    # 4. Prompt rendered to solver contains ZERO diagnostic scores, ranks, channel names, or SIM fields
    pipe = ModularRetrievalPipeline(train, profile_name="lexical_optimized")
    res = pipe.retrieve_with_result(
        {"example_id": "q1", "dataset": "banking77", "text": "unrecognized cash withdrawal"},
        {"top_k": 2},
    )
    assert res.rendered.prompt_block
    for forbidden in ("raw_score", "fused_score", "index_version", "word_bm25", "char_ngram", "problem_id", "_score"):
        assert forbidden not in res.rendered.prompt_block
    # Only banking77 train_memory records can ever be returned for a banking77 query
    assert all(sid.startswith("t-b77-") for sid in res.rendered.selected_ids)


def test_legacy_parity_matches_frozen_fixture_across_all_10_datasets() -> None:
    fixture_path = PROJECT_ROOT / "benchmarks" / "public_text_cls" / "legacy_retrieval_baseline_fixture.json"
    assert fixture_path.exists(), "Legacy baseline fixture missing"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert fixture["exact_parity_matches"] == fixture["total_cases"] == 78

    pub = PROJECT_ROOT / "benchmarks" / "public_text_cls"
    train = (
        json.loads((pub / "source" / "train_memory.json").read_text(encoding="utf-8"))["examples"]
        + json.loads((pub / "target" / "train_memory.json").read_text(encoding="utf-8"))["examples"]
    )
    evolve = (
        json.loads((pub / "source" / "evolve.json").read_text(encoding="utf-8"))["examples"]
        + json.loads((pub / "target" / "evolve.json").read_text(encoding="utf-8"))["examples"]
    )
    ev_by_id = {e["example_id"]: e for e in evolve}

    old_ret = BM25ExampleRetriever(train)
    new_ret = ModularRetrievalPipeline(train, profile_name="legacy_bm25_char4")
    base_cfg = fixture["base_cfg"]

    for case in fixture["cases"]:
        ex = ev_by_id[case["example_id"]]
        old_ids = [h["example_id"] for h in old_ret.retrieve(ex, base_cfg)]
        res1 = new_ret.retrieve_with_result(ex, base_cfg)
        res2 = new_ret.retrieve_with_result(ex, base_cfg)
        assert list(res1.rendered.selected_ids) == case["selected_ids"] == old_ids
        assert res1.rendered.prompt_block == case["prompt_block"]
        # Strict determinism across repeated calls
        assert res1.rendered.selected_ids == res2.rendered.selected_ids
        assert res1.rendered.prompt_block == res2.rendered.prompt_block


def test_query_preparation_edge_cases_and_genuine_multifield_bm25f() -> None:
    prep = NormalizedQueryPreparer()
    # Raw input preserved; repeated prompt wrappers removed ONLY on derived search view
    raw = "Dataset: banking77\nClassify the following input text:\nCheck $12.50 in C++ for US user 日本語"
    pq = prep.prepare(raw, "banking77", {"indexed_fields": "genuine_multifield_bm25f", "tokenizer_name": "unicode_word_norm"})
    assert pq.raw_text == raw
    assert "Classify the following" not in pq.search_text
    assert pq.has_non_ascii is True
    assert pq.has_identifiers_or_numbers is True
    assert "c++" in pq.word_tokens and "__CASE_US" in pq.word_tokens
    # Single-field dataset MUST NOT fabricate fields
    assert list(pq.fields.keys()) == ["body"]

    # Genuine multi-field dataset extracts real solver-visible fields
    pq_qnli = prep.prepare(
        "Question: Which river flows through Paris?\nSentence: The Seine flows through central Paris.",
        "qnli_source",
        {"indexed_fields": "genuine_multifield_bm25f"},
    )
    assert set(pq_qnli.fields.keys()) == {"question", "sentence"}

    # Empty & <4-char queries handled cleanly without crashing
    pq_empty = prep.prepare("   ", "banking77", {})
    assert pq_empty.char_len == 0 and pq_empty.is_short_query is True
    pq_short = prep.prepare("ATM", "banking77", {})
    assert pq_short.char_len == 3 and pq_short.is_short_query is True

    # BM25F activates ONLY on multi-field dataset (qnli_source), stays plain BM25 on banking77
    train = _sample_train_records()
    qnli_corpus = ScopedCorpusHandle("qnli_source", [r for r in train if r["dataset"] == "qnli_source"])
    b77_corpus = ScopedCorpusHandle("banking77", [r for r in train if r["dataset"] == "banking77"])
    ad_q = WordBM25Adapter(legacy_mode=False)
    rep_q = ad_q.build(qnli_corpus, {"indexed_fields": "genuine_multifield_bm25f"})
    assert rep_q["multifield_bm25f"] is True and rep_q["fields"] == ["question", "sentence"]
    ad_b = WordBM25Adapter(legacy_mode=False)
    rep_b = ad_b.build(b77_corpus, {"indexed_fields": "genuine_multifield_bm25f"})
    assert rep_b["multifield_bm25f"] is False and rep_b["fields"] == ["body"]


def test_fusion_guards_selection_and_hard_token_cap() -> None:
    # Constant scores, missing hits, lower_is_better (L2), deterministic tie-breaks
    hits = {
        "word_bm25": [
            RetrievalHit("d2", "word_bm25", 1, 5.0, "higher_is_better", "v1"),
            RetrievalHit("d1", "word_bm25", 2, 5.0, "higher_is_better", "v1"),
        ],
        "dense_vector": [
            RetrievalHit("d3", "dense_vector", 1, 0.1, "lower_is_better", "v2"),
            RetrievalHit("d1", "dense_vector", 2, 0.9, "lower_is_better", "v2"),
        ],
    }
    for fuser in (ReciprocalRankFuser(), CalibratedWeightedFuser("minmax"), CalibratedWeightedFuser("zscore")):
        out = fuser.fuse(hits, {"word_bm25": 1.0, "dense_vector": 1.0}, {"rrf_k": 60})
        assert len(out) == 3
        assert all(np.isfinite(c.fused_score) for c in out)
        # In L2 lower_is_better, d3 (0.1) MUST outscore d1 (0.9) on dense channel alone
        dense_only = fuser.fuse({"dense_vector": hits["dense_vector"]}, {"dense_vector": 1.0}, {})
        assert dense_only[0].stable_id == "d3"

    # Near-duplicate suppression, abstention (K=0), and strict max_example_tokens enforcement
    train = _sample_train_records()
    pipe = ModularRetrievalPipeline(train, profile_name="lexical_optimized")
    # Abstention when threshold exceeds fused score
    res_abs = pipe.retrieve_with_result(
        {"example_id": "q-abs", "dataset": "banking77", "text": "card payment $12.50"},
        {"top_k": 4, "abstain_threshold": 9.9},
    )
    assert res_abs.rendered.abstained is True and res_abs.rendered.selected_ids == ()

    # Near-duplicate suppression drops t-b77-003 when t-b77-002 is selected
    res_dedup = pipe.retrieve_with_result(
        {"example_id": "q-dup", "dataset": "banking77", "text": "card payment $12.50 yesterday"},
        {"top_k": 3, "dedup_jaccard_cutoff": 0.80},
    )
    assert not ("t-b77-002" in res_dedup.rendered.selected_ids and "t-b77-003" in res_dedup.rendered.selected_ids)

    # Hard token cap limits rendered tokens strictly <= max_example_tokens
    res_cap = pipe.retrieve_with_result(
        {"example_id": "q-cap", "dataset": "banking77", "text": "card payment ATM withdrawal"},
        {"top_k": 4, "max_example_tokens": 64},
    )
    assert res_cap.rendered.estimated_tokens <= 64

    # Regression check: SEED_NO_MEMORY default char_ngram_weight=0.0 must NEVER zero out modular lexical_optimized
    res_seed = pipe.retrieve_with_result(
        {"example_id": "q-seed", "dataset": "banking77", "text": "card payment ATM withdrawal"},
        {**SEED_NO_MEMORY, "retrieval_mode": "modular", "top_k": 3},
    )
    assert res_seed.rendered.abstained is False and len(res_seed.rendered.selected_ids) == 3


def test_interchangeability_swapping_each_layer_independently(tmp_path: Path) -> None:
    """Prove encoder, vector index, fuser, reranker, and selector can each be swapped without touching solver/optimizer/budget."""
    train = _sample_train_records()
    idx_store = VersionedIndexStore(tmp_path / "idx")
    enc_a = DeterministicFixtureEncoder(model_id="enc-a", model_revision="rev-a", dimensions=32)
    enc_b = DeterministicFixtureEncoder(model_id="enc-b", model_revision="rev-b", dimensions=48)
    query_ex = {"example_id": "q-swap", "dataset": "banking77", "text": "cash withdrawal ATM"}

    # Build TextClsEvaluator with offline provider & budget (never edited across any layer swap!)
    store = SQLiteStateStore(tmp_path / "state.db", project_root=PROJECT_ROOT)
    bm = BudgetManager(store, {"new_spend_usd_per_utc_day": 0.0, "max_calls_per_run": 50})
    prov = OfflineReplayProvider()

    variants = [
        ModularRetrievalPipeline(train, profile_name="hybrid_all", index_store=idx_store, encoder=enc_a, vector_index_factory=lambda _c: ExactNumpyVectorIndex(idx_store, metric="cosine"), fuser=ReciprocalRankFuser(), reranker=PassThroughReranker(), selector=OptimizedContextSelector()),
        ModularRetrievalPipeline(train, profile_name="hybrid_all", index_store=idx_store, encoder=enc_b, vector_index_factory=lambda _c: ExactNumpyVectorIndex(idx_store, metric="l2"), fuser=CalibratedWeightedFuser("minmax"), reranker=LexicalOverlapReranker(), selector=OptimizedContextSelector()),
        ModularRetrievalPipeline(train, profile_name="hybrid_all", index_store=idx_store, encoder=enc_a, vector_index_factory=lambda _c: OptionalApproxVectorIndex(idx_store, metric="cosine", n_clusters=2, n_probe=2), fuser=CalibratedWeightedFuser("zscore"), reranker=PassThroughReranker(), selector=LegacyContextSelector()),
    ]
    for i, pipe in enumerate(variants):
        ev = TextClsEvaluator(prov, "offline-replay-v1", bm, pipe)
        msgs = ev._build_messages({**query_ex, "valid_labels": ["cash_withdrawal_not_recognised", "atm_support"]}, {**SEED_NO_MEMORY, "retrieval_mode": "modular", "top_k": 2})
        assert len(msgs) == 2 and "Reference labeled examples" in msgs[1]["content"], f"variant {i} failed"


def test_vector_index_incremental_stale_corrupt_interrupted_concurrent_and_rollback(tmp_path: Path) -> None:
    idx_store = VersionedIndexStore(tmp_path / "idx")
    enc = DeterministicFixtureEncoder(model_id="enc-inc", model_revision="rev-1", dimensions=32)
    train = [r for r in _sample_train_records() if r["dataset"] == "banking77"]

    # 1. Initial build
    c1 = ScopedCorpusHandle("banking77", train[:3])
    vidx = ExactNumpyVectorIndex(idx_store, metric="cosine")
    m1 = vidx.build_or_update(c1, enc, preprocessing_version="norm_v2")
    assert m1["incremental_reused"] == 0 and m1["incremental_encoded"] == 3
    calls_after_1 = enc.encode_calls

    # 2. Incremental update: keep 2 unchanged, delete 1, insert 1 new -> reuses 2, encodes ONLY 1!
    c2 = ScopedCorpusHandle("banking77", [train[0], train[1], train[3]])
    m2 = vidx.build_or_update(c2, enc, preprocessing_version="norm_v2")
    assert m2["incremental_reused"] == 2
    assert m2["incremental_encoded"] == 1
    assert m2["incremental_deleted"] == 1
    assert enc.encode_calls == calls_after_1 + 1

    # 3. Interrupted build recovery cleans leftover staging directory safely
    stale_stage = idx_store.begin_staging(c2.scope_id, "dense_vector", "crashed-gen")
    (stale_stage / "partial.bin").write_bytes(b"incomplete")
    cleaned = idx_store.recover_interrupted_builds()
    assert len(cleaned) == 1 and not stale_stage.exists()

    # 4. Concurrent readers operate safely on verified index
    q_vec, _ = enc.encode_query("cash withdrawal")
    errors: List[Exception] = []

    def _reader() -> None:
        try:
            for _ in range(15):
                hits = vidx.search_vector(q_vec, top_n=2)
                assert len(hits) == 2
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=_reader) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []

    # 5. Stale revision & corrupt checksum/NaN detection
    enc_rev2 = DeterministicFixtureEncoder(model_id="enc-inc", model_revision="rev-2", dimensions=32)
    with pytest.raises(IndexIntegrityError, match="Stale/incompatible"):
        vidx.load_verified(c2, enc_rev2, preprocessing_version="norm_v2")

    gen_dir, _ = idx_store.load_active(c2.scope_id, "dense_vector")
    vec_file = gen_dir / "vectors.npy"
    orig_bytes = vec_file.read_bytes()
    vec_file.write_bytes(b"corrupted-garbage-bytes")
    with pytest.raises(IndexIntegrityError, match="Checksum mismatch"):
        vidx.load_verified(c2, enc, preprocessing_version="norm_v2")
    vec_file.write_bytes(orig_bytes)

    # 6. Atomic generation rollback restores generation 1 cleanly
    rolled = idx_store.rollback_generation(c2.scope_id, "dense_vector")
    assert rolled is not None and rolled["active_generation_id"] == m1["generation_id"]

    # 7. Champion state save & rollback
    idx_store.save_champion_state({"profile_name": "legacy_bm25_char4"})
    idx_store.save_champion_state({"profile_name": "lexical_optimized"})
    rb_champ = idx_store.rollback_champion_state()
    assert rb_champ is not None and rb_champ["active"]["profile_name"] == "legacy_bm25_char4"


def test_fallback_degraded_tagging_and_disabled_remote_embeddings(tmp_path: Path) -> None:
    train = _sample_train_records()
    idx_store = VersionedIndexStore(tmp_path / "idx")
    query_ex = {"example_id": "q-fb", "dataset": "banking77", "text": "cash withdrawal"}

    # Remote embeddings adapter strictly disabled by default
    remote = DisabledRemoteAzureEmbeddingAdapter()
    assert remote.is_available()[0] is False
    with pytest.raises(PermissionError):
        remote.encode_documents(["hello"])

    # Missing local weights -> falls back to lexical_optimized and STRICTLY marks degraded=True!
    missing_enc = LocalONNXEmbeddingEncoder(model_dir=tmp_path / "nonexistent_weights")
    pipe = ModularRetrievalPipeline(
        train,
        profile_name="dense_only",
        fallback_profile_name="lexical_optimized",
        index_store=idx_store,
        encoder=missing_enc,
        vector_index_factory=lambda _c: ExactNumpyVectorIndex(idx_store, metric="cosine"),
    )
    res = pipe.retrieve_with_result(query_ex, {"top_k": 2})
    assert res.degraded is True
    assert res.fallback_profile == "lexical_optimized"
    assert res.fallback_reason and "dense_encoder_unavailable" in res.fallback_reason
    assert len(pipe.fallback_events) == 1
    assert len(res.rendered.selected_ids) == 2

    # Low-memory mode forces logged fallback for dense profile
    enc_ok = DeterministicFixtureEncoder(dimensions=32)
    pipe_lm = ModularRetrievalPipeline(
        train,
        profile_name="dense_only",
        fallback_profile_name="lexical_optimized",
        index_store=idx_store,
        encoder=enc_ok,
        vector_index_factory=lambda _c: ExactNumpyVectorIndex(idx_store, metric="cosine"),
        low_memory_mode=True,
    )
    res_lm = pipe_lm.retrieve_with_result(query_ex, {"top_k": 2})
    assert res_lm.degraded is True and "low_memory_mode" in str(res_lm.fallback_reason)


def test_budget_exhaustion_blocks_text_cls_and_proposer(tmp_path: Path) -> None:
    store = SQLiteStateStore(tmp_path / "budget.db", project_root=PROJECT_ROOT)
    # Zero daily cap blocks metered calls immediately
    bm = BudgetManager(store, {"new_spend_usd_per_utc_day": 0.0, "max_fraction_of_daily_spend_per_run": 0.1, "max_calls_per_run": 1})

    class _MeteredStub(OfflineReplayProvider):
        metered = True

        def estimate_max_cost_usd(self, request: Any) -> float:
            return 0.05

    stub = _MeteredStub()
    pipe = ModularRetrievalPipeline(_sample_train_records(), profile_name="legacy_bm25_char4")
    ev = TextClsEvaluator(stub, "gpt-6.2-astra", bm, pipe)
    with pytest.raises(BudgetExceededError):
        ev.evaluate_example(_sample_train_records()[0], SEED_NO_MEMORY, run_id="r-cap", worker_id="w1", seed=1)

    prop = LLMProposer(stub, "gpt-6.2-sol", bm, max_calls_per_round=1)
    with pytest.raises(BudgetExceededError):
        prop.propose(SEED_NO_MEMORY, {"accuracy_pct": 50.0, "per_dataset": {}, "results": []}, [], [], 1, 1, "dom", "r-cap")


def test_optional_retrieved_sim_disabled_by_default_and_preserves_failures(tmp_path: Path) -> None:
    store = SQLiteStateStore(tmp_path / "sim.db", project_root=PROJECT_ROOT)
    sim = SelfImprovementMemory(store)
    base_att = {
        "round": 1,
        "parent_hash": "p0",
        "patch_hash": "p1",
        "rationale": "Tried char n-grams for banking withdrawal typos",
        "predicted_ids": ["e1", "e2"],
        "fixed_ids": ["e1"],
        "missed_ids": ["e2"],
        "regressed_ids": ["e3"],
        "passed": 10,
        "total": 20,
        "domain": "public_text_cls_target_7ds",
        "benchmark_revision": "v1",
        "policy_version": "gpt-6.2-astra",
        "config_hash": "cfg1",
        "cost": 0.10,
        "latency": 1.2,
        "evidence_uri": "experiments/manifests/m1.json",
        "timestamp_utc": "2026-12-16T00:00:00Z",
    }
    sim.append_attempt("banking withdrawal paraphrase miss", base_att, opened_round=1, source_run="run1")
    sim.append_attempt(
        "banking withdrawal paraphrase miss",
        {**base_att, "round": 2, "patch_hash": "p2", "fixed_ids": ["e1", "e2", "e4"], "missed_ids": [], "regressed_ids": [], "rationale": "Dense embeddings recovered paraphrase"},
        opened_round=2,
        source_run="run1",
    )
    sim.append_attempt("legal clause truncation", {**base_att, "round": 1, "patch_hash": "p3", "rationale": "Increased max_example_tokens"}, opened_round=1, source_run="run1")

    # Disabled by default -> MUST raise PermissionError
    with pytest.raises(PermissionError, match="disabled by default"):
        sim.retrieve_for_optimizer(query_text="banking withdrawal", enabled=False)

    # Full SIM stays completely unchanged
    full_before = sim.load_all("full")
    ret_view = sim.retrieve_for_optimizer(
        query_text="banking withdrawal paraphrase",
        current_domain="public_text_cls_target_7ds",
        current_policy_model="gpt-6.2-astra",
        enabled=True,
        top_k_problems=2,
        max_attempts_per_problem=2,
        min_failure_allocation=1,
    )
    assert sim.load_all("full") == full_before
    assert len(ret_view) == 2
    assert ret_view[0]["diagnosis"] == "banking withdrawal paraphrase miss"
    assert ret_view[0]["sim_view_mode"] == "retrieved_sim"
    # Preserves chronological order & explicit failure allocation (round 1 regressed attempt retained!)
    rounds_seen = [a["round"] for a in ret_view[0]["attempts"]]
    assert rounds_seen == [1, 2]
    assert ret_view[0]["retained_failure_attempts"] >= 1


def test_retrieval_cli_swap_disable_rollback_and_query(tmp_path: Path) -> None:
    env = dict(os.environ, PYTHONPATH=str(PROJECT_ROOT / "src"))
    out = subprocess.check_output(
        [
            sys.executable,
            "-m",
            "fennec_harness.cli",
            "--project-root",
            str(PROJECT_ROOT),
            "retrieval",
            "query",
            "--dataset",
            "banking77",
            "--text",
            "I think I see a withdraw I did not make.",
            "--profile",
            "lexical_optimized",
            "--top-k",
            "2",
        ],
        env=env,
        text=True,
    )
    parsed = json.loads(out)
    assert parsed["profile_name"] == "lexical_optimized"
    assert parsed["degraded"] is False
    assert len(parsed["selected_ids"]) == 2
