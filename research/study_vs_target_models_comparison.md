# Study Models (`arXiv:2611.18856v2`) vs Target Models (`gpt-6.2-astra`, `claude-fable-5-2`)

> **Full-text verification:** Primary HTML of [Yu et al., `arXiv:2611.18856v2`](https://arxiv.org/html/2611.18856v2) fetched and archived at `research/fulltext/2611.18856v2.txt` on `2026-12-14 UTC` (`full_text_verified: true`). Public benchmark references for `gpt-6.2-astra` and `claude-fable-5-2` come from public November–December 2026 release/leaderboard reports (external references, not matched controls until run under identical harness/split).

## 1. Exact Models, Parameters & Benchmarks in Yu et al. (`2611.18856v2`)

### Optimization Parameters (Section 4.1 & Appendix C.1)
- **Rounds per stage:** `N = 10`
- **Candidate proposals per round:** `k = 5` (screened-out proposals receive no rollout score)
- **Evaluation rollouts per task:** `5` rollouts/task on both evolve and held-out splits (50/50 unstratified random split; failed infrastructure rollouts stay in denominator as 0)
- **Four matched conditions (Appendix C.3):** `Cold Start (H0, None)`, `Harness Transfer (HS, None)`, `Problem-Only (HS, Root Causes)`, `Full SIM (HS, Full Record updated on target)`
- **SIM Matching & Prompts (Appendix D.1–D.3):** Proposer matches diagnoses directly without an embedding/similarity model; deterministic merge on identical root-cause text; 8 prompt rules in Appendix D.2; single JSON record with `{next_id, carried_from, aliases, problems[]}`.

### Exact Models Used in Yu et al.
| Role / Experiment | Models Used | Benchmark(s) | Exact Held-Out Scores (Tables 1, 2, 3, 5, 6, 7) |
| --- | --- | --- | --- |
| Main Policy + Proposer/Selector + Workspace Judge | **Gemini 3.8 Flash** | TB2.1→TB4, Text Cls (3→8 datasets), Workspace (Harvey→JobBench/GDPval/APEX), EngDesign→Frontier-Eng | TB4 (AHE): Seed `16.36` → Cold Start `19.39` → Harness Transfer `20.61` → **Full SIM `24.85`** (+4.24 over HT). TB4 (Terminus-2, 10 paired runs, Table 3): Start `18.36` → No SIM `19.33` → **SIM `21.70`** (mean Δ `+2.36`, 95% CI `[1.05, 3.68]`, `p=0.003`). Text Cls FewShotAll: Seed `75.72` → HT `74.12` → **Full SIM `77.92`**. Workspace: Seed `73.89` → HT `85.07` → **Full SIM `87.89`**. Engineering: Seed `39.13` → HT `42.61` → **Full SIM `46.96`**. |
| Cross-Model Source Policy & Optimizer Ablation | **Claude Opus 5.5** → **Gemini 3.8 Flash** | Same 4 target benchmarks (Table 6) + TB2.1 optimizer ablation (Table 7) | Opus-evolved harness starts *below* Gemini seed in all 4 domains (`-0.60` to `-5.48` pts). Full SIM finishes highest in all 4, beating Harness Transfer by `+3.60` to `+11.33` pts (e.g., Workspace `68.41` → HT `73.42` vs **Full SIM `84.75`**; TB4 AHE `13.94` → HT `18.18` vs **Full SIM `21.82`**). As optimizer on TB2.1 (Table 7), Opus beats Gemini 3.8 Flash by `+1.06` pts on AHE (`91.28` vs `90.22`) and `+0.05` on Terminus-2 (`91.61` vs `91.56`). |
| Model-Generation Chain (Table 1) | **Gemini 2.5 Flash → 3.5 Flash → 3.8 Flash → 4 Argon** | TB2.1 held-out (45 tasks) | Seed / Fresh RSI / CRSI: `2.5 Flash` (`17.8 / 21.4 / 22.4`), `3.5 Flash` (`70.2 / 73.3 / 76.8`), `3.8 Flash` (`87.2 / 88.9 / 90.5`), `4 Argon` (`89.7 / 95.6 / 94.8`). |
| Multi-Model Shared Harness (Table 2) | **Grok 4.20 Reasoning**, **Claude Opus 5.5**, **Gemini 3.8 Flash** | 8-dataset Text Classification (`500` evolve / `500` held-out) | Shared seed `73.28` → Per-model B1 `75.20` → Unified synthesis S2 **`75.24`** → Sequential CRSI S1 `74.20` (vs single-model transfer S3: `66.84–72.24`). |

---

## 2. Side-by-Side Comparison: Study Models vs Your Target Models

| Model | In Yu et al. (`2611.18856v2`)? | Role / Tier | Public Terminal-Bench 4.0 Score (External Ref) | Public SWE-bench / Coding Ref | Standard API Pricing (In / Out per 1M) | Live Azure Probe (`jhngo-5341-resource`, 2026-12-14) |
| --- | --- | --- | --- | --- | --- | --- |
| **Gemini 3.8 Flash** | Yes (primary policy & optimizer) | Fast mid-tier Flash | `16.36%` seed → `24.85%` Full SIM (Table 5, TB4 held-out 33 tasks) | TB2.1: `87.2%` seed → `90.5%` CRSI | Low-cost Flash tier | Not on Azure catalog |
| **Claude Opus 5.5** | Yes (cross-model source, Table 2/6/7) | Prior frontier Opus | Source on TB4 (not directly printed in Table 6) | Strong optimizer (`91.28%` TB2.1 AHE) | High frontier tier | Listed in Azure catalog (`claude-opus-5-5`) |
| **Grok 4.20 Reasoning** | Yes (Table 2 shared harness) | Reasoning model | — | — | — | Listed in Azure catalog (`grok-4-20-reasoning`) |
| **GPT-6.2 Astra** (`gpt-6.2-astra`) | **No (newer Nov 2026 frontier)** | Frontier reasoning/agentic (1.05M ctx) | **`62.1% – 64.1%`** (Max effort, TB 4.0/4.1) | Agent Index v1.4 `89.7/100`, GPQA Diamond `~97.0%` | **`$8.00` / `$40.00`** (cached `$0.40`) | **LIVE OK** (`gpt-6.2-astra-2026-11-17`, HTTP 200 via `/openai/v1/chat/completions`, `3.37s`) |
| **Claude Fable 5.2** (`claude-fable-5-2`) | **No (newer Nov 2026 frontier)** | Frontier coding/agentic (Anthropic) | **`67.6%`** (Max effort, TB 4.0) | **SWE-bench Pro `93.0%`**, Multilingual `96.6%`, FrontierCode 2.0 `49.1%` | **`$8.00` / `$40.00`** (cached `$0.20`; Fast `$16/$80`) | **BLOCKED (Deployment Required)**: HTTP 400 — `does not support deploymentless inference` |

## 3. Implications & Budget-Safe Public Benchmark Plan

1. **Higher Capability Ceiling Means Harder Benchmarks Are Required:**
   - Yu et al.'s main policy (`Gemini 3.8 Flash`) started at `16.36%` on Terminal-Bench 4 and `68.6–75.7%` on 8-dataset text classification.
   - `gpt-6.2-astra` (`62–64%` TB4) and `claude-fable-5-2` (`67.6%` TB4, `93%` SWE-bench Pro) are frontier models — they will saturate easy tasks immediately.
2. **Pricing Reality (`$8/$40` per 1M tokens vs `$25/UTC day` cap):**
   - Full Yu et al. paper scale (`10 rounds × 5 proposals × 5 rollouts × 500 examples` = 125k calls) on `$8/$40` frontier models would exceed `$25/day` by orders of magnitude.
   - **Smart, budget-controlled public benchmark design (`$2–$8` per experiment under your `$25/day` cap):**
     - **Track A — Public Text Classification Transfer (Exact Yu et al. Table 4 datasets, zero Docker needed!):** Pull pinned subsets of Yu et al.'s exact public HuggingFace/open datasets (**Source:** LawBench / Symptom2Disease / USPTO-50k → **Target:** AG News, GoEmotions, Banking77, Financial PhraseBank, SciCite, TweetEval-Hate, SciTail), e.g., `60` evolve / `60` held-out stratified examples with `NoMemory` & `FewShotAll` seeds, using `gpt-5.4-mini` as fast/cheap optimizer (just like Yu et al. used `Gemini 3.8 Flash` as optimizer even when `Claude Opus 5.5` was the policy!) and evaluating `gpt-6.2-astra` vs `claude-fable-5-2`!
     - **Track B — Public Coding / Terminal Tasks (Terminal-Bench / SWE-bench public subset):** Run a version-pinned slice of public coding/terminal tasks (requires Docker Desktop started for Terminal-Bench containers, or local Python repo testbeds for SWE-bench-style Python tasks) so we can directly compare our Seed vs SIM-evolved harness pass@1 against published external baselines (`62–64%` for Astra 6.2, `67.6%` for Fable 5.2)!
3. **Blocker to Unlock `claude-fable-5-2`:**
   - Deploy `claude-fable-5-2` once in Azure AI Foundry on your resource (or share the exact deployment name + Anthropic/Foundry endpoint if already deployed), and we will wire an Azure Anthropic Messages adapter (`providers/azure_anthropic.py`) alongside `azure_openai.py`.
