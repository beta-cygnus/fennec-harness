# Fennec Windows Desktop Application — Verification & Test Report

**Date:** 2026-12-16 (UTC)  
**Repository:** `C:\Users\JHNgo\.gemini\antigravity\scratch\fennec-harness`  
**Build Artifact:** `dist\Fennec-Desktop\Fennec.exe` (20,992 bytes, compiled via `.NET Framework 4.0 csc.exe` with embedded multi-resolution `fennec.ico`)  
**Total API Spend During Desktop Build & Verification:** **`$0.00`** (strictly offline; existing UTC budget `$0.7106` used / `$24.2894` remaining untouched)

---

## 1. Automated Test Suite Summary

| Suite | Interpreter | Result | Scope |
|---|---|---|---|
| `tests/test_core_and_resilience.py` | `pythoncore-3.12-64` (`pytest 8.2.2`) | **8 / 8 PASSED** | Core harness config, budget atomic caps, split isolation, leases, cancellation, Amdahl, rollback |
| `tests/test_retrieval_pipeline.py` | `pythoncore-3.12-64` (`pytest 8.2.2`) | **12 / 12 PASSED** | Legacy 234/234 parity, BM25F, local CPU ONNX dense/hybrid, stale/corrupt index recovery, fallback tagging, CLI swap/rollback |
| `tests/test_desktop_and_controls.py` | `pythoncore-3.12-64` (`pytest 8.2.2`) | **9 / 9 PASSED** | Real artifact reconciliation, evolution-proof operator controls, observer lock, dry-run, circuit breaker, emergency kill switch, concurrent atomic budget reservations, missing credentials + HITL gate + secret redaction, dense fallback probe, sealed/SIM isolation, clean/upgrade `UIPrefsStore` |
| `tests/test_desktop_gui_e2e.py` | `neon-env` (`PySide6 6.12.1`) | **8 / 8 PASSED** | First-launch offline walkthrough, real run reconciliation, Human-Only Sealed view button audit, keyboard nav (`Ctrl+1..0`, `F1`, `F5`) & compact/desktop scaling (`1000x660` & `1310x860`), disconnected fixture + stale async generation guard, all **10 original Neon modules** regression + note isolation, full `$0` offline replay + branch draft + reopen + `command_id` dedup, SHA-256 non-mutation proof of original Neon files |
| Native `Fennec.exe` Launch Smoke Test | Windows `.NET` WinForms launcher | **PASS (exit 0)** | Compiled `Fennec.exe --allow-multi --state-dir <tmp> --smoke-exit-ms 1800` launched cleanly with zero console window and exited 0 |

**Total Automated Checks:** **37 / 37 PASSED (`0 failed`, `0 skipped`)**.

---

## 2. Measured Performance & Resource Telemetry

Measured via Windows 64-bit `K32GetProcessMemoryInfo` and Qt event-loop instrumentation in `tests/test_desktop_gui_e2e.py` (saved in `docs/desktop_perf_measurements.json`):

| Metric | Measured Value | Target / Notes |
|---|---|---|
| Cold GUI Startup Time (`FennecMainWindow` constructed & shown) | **143.0 ms** | Sub-200 ms; ML/ONNX weights never load in GUI process |
| Idle GUI Working-Set RAM | **77.30 MB** | Lightweight PySide6 UI + separate `UIPrefsStore` |
| Peak GUI RAM (All 10 Fennec + All 10 Neon modules + Full Offline Replay) | **126.26 MB** | Retrieval ONNX weights stay isolated in short-lived worker subprocesses |
| UI Event-Loop Responsiveness (Max Tick Jitter During Async Bridge Calls) | **29.26 ms** | < 33 ms (~30+ FPS responsiveness); zero GUI thread blocking |
| Native `Fennec.exe` Launcher Binary Size | **20.5 KB** | Zero heavy bundled installer bloat; reuses `neon-env` read-only |

---

## 3. Acceptance Scenario Matrix

| Scenario | Evidence & Outcome |
|---|---|
| Open real sanitized runs & reconcile against underlying JSON artifacts | **PASS** — `retrieval_live_finalists_gpt-6.2-astra` (`69.05%`, `n=42`, `$0.7106`, `measured_live`) and `evolve-b09cc7f278` (`100.0%`, `n=32`) reconciled to `< 1e-4` against raw JSON files. |
| Offline replay -> inspect -> compare -> branch draft -> close & reopen -> zero duplicate execution & zero paid spend | **PASS** — Full E2E executed on disposable repo copy; `used_total_usd == $0.00`, `settled_usd == $0.00`, `command_id` replay returned `duplicate_blocked: true`, saved draft persisted across restart. |
| Rejected patch & evolution-proof operator controls | **PASS** — `control/operator_policy.json` SHA-256 verified; `MutationRegistry` locks all operator keys under `protected`; `PermissionError` raised for non-human actors; `screen_candidate_manifest` & `screen_text_cls_patch` reject protected control edits cleanly. |
| Exhausted budget & concurrent atomic reservations | **PASS** — 5 concurrent threads racing for `$0.45` reservations under a `$1.00` cap: exactly 2 succeeded (`$0.90`), 3 raised `BudgetExceededError`; subsequent `$0.25` request against `$0.15` remaining blocked. |
| Missing credentials, HITL live gate & secret redaction | **PASS** — Missing Azure keys flagged `ready: false` and blocked live launch (`missing_provider_credentials:azure_openai` + `live_approval_gate_required`); injected fake `sk-proj-...` scrubbed from bridge JSON outputs. |
| Worker crash, circuit breaker (`CLOSED -> OPEN -> Reset`) & Emergency Kill Switch | **PASS** — Consecutive failures tripped breaker `OPEN` and blocked dispatch; `reset_breaker` restored `CLOSED`; Emergency Kill Switch paused `control/stop_flag.json` and latched breaker `OPEN`. |
| Stale/corrupt index & unavailable dense encoder fallback | **PASS** — `test_vector_index_incremental_stale_corrupt_interrupted_concurrent_and_rollback` + `simulate_missing_dense=True` verified `degraded_fallback: true`, explicit `fallback_reason`, and fallback to `lexical_optimized`. |
| Disconnected engine & stale async response race protection | **PASS** — Selecting a non-Fennec directory immediately shows `DISCONNECTED FIXTURE` banner & badges; monotonic `root_generation` counter discards stale in-flight health replies. |
| Strict isolation (Solver vs SIM, Optimizer vs Held-Out, Neon Notes vs Fennec) | **PASS** — Retrieval prompt blocks strip diagnostic scores & SIM markers; Evaluation Sealed tab audited for 0 winner-selection/tuning buttons; sentinel note written in Neon's isolated DB verified absent from Fennec SIM, evaluation, and retrieval probes. |
| All 10 original Neon modules regression + zero original data mutation | **PASS** — All 10 modules (`Overview`, `Router`, `Providers`, `Agents`, `Workflows`, `Research`, `Evolution`, `Benchmarks`, `Memory`, `Settings`) rendered cleanly side-by-side; SHA-256 and mtime of `bu\outputs\routes.json` and `bu\work\neon-state\desktop.sqlite3` verified **100% unchanged**. |
| Clean install & existing-data upgrade (`UIPrefsStore`) | **PASS** — Fresh DB creation + reopen verified all prefs, drafts, and named presets intact. |
| Keyboard navigation, `F1`, compact (`1000x660`) & desktop (`1310x860`) visual audit | **PASS** — Real rendered screenshots captured and visually inspected across both sizes; ampersand mnemonic & compact width issues fixed and re-verified. |

---

## 4. Architecture Diagram & Annotated Screenshots

- **Desktop Architecture Diagram:** `docs/fennec_desktop_architecture.jpg`
- **Annotated Screenshots:** `docs/screenshots/01_home_annotated.png`, `02_builder_annotated.png`, `04_history_compare_annotated.png`, `06_retrieval_lab_annotated.png`, `07_evaluation_sealed_annotated.png`, `09_automation_controls_annotated.png`, `11_neon_local_tools_annotated.png`
- **Additional Screen & Compact Captures:** `03_pipeline.png`, `05_sim_explorer.png`, `08_models_budgets.png`, `10_help.png`, `12_compact_layout_1000x660.png`
- **Interactive 20-Lesson F1 Tutorial:** `dist/Fennec-Desktop/Fennec-Tutorial.html` (4.1 MB standalone offline HTML with embedded annotated screenshots, quizzes, searchable glossary, and recovery runbook)

---

## 5. Verification Boundary Table & Known Limitations

| Category | Items |
|---|---|
| **Verified Live Integrations** | - Read-only inspection and exact reconciliation of previously executed live Azure runs (`retrieval_live_finalists_gpt-6.2-astra` at `69.05%`, `$0.7106` spent today / `$24.2894` remaining; `track_a_gpt-6.2-astra_complete` at `76.19%`; `evolve-b09cc7f278` at `100.0%`).<br>- Verified role bindings loaded live from `config/fennec.yaml`: Outer Coordinator = Gemini 4 Neon (`host_session`), Inner Optimizer = Azure `gpt-6.2-sol` (verified `gpt-6.2-sol-2026-11-17`), Frozen Track A Policy = `gpt-6.2-astra` (`gpt-6.2-astra-2026-11-17`), Dev Solver = `gpt-5.4-mini`, Local CPU ONNX Encoder = `BAAI/bge-small-en-v1.5`. *(Zero new live paid API calls were made during desktop development/testing.)* |
| **Verified Offline Behavior** | - Native Windows `Fennec.exe` compilation and clean launch/exit.<br>- All 10 Fennec screens + all 10 isolated Neon Local Tools modules rendered cleanly with zero mutation to original Neon install or `neon-state`.<br>- Full `$0` offline replay, side-by-side comparison, confounder checks, branching into drafts, restart persistence, `command_id` dedup, all evolution-proof operator controls (Persistent Mode, Read-Only Observer, Dry-Run, HITL Gate, Circuit Breakers, Hourly Spend Cap, RAM Watchdog, Low-Memory Safe Mode, Locked Redaction, 4-Layer Emergency Kill Switch), local CPU ONNX retrieval probes & explicit dense-fallback labeling, strict SIM/Sealed/Neon isolation, and interactive 20-lesson F1 tutorial. |
| **Unavailable / Intentionally Disabled Features** | - **Remote cloud embedding APIs:** Disabled by policy (local CPU ONNX `BAAI/bge-small-en-v1.5` used instead).<br>- **Cross-encoder reranker:** Marked `PLANNED_UNAVAILABLE` in Retrieval Lab (lightweight `PassThrough` and `LexicalOverlapReranker` installed).<br>- **Recurring OS background schedules & Windows startup services:** Prepared in config but intentionally **OFF by default** until explicitly authorized.<br>- **Outer Coordinator host handoff:** Host session controls the outer coordinator (`gemini-4-neon` per prior owner instruction); Screen 8 dynamically flags `handoff_required` whenever any host-owned role's requested model differs from the active host session. |
| **Remaining User Actions** | 1. Double-click `dist\Fennec-Desktop\Fennec.exe` whenever ready to explore interactively (lands on safe `$0` offline walkthrough).<br>2. Optional: enable **Persistent Mode** in Screen 9 (`Automation & Controls`) before launching long-running experiments you want to survive closing the UI.<br>3. Optional: if/when you wish to run a live metered 4-arm CRSI study under `gpt-6.2-sol` + `hybrid_word_dense_minmax`, switch Mode from Offline to Live in Screen 2 (`Builder`) and review the explicit cost confirmation gate (`$24.2894` remains in today's `$25.00` UTC cap). |

### Limitations Noted
- GUI automated tests and screenshot capture ran under Qt `offscreen` QPA with Windows Segoe UI fonts loaded via `QFontDatabase` (preventing visible popup windows during unattended verification). Native Windows `Fennec.exe` launcher execution was verified end-to-end with `--smoke-exit-ms`.
- If moved to a machine without the sibling `neon-env` or `pythoncore-3.12-64` interpreters, update the two executable paths in `dist\Fennec-Desktop\runtime_config.json` (or rebuild via `scripts\build_windows_app.ps1`).
