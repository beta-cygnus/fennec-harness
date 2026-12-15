# Provider, Runtime, OS, and Feature Compatibility Matrix

> Last verified: `2026-12-14 UTC` | Harness version: `0.1.0` | Policy: `local_experimental_only`

## 1. Provider Matrix

| Provider | Adapter | Tool Calling | Structured JSON | Streaming | Parallel Calls | Cost Bounding | Status (2026-12-14) | Evidence / Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `offline_replay` | `providers/offline_replay.py` | Tested | Tested | Tested | Tested | Exact (`$0.00`) | **Tested (Functional Check Only)** | 8/8 pytest + 297 rollouts + exact replay (`evolve-a0b019079f`) |
| `azure_openai` | `providers/azure_openai.py` | **Live Tested** | Implemented | Implemented | **Live Tested (`workers=4`)** | Calibrated Data-Zone (`gpt-5.4-mini`) | **Live Tested (`2026-12-14`)** | Verified on `openai_v1` endpoint with `gpt-5.4-mini`: live paired evolution `evolve-b09cc7f278` (`0.9062 -> 1.0000`, `\$0.053` final batch), live sealed validation `4/4` (`\$0.0053`). |
| `gemini` | `providers/gemini.py` | Unit-tested contract | Unit-tested contract | Implemented (SSE) | Supported | Conservative upper bound | **Contract-Tested / Live Untested** | Targets `gemini-4-neon` (1M context). Live blocked pending `GEMINI_API_KEY`, network egress & owner spend approval. |
| `openai_compat` | `providers/openai_compat.py` | Implemented | Implemented | Implemented | Supported | Configurable | **Implemented / Live Untested** | Targets OpenAI or local Ollama (`127.0.0.1:11434/v1`). Local Ollama socket blocked inside sandbox (`connectex` access denied). |

## 2. Runtime & OS Matrix

| OS | Runtime | SQLite | PyYAML | Pytest | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| Windows 11 (`NT 10.0.26300.0`) | CPython `3.12.10` | `3.49.1` (WAL) | `6.0.1` | `8.2.2` | **Tested** | All 8 pytest tests + all 11 CLI commands + Unicode/atomic write tests passed |
| Windows 11 (`NT 10.0.26300.0`) | CPython `3.14.4` | `3.50.4` | — | — | **Probe-Verified** | Interpreter & sqlite3 probed cleanly; full test suite untested on 3.14 |
| Windows 11 (`NT 10.0.26300.0`) | CPython `3.11.15` (uv) | `3.50.4` | — | — | **Probe-Verified** | Interpreter & sqlite3 probed cleanly; full test suite untested on 3.11 |
| Linux (x86_64/arm64) | CPython >= 3.11 | >= 3.35 | Optional | Optional | **Untested** | No Linux host available in this session; paths use `pathlib` + UTF-8 |
| macOS (arm64) | CPython >= 3.11 | >= 3.35 | Optional | Optional | **Untested** | No macOS host available in this session |

## 3. Feature Support Matrix

| Feature | Status | Evidence |
| --- | --- | --- |
| Config schema validation & owner cap clamping | **Tested** | `test_config_validation_and_owner_cap_enforcement` |
| Atomic budget reservation & zero-spend blocking | **Tested** | `test_budget_zero_spend_unbounded_blocking_and_idempotency` |
| SQLite WAL + atomic JSON writes + Unicode paths | **Tested** | `test_resilience_concurrent_leases_interrupted_jobs_cancellation_pause_and_fresh_process` |
| Exclusive renewable coordinator leases | **Tested** | Concurrent wake test blocked second coordinator cleanly |
| SIM Appendix D.1 deterministic root-cause merging | **Tested** | `test_paired_evolution_accept_reject_screenout_sim_merge_and_rollback` |
| Evolve vs Sealed Validation split isolation | **Tested** | `test_split_isolation_task_memory_and_screener` + `doctor` |
| CLI (`11/11` commands) | **Tested** | All 11 commands executed with exit code 0 |
| Local HTTP API (`http_api.py`) | **Implemented / Socket Untested in Sandbox** | Stdlib `HTTPServer` implemented; loopback binding restricted inside sandbox |
| Live arXiv API fetch (`research`) | **Live Tested (`2026-12-14`)** | Fetched 5 live papers (`total_indexed_papers: 14`), cursor updated to `2026-12-14T23:59:59Z` |
| Persistent unattended hourly schedule | **Prepared (Unactivated)** | Templates in `scheduler/`; awaiting separate activation request |
