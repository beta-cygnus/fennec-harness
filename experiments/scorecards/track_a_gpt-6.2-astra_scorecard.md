# Track A Live Public-Benchmark Scorecard — `gpt-6.2-astra`

- **Generated (UTC):** `2026-12-15T06:11:00Z`
- **Evaluation Mode:** `live_model_evaluation` (`is_functional_simulation: false`)
- **Policy Model:** `gpt-6.2-astra` (frozen weights)
- **Optimizer (Proposer/Selector):** `gpt-5.4-mini`
- **Budget / Search Scale:** `3` rounds × `2` proposals/round | Source: `{'train_memory': 360, 'evolve': 36, 'held_out': 36}` | Target: `{'train_memory': 700, 'evolve': 42, 'held_out': 42}`
- **Total Live Study Spend:** `$3.7963` (Daily cap: `$25.00`)

## 1. Source RSI (3 Public Datasets: Symptom2Disease, LexGLUE LEDGAR, QNLI)

- **Seed (`NoMemory`) Held-Out:** `83.33%` → **Evolved (`H_S`) Held-Out:** `83.33%` (`+0.00` pts, 95% CI `[+0.00, +0.00]` pts, spend `$0.6587`)

## 2. Target 4-Arm CRSI Transfer (7 Public Yu et al. Table 4 Datasets)

| Condition | Starting Harness | SIM Mode | Held-Out Before | Held-Out After | Target Gain | 95% Paired CI (After-Before) | Source Retention | Stage Spend (USD) |
| --- | --- | --- | ---: | ---: | ---: | --- | ---: | ---: |
| **Cold Start** | `H_0 (NoMemory)` | `none` | 78.57% | **73.81%** | -4.76 pts | [-11.90, +0.00] | 83.33% | $0.9193 |
| **Harness Transfer** | `H_S (Source Evolved)` | `none` | 73.81% | **76.19%** | +2.38 pts | [+0.00, +7.14] | 83.33% | $0.7998 |
| **Problem-Only Memory** | `H_S (Source Evolved)` | `diagnoses_only` | 73.81% | **73.81%** | +0.00 pts | [+0.00, +0.00] | 83.33% | $0.4899 |
| **Full SIM** | `H_S (Source Evolved)` | `full` | 73.81% | **76.19%** | +2.38 pts | [-11.96, +16.67] | 83.33% | $0.7560 |

## 3. Head-to-Head Paired Contrasts on Target Held-Out (Clustered 95% Bootstrap CI)

| Comparison | Mean Diff (pts) | 95% Bootstrap CI (pts) | Clusters (n) |
| --- | ---: | --- | ---: |
| `Full_SIM_minus_Harness_Transfer` | +0.00 | [-14.29, +14.29] | 42 |
| `Full_SIM_minus_Cold_Start` | +2.38 | [-14.29, +19.05] | 42 |
| `Full_SIM_minus_Problem_Only` | +2.38 | [-11.96, +16.67] | 42 |
| `Harness_Transfer_minus_Cold_Start` | +2.38 | [-7.14, +11.90] | 42 |

## 4. Reference Comparison Against Yu et al. (`arXiv:2611.18856v2` Table 5, NoMemory Text Cls)

| System / Policy | Benchmark Scope | Cold Start (After) | Harness Transfer (After) | Problem-Only (After) | Full SIM (After) | Full SIM vs HT |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| **Yu et al. Table 5 (`Gemini 3.8 Flash`)** | 3 src → 8 target (`500` held-out × 5 rollouts, 10 rounds) | 72.00% | 71.00% | 73.40% | **73.60%** | +2.60 pts |
| **This Run (`gpt-6.2-astra`)** | 3 src → 7 target (`42` held-out × 1 rollout, `3` rounds) | 73.81% | 76.19% | 73.81% | **76.19%** | +0.00 pts |

> **Methodological note:** External Yu et al. Table 5 numbers use Gemini 3.8 Flash on 500 held-out examples over 10 rounds (`N=10, k=5, 5` rollouts) including SciCite; our Track A study evaluates `gpt-6.2-astra` on 42 disjoint public held-out examples across 7 of those 8 datasets over 3 rounds (`N=3, k=2`) under the `$25/day` cap. Compare internal 4-arm paired differences directly; treat cross-paper absolutes as external reference context only.

## 5. Per-Dataset Held-Out Accuracy (Final Retained Harnesses)

| Dataset | Cold Start | Harness Transfer | Problem-Only | Full SIM |
| --- | ---: | ---: | ---: | ---: |
| `ag_news` | 100.0% | 100.0% | 100.0% | **100.0%** |
| `amazon5` | 50.0% | 66.7% | 66.7% | **66.7%** |
| `banking77` | 100.0% | 100.0% | 100.0% | **100.0%** |
| `financial_phrasebank` | 83.3% | 83.3% | 83.3% | **83.3%** |
| `go_emotions` | 50.0% | 50.0% | 50.0% | **50.0%** |
| `scitail` | 83.3% | 83.3% | 83.3% | **100.0%** |
| `tweeteval_hate` | 50.0% | 50.0% | 33.3% | **33.3%** |

## 6. Scientific Audit & Honest Diagnostics

1. **Why Source RSI retained `H_0` (`83.33% -> 83.33%`):** In all 3 Source RSI rounds, the LLM proposer (`gpt-5.4-mini`) proposed BM25/hybrid retrieval bundles touching `5–6` config keys, which our pre-execution complexity screener (`max_keys=4`) rejected unscored (`excessive_complexity`). Consequently `H_S == H_0` and Source SIM `M_S` was empty entering Target RSI — meaning Target `full_sim` measured **within-target SIM** rather than inherited source-to-target SIM transfer.
2. **Stochastic variance on 1 rollout (`gpt-6.2-astra`):** Because `gpt-6.2-astra` runs with fixed default sampling temperature on Azure OpenAI v1, the identical `NoMemory` harness scored `78.57%`, `73.81%`, and `76.19%` across repeated single-rollout evaluations (`±2.4–4.8` pts on `n=42`). This directly validates Yu et al.'s `5 rollouts/task` design and Wang et al.'s (`arXiv:2607.12227`) variance controls.
3. **Overfitting vs. retention observed:** `Cold Start` gained `+7.14` pts on evolve (`66.67% -> 73.81%`) but dropped `-4.76` pts on held-out (`78.57% -> 73.81%`). `Full SIM` reached the same `73.81%` on evolve (with `0` evolve regressions in Round 2), moved held-out `73.81% -> 76.19%` (`+2.38` pts, `scitail` `83.3% -> 100.0%`), and retained `83.33%` on source held-out (`0.0` forgetting) — however, its 95% paired CI `[-11.96, +16.67]` crosses zero, so **no statistically significant SIM advantage is claimed from this single 3-round, 1-rollout pilot**.
4. **Actionable fixes before the follow-up / `claude-fable-5-2` run:** (a) raise screener `max_keys` from `4` to `6` so BM25/hybrid retrieval edits aren't blocked; (b) increase evaluation rollouts from `1` to `3` (matching Yu et al.'s variance reduction) and expand held-out sample size.
