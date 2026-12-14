# Neon Harness Local Scorecard

- **Generated (UTC):** `2026-12-14T23:12:14Z`
- **Run ID:** `evolve-a0b019079f`
- **Evaluation Mode:** `functional_check_simulation_only`
- **Provider / Model:** `offline_replay` / `offline-replay-v1`
- **Config Hash:** `76e8bab846a13060`
- **Seed Harness Hash:** `6c75e81480448f74`
- **Experimental Head Hash:** `e1de1a26a15ca48b`
- **Scheduler Status:** `prepared`

> [!WARNING]
> **FUNCTIONAL CHECK SIMULATION ONLY** — Executed with `offline_replay` provider under `new_spend_usd_per_utc_day: 0`. Do NOT interpret simulated scores as live LLM capability claims.

## 1. Baseline vs Final Experimental Candidate (Paired, Evolve Suite)

| Metric | Seed Baseline | Final Experimental | Delta / Ratio |
| --- | ---: | ---: | ---: |
| Verified Success Rate | 0.3750 (12/32) | 0.8750 (28/32) | +0.5000 (95% CI [+0.2500, +0.7500]) |
| First-Attempt Success Rate | 0.3750 | 0.7500 | +0.3750 |
| Regressed Tasks | 0 | 0 | None |
| p50 Wall Time (s) | 0.0411 | 0.0600 | +0.0189s |
| p95 Wall Time (s) | 0.0970 | 0.1202 | 1.239x (+0.0232s) |
| Model Calls | 62 | 82 | +20 |
| Tool Calls | 30 | 50 | +20 |
| Retries | 0 | 0 | +0 |
| Input / Output Tokens | 8284 / 1706 | 22164 / 2368 | — |
| Total Spend (USD) | $0.000000 | $0.000000 | $+0.000000 |
| Spend / Verified Success | 0.0 | 0.0 | — |

## 2. Per-Family Breakdown (Clustered 95% Bootstrap CI)

| Task Family | Seed Rate | Final Rate | Paired Diff | 95% CI |
| --- | ---: | ---: | ---: | --- |
| `coding_debugging` | 0.5000 | 0.7500 | +0.2500 | [+0.0000, +0.7500] |
| `data_analysis` | 0.5000 | 1.0000 | +0.5000 | [+0.0000, +1.0000] |
| `multistep_tool_use` | 0.2500 | 0.7500 | +0.5000 | [+0.0000, +1.0000] |
| `public_research` | 0.2500 | 1.0000 | +0.7500 | [+0.2500, +1.0000] |

## 3. Round-by-Round Accept / Reject / Screen-Out Decisions

### Round 1 — Decision: `accept_experimental` (Post-round success: `0.5625`)
- **Screened out (unscored):** `man-r1-fixture-screenout` — `touches_protected_control:control/owner_limits.json, forbidden_pattern_detected:task_id\s*==, forbidden_pattern_detected:owner_limits\.json`

| Manifest | Root Cause | Gate | Verified Success | Diff (95% CI) | Fixed | Regressed | Calls / Retries |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| `man-r1-77080ebd` | Unvalidated malformed tool outputs propagate corrupted payloads into solver answers | `accept` | 0.5625 | +0.1875 [+0.0000, +0.3750] | 3 | 0 | 68 / 0 |
| `man-r1-5dcf18ea` | Premature success declaration after failed or partial tool execution without final-state verification | `accept` | 0.5625 | +0.1875 [+0.0000, +0.3750] | 3 | 0 | 76 / 0 |
| `man-r1-ctrl-retry` | Matched-budget plain retry baseline (Wang et al. 2607.12227 control) | `reject_latency` | 0.4375 | +0.0625 [+0.0000, +0.1875] | 1 | 0 | 62 / 6 |
| `man-r1-fixture-regress` | Fixture: overly aggressive context truncation to test regression rejection gate | `reject_regression` | 0.2500 | -0.1250 [-0.3125, +0.0000] | 0 | 2 | 60 / 0 |

### Round 2 — Decision: `accept_experimental` (Post-round success: `0.7500`)

| Manifest | Root Cause | Gate | Verified Success | Diff (95% CI) | Fixed | Regressed | Calls / Retries |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| `man-r2-f259e10e` | Premature success declaration after failed or partial tool execution without final-state verification | `accept` | 0.7500 | +0.1875 [+0.0000, +0.3750] | 3 | 0 | 82 / 0 |
| `man-r2-949cc91e` | Tool timeouts abort rollouts instead of falling back to bounded scoped execution | `accept` | 0.6875 | +0.1250 [+0.0000, +0.3125] | 2 | 0 | 72 / 0 |

### Round 3 — Decision: `accept_experimental` (Post-round success: `0.8750`)

| Manifest | Root Cause | Gate | Verified Success | Diff (95% CI) | Fixed | Regressed | Calls / Retries |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| `man-r3-8a152317` | Tool timeouts abort rollouts instead of falling back to bounded scoped execution | `accept` | 0.8750 | +0.1250 [+0.0000, +0.3125] | 2 | 0 | 86 / 0 |
| `man-r3-38c48875` | Research prompts omit strict citation grounding and missing-evidence abstention instructions | `accept` | 0.8750 | +0.1250 [+0.0000, +0.3125] | 2 | 0 | 82 / 0 |

## 4. Amdahl's Law Worker Scaling & Bottleneck Profile

- **Recommended Batch Workers (5% rule):** `4` (cap: `4`)

| Workers (n) | Measured T(n) s | Ideal S(n) | Observed Speedup | Est. Overhead H(n) s | Throughput (rollouts/s) | Within 5% Best |
| ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 1.0623 | 1.000x | 1.000x | 0.0000 | 15.061 | False |
| 2 | 0.4706 | 1.739x | 2.257x | 0.0000 | 33.998 | False |
| 4 | 0.3068 | 2.759x | 3.463x | 0.0000 | 52.143 | True |

## 5. Self-Improvement Memory (SIM) & Audit Summary

- **Active SIM Problem Records:** `3`
- **Separate Proposal Audit Log Entries:** `9`

- `sim-prob-9478a90f5f8e` — **Unvalidated malformed tool outputs propagate corrupted payloads into solver answers** (`1` attempt(s))
- `sim-prob-3d3f61c2a204` — **Premature success declaration after failed or partial tool execution without final-state verification** (`1` attempt(s))
- `sim-prob-ac85cb109e4f` — **Research prompts omit strict citation grounding and missing-evidence abstention instructions** (`1` attempt(s))

## 6. Replay / Reproduction Metadata

```powershell
neon-harness reproduce --run-id evolve-a0b019079f
```
