# Fennec Desktop — Windows User Guide

**Version:** 1.0.0  
**Launchers:** `dist\Fennec-Desktop\Fennec.exe` (native Windows GUI launcher, no console window) or `dist\Fennec-Desktop\Fennec.cmd` (console diagnostics mode).

---

## 1. Quick Start (Zero Spend Default)

1. Double-click **`dist\Fennec-Desktop\Fennec.exe`** (or run `dist\Fennec-Desktop\Fennec.cmd` from a terminal).
2. First launch lands safely on **Home & Connection** with the **Safe Offline Walkthrough** banner active and **Mode defaulted to Offline (`$0.00`)**.
3. Press **`F1`** from any screen (in either **Fennec** or **Local tools**) to open the 20-lesson interactive field guide (`Fennec-Tutorial.html`) directly at the matching lesson.
4. Safe first workflow:
   - Click **Open latest run** to inspect sanitized completed runs (`retrieval_live_finalists_gpt-6.2-astra` and `evolve-b09cc7f278`).
   - Open **Run History**, choose a parent and child run, and click **Compare Side by Side** to inspect JSON patches, regressions, and automatic confounder checks.
   - Click **Branch Selected Run into Safe Offline Draft** -> opens **Experiment Builder** locked to `$0` offline mode -> save a draft -> click **Launch Offline Replay (`$0`)**.
   - Close and reopen `Fennec.exe` -> your saved drafts and completed artifacts persist with zero duplicate execution.

---

## 2. Dual-Workspace Navigation & Keyboard Shortcuts

Switch workspaces anytime using the top-left sidebar tabs:

- **Fennec Workspace (10 Screens):**
  1. `Ctrl+1` — **Home & Connection** (health, budget, closing behavior, quick offline replay)
  2. `Ctrl+2` — **Experiment Builder** (validated config preview, parent diff, max reserved cost, HITL live gate)
  3. `Ctrl+3` — **Live Pipeline** (interactive stage graph, redacted logs, pause/resume/cancel)
  4. `Ctrl+4` — **Run History & Comparison** (immutable ledger, side-by-side comparison, confounders, branching)
  5. `Ctrl+5` — **SIM Explorer** (optimizer-only root causes + separate Proposal Audit Log)
  6. `Ctrl+6` — **Retrieval Lab** (word BM25F, char n-grams, local CPU ONNX dense `bge-small-en-v1.5`, live `$0` probe, explicit FALLBACK verification)
  7. `Ctrl+7` — **Evaluation & Sealed View** (4-arm CRSI vs retrieval studies + distinct purple Human-Only Sealed Scorecards with zero tuning buttons)
  8. `Ctrl+8` — **Models, Budgets & Resources** (requested vs verified role bindings, authoritative API ledger vs separate manual subscription notes, CPU/RAM/VRAM, Low-Memory Preset)
  9. `Ctrl+9` — **Automation & Operator Controls** (evolution-proof safeguards, circuit breakers, kill switch, checkpoints)
  10. `Ctrl+0` — **Help & Walkthrough** (shortcuts, quick recovery, F1 tutorial launch)

- **Local tools (Neon Side-by-Side — All 10 Original Modules Preserved):**
  - `Overview`, `Router`, `Providers`, `Agents`, `Workflows`, `Research`, `Evolution`, `Benchmarks`, `Memory`, `Settings`.
  - Runs in an **isolated side-by-side directory** (`desktop_state\neon_local_tools\`).
  - **Original Neon install (`C:\Users\JHNgo\Documents\Codex\2026-12-14\bu\outputs`) and original user data (`bu\work\neon-state`) are NEVER modified.**
  - Local Neon notes in `desktop.sqlite3` can **never** enter Fennec SIM or solver prompts automatically.

- **Global Shortcuts:** `F1` (contextual tutorial), `F5` (refresh current view), `Ctrl+1`..`Ctrl+9` & `Ctrl+0` (jump to screens 1–10 in active workspace).

---

## 3. Evolution-Proof Operator Controls (Screen 9)

All runtime safeguards live inside `control/operator_policy.json` (protected by SHA-256 `control/` integrity checks, `MutationRegistry`, and the RRSI screener). **Automated evolution and candidate patches can NEVER disable or weaken these settings:**

| Control | Default | Behavior |
|---|---|---|
| **Persistent Mode** | `OFF` | When `ON`, detached background workers survive closing `Fennec.exe` and reconnect automatically by `run_id` on reopen (Temporal / OpenHands pattern). |
| **Read-Only Observer Lock** | `OFF` | Blocks all launches, swaps, and mutations while keeping dashboards readable (Inspect AI pattern). |
| **Dry-Run / Shadow Preview** | `OFF` | Validates config, diffs, and guardrails without spawning workers or spending budget. |
| **Require Live Approval Gate (HITL)** | `ON` | Mandatory confirmation showing model bindings, data destination, and max reserved USD before any live metered run (LangGraph interrupt pattern). |
| **Circuit Breaker Threshold** | `3` failures | Automatically trips `OPEN` and pauses dispatch after `N` consecutive worker failures until a human resets it (SWE-agent pattern). |
| **Hourly Spend Velocity Cap** | `$5.00/hr` | Additional velocity guard nested inside the owner ceilings (`$2.50/run`, `$25.00/UTC day`). |
| **RAM Watchdog** | `88%` | Blocks dense or multi-worker dispatch when host RAM meets or exceeds the threshold. |
| **Low-Memory Safe Mode** | `OFF` | Clamps workers to `1`, enforces lazy loading, and restricts retrieval to lexical-only. |
| **Idempotent Dispatch Lock** | `ON` | Deduplicates launches by `command_id` to stop double-click or crash duplicate runs. |
| **Audit Redaction Guard** | **LOCKED ON** | Always scrubs API secrets from logs, bridge responses, and exports; cannot be turned off. |
| **Background Recurring Schedules** | `OFF` | Recurring schedules and startup services are disabled by default. |
| **4-Layer Emergency Kill Switch** | On-demand | Immediately sets `control/stop_flag.json` pause, terminates managed worker PIDs, latches Circuit Breaker `OPEN`, and logs an audit event. |

---

## 4. Architecture & Runtime Split

See the full architecture diagram at `docs/fennec_desktop_architecture.jpg`.

Fennec Desktop intentionally separates two lightweight local runtimes:
- **GUI Process (`neon-env\Scripts\pythonw.exe`):** Runs PySide6 UI + separate `desktop_state\fennec_ui_prefs.sqlite3`. **Zero ML weights or ONNX models load inside the GUI process**, keeping idle memory ~77 MB.
- **Harness Engine Process (`pythoncore-3.12-64\python.exe`):** Invoked out-of-process via the versioned JSON bridge (`python -m fennec_harness.cli bridge <action>`). All dashboards read Fennec's `state\fennec_state.db` via read-only SQLite URI snapshots (`mode=ro`); all mutations route through validated bridge commands.

---

## 5. Reproducible Build Command & Dependencies

### Dependencies (`dist\Fennec-Desktop\desktop_requirements.txt`)
- **GUI Runtime:** Python 3.12, `PySide6>=6.8,<7`, `PyYAML>=6.0` (existing `bu\work\neon-env` reused read-only).
- **Engine Runtime:** Python 3.12, `numpy>=1.26`, `onnxruntime>=1.19`, `tokenizers>=0.20`, `PyYAML>=6.0`, `pytest>=8.0` (existing `pythoncore-3.12-64`).
- **Native Windows Launcher Compiler:** Built-in Windows `.NET Framework 4.x` (`C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe`).

### Reproducible Build Command
Run from the repository root in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\build_windows_app.ps1
```

Optional: rebuild screenshots and the 20-lesson embedded F1 tutorial:

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
& "C:\Users\JHNgo\Documents\Codex\2026-12-14\bu\work\neon-env\Scripts\python.exe" .\desktop\capture_screenshots.py
& "C:\Users\JHNgo\AppData\Local\Python\pythoncore-3.12-64\python.exe" .\desktop\build_tutorial.py
```

Moving to another machine? Update paths inside `dist\Fennec-Desktop\runtime_config.json` (or set `FENNEC_GUI_PYTHON`, `FENNEC_PYTHON`, `FENNEC_PROJECT_ROOT`, `FENNEC_NEON_SOURCE_DIR`). If original Neon is absent on another PC, Fennec Desktop runs cleanly in standalone mode with a clear integration card on the `Local tools` tab.

---

## 6. Rollback & Uninstall Instructions

1. **Zero Risk to Original Neon:** Removing Fennec Desktop requires **zero changes** to your original Neon app (`C:\Users\JHNgo\Documents\Codex\2026-12-14\bu\outputs`), its Python environment (`bu\work\neon-env`), or its state (`bu\work\neon-state`).
2. **Rollback a Retrieval Champion or Harness Candidate:**
   - Inside the app: click **Retrieval Lab -> Rollback Champion**, or use CLI:
     ```powershell
     & "C:\Users\JHNgo\AppData\Local\Python\pythoncore-3.12-64\python.exe" -m fennec_harness.cli retrieval rollback
     & "C:\Users\JHNgo\AppData\Local\Python\pythoncore-3.12-64\python.exe" -m fennec_harness.cli rollback
     ```
3. **Reset Only Desktop UI State (Keeping All Fennec Experiments Intact):**
   - Close `Fennec.exe` and delete `desktop_state\` inside the Fennec repo root. Next launch starts fresh on the Safe Offline Walkthrough without affecting `state\fennec_state.db` or `experiments\`.
4. **Full Code Rollback via Git:**
   - Check `git log --oneline -n 5` and revert or checkout the pre-desktop commit (`d0c94a2`) cleanly without losing experiment artifacts.
