# Bootstrap Literature Notes (Separated from Experimental Observations)

> **Important provenance note:** All records below are literature notes gathered on `2026-12-14 UTC` via public web search summaries (`evidence_level: summary_secondary_search`). Direct HTTP fetches to `arxiv.org`, `api.openalex.org`, `api.crossref.org`, and `api.semanticscholar.org` were blocked inside the standard sandbox (`socket.gaierror`), so `full_text_verified` is explicitly `false` until a network-authorized research poll fetches the canonical HTML/PDFs and verifies exact tables, sample sizes, and licenses. An unavailable source is recorded as a coverage gap, never an empty search.

## 1. Anchor Paper: Yu et al., Self-Improvement Memory v2 (`arXiv:2611.18856v2`)

- **Canonical URLs:** [Abstract](https://arxiv.org/abs/2611.18856v2), [HTML](https://arxiv.org/html/2611.18856v2)
- **Revision tracked:** `v2` (2026-11-29). Kept pinned as the reproducible baseline; future revisions (v3+) will be logged separately.
- **Core method (§3 & Appendix D):**
  - Formalizes **Continual Recursive Self-Improvement (CRSI)**: continuing harness optimization across shifting task distributions or policy models without starting from scratch or losing historical rationale.
  - **Self-Improvement Memory (SIM)** belongs strictly to the *optimizer* (both proposer and selector read the full SIM in the reference design; the task solver never sees SIM and keeps normal task memory isolated).
  - Groups attempts by recurring root-cause diagnosis. Under Appendix D.1, the proposer matches failures to existing entries and merges identical root-cause text deterministically without deleting legacy or failed attempts.
  - Each attempt preserves rationale, **pre-registered predictions** (task IDs predicted to be fixed), observed outcomes (fixed, missed, regressed), and provenance context (domain, benchmark revision, policy version, round).
  - Evaluated across 4 matched transfer arms: Cold Start `(H0, ∅)`, Harness-Only `(HS, ∅)`, Diagnosis/Problem-Only `(HS, M_problem)`, and Full SIM `(HS, M_S)`.
- **Limitations (§5):**
  - Compute constraints concentrated multi-run independent repetitions in coding (e.g., Terminal-Bench); text classification, agentic workspace, and engineering design used single runs per condition.
  - Assumes compatible harness interfaces across transfer stages.
  - Keeps optimizer planning, search, and token-allocation procedures fixed.
  - Evaluates inherited memory + active target-phase updates together as a complete procedure (motivating our separate inherited-vs-new ablation hook).

## 2. Seed Sweep & Counter-Evidence

1. **Harness Evaluation Controls — Wang et al., `arXiv:2607.12227`** (*Rethinking the Evaluation of Harness Evolution for Agents*, AI2 & UW):
   - **Critical counter-evidence:** Under strict train/test separation and matched inference/feedback budgets, automatic harness evolution often **fails to outperform simpler test-time scaling** (parallel sampling / sequential refinement) on benchmarks like Terminal-Bench 2.1, while genuine harness gains appear mainly on complex long-horizon OOD benchmarks (ARC-AGI-3, EdgeBench).
   - **Actionable impact on Fennec Harness:** Every candidate evolution comparison MUST include a matched-budget **plain retry / task-level search** baseline, paired evaluation on identical seeds, and hard separation between `evolve_v1` and `validation_sealed`.
2. **RRSI — Xia et al., `arXiv:2609.24972`** (*Regularized Recursive Self-Improvement of Agent Harnesses*, Google Cloud AI Research / Stanford / UNC; `google-research/rrsi`):
   - Regularizes open-ended RSI via annealed bundled-edit caps, full historical edit-log conditioning, pre-execution critic screening for benchmark-specific shortcuts, noise-adjusted acceptance floors, token-cost justification rules, active pruning, and git worktree isolation.
3. **PluginRSI — `arXiv:2609.32423`** (*Recursive Improvement of Agent Harnesses with Reusable Plugins*):
   - Decomposes harnesses into atomized YAML+Python plugins stored in a shared reusable library, yielding better cross-model transfer and faster convergence.
4. **Adaptive Auto-Harness — `arXiv:2606.01770`** (`A-EVO-Lab/AdaptiveHarness`):
   - Decomposes streaming regret into *evolution loss* (handled via global-signal mining + consolidation) and *adaptation loss* (handled via a harness tree with solve-time routing + human-steering hooks), preventing late-stage degradation on open-ended streams.
5. **GEPA — `arXiv:2507.19457`** (*Reflective Prompt Evolution Can Outperform Reinforcement Learning*, ICLR 2026 Oral):
   - Uses natural-language trajectory reflection + Pareto frontier maintenance rather than scalar reward RL, outperforming GRPO by up to 20% with up to 35x fewer rollouts (`dspy.GEPA` / `gepa`).
6. **Holdout Reuse Risks — Dwork et al., `arXiv:1506.02629`** (NIPS 2015):
   - Proves adaptive reuse of a holdout set breaks generalization guarantees, requiring single-use sealed confirmation batches or noise-protected access (Thresholdout).

## 3. Distinguishing Authors' Method vs Engineering Extensions

| Component | Yu et al. (`2611.18856v2`) Reference | Fennec Harness Engineering Extensions |
| --- | --- | --- |
| SIM access | Full SIM in proposer & selector prompts; solver isolated | Exact match + JSONL/SQLite archive + optional separately-labeled compression/retrieval checkpoint when oversized |
| Attempt history | Preserves rationale, predicted vs observed, failed attempts | Exact match + git `parent_hash`/`patch_hash`, `config_hash`, cost, latency, `evidence_uri`, separate audit log for unchosen proposals |
| Screening & overfitting guard | Optimizer judgement | Pre-execution static & critic screener (RRSI-inspired): blocks task-ID branches, answer keys, protected-control edits |
| Baselines & statistics | 4 matched CRSI transfer arms | Adds Wang et al. matched-budget plain-retry baseline + clustered bootstrap 95% CIs + Amdahl subagent routing |
| Persistence & safety | Offline benchmark runs | Atomic budget reservation, exclusive coordinator leases, stop flag, sealed holdout isolation, rollback |
