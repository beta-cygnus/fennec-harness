# Live Finalist Retrieval Scorecard — Frozen `gpt-6.2-astra` + Verified `gpt-6.2-sol` Optimizer

- **Generated (UTC):** `2026-12-16T01:18:26Z`
- **Evaluation Mode:** `live_model_finalist_retrieval_benchmark` (`is_functional_simulation: false`, `held_out_accessed: false`)
- **Split:** `public_text_cls/target/evolve (n=42, 7 datasets)` (frozen prompts, frozen rubrics, zero replay reuse)
- **Outer Coordinator:** `gemini-4-neon` (host session)
- **Policy Solver:** requested=`gpt-6.2-astra` | verified=`gpt-6.2-astra-2026-11-17` (frozen)
- **Inner Optimizer:** requested=`gpt-6.2-sol` | verified=`gpt-6.2-sol-2026-11-17` (`verified_live_azure`, 1 call/round, cost `$0.0564`)
- **Total Live Spend:** `$0.7106` (Daily remaining: `$24.2894` / `$25.00`)
- **Promotion Decision:** **`hybrid_word_dense_minmax`** (pre-declared gate: `>= +2.0` pts gain, worst dataset `>= -17.0` pts, tokens `<= 1.15x`, retrieval p95 `<= 50 ms`, RAM `<= 2048 MB`, `0` degraded queries)

## 1. Live `gpt-6.2-astra` Classification Accuracy, Cost, Latency & Resource Summary

| Finalist | Micro Acc | Macro Acc | Passed | Gain vs Legacy | Paired 95% CI (pts) | Worst Dataset Diff | Mean In Tokens | Live Cost | Solver p95 (s) | Ret p95 (ms) | Peak RAM (MB) | Degraded | Gate |
| --- | ---: | ---: | ---: | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `legacy_bm25_char4` | **66.67%** | 66.67% | 28/42 | baseline | — | — | 362.6 | $0.1436 | 4.00 | 0.96 | 62.7 | 0 | baseline |
| `lexical_optimized` | **69.05%** | 69.05% | 29/42 | +2.38 pts | [+0.00, +7.14] | `ag_news` (+0.0) | 369.5 | $0.1446 | 2.49 | 1.88 | 69.2 | 0 | **PASS** |
| `dense_only_balanced_q2` | **66.67%** | 66.67% | 28/42 | +0.00 pts | [+0.00, +0.00] | `ag_news` (+0.0) | 362.6 | $0.1421 | 2.82 | 11.89 | 251.2 | 0 | experimental |
| `hybrid_word_dense_minmax` | **69.05%** | 69.05% | 29/42 | +2.38 pts | [+0.00, +7.14] | `ag_news` (+0.0) | 356.6 | $0.1399 | 2.32 | 13.04 | 252.4 | 0 | **PASS** |
| `no_memory_zero_shot_ref` | **66.67%** | 66.67% | 28/42 | +0.00 pts | [+0.00, +0.00] | `ag_news` (+0.0) | 191.1 | $0.0840 | 2.91 | 0.63 | 80.1 | 0 | experimental |

## 2. Per-Dataset Live `gpt-6.2-astra` Accuracy (Target Evolve, `n=6` per dataset)

| Dataset | `legacy_bm25_char4` | `lexical_optimized` | `dense_only_balanced_q2` | `hybrid_word_dense_minmax` |
| --- | ---: | ---: | ---: | ---: |
| `ag_news` | 100.0% | 100.0% | 100.0% | 100.0% |
| `amazon5` | 33.3% | 33.3% | 33.3% | 33.3% |
| `banking77` | 83.3% | 83.3% | 83.3% | 83.3% |
| `financial_phrasebank` | 66.7% | 83.3% | 66.7% | 83.3% |
| `go_emotions` | 16.7% | 16.7% | 16.7% | 16.7% |
| `scitail` | 100.0% | 100.0% | 100.0% | 100.0% |
| `tweeteval_hate` | 66.7% | 66.7% | 66.7% | 66.7% |

## 3. Live `gpt-6.2-sol` Optimizer Verification (1 Bounded Call)

- **Requested:** `gpt-6.2-sol` → **Verified Azure Model ID:** `gpt-6.2-sol-2026-11-17`
- **Proposals returned:** `2` | **Screening:** `[{"manifest_id": "tc-r1-p1-98dac8", "patch": {"dataset_rubrics": {"amazon5": "Infer the overall rating from the balance and severity of the review. Use 3_star for mixed or qualified assessments with meaningful positives or remaining utility, 2_star for predominantly negative assessments short of outright rejection, and 1_star for severe failure or clear rejection. Do not let one strongly worded complaint determine the rating.", "banking77": "Choose compromised_card when the central concern is suspected unauthorized access or use. Choose card_payment_not_recognised when the user mainly asks about an unfamiliar card charge without expressing broader concern about compromise.", "financial_phrasebank": "Judge the reported financial implications for the focal company. Routine announcements and precautionary actions are neutral unless the text establishes a favorable or unfavorable business impact.", "go_emotions": "Label the emotion the author expresses, not an emotion attributed to someone else or merely suggested by a loaded word. Use neutral for descriptions, observations, or preferences that do not clearly express a labeled emotion. If multiple emotions are present, choose the one most clearly expressed by the author.", "tweeteval_hate": "Use hate for attacks on women or immigrants as groups, or on individuals because of that group membership. Profanity, personal insults, and slurs alone do not establish that the attack is directed at a benchmark target on that basis."}}, "screen_passed": true, "reasons": []}, {"manifest_id": "tc-r1-p2-25c596", "patch": {"class_balanced_quota": 2, "contrastive_ordering": true}, "screen_passed": true, "reasons": []}]`
