# Fennec Harness Local Scorecard

- **Generated (UTC):** `2026-12-14T23:59:17Z`
- **Run ID:** `evolve-b09cc7f278`
- **Evaluation Mode:** `live_model_evaluation`
- **Provider / Model:** `azure_openai` / `gpt-5.4-mini`
- **Config Hash:** `68a91dc2c819727e`
- **Seed Harness Hash:** `962918cb00bbac6c`
- **Experimental Head Hash:** `f8fb4eeb5263d084`
- **Scheduler Status:** `prepared`

> [!NOTE]
> **LIVE MODEL EVALUATION** — Executed against real provider API.

## 1. Baseline vs Final Experimental Candidate (Paired, Evolve Suite)

| Metric | Seed Baseline | Final Experimental | Delta / Ratio |
| --- | ---: | ---: | ---: |
| Verified Success Rate | 0.9062 (29/32) | 1.0000 (32/32) | +0.0938 (95% CI [+0.0000, +0.2500]) |
| First-Attempt Success Rate | 0.7188 | 0.7812 | +0.0624 |
| Regressed Tasks | 0 | 0 | None |
| p50 Wall Time (s) | 3.2427 | 3.5610 | +0.3183s |
| p95 Wall Time (s) | 6.0186 | 6.3546 | 1.056x (+0.3360s) |
| Model Calls | 93 | 95 | +2 |
| Tool Calls | 65 | 66 | +1 |
| Retries | 0 | 0 | +0 |
| Input / Output Tokens | 43597 / 3025 | 44423 / 3042 | — |
| Total Spend (USD) | $0.052182 | $0.052970 | $+0.000788 |
| Spend / Verified Success | 0.001799 | 0.001655 | — |

## 2. Per-Family Breakdown (Clustered 95% Bootstrap CI)

| Task Family | Seed Rate | Final Rate | Paired Diff | 95% CI |
| --- | ---: | ---: | ---: | --- |
| `coding_debugging` | 0.7500 | 1.0000 | +0.2500 | [+0.0000, +0.7500] |
| `data_analysis` | 1.0000 | 1.0000 | +0.0000 | [+0.0000, +0.0000] |
| `multistep_tool_use` | 1.0000 | 1.0000 | +0.0000 | [+0.0000, +0.0000] |
| `public_research` | 0.8750 | 1.0000 | +0.1250 | [+0.0000, +0.3750] |

## 3. Round-by-Round Accept / Reject / Screen-Out Decisions

### Round 1 — Decision: `accept_experimental` (Post-round success: `1.0000`)

| Manifest | Root Cause | Gate | Verified Success | Diff (95% CI) | Fixed | Regressed | Calls / Retries |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| `man-r1-cee9cdf7` | Multi-step tool loops exhaust max_steps on a tool call without issuing a final tool-free synthesis turn | `accept` | 1.0000 | +0.0938 [+0.0000, +0.2500] | 2 | 0 | 95 / 0 |
| `man-r1-18c523e2` | Research prompts omit strict citation grounding and missing-evidence abstention instructions | `reject_weak_evidence` | 0.9375 | +0.0312 [+0.0000, +0.0938] | 1 | 0 | 92 / 0 |

## 4. Amdahl's Law Worker Scaling & Bottleneck Profile

- **Recommended Batch Workers (5% rule):** `4` (cap: `4`)

| Workers (n) | Measured T(n) s | Ideal S(n) | Observed Speedup | Est. Overhead H(n) s | Throughput (rollouts/s) | Within 5% Best |
| ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 1.0623 | 1.000x | 1.000x | 0.0000 | 15.061 | False |
| 2 | 0.4706 | 1.739x | 2.257x | 0.0000 | 33.998 | False |
| 4 | 0.3068 | 2.759x | 3.463x | 0.0000 | 52.143 | True |

## 5. Self-Improvement Memory (SIM) & Audit Summary

- **Active SIM Problem Records:** `4`
- **Separate Proposal Audit Log Entries:** `11`

- `sim-prob-280c8e65080b` — **Multi-step tool loops exhaust max_steps on a tool call without issuing a final tool-free synthesis turn** (`1` attempt(s))
- `sim-prob-9478a90f5f8e` — **Unvalidated malformed tool outputs propagate corrupted payloads into solver answers** (`1` attempt(s))
- `sim-prob-3d3f61c2a204` — **Premature success declaration after failed or partial tool execution without final-state verification** (`1` attempt(s))
- `sim-prob-ac85cb109e4f` — **Research prompts omit strict citation grounding and missing-evidence abstention instructions** (`1` attempt(s))

## 6. Replay / Reproduction Metadata

```powershell
fennec-harness reproduce --run-id evolve-b09cc7f278
```
