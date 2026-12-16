# Phase 2 Local Dense & Hybrid Retrieval Scorecard (vs Frozen Lexical Champion)

- **Generated (UTC):** `2026-12-16T01:09:11Z`
- **Evaluation Mode:** `offline_evolve_dense_hybrid_local_onnx` (zero API spend, `held_out_accessed: false`, zero fallback/degraded queries)
- **Local Dense Encoder:** `BAAI/bge-small-en-v1.5` (`MIT`, rev `5c38ec7c405e`, 384-dim CLS, L2-normalized, CPU ONNX)
- **Cold Index Build (All 10 Datasets / 1,060 Train Docs):** `51.3 ms` | **Disk Footprint:** `3411.6 KB` | **Observed Peak Process RAM:** `262.4 MB` (cap `2048 MB`)
- **Top Offline Phase 2 Finalist (Selected on `evolve_tune`):** `dense_only_balanced_q2`

## 1. Full Staged Matrix (Legacy vs Frozen Lexical Champion vs Local Dense vs Hybrid)

| Candidate | Group | Tune kNN | Confirm kNN | Full Evolve kNN | Full Evolve Hit@K | Full P@1 | Tokens | p95 (ms) | Degraded |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `legacy_bm25_char4` | `baseline` | 46.67% | 38.33% | **42.50%** | **74.17%** | 42.50% | 249.2 | 1.34 | 0 |
| `lexical_word_only` | `phase1_lexical` | 43.34% | 41.67% | **42.50%** | **82.50%** | 40.83% | 263.4 | 1.80 | 0 |
| `lexical_optimized` | `phase1_frozen_champion` | 55.00% | 45.00% | **50.00%** | **75.83%** | 48.33% | 251.9 | 3.16 | 0 |
| `dense_only_cosine` | `dense_only` | 50.00% | 43.33% | **46.67%** | **80.00%** | 50.84% | 242.2 | 20.47 | 0 |
| `dense_only_l2` | `dense_only` | 50.00% | 43.33% | **46.67%** | **80.00%** | 50.84% | 242.2 | 20.51 | 0 |
| `hybrid_word_dense_rrf` | `word_plus_dense` | 46.67% | 55.00% | **50.84%** | **80.00%** | 53.33% | 255.4 | 21.08 | 0 |
| `hybrid_word_dense_minmax` | `word_plus_dense` | 51.67% | 56.67% | **54.17%** | **80.00%** | 55.83% | 246.0 | 20.52 | 0 |
| `hybrid_word_dense_qroute` | `word_plus_dense` | 51.67% | 53.33% | **52.50%** | **80.83%** | 55.83% | 247.4 | 21.75 | 0 |
| `hybrid_char5_dense_rrf` | `char_plus_dense` | 43.33% | 50.00% | **46.67%** | **81.67%** | 45.00% | 250.9 | 21.80 | 0 |
| `hybrid_char5_dense_minmax` | `char_plus_dense` | 46.67% | 45.00% | **45.83%** | **84.17%** | 49.17% | 245.9 | 22.04 | 0 |
| `hybrid_all_rrf` | `all_three` | 46.67% | 56.67% | **51.67%** | **80.00%** | 47.50% | 256.9 | 23.55 | 0 |
| `hybrid_all_minmax` | `all_three` | 48.33% | 50.00% | **49.17%** | **85.00%** | 52.50% | 248.1 | 23.44 | 0 |
| `hybrid_all_qroute` | `all_three` | 48.33% | 56.67% | **52.50%** | **83.33%** | 50.83% | 250.4 | 23.09 | 0 |
| `hybrid_all_minmax_rerank` | `rerank_and_select` | 46.67% | 53.33% | **50.00%** | **85.00%** | 53.33% | 250.3 | 22.34 | 0 |
| `dense_only_balanced_q2` **★** | `rerank_and_select` | 53.33% | 48.33% | **50.84%** | **88.33%** | 50.84% | 245.3 | 19.92 | 0 |
| `hybrid_all_balanced_q2` | `rerank_and_select` | 45.00% | 60.00% | **52.50%** | **89.17%** | 52.50% | 252.0 | 23.61 | 0 |

## 2. Paired Bootstrap 95% CIs (`dense_only_balanced_q2`)

- **vs `legacy_bm25_char4` (Full Evolve, n=78):** kNN-Acc `+8.97` pts `[+0.00, +19.23]` | Hit@K `+11.54` pts `[+1.28, +20.51]`
- **vs `lexical_optimized` (Full Evolve, n=78):** kNN-Acc `+3.85` pts `[-7.72, +16.67]` | Hit@K `+10.26` pts `[+1.28, +19.23]`
- **vs `lexical_optimized` (Untouched Confirm, n=39):** kNN-Acc `+5.13` pts `[-10.26, +20.51]` | Hit@K `+12.82` pts `[+0.00, +28.21]`

## 3. Per-Dataset Full Evolve Accuracy & Hit@K Breakdown

| Dataset | Legacy kNN | Lex-Opt kNN | Dense-Only kNN | Best Phase 2 kNN | Lex-Opt Hit@K | Best Phase 2 Hit@K |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `ag_news` | 50.0% | 50.0% | 83.3% | **66.7%** | 83.3% | **100.0%** |
| `amazon5` | 50.0% | 50.0% | 16.7% | **16.7%** | 83.3% | **83.3%** |
| `banking77` | 33.3% | 33.3% | 83.3% | **83.3%** | 33.3% | **100.0%** |
| `financial_phrasebank` | 16.7% | 50.0% | 33.3% | **50.0%** | 83.3% | **100.0%** |
| `go_emotions` | 33.3% | 50.0% | 16.7% | **16.7%** | 50.0% | **50.0%** |
| `ledgar_legal` | 41.7% | 33.3% | 41.7% | **41.7%** | 50.0% | **58.3%** |
| `qnli_source` | 33.3% | 41.7% | 33.3% | **41.7%** | 100.0% | **100.0%** |
| `scitail` | 33.3% | 50.0% | 50.0% | **50.0%** | 83.3% | **100.0%** |
| `symptom2disease` | 66.7% | 58.3% | 75.0% | **91.7%** | 91.7% | **91.7%** |
| `tweeteval_hate` | 66.7% | 83.3% | 33.3% | **50.0%** | 100.0% | **100.0%** |

## 4. Amdahl Stage Timing, Concurrency & Approximate vs Exact Index Profiling

- **Serial vs Concurrent Channels (`hybrid_all`, 78 queries):** serial=`827.5 ms` (p95 `22.79 ms`) vs concurrent=`864.2 ms` (p95 `23.53 ms`) → speedup `0.958x` (`enable_concurrent_recommended: False`)
- **Mean Per-Query Stage Breakdown (ms):** `{"channels_ms": 8.745, "fusion_ms": 0.123, "prep_ms": 0.062, "render_ms": 0.016, "rerank_ms": 0.001, "route_ms": 0.005, "select_ms": 1.372}`
- **Approximate IVF vs Exact NumPy (`banking77`, K=4):** recall@K=`1.0` | exact RAM=`160900 B` vs approx RAM=`170116 B` → exact float32 search is already sub-millisecond at `100-120` docs/dataset, so exact remains the default backend.

## 5. Reference Case (`target-banking77-evo-000`: *"I think I see a withdraw I did not make."*)

- **Legacy BM25+Char4:** top-4=`['card_payment_not_recognised', 'exchange_via_app', 'atm_support', 'compromised_card']` | Hit@K=`0.0` | kNN=`0.0`
- **Frozen Lexical Champion:** top-4=`['card_payment_not_recognised', 'exchange_via_app', 'atm_support', 'compromised_card']` | Hit@K=`0.0` | kNN=`0.0`
- **Dense-Only (`bge-small`):** top-4=`['cash_withdrawal_not_recognised', 'declined_cash_withdrawal', 'card_payment_not_recognised', 'card_payment_not_recognised']` | Hit@K=`1.0` | kNN=`1.0`
- **Best Phase 2 (`dense_only_balanced_q2`):** top-4=`['cash_withdrawal_not_recognised', 'declined_cash_withdrawal', 'card_payment_not_recognised', 'card_payment_not_recognised']` | Hit@K=`1.0` | kNN=`1.0`

## 6. Qualitative Win/Loss Case Studies

### Dense Recovers Paraphrase Missed by Lexical
- `source-symptom2disease-evo-004` (`symptom2disease`, gold=`peptic ulcer disease`): *"I've had a change in my bowel movements. They've been both constipated and diarrheal. I have no energy, no appetite, and I feel exhausted al..."* | lex=`['chicken pox', 'chicken pox', 'chicken pox', 'urinary tract infection']` | dense=`['peptic ulcer disease', 'peptic ulcer disease', 'typhoid', 'jaundice']` | hybrid=`['peptic ulcer disease', 'chicken pox', 'urinary tract infection', 'peptic ulcer disease']`
- `source-symptom2disease-evo-008` (`symptom2disease`, gold=`urinary tract infection`): *"My pee is dark and bloody and has a very bad smell. I have been having temperature fluctuations and can't sleep at night..."* | lex=`['chicken pox', 'urinary tract infection', 'chicken pox', 'jaundice']` | dense=`['urinary tract infection', 'urinary tract infection', 'diabetes', 'jaundice']` | hybrid=`['urinary tract infection', 'urinary tract infection', 'chicken pox', 'jaundice']`
- `source-ledgar_legal-evo-002` (`ledgar_legal`, gold=`Organizations`): *"The Company (a) is a corporation duly organized and validly existing under the Laws of the State of Delaware, (b) has the requisite corporat..."* | lex=`['Existence', 'Taxes', 'Disclosures', 'Organizations']` | dense=`['Organizations', 'Successors', 'Authorizations', 'Governing Laws']` | hybrid=`['Organizations', 'Existence', 'Successors', 'Authorizations']`
- `source-ledgar_legal-evo-005` (`ledgar_legal`, gold=`Waivers`): *"No waiver or course of dealing shall be established by (a) the failure or delay of Agent or any Lender to require strict performance by Obli..."* | lex=`['Survival', 'Disclosures', 'Authorizations', 'Disclosures']` | dense=`['Severability', 'Waivers', 'Amendments', 'Severability']` | hybrid=`['Authorizations', 'Disclosures', 'Severability', 'Amendments']`
- `source-ledgar_legal-evo-007` (`ledgar_legal`, gold=`Waivers`): *"The failure of either party to seek a redress for violation, or to insist upon the strict performance, of any covenant, agreement, provision..."* | lex=`['Entire Agreements', 'Waivers', 'Approvals', 'Amendments']` | dense=`['Waivers', 'Interpretations', 'Submission To Jurisdiction', 'Severability']` | hybrid=`['Waivers', 'Interpretations', 'Jurisdictions', 'Entire Agreements']`

### Lexical Preserves Exact Distinction Over Dense
- `source-symptom2disease-evo-003` (`symptom2disease`, gold=`diabetes`): *"I have rashes and skin irritations especially in the folds of my skin. My cuts and bruises don't heal very quickly either...."* | lex=`['psoriasis', 'chicken pox', 'drug reaction', 'diabetes']` | dense=`['drug reaction', 'fungal infection', 'psoriasis', 'dengue']` | hybrid=`['psoriasis', 'chicken pox', 'drug reaction', 'drug reaction']`
- `source-ledgar_legal-evo-003` (`ledgar_legal`, gold=`Binding Effects`): *"The covenants, conditions, waivers, releases and agreements contained in this Guaranty shall bind, and the benefits thereof shall inure to, ..."* | lex=`['Binding Effects', 'Successors', 'Assignments', 'Amendments']` | dense=`['Successors', 'Binding Effects', 'No Conflicts', 'Transactions With Affiliates']` | hybrid=`['Binding Effects', 'Successors', 'Assignments', 'Amendments']`
- `source-qnli_source-evo-000` (`qnli_source`, gold=`entailment`): *"Question: Who created the theme used in 1986?
Sentence: A different arrangement was recorded by Peter Howell for season 18 (1980), which was..."* | lex=`['entailment', 'entailment', 'not entailment', 'not entailment']` | dense=`['entailment', 'not entailment', 'not entailment', 'not entailment']` | hybrid=`['not entailment', 'entailment', 'not entailment', 'entailment']`
- `source-qnli_source-evo-006` (`qnli_source`, gold=`not entailment`): *"Question: What kinds of trees is Kearney Boulevard lined with?
Sentence: The roughly half-mile stretch of Kearney Boulevard between Fresno S..."* | lex=`['not entailment', 'entailment', 'not entailment', 'not entailment']` | dense=`['entailment', 'entailment', 'entailment', 'entailment']` | hybrid=`['entailment', 'entailment', 'entailment', 'not entailment']`
- `source-qnli_source-evo-010` (`qnli_source`, gold=`entailment`): *"Question: What has been characterized as Arminian theology with an emphasis on the work of the Holy Spirit?
Sentence: Wesleyan theology stan..."* | lex=`['entailment', 'not entailment', 'not entailment', 'entailment']` | dense=`['not entailment', 'not entailment', 'entailment', 'entailment']` | hybrid=`['not entailment', 'not entailment', 'entailment', 'entailment']`

### Cases Where Fusion Demotes the Best Single Channel
- `source-qnli_source-evo-000` (`qnli_source`, gold=`entailment`): *"Question: Who created the theme used in 1986?
Sentence: A different arrangement was recorded by Peter Howell for season 18 (1980), which was..."* | lex=`['entailment', 'entailment', 'not entailment', 'not entailment']` | dense=`['entailment', 'not entailment', 'not entailment', 'not entailment']` | hybrid=`['not entailment', 'entailment', 'not entailment', 'entailment']`
- `source-qnli_source-evo-006` (`qnli_source`, gold=`not entailment`): *"Question: What kinds of trees is Kearney Boulevard lined with?
Sentence: The roughly half-mile stretch of Kearney Boulevard between Fresno S..."* | lex=`['not entailment', 'entailment', 'not entailment', 'not entailment']` | dense=`['entailment', 'entailment', 'entailment', 'entailment']` | hybrid=`['entailment', 'entailment', 'entailment', 'not entailment']`
- `source-qnli_source-evo-010` (`qnli_source`, gold=`entailment`): *"Question: What has been characterized as Arminian theology with an emphasis on the work of the Holy Spirit?
Sentence: Wesleyan theology stan..."* | lex=`['entailment', 'not entailment', 'not entailment', 'entailment']` | dense=`['not entailment', 'not entailment', 'entailment', 'entailment']` | hybrid=`['not entailment', 'not entailment', 'entailment', 'entailment']`
- `target-ag_news-evo-001` (`ag_news`, gold=`Sci/Tech`): *"IBM Says Swamps Rivals in Key UNIX Computer Test IBM (IBM.N: Quote, Profile, Research) said on Thursday its workhorse commercial computers h..."* | lex=`['Business', 'World', 'Business', 'Business']` | dense=`['Sci/Tech', 'Business', 'Sci/Tech', 'Sci/Tech']` | hybrid=`['Sci/Tech', 'Business', 'Business', 'Business']`
- `target-go_emotions-evo-002` (`go_emotions`, gold=`neutral`): *"[NAME] is 110% 24/7/365 all the time Swag, I just can't fathom...."* | lex=`['neutral', 'neutral', 'neutral', 'anger']` | dense=`['annoyance', 'curiosity', 'annoyance', 'confusion']` | hybrid=`['curiosity', 'annoyance', 'annoyance', 'neutral']`

