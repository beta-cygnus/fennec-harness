# Fennec Harness — Retrieval Architecture & Optimizer Migration Notes

## 1. Role Binding & Optimizer Migration (`gpt-5.4-mini` → `gpt-6.2-sol`)

| Role | Owner | Requested Model | Notes |
| --- | --- | --- | --- |
| **Outer Coordinator** | Host Antigravity Session | `gemini-4-neon` | Unchanged per owner directive. Orchestrates code, experiments, checkpoints, and scorecards. |
| **Inner Optimizer (`proposer` / `selector`)** | Fennec Config (`config/fennec.yaml`, `run_track_a.py`) | `gpt-6.2-sol` | Migrated from `gpt-5.4-mini`. Retains strict **1-call-per-round** limit. Actual provider-returned `verified_model_id` is logged separately from requested alias (an alias is never treated as proof of identity). |
| **Track A Policy Solver** | Fennec Config | `gpt-6.2-astra` | Frozen weights (`gpt-6.2-astra-2026-11-17`, `temperature=0`, `reasoning_effort=low`). |
| **Dev Tool-Use Solver** | Fennec Config | `gpt-5.4-mini` | Frozen weights; retains its isolated `IsolatedTaskMemory`. |
| **Embedding Encoder** | Fennec Local Retrieval | `BAAI/bge-small-en-v1.5` | Independent of all four LLM roles; runs locally on CPU via `onnxruntime` + `tokenizers`. Remote embeddings are strictly disabled by default. |

- **Accounting Integrity:** Zero budget resets (`state/fennec_state.db` preserved intact). Removed `run_track_a.py`'s local `max_calls_per_run = 600` override so `control/owner_limits.json` caps (`<= $2.50/run`, `<= $25.00/UTC day`, `<= 250 calls/run_id`) govern uniformly.
- **Migration Checkpoint:** `state/optimizer_migration_checkpoint.json` + refreshed `state/latest_checkpoint.json`.

---

## 2. Four-Scope Mutation Governance (`config/mutation_registry.json`)

Enforced in code by `src/fennec_harness/retrieval/mutation_registry.py` and wired into `screen_text_cls_patch` (`src/fennec_harness/llm_sim_optimizer.py`):

1. **`per_query` (read-only runtime signals):** Channel routing, adaptive `K`, abstention (`K=0`), calibrated weights, and token allocation using ONLY the current unlabeled query and permitted corpus stats. Never persists policy changes.
2. **`per_iteration` (reversible bounded JSON diffs, `max_keys <= 4`):** Typed, range-bounded retrieval knobs (`top_k`, `candidate_depth`, `fusion_weight_*`, `rrf_k`, `min_score_threshold`, `abstain_threshold`, `adaptive_k_min_ratio`, `query_dependent_routing`, `dedup_jaccard_cutoff`, `mmr_lambda`, `class_balanced_quota`, `contrastive_ordering`, `example_order`, `max_example_tokens`, `per_example_max_chars`, `strip_boilerplate`, query-time tunable `bm25_k1`, `bm25_b`, `bm25f_primary_weight`, `bm25f_secondary_weight`).
   - Prompt/rubric keys (`system_instructions`, `dataset_rubrics`, `show_valid_labels`, `answer_first_schema`, `postprocess_fuzzy_match`) live in a separate `prompt_and_rubric` group that is **frozen** (`freeze_prompt_and_rubric=True`) whenever isolating retrieval effects.
3. **`between_series` (structural challenger rebuilds):** Adding/replacing retrievers, changing indexed fields, tokenizer, n-gram sizes, embedding model/revision/pooling, index backend, reranker, or fusion algorithm. Rejected during per-iteration optimization (`scope_escalation`).
4. **`protected` (owner-only immutable controls):** Access boundaries, split definitions, budget ceilings/accounting, screening rules, scorers, promotion tests, SIM write permissions, model identities, frozen weights, arm definitions, remote embedding enablement, and executable plugin paths.

---

## 3. Replaceable Retrieval Pipeline & Local Dense Model Selection

```text
ScopedCorpusHandle (dataset + train_memory ONLY; blocks evolve/held_out/SIM)
  → QueryPreparer (raw preserved; derived clean search view; genuine BM25F fields on qnli_source & scitail ONLY)
  → RouteSelector (static or unlabeled query-dependent weights)
  → Enabled Channels (lazy-built ONLY when enabled):
       [Word BM25 / BM25F | Char n-gram BM25 | Local ONNX EmbeddingEncoder -> Disk-Backed VectorIndex]
  → ScoreFuser (LegacyRawSum | RRF | Calibrated MinMax / Z-Score)
  → Optional Reranker (PassThrough default | LexicalOverlapReranker)
  → ContextSelector (Abstention K=0, Adaptive K, Jaccard Dedup, MMR, Class Quota, Contrastive Order)
  → PromptSafeExampleRenderer (512-token hard budget; ZERO scores/ranks/diagnostics in prompt)
```

### Local Dense Model Choice & Rationale
- **Model:** `BAAI/bge-small-en-v1.5`
- **Pinned Revision:** `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`
- **License:** MIT (open-source, zero incremental cost)
- **Why this model:** All 10 Track A datasets are English with texts capped at ≤ 1,000 chars (~200–260 tokens, well inside its 512-token window). At 384 dimensions (`133 MB` FP32 ONNX, `~262 MB` observed peak process RAM on Windows 11 with 4 CPU threads, lazy-loaded and explicitly unloaded when idle), it runs deterministically with zero PyTorch bloat and ~8× headroom below our `2048 MB` cap on a shared 32 GB PC.
- **Exact vs Approximate Index:** `ExactNumpyVectorIndex` (disk-backed float32 `.npy` + SHA-256 atomic manifests in `VersionedIndexStore`) is the default correctness reference because exact search over `100–120` training docs/dataset runs in `< 1 ms` (`1.7–3.4 MB` disk total across all 10 datasets). `OptionalApproxVectorIndex` is provided as an interchangeable adapter with `measure_recall_against_exact(...)`.
- **Fallback Safety:** Missing weights, timeouts, corrupt/stale indexes, low-memory mode, or RAM pressure automatically fall back to the validated Phase 1 lexical champion (`lexical_optimized`), log the reason, and set `degraded=True` so fallback outputs are NEVER reported as clean dense performance.

---

## 4. Reproducible Setup & Exact CLI Commands

### One-Time Local Dense Weights Setup (Free Open-Source, Zero API Spend)
```powershell
python -m pip install onnxruntime tokenizers
$env:PYTHONPATH = "src"
python -m fennec_harness.retrieval.setup_local_dense --project-root .
```

### Operational CLI Commands
```powershell
$env:PYTHONPATH = "src"

# 1. Inspect health, role verification status, and active retrieval champion
python -m fennec_harness.cli --project-root . doctor

# 2. Build versioned indexes for enabled channels (one dataset or all 10)
python -m fennec_harness.cli --project-root . retrieval build --profile hybrid_word_dense
python -m fennec_harness.cli --project-root . retrieval build --profile hybrid_word_dense --dataset banking77

# 3. Query a single unlabeled input (returns prompt-safe block + isolated diagnostics)
python -m fennec_harness.cli --project-root . retrieval query --dataset banking77 --text "I think I see a withdraw I did not make." --profile hybrid_word_dense --top-k 4

# 4. Run offline Phase 1 lexical and Phase 2 dense/hybrid benchmarks on evolve ($0 spend, zero held_out access)
python -m fennec_harness.cli --project-root . retrieval benchmark --phase phase1
python -m fennec_harness.cli --project-root . retrieval benchmark --phase phase2

# 5. Swap active retrieval profile or individual layers atomically (retains previous champion)
python -m fennec_harness.cli --project-root . retrieval swap --profile hybrid_word_dense --fuser calibrated_minmax --selector optimized_selector

# 6. Safely disable a channel (e.g., force lexical-only low-memory fallback or verify remote embeddings disabled)
python -m fennec_harness.cli --project-root . retrieval disable --channel dense_vector
python -m fennec_harness.cli --project-root . retrieval disable --channel remote_embeddings

# 7. One-command atomic rollback (champion profile OR a specific dataset/channel index generation)
python -m fennec_harness.cli --project-root . retrieval rollback --scope champion
python -m fennec_harness.cli --project-root . retrieval rollback --scope index --dataset banking77 --channel dense_vector

# 8. Run full automated unit, isolation, governance, resilience & parity tests
python -m pytest tests -v
```

### Independent `retrieved_sim` Experiment (Disabled by Default)
- Kept strictly isolated from Track A's `train_memory` and behind `sim_retrieval_experiment.enabled: false` in `config/fennec.yaml`.
- Leaves `Full SIM`, `Cold Start`, `Harness Transfer`, and `Problem-Only` completely untouched; compare `retrieved_sim` only under its own distinct arm name.
