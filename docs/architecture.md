# Architecture Notes

## 1. Core Design Principles

1. **Frozen Task Model, Evolving Harness:** Model ID and decoding settings (`temperature`, `max_output_tokens`, `allowed_tools`) are locked on `AgentHarness` initialization; silent mid-experiment swaps raise `RuntimeError`.
2. **Logical & Data Isolation:**
   - **Solver vs Optimizer/SIM:** `IsolatedTaskMemory` rejects any key containing `sim` / `self_improvement_memory`. Only `DiagnosticProposer` and `EvolutionCoordinator` read `SelfImprovementMemory`.
   - **Evolve vs Sealed Validation:** `JsonBenchmarkSuite` raises `SplitIsolationError` if non-evolve splits are requested without `allow_sealed=True`. `EvolutionCoordinator` refuses any task whose `split != "evolve"`. `SelfImprovementMemory` blocks non-evolve task IDs.
   - **Protected Controls:** `FENNEC.md`, `control/`, `budget.py`, `control.py`, `evaluator.py`, `scheduler_core.py`, `storage.py`, and `benchmarks/validation_sealed/` are protected by `screen_candidate_manifest` before execution.
3. **Zero-Dependency Portable Core:** Runs on Python >= 3.11 standard library (`sqlite3` WAL, `urllib.request`, `http.server`, `concurrent.futures`, `json`), using `PyYAML` when available.

## 2. Replaceable Core Interfaces (`src/fennec_harness/protocols.py`)

All 15 interfaces are exposed as runtime-checkable `Protocol` definitions:
`ModelProvider`, `PromptTemplate`, `ContextBuilder`, `Retriever`, `TaskMemory`, `Planner`, `Router`, `Tool`, `Executor`, `Verifier`, `BenchmarkSuite`, `Optimizer`, `Storage`, `Telemetry`, and `Scheduler`.

## 3. Data & Control Flow

```text
FENNEC.md + control/owner_limits.json + config/fennec.yaml
        │ (validated + SHA-256 config_hash)
        ▼
Scheduler / Wake Cycle (exclusive SQLite lease + stop_flag check)
        │
        ├──► Research Poller (48h overlap cursors, coverage-gap tracking)
        ├──► Evolution Coordinator (evolve_v1 ONLY)
        │       ├─► DiagnosticProposer (reads SIM archive) -> commits ChangeManifest
        │       ├─► Pre-execution Critic Screener -> blocks shortcuts / protected paths
        │       ├─► Paired Evaluator (BudgetManager atomic reserve/reconcile)
        │       └─► Selection Gate -> updates experimental_head + SIM OR proposal_audit_log
        └──► Independent Evaluator Gate (validation_sealed ONLY; never feeds optimizer)
```
