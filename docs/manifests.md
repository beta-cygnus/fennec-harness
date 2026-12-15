# Model and Dataset Manifests

## 1. Recorded Models by Role (`2026-12-14 UTC`)

| Role | Provider | Model ID / Runtime | Version Pinning | Status |
| --- | --- | --- | --- | --- |
| Coordinator | Antigravity Session | Gemini 4 Neon (`gemini-4-neon`) | `unpinned-session` (host-managed) | Active in bootstrap session |
| Task Solver (current local check) | `offline_replay` | `offline-replay-v1` | Deterministic local code (`0.1.0`) | Verified (functional check simulation only) |
| Task Solver (planned live testing) | `azure_openai` | `AZURE_OPENAI_DEPLOYMENT` (user-supplied) | Pending deployment pin | Ready once Azure env vars + budget authorized |
| Task Solver (alternate live) | `gemini` | `gemini-4-neon` | Pending API pin | Ready once `GEMINI_API_KEY` + budget authorized |
| Proposer / Selector | `offline_replay` | `offline-optimizer-v1` | Deterministic local (`0.1.0`) | Verified (diagnostic rule-based + SIM reader); swap to live LLM optimizer under controlled A/B comparison |

## 2. Dataset Manifest

| Suite | Path | Split | Revision | Task Count | Families | Contamination / Isolation Notes |
| --- | --- | --- | --- | ---: | --- | --- |
| `fennec_evolve_v1` | `benchmarks/evolve_v1/tasks.json` | `evolve` | `2026.12.14-v1` | 16 | 4 each: `coding_debugging`, `public_research`, `data_analysis`, `multistep_tool_use` | Synthetic local mechanically scored tasks; zero overlap with public SWE-bench/Terminal-Bench answer repos. Includes clean successes, known premature-success failure (`evolve-tool-02`, `evolve-code-03`), timeouts (`evolve-tool-03`, `evolve-code-04`), malformed tool outputs (`evolve-tool-04`, `evolve-data-02`, `evolve-research-04`), and long-context regression traps (`evolve-code-02`, `evolve-data-03`). |
| `fennec_validation_sealed_v1` | `benchmarks/validation_sealed/tasks.json` | `validation_sealed` | `2026.12.14-sealed-v1` | 4 | 1 per family | Strictly disjoint from `evolve_v1` (verified by `doctor`). Blocked from proposer, selector, SIM, and stopping decisions; requires `--independent-gate` to evaluate. |
| Public Pinned Suites (Planned) | `benchmarks/public_pinned/` (not yet populated) | `validation_sealed` / `confirmation_sealed` | TBD | 0 | SWE-bench Verified subset, Terminal-Bench subset | Blocked pending network egress, Docker daemon access, license verification, and public contamination documentation. |
