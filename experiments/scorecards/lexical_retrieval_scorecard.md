# Phase 1 Lexical Retrieval Scorecard (Frozen Before Dense Comparisons)

- **Generated (UTC):** `2026-12-16T01:01:31Z`
- **Evaluation Mode:** `offline_evolve_retrieval_diagnostics` (zero API spend, `held_out_accessed: false`)
- **Legacy Exact Parity Check:** `78/78` exact prompt & ID matches (`True`)
- **Evolve Partitioning:** `evolve_tune` (`n=39`) for parameter screening → untouched `evolve_confirm` (`n=39`) for confirmation across all 10 datasets
- **Frozen Phase 1 Lexical Champion:** `char_5gram_pruned_cap4` (previous champion `legacy_bm25_char4` retained atomically for 1-command rollback)

> **Metric note:** Offline retrieval metrics report same-class exemplar retrieval diagnostics on `evolve` (`kNN-Acc` = rank-weighted exemplar class vote; `Hit@K` = at least one same-class training exemplar retrieved; `P@1` = rank-1 class match). True end-to-end classification accuracy requires live `gpt-6.2-astra` evaluation on finalists.

## 1. Evolve-Tune Ablation Matrix (Word BM25/BM25F, Char 3/4/5-grams, Fusion, Routing & Selection)

| Candidate | Group | Macro kNN-Acc | Macro Hit@K | Macro P@1 | Mean Tokens | p95 Latency (ms) | Build (ms) | Index RAM (KB) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `legacy_bm25_char4` | `baseline` | 46.67% | 75.00% | 46.67% | 250.4 | 1.416 | 120.37 | 3881.5 |
| `word_legacy_default` | `word_bm25` | 38.33% | 80.00% | 35.00% | 257.3 | 1.787 | 22.16 | 707.9 |
| `word_norm_k12_b65` | `word_bm25` | 41.67% | 81.67% | 38.33% | 258.2 | 1.885 | 30.57 | 734.0 |
| `word_bm25f_k12_b65` | `word_bm25` | 41.67% | 81.67% | 38.33% | 255.2 | 1.817 | 27.92 | 768.1 |
| `word_bm25f_k09_b50` | `word_bm25` | 43.34% | 83.33% | 36.67% | 264.6 | 1.809 | 26.12 | 768.1 |
| `char_3gram` | `char_ngram` | 53.33% | 70.00% | 45.00% | 275.0 | 3.733 | 109.70 | 2098.5 |
| `char_4gram` | `char_ngram` | 48.33% | 71.67% | 46.67% | 260.6 | 3.117 | 193.68 | 3626.1 |
| `char_5gram` | `char_ngram` | 55.00% | 78.33% | 55.00% | 252.7 | 3.500 | 207.24 | 5014.9 |
| `char_5gram_pruned_cap4` **★** | `char_ngram` | 55.00% | 78.33% | 55.00% | 252.7 | 2.904 | 207.14 | 4990.4 |
| `char_345_pruned_cap4` | `char_ngram` | 46.67% | 71.67% | 43.33% | 260.7 | 6.109 | 645.36 | 10801.3 |
| `char_34_pruned_cap4` | `char_ngram` | 48.33% | 68.33% | 45.00% | 267.7 | 4.828 | 311.61 | 5724.0 |
| `fusion_bm25f_char5_rrf` | `fusion` | 45.00% | 83.33% | 43.33% | 260.0 | 3.742 | 267.94 | 5758.5 |
| `fusion_bm25f_char5_minmax` | `fusion` | 48.33% | 78.33% | 45.00% | 258.6 | 4.788 | 273.37 | 5758.5 |
| `fusion_bm25f_char5_qroute` | `fusion` | 45.00% | 83.33% | 43.33% | 262.4 | 4.624 | 282.03 | 5758.5 |
| `fusion_raw_sum` | `fusion` | 46.67% | 78.33% | 43.33% | 263.9 | 10.372 | 790.89 | 11569.4 |
| `fusion_rrf_static` | `fusion` | 51.67% | 76.67% | 48.33% | 263.3 | 7.340 | 761.52 | 11569.4 |
| `fusion_minmax_static` | `fusion` | 50.00% | 76.67% | 45.00% | 260.9 | 8.296 | 802.47 | 11569.4 |
| `fusion_zscore_static` | `fusion` | 48.33% | 73.33% | 45.00% | 261.3 | 7.982 | 818.91 | 11569.4 |
| `fusion_minmax_qroute` | `fusion` | 41.67% | 75.00% | 38.33% | 259.0 | 7.174 | 687.84 | 11569.4 |
| `fusion_rrf_qroute` | `fusion` | 48.33% | 76.67% | 45.00% | 260.8 | 7.255 | 640.29 | 11569.4 |
| `lex_opt_dedup_mmr` | `selection` | 43.33% | 78.33% | 38.33% | 258.3 | 7.162 | 797.98 | 11569.4 |
| `lex_opt_balanced_q2` | `selection` | 38.33% | 85.00% | 38.33% | 259.8 | 7.317 | 752.80 | 11569.4 |
| `lex_opt_adaptive_k` | `selection` | 38.33% | 78.33% | 38.33% | 214.8 | 5.437 | 740.89 | 11569.4 |
| `lex_opt_rrf_balanced_q2` | `selection` | 45.00% | 78.33% | 45.00% | 263.1 | 7.783 | 776.26 | 11569.4 |
| `lex_opt_char345_mmr90_q2` | `selection` | 35.00% | 83.33% | 35.00% | 269.7 | 7.948 | 762.34 | 11569.4 |

## 2. Untouched Evolve-Confirm & Full Evolve Comparison (Finalists vs Legacy Baseline)

| Profile | Confirm kNN-Acc | Confirm Hit@K | Full Evolve kNN-Acc | Full Evolve Hit@K | Mean Tokens | p95 (ms) | Index RAM (KB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `legacy_bm25_char4` | 38.33% | 73.34% | **42.50%** | **74.17%** | 249.2 | 1.049 | 3881.5 |
| `word_bm25f_k09_b50` | 41.67% | 81.67% | **42.50%** | **82.50%** | 263.4 | 2.483 | 768.1 |
| `char_5gram` | 45.00% | 73.34% | **50.00%** | **75.83%** | 251.9 | 2.955 | 5014.9 |
| `char_5gram_pruned_cap4` | 45.00% | 73.34% | **50.00%** | **75.83%** | 251.9 | 3.052 | 4990.4 |

## 3. Paired Bootstrap 95% CIs (`tune_winner` minus `legacy_bm25_char4`)

- **Evolve-Confirm kNN-Acc:** `+5.13` pts, 95% CI `[-5.13, +15.38]` (`n=39`)
- **Evolve-Confirm Hit@K:** `+0.00` pts, 95% CI `[+0.00, +0.00]` (`n=39`)
- **Full Evolve kNN-Acc:** `+5.13` pts, 95% CI `[-2.60, +15.38]` (`n=78`)
- **Full Evolve Hit@K:** `+1.28` pts, 95% CI `[+0.00, +3.85]` (`n=78`)

## 4. Per-Dataset Full Evolve Breakdown (Legacy vs Frozen Lexical Champion)

| Dataset | Legacy kNN-Acc | Champion kNN-Acc | Legacy Hit@K | Champion Hit@K |
| --- | ---: | ---: | ---: | ---: |
| `ag_news` | 50.0% | **50.0%** | 83.3% | **83.3%** |
| `amazon5` | 50.0% | **50.0%** | 83.3% | **83.3%** |
| `banking77` | 33.3% | **33.3%** | 33.3% | **33.3%** |
| `financial_phrasebank` | 16.7% | **50.0%** | 66.7% | **83.3%** |
| `go_emotions` | 33.3% | **50.0%** | 50.0% | **50.0%** |
| `ledgar_legal` | 41.7% | **33.3%** | 50.0% | **50.0%** |
| `qnli_source` | 33.3% | **41.7%** | 100.0% | **100.0%** |
| `scitail` | 33.3% | **50.0%** | 83.3% | **83.3%** |
| `symptom2disease` | 66.7% | **58.3%** | 91.7% | **91.7%** |
| `tweeteval_hate` | 66.7% | **83.3%** | 100.0% | **100.0%** |

## 5. Reference Traced Example (`target-banking77-evo-000`)

- **Gold Label:** `cash_withdrawal_not_recognised`
- **Legacy Top-4 Labels:** `['card_payment_not_recognised', 'exchange_via_app', 'atm_support', 'compromised_card']` (Hit@K=`0.0`)
- **Frozen Lexical Champion Top-4 Labels:** `['card_payment_not_recognised', 'exchange_via_app', 'atm_support', 'compromised_card']` (Hit@K=`0.0`)

## 6. Frozen Lexical Champion Configuration

```json
{
  "base_profile": "lexical_char_only",
  "profile_overrides": {},
  "harness_overrides": {
    "char_ngram_sizes": [
      5
    ],
    "char_tf_cap": 4,
    "char_max_df_ratio": 0.85,
    "bm25_k1": 1.2,
    "bm25_b": 0.65,
    "dedup_jaccard_cutoff": 1.0,
    "mmr_lambda": 1.0,
    "top_k": 4
  },
  "group": "char_ngram"
}
```
