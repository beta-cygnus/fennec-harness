# Gemini 4 Neon | Configurable Agent Harness (`fennec-harness`)

Reproducible continual recursive self-improvement (CRSI) agent harness anchored to **Yu et al., *Self-Improvement Memory Enables Continual Recursive Self-Improvement* (`arXiv:2611.18856v2`)**, hardened with **RRSI** screening (`arXiv:2609.24972`), **Wang et al.** matched-budget controls (`arXiv:2607.12227`), **PluginRSI** atomized plugins (`arXiv:2609.32423`), and **Amdahl's Law** worker routing.

## Quick Start (Windows PowerShell)

> **Note on Windows Python binary:** On this host, the WindowsApps `python.exe` / `py.exe` stubs are blocked in sandboxed terminals; invoke the real CPython 3.12 binary directly (or install into a venv with `uv`).

```powershell
$root = "C:\Users\JHNgo\.gemini\antigravity\scratch\fennec-harness"
$py   = "C:\Users\JHNgo\AppData\Local\Python\pythoncore-3.12-64\python.exe"
$env:PYTHONPATH = "$root\src"

# 1. Verify controls, split isolation, providers, and credentials presence
& $py -m fennec_harness.cli --project-root $root doctor

# 2. Run a single task (thin baseline path)
& $py -m fennec_harness.cli --project-root $root run --task-id evolve-tool-02 --use-seed

# 3. Run paired SIM evolution (offline zero-spend functional check)
& $py -m fennec_harness.cli --project-root $root evolve --rounds 3 --proposals 2 --rollouts 2 --workers 2

# 4. Run Amdahl worker scaling pilot (n=1,2,4)
& $py -m fennec_harness.cli --project-root $root profile --rollouts 1

# 5. Run independent sealed validation check
& $py -m fennec_harness.cli --project-root $root benchmark --split validation_sealed --independent-gate

# 6. Run full pytest suite
& $py -m pytest -v "$root\tests"
```

## All 11 Tested CLI Commands

| Command | Purpose |
| --- | --- |
| `doctor` | Probes runtime, SQLite schema, control SHA-256 hashes, split disjointness, providers, and env credential presence |
| `run` | Runs one task rollout through the single-worker harness |
| `research` | Polls arXiv/public literature APIs with 48h overlap cursors and coverage-gap logging |
| `benchmark` | Scores `evolve` (or `validation_sealed` with `--independent-gate`) |
| `evolve` | Runs SIM-backed CRSI rounds, pre-execution manifests, screening, paired CIs, audit log, and scorecard publishing |
| `resume` | Executes one bounded coordinator wake cycle under an exclusive lease |
| `status` | Displays config hash, stop flag, lineage pointers, queue counts, SIM counts, budget, and latest checkpoint |
| `pause` | Sets or clears `control/stop_flag.json` (`--unpause` to clear) |
| `rollback` | Restores `experimental_head` (or `stable_pointer`) to previous or named `--to-hash` |
| `export` | Exports SQLite tables to portable JSONL files in `experiments/exports/` |
| `reproduce` | Replays a recorded `--run-id` and verifies exact score & harness hash reproduction |

Additional commands: `profile` (Amdahl worker pilot) and `serve` (local HTTP API at `http://127.0.0.1:8765`).

## Using Azure OpenAI / Azure AI Foundry Keys (Ready for Live Testing)

This harness includes a first-class `azure_openai` provider (`src/fennec_harness/providers/azure_openai.py`) supporting `azure_deployment`, `foundry_models`, and `openai_v1` endpoints:

```powershell
# Store credentials in your environment / host secret store (never commit keys to files):
$env:AZURE_OPENAI_API_KEY   = "<your-azure-key>"
$env:AZURE_OPENAI_ENDPOINT  = "https://<your-resource>.openai.azure.com"
$env:AZURE_OPENAI_DEPLOYMENT = "<your-deployment-name>"
$env:AZURE_OPENAI_API_VERSION = "2024-10-21"

# Verify detection without leaking values:
& $py -m fennec_harness.cli --project-root $root doctor
```

**Budget Gate Note:** While `control/owner_limits.json` sets `new_spend_usd_per_utc_day: 0.0`, metered Azure/Gemini calls are **automatically blocked before dispatch** unless the owner explicitly authorizes a positive daily USD cap in `control/owner_limits.json` + `config/fennec.yaml` (or explicitly marks an already-included free/grant tier as `metered: false`).

## Project Layout

- `FENNEC.md` & `control/` — Immutable brief, owner limits, and durable stop flag (outside candidate write access)
- `config/fennec.yaml` — Commented, validated operating config with presets and task-family overrides
- `schemas/` — Versioned JSON Schemas (`1.0.0`)
- `src/fennec_harness/` — Zero-external-dep Python core (`providers/`, `plugins/`, `suites/` kept modular)
- `benchmarks/` — `evolve_v1/` (16 dev tasks across 4 families) and `validation_sealed/` (4 isolated holdout tasks)
- `research/` — Deduplicated literature index (`papers.jsonl`), source cursors (`cursors.json`), notes, ranked hypotheses
- `experiments/` — Change manifests, run artifacts, SIM archive (`sim_archive.jsonl`), JSONL exports, local Markdown/HTML scorecards
- `state/` — SQLite WAL transactional database and atomic latest checkpoint
- `scheduler/` — Prepared hourly UTC recurring prompt & deployment templates (`status: prepared`, awaiting separate activation)
- `docs/` — Architecture, provider matrix, plugin guide, model/dataset manifests, and recovery runbook
