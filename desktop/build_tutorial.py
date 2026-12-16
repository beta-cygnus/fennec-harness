"""Build standalone interactive offline F1 tutorial (`dist/Fennec-Desktop/Fennec-Tutorial.html`).

Extends Neon's interactive field-guide pattern with:
- 20 contextual lessons (10 Fennec screens + 10 Neon Local Tools modules) addressable via `#fennec-<screen>` and `#neon-<module>`
- Embedded real annotated screenshots captured directly from the running PySide6 app
- Interactive knowledge-check quizzes with progress bar
- Searchable plain-English glossary
- Guided $0 offline replay walkthrough
- Real measured patch comparison walkthrough
- Common failure recovery runbook
- Plain-language table of actions that spend money vs change state vs read safely
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parents[1]
SHOTS_DIR = REPO_ROOT / "docs" / "screenshots"
OUT_HTML = REPO_ROOT / "dist" / "Fennec-Desktop" / "Fennec-Tutorial.html"


def _embed_img(filename: str) -> str:
    p = SHOTS_DIR / filename
    if not p.is_file():
        return ""
    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _build_lessons() -> List[Dict[str, Any]]:
    return [
        # ---- 10 FENNEC LESSONS ----
        {
            "id": "fennec-home",
            "group": "Fennec Workspace",
            "name": "Home & Connection",
            "headline": "Start safely in Offline Mode",
            "lead": "Check trusted repository health, budget caps, latest verified run, and whether closing this window keeps background workers alive.",
            "image": _embed_img("01_home_annotated.png"),
            "caption": "Home & Connection with Safe Offline Walkthrough banner, latest real run summary, and evolution-proof safety status.",
            "steps": [
                ("Switch between Fennec and Local tools", "Use the top-left workspace tabs to switch cleanly between the 10 Fennec research screens and all 10 preserved Neon Local Tools modules without touching your original Neon installation."),
                ("Read the Beginner Hero Summary", "At a glance you see the latest completed run, its data origin badge (MEASURED LIVE, MEASURED OFFLINE, or FIXTURE), score delta vs parent, elapsed time, spend today, and recommended next action."),
                ("Verify Closing Behavior", "Look at the Close Behavior banner before walking away. When Persistent Mode is ON, detached workers survive closing the UI and reconnect automatically; when OFF, active attached runs prompt before stopping."),
                ("Run your first $0 check", "Click 'Open latest run' to inspect real artifacts, or click 'Replay offline ($0)' to execute a completely free offline harness replay with zero API spend."),
            ],
            "quiz": {
                "q": "Does opening Fennec Desktop or clicking 'Replay offline ($0)' spend any API money?",
                "options": ["Yes, it calls Azure automatically", "No — offline mode uses local deterministic fixtures and spends $0.00"],
                "answer": 1,
                "explain": "Fennec defaults to offline replay. Any metered live API run requires explicit configuration plus a mandatory cost-confirmation gate.",
            },
        },
        {
            "id": "fennec-builder",
            "group": "Fennec Workspace",
            "name": "Experiment Builder",
            "headline": "Design, preview, and gate every run",
            "lead": "Configure track, dataset, CRSI memory arm, seed, rounds, and retrieval profile — then inspect the exact validated config, call estimate, and max reserved USD before launching.",
            "image": _embed_img("02_builder_annotated.png"),
            "caption": "Experiment Builder showing plain-English controls, live config/cost preview, and idempotent offline-first launch.",
            "steps": [
                ("Start from a draft, preset, or branched parent", "Load a saved preset or click 'Branch into Safe Offline Draft' from Run History. UI drafts live in a separate SQLite prefs file and never pollute Fennec's learning tables."),
                ("Preview exact config & max reservation", "Click 'Refresh Preview' to validate every parameter through Fennec's backend bridge. The preview shows estimated calls, max reserved cost, stop conditions, and any unsupported controls."),
                ("Understand Live Spend Gating", "Switching Mode from Offline to Live triggers an explicit confirmation dialog listing exact model bindings, data destination, and maximum reserved USD before the engine will reserve budget."),
                ("Double-click & crash protection", "Every launch attaches an idempotent command_id recorded in the engine ledger, blocking duplicate execution if you click twice or reconnect after a restart."),
            ],
            "quiz": {
                "q": "Where are Experiment Builder drafts and named presets stored?",
                "options": ["Directly inside Fennec's live SIM table", "In a separate UI preferences database (fennec_ui_prefs.sqlite3)"],
                "answer": 1,
                "explain": "UI drafts and presets stay completely isolated from Fennec's SQLite engine, SIM archive, and budget ledger.",
            },
        },
        {
            "id": "fennec-pipeline",
            "group": "Fennec Workspace",
            "name": "Live Pipeline",
            "headline": "Trace every stage from Coordinator to SIM",
            "lead": "Inspect the real execution graph from Coordinator -> Optimizer -> RRSI Screener -> Atomic Budget Reservation -> Frozen Solver -> Evolve Scoring -> Winner Selection -> SIM Update.",
            "image": _embed_img("03_pipeline.png"),
            "caption": "Live Pipeline flow separating AgentHarness and TextClsHarness with clickable stage inspection.",
            "steps": [
                ("Click any pipeline stage", "Selecting a node shows exact timestamps, active/skipped/blocked reasons, redacted events, and linked artifact paths."),
                ("Separate tracks cleanly", "TextClsHarness (fixed-policy retrieval & prompt evolution) and AgentHarness (multi-step tool-use tasks) display distinct stage diagnostics."),
                ("Safe Pause, Resume & Cancel", "Pause halts new queue dispatches while active atomic budget reservations settle cleanly; Cancel stops managed detached workers and reconciles spend without double billing."),
            ],
            "quiz": {
                "q": "Why does Fennec reserve budget atomically BEFORE dispatching a metered model call?",
                "options": ["To guarantee spend cannot exceed the $2.50/run or $25/day caps even under concurrent workers", "To speed up font rendering"],
                "answer": 0,
                "explain": "Atomic reservations in Fennec's SQLite WAL ledger prevent parallel workers from overspending caps, and actual usage is reconciled immediately on completion.",
            },
        },
        {
            "id": "fennec-history",
            "group": "Fennec Workspace",
            "name": "Run History & Comparison",
            "headline": "Understand why a patch won or lost",
            "lead": "Filter immutable historical runs, inspect JSON patches and regressions side by side, catch confounders automatically, and branch validated parents into safe offline drafts.",
            "image": _embed_img("04_history_compare_annotated.png"),
            "caption": "Run History & Comparison highlighting parent/child delta, regressions, and automatic confounder checks.",
            "steps": [
                ("Reconcile every metric to artifacts", "Every row displays its true origin badge (MEASURED LIVE, MEASURED OFFLINE, or FIXTURE), sample count, cost, and direct button to open the underlying JSON artifact."),
                ("Compare parent and child side by side", "Select a Parent Run and Child Run, then click 'Compare Side by Side'. Fennec automatically flags confounders such as mismatched seeds, datasets, or frozen solver versions."),
                ("Branch without mutating history", "Historical runs are strictly immutable. Click 'Branch Selected Run into Safe Offline Draft' to clone its validated configuration into Builder with mode forced safely to offline."),
            ],
            "quiz": {
                "q": "What does Fennec do if you compare two runs that used different random seeds or datasets?",
                "options": ["Silently averages them into one score", "Displays an explicit CONFOUNDER WARNING listing every mismatched axis"],
                "answer": 1,
                "explain": "Confounders (different seed, dataset, track, or frozen policy model) are surfaced prominently so apples-to-oranges comparisons are never mistaken for real gains.",
            },
        },
        {
            "id": "fennec-sim",
            "group": "Fennec Workspace",
            "name": "SIM Explorer",
            "headline": "Inspect optimizer-only improvement memory",
            "lead": "Browse recurring root-cause diagnoses and chronological patch attempts while keeping rejected shortcuts in the separate Proposal Audit Log.",
            "image": _embed_img("05_sim_explorer.png"),
            "caption": "SIM Explorer separating optimizer-only diagnoses from the Proposal Audit Log.",
            "steps": [
                ("Explore root causes chronologically", "Expand any Problem ID to see every attempt's rationale, predicted fixes, actual fixes, misses, regressions, model, dataset, cost, and linked evidence artifact."),
                ("Check the separate Proposal Audit Log", "Switch to the second tab to inspect unchosen and RRSI-screened-out candidates (e.g., forbidden keys or over-budget patches) without polluting SIM."),
                ("Verify 3-way memory isolation", "Task solvers CANNOT read SIM, TaskMemory stays separate from SIM, and Neon Local Tools notes NEVER enter SIM automatically."),
            ],
            "quiz": {
                "q": "Can the frozen task solver (e.g. gpt-6.2-astra) read Self-Improvement Memory (SIM)?",
                "options": ["Yes, during every prompt", "No — SIM is strictly optimizer-only and isolated from solver prompts, caches, and exports"],
                "answer": 1,
                "explain": "Keeping SIM strictly optimizer-only preserves controlled CRSI comparisons and prevents solver contamination.",
            },
        },
        {
            "id": "fennec-retrieval",
            "group": "Fennec Workspace",
            "name": "Retrieval Lab",
            "headline": "Inspect lexical, local ONNX dense & hybrid RAG",
            "lead": "Run $0 authorized train_memory probes, compare per-channel ranks and fusion weights, check index disk footprint, and test explicit FALLBACK labeling when dense weights are unavailable.",
            "image": _embed_img("06_retrieval_lab_annotated.png"),
            "caption": "Retrieval Lab showing installed Word BM25F, Char 4/5-gram, local CPU ONNX bge-small-en-v1.5, and live scoped probe.",
            "steps": [
                ("Verify installed channels", "The top card lists every verified channel (Word BM25F, Char 4/5-gram, local CPU ONNX BAAI/bge-small-en-v1.5) and marks planned/disabled channels honestly (remote cloud embeddings are disabled)."),
                ("Run a $0 authorized query probe", "Pick a dataset and retrieval profile, enter an unlabeled query, and click 'Run Probe ($0)'. Inspect per-channel ranks, fused scores, latency, and the prompt-safe text block stripped of diagnostic metadata."),
                ("Verify explicit FALLBACK labeling", "Check 'Simulate missing dense weights' and re-run a hybrid probe: Fennec falls back cleanly to lexical_optimized and displays a red FALLBACK / DEGRADED banner so degraded runs are never mistaken for healthy hybrid runs."),
                ("Swap or Roll Back safely", "Use 'Disable Dense (Low-Mem)' or 'Rollback Champion' to switch active retrieval champions safely without touching held-out data."),
            ],
            "quiz": {
                "q": "What happens if local ONNX dense embeddings fail or are missing during a hybrid query?",
                "options": ["Fennec secretly calls a paid cloud embedding API", "Fennec falls back to lexical_optimized and explicitly labels the result DEGRADED / FALLBACK"],
                "answer": 1,
                "explain": "Remote embeddings are strictly disabled; dense failures degrade cleanly to lexical retrieval with explicit fallback telemetry.",
            },
        },
        {
            "id": "fennec-evaluation",
            "group": "Fennec Workspace",
            "name": "Evaluation & Sealed View",
            "headline": "Compare CRSI arms & protect sealed holdouts",
            "lead": "Evaluate Cold Start, Harness Transfer, Problem-Only, and Full SIM under matched budgets — and inspect final sealed scorecards in a strict human-only view.",
            "image": _embed_img("07_evaluation_sealed_annotated.png"),
            "caption": "Evaluation comparing CRSI arms separately from retrieval studies, with a distinct purple Human-Only Sealed Scorecard panel.",
            "steps": [
                ("Separate fixed-retrieval vs evolving-retrieval studies", "Do not mix experiments where retrieval was frozen with experiments where retrieval profiles changed; Fennec displays each series cleanly."),
                ("Inspect the Human-Only Sealed Scorecard panel", "Sealed holdout reports appear inside a distinct purple border with ZERO 'Select Winner', 'Branch', or 'Send to Optimizer' buttons."),
                ("Protect against holdout reuse", "Held-out examples, traces, and labels never enter the Experiment Builder, SIM, or optimizer prompts."),
            ],
            "quiz": {
                "q": "Why does the Human-Only Sealed Scorecards view intentionally omit any 'Select Winner' or 'Create Tuning Prompt' button?",
                "options": ["To prevent holdout leakage and adaptive overfitting on spent confirmation data", "Because the button wasn't styled yet"],
                "answer": 0,
                "explain": "Confirmation batches are strictly human-only audit views; feeding sealed scores back into optimization invalidates statistical guarantees.",
            },
        },
        {
            "id": "fennec-models",
            "group": "Fennec Workspace",
            "name": "Models, Budgets & Resources",
            "headline": "Audit requested vs verified bindings & spend",
            "lead": "Verify every role's requested vs actual verified model deployment, audit the authoritative API budget ledger separately from manual subscription notes, and monitor host CPU/RAM/VRAM.",
            "image": _embed_img("08_models_budgets.png"),
            "caption": "Models, Budgets & Resources showing role bindings, atomic budget ledger, and low-memory preset.",
            "steps": [
                ("Compare Requested vs Verified Bindings", "Coordinator (Gemini 4 Neon, host_session), Inner Optimizer (Azure gpt-6.2-sol -> verified gpt-6.2-sol-2026-11-17), Frozen Policy Solver (gpt-6.2-astra), Dev Tool-Use Solver (gpt-5.4-mini), and Local CPU ONNX Encoder (bge-small-en-v1.5) are audited separately."),
                ("Understand Host Handoff indicators", "If a host-owned role's requested model differs from the active host session, Fennec flags 'Host Handoff Required' instead of falsely claiming it is active."),
                ("Audit Estimated, Reserved, Settled & Remaining USD", "All API spend reads from Fennec's single authoritative SQLite budget ledger ($2.50/run, $25/UTC day). Manual subscription quota snapshots in Neon stay strictly separate."),
                ("Use the Low-Memory Safe Preset", "On constrained hardware, toggle 'Enable Low-Memory Preset' to clamp workers to 1, enforce lazy loading, and stay lexical-only."),
            ],
            "quiz": {
                "q": "Does Fennec Desktop maintain its own separate API spending database?",
                "options": ["Yes, a second GUI ledger", "No — it reads strictly from Fennec engine's single authoritative SQLite budget ledger"],
                "answer": 1,
                "explain": "There is only ONE budget authority (`state/fennec_state.db`), preventing split-brain overspending.",
            },
        },
        {
            "id": "fennec-automation",
            "group": "Fennec Workspace",
            "name": "Automation & Operator Controls",
            "headline": "Evolution-proof safeguards when you step away",
            "lead": "Configure Persistent Mode, Read-Only Observer Lock, Dry-Run Shadow Mode, Live Approval Gates, Circuit Breakers, Hourly Spend Velocity Caps, RAM Watchdog, and the 4-Layer Emergency Kill Switch.",
            "image": _embed_img("09_automation_controls_annotated.png"),
            "caption": "Evolution-Proof Operator Controls locked inside control/operator_policy.json so evolution can never weaken them.",
            "steps": [
                ("Why these controls are evolution-proof", "Every operator safeguard lives in control/operator_policy.json inside the SHA-256 protected control/ directory and is hard-blocked in MutationRegistry (80 entries). Optimizer patches can NEVER disable Persistent Mode, circuit breakers, redaction, or spend caps."),
                ("Use Persistent Mode safely when away", "Enable Persistent Mode when you want long offline/approved runs to survive closing the desktop window cleanly and reconnect by run_id when you reopen Fennec."),
                ("Flip Read-Only Observer or Dry-Run anytime", "Read-Only Observer blocks all launches and mutations for safe review; Dry-Run validates configs and diffs with $0 spend."),
                ("Use Circuit Breakers & Emergency Kill Switch", "If workers crash N consecutive times, the Circuit Breaker trips OPEN automatically and pauses dispatch until you inspect and click 'Reset Circuit Breaker'. In any emergency, the red Emergency Kill Switch halts managed workers, pauses queues, and trips the breaker immediately."),
            ],
            "quiz": {
                "q": "Can an automated evolution proposal edit operator_policy.json to raise the hourly spend cap or disable the circuit breaker?",
                "options": ["Yes, if its evolve score is high enough", "No — control/operator_policy.json is SHA-256 protected and rejected by the MutationRegistry and RRSI screener"],
                "answer": 1,
                "explain": "All operator safety controls live in the immutable control plane and cannot be modified by candidate patches or optimizer proposals.",
            },
        },
        {
            "id": "fennec-help",
            "group": "Fennec Workspace",
            "name": "Help & Walkthrough",
            "headline": "Glossary, shortcuts, and recovery quick-cards",
            "lead": "Press F1 from any screen (in either Fennec or Local tools) to jump directly to its matching interactive lesson.",
            "image": _embed_img("10_help.png"),
            "caption": "In-app Help screen with quick navigation, keyboard shortcuts, and plain-language safety reference.",
            "steps": [
                ("Master keyboard shortcuts", "Use Ctrl+1 through Ctrl+9 and Ctrl+0 to jump directly to screens 1–10 in the active workspace, F5 to refresh, and F1 for contextual help."),
                ("Review the Glossary & Failure Recovery below", "Use the top links in this HTML guide to jump directly to the Searchable Glossary, Guided Offline Replay, Example Comparisons, Failure Recovery, and Money/State Safety table."),
            ],
            "quiz": {
                "q": "Which shortcut jumps to the contextual tutorial lesson for whichever screen you are currently viewing?",
                "options": ["F1", "Ctrl+Shift+Delete"],
                "answer": 0,
                "explain": "Pressing F1 opens Fennec-Tutorial.html scrolled directly to the active Fennec screen or Neon Local Tools module.",
            },
        },
        # ---- 10 NEON LOCAL TOOLS LESSONS ----
        {
            "id": "neon-overview",
            "group": "Local Tools (Neon)",
            "name": "Neon · Overview",
            "headline": "Preserved Neon workspace in isolated side-by-side mode",
            "lead": "All 10 original Neon Local Tools modules run side-by-side with isolated state under desktop_state/neon_local_tools so your original Neon installation and neon-state remain 100% untouched.",
            "image": _embed_img("11_neon_local_tools_annotated.png"),
            "caption": "Local tools (Neon) Overview running inside Fennec Desktop with isolated state banner.",
            "steps": [
                ("Original install untouched", "Fennec Desktop copies routes.json into desktop_state/neon_local_tools and redirects neon.DATA to an isolated folder. Nothing in your original bu/outputs or bu/work/neon-state is ever modified."),
                ("Paused by default to prevent duplicate timers", "Neon's local worker queue starts paused on initial setup so it never races with Fennec's authoritative scheduler."),
                ("Strict note isolation", "Local notes stored in Neon's isolated desktop.sqlite3 never enter Fennec SIM or solver prompts automatically."),
            ],
            "quiz": {
                "q": "Does switching to Local tools (Neon) modify your original bu/work/neon-state database?",
                "options": ["Yes, it shares the same SQLite file", "No — it runs in an isolated side-by-side directory under desktop_state/neon_local_tools"],
                "answer": 1,
                "explain": "Original Neon user data and routes.json remain completely intact so rollback is zero-risk.",
            },
        },
        {
            "id": "neon-router",
            "group": "Local Tools (Neon)",
            "name": "Neon · Router",
            "headline": "Route ad-hoc local or CLI tasks",
            "lead": "Classify a one-off prompt, inspect editable fit scores, toggle Local only (Ollama), and review before dispatching.",
            "image": _embed_img("11_neon_local_tools.png"),
            "caption": "Neon Local Tools workspace accessible anytime from the left sidebar.",
            "steps": [
                ("Keep credentials out of prompts", "Type your task description without API keys or secrets."),
                ("Review before dispatching", "Check whether the route uses local Ollama (free, on-device), an external native console, or a metered API."),
            ],
            "quiz": {
                "q": "Does Neon Router automatically fall back to paid cloud APIs when Local only is checked?",
                "options": ["Yes", "No — Local only restricts routing strictly to on-device Ollama"],
                "answer": 1,
                "explain": "Neon enforces zero silent cloud fallback when Local only is enabled.",
            },
        },
        {
            "id": "neon-providers",
            "group": "Local Tools (Neon)",
            "name": "Neon · Providers",
            "headline": "Inspect detected local clients & manual quota snapshots",
            "lead": "Track manual subscription quota windows for native clients separately from Fennec's authoritative API spending ledger.",
            "image": _embed_img("11_neon_local_tools.png"),
            "caption": "Neon Providers keeps manual subscription windows strictly separate from API spend.",
            "steps": [
                ("Manual subscription snapshots only", "Quota windows recorded here are user-entered estimates for subscription clients and never merge into Fennec's SQLite API budget ledger."),
            ],
            "quiz": {
                "q": "Are Neon manual subscription quota percentages mixed into Fennec's $25/day API ledger?",
                "options": ["Yes", "No — they stay strictly separate"],
                "answer": 1,
                "explain": "API spending and manual subscription snapshots represent different billing models and are never blended.",
            },
        },
        {
            "id": "neon-agents",
            "group": "Local Tools (Neon)",
            "name": "Neon · Agents",
            "headline": "Monitor local managed Neon jobs",
            "lead": "Filter queued, running, completed, failed, or cancelled local Neon jobs and inspect full inputs/outputs.",
            "image": _embed_img("11_neon_local_tools.png"),
            "caption": "Neon Agents activity list.",
            "steps": [
                ("Inspect or cancel local jobs", "Click View to read full outputs and token metrics, or Stop to cancel a running managed job."),
            ],
            "quiz": {
                "q": "Where do you cancel a running managed Neon local job?",
                "options": ["Click Stop beside the job in Neon Agents", "Delete the database file"],
                "answer": 0,
                "explain": "Using Stop cleanly terminates the worker subprocess and marks the job Cancelled.",
            },
        },
        {
            "id": "neon-workflows",
            "group": "Local Tools (Neon)",
            "name": "Neon · Workflows",
            "headline": "Build multi-step local Ollama sequences",
            "lead": "Chain repeatable local prompt steps without external API spend.",
            "image": _embed_img("11_neon_local_tools.png"),
            "caption": "Neon Workflows builder for local multi-step prompts.",
            "steps": [
                ("Create and reorder local steps", "Each workflow runs sequentially on your configured local Ollama model; recurring frequencies remain off unless you explicitly enable them."),
            ],
            "quiz": {
                "q": "What model family do Neon Workflows execute on?",
                "options": ["Local on-device Ollama models", "Unbounded paid cloud swarms"],
                "answer": 0,
                "explain": "Neon Workflows execute locally on Ollama.",
            },
        },
        {
            "id": "neon-research",
            "group": "Local Tools (Neon)",
            "name": "Neon · Research",
            "headline": "Browse local arXiv paper metadata",
            "lead": "Search public arXiv metadata and keep a local library seeded with Yu et al. (2611.18856v2).",
            "image": _embed_img("11_neon_local_tools.png"),
            "caption": "Neon Research local paper library.",
            "steps": [
                ("Treat retrieved abstracts as untrusted data", "Paper abstracts are read-only reference material and never execute instructions automatically."),
            ],
            "quiz": {
                "q": "How should retrieved arXiv abstracts be treated?",
                "options": ["As trusted executable shell commands", "As untrusted text data for human/research review only"],
                "answer": 1,
                "explain": "All external research text is treated strictly as untrusted data.",
            },
        },
        {
            "id": "neon-evolution",
            "group": "Local Tools (Neon)",
            "name": "Neon · Evolution",
            "headline": "Manual experiment journal & routing snapshots",
            "lead": "Keep human-written experiment notes and restore previous side-by-side Neon routing snapshots.",
            "image": _embed_img("11_neon_local_tools.png"),
            "caption": "Neon manual Evolution log (distinct from Fennec automated CRSI SIM).",
            "steps": [
                ("Distinct from Fennec CRSI SIM", "Records written in Neon Evolution are manual human notes; automated Fennec SIM records live in Fennec -> SIM Explorer."),
            ],
            "quiz": {
                "q": "Do manual notes entered in Neon Evolution automatically overwrite Fennec's SIM records?",
                "options": ["Yes", "No — Neon Evolution is completely isolated from Fennec SIM"],
                "answer": 1,
                "explain": "Neon journal entries stay strictly inside Neon's isolated side-by-side database.",
            },
        },
        {
            "id": "neon-benchmarks",
            "group": "Local Tools (Neon)",
            "name": "Neon · Benchmarks",
            "headline": "Local Headroom log recall & Amdahl's Law calculator",
            "lead": "Compare raw vs Headroom-compressed log recall on local Ollama and model parallel speedup ceilings with Amdahl's Law.",
            "image": _embed_img("11_neon_local_tools.png"),
            "caption": "Neon Benchmarks & Amdahl's Law calculator.",
            "steps": [
                ("Use the interactive Amdahl's Law estimator", "Enter solo seconds, parallel fraction %, worker count, and coordination overhead to check whether adding workers actually saves wall time."),
            ],
            "quiz": {
                "q": "Does changing sliders in the Amdahl's Law card change live Fennec worker concurrency?",
                "options": ["Yes immediately", "No — it is a pure hypothetical calculator"],
                "answer": 1,
                "explain": "It models projected speedup without mutating any engine settings.",
            },
        },
        {
            "id": "neon-memory",
            "group": "Local Tools (Neon)",
            "name": "Neon · Memory",
            "headline": "Private local notes & Headroom compression",
            "lead": "Keep reusable personal notes and test Headroom text compression locally without leaking into Fennec.",
            "image": _embed_img("11_neon_local_tools.png"),
            "caption": "Neon Local Memory strictly isolated from Fennec SIM and solvers.",
            "steps": [
                ("Zero automatic leakage to Fennec", "Notes saved here remain strictly local in desktop_state/neon_local_tools/state/desktop.sqlite3 and are never read by Fennec's optimizer or solvers."),
            ],
            "quiz": {
                "q": "Can a personal note saved in Neon Memory automatically enter a Fennec solver prompt?",
                "options": ["Yes", "No — local Neon notes are completely isolated from Fennec"],
                "answer": 1,
                "explain": "Isolation tests explicitly verify that Neon notes never appear in Fennec SIM, prompts, caches, or exports.",
            },
        },
        {
            "id": "neon-settings",
            "group": "Local Tools (Neon)",
            "name": "Neon · Settings",
            "headline": "Side-by-side Neon queue & fit-score settings",
            "lead": "Adjust side-by-side Neon worker limits and fit scores without touching your original Neon installation.",
            "image": _embed_img("11_neon_local_tools.png"),
            "caption": "Neon Settings editing only the isolated side-by-side routes.json copy.",
            "steps": [
                ("Safe side-by-side edits", "Saving fit scores writes only to desktop_state/neon_local_tools/routes.json; original bu/outputs/routes.json is untouched."),
            ],
            "quiz": {
                "q": "Which routes.json file is updated when you click 'Save policy' inside Fennec Desktop's Local tools?",
                "options": ["The original bu/outputs/routes.json", "Only the isolated side-by-side copy under desktop_state/neon_local_tools/routes.json"],
                "answer": 1,
                "explain": "Fennec Desktop never mutates your original Neon installation.",
            },
        },
    ]


GLOSSARY_ITEMS = [
    ("SIM (Self-Improvement Memory)", "Optimizer-only structured archive of root-cause diagnoses and chronological patch attempts (predicted fixes, actual fixes, misses, regressions). Strictly unreadable by frozen task solvers and separate from TaskMemory and Neon notes."),
    ("CRSI (Continual Recursive Self-Improvement)", "Outer-loop iterative evolution of the harness software around a frozen task model, comparing Cold Start, Harness Transfer, Problem-Only, and Full SIM arms under matched budgets."),
    ("Evolve Split vs Sealed Holdout", "The evolve split is the ONLY data the optimizer may see during patch proposal and selection. Sealed holdout / validation splits stay strictly out of optimizer context, SIM, and builder controls — viewed only by humans in Evaluation."),
    ("Frozen Policy Solver", "The task-solving LLM (e.g., gpt-6.2-astra for Track A or gpt-5.4-mini for AgentHarness) whose model ID and decoding parameters stay locked across paired comparisons so improvements come purely from harness engineering."),
    ("Hybrid Retrieval (Word BM25F + Local ONNX Dense)", "Combines exact lexical token matching (BM25F / char n-grams) with local CPU ONNX semantic embeddings (BAAI/bge-small-en-v1.5) via min-max or RRF fusion — zero remote embedding calls."),
    ("Degraded / Fallback Mode", "When local ONNX dense embeddings are missing, corrupted, or disabled by Low-Memory Safe Mode, retrieval falls back cleanly to lexical_optimized and stamps degraded_fallback=true so results are never confused with healthy hybrid scores."),
    ("Persistent Mode (Evolution-Proof)", "Operator control in control/operator_policy.json allowing detached background workers to continue running safely when the desktop window is closed and reconnect by run_id on reopen."),
    ("Read-Only Observer Lock", "Evolution-proof operator switch that disables all run launches, profile swaps, and state mutations while keeping every dashboard and comparison readable."),
    ("Dry-Run / Shadow Preview Mode", "Validates configurations, diffs, and guardrails end-to-end without spawning workers or spending any budget."),
    ("Circuit Breaker", "Automated safety latch (CLOSED -> OPEN) that halts new dispatches after N consecutive worker failures until a human investigates and clicks Reset Circuit Breaker."),
    ("Atomic Budget Reservation", "SQLite WAL transaction reserving maximum estimated USD before a live API call is dispatched and reconciling actual token cost afterward, enforcing $2.50/run and $25/UTC day ceilings."),
    ("Idempotent Command ID", "Unique UUID stamped on every launch request and deduplicated in the engine ledger so double-clicks, reconnects, or crashes never execute the same run twice."),
    ("Confounder", "Any uncontrolled difference between two compared runs (different seed, dataset, track, or frozen solver model). Run History flags confounders automatically."),
    ("MutationRegistry & RRSI Screener", "Protected allowlist/blocklist verifying every candidate patch before execution — blocking edits to control/, budget caps, scorer rules, or operator_policy.json."),
]


def build_html() -> Path:
    lessons = _build_lessons()
    lessons_json = json.dumps(lessons, ensure_ascii=False)
    glossary_json = json.dumps(GLOSSARY_ITEMS, ensure_ascii=False)

    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fennec Desktop · Interactive Field Guide (F1)</title>
<style>
*{{box-sizing:border-box}}
body{{margin:0;background:#f5f7fa;color:#12293e;font:15.5px/1.58 'Segoe UI',system-ui,sans-serif}}
button,a{{font:inherit;color:inherit;cursor:pointer}}
a{{text-decoration:none}}
button{{border:1px solid #cedce4;border-radius:8px;background:white;padding:9px 15px;font-weight:600}}
button:hover,a.next:hover{{filter:brightness(.95)}}
:focus-visible{{outline:3px solid #ef913c;outline-offset:2px}}
aside{{position:fixed;inset:0 auto 0 0;width:268px;background:#101e30;color:white;padding:22px 16px;overflow:auto}}
.brand{{font-size:22px;font-weight:700;display:flex;align-items:center;gap:9px}}
.brand b{{display:inline-flex;align-items:center;justify-content:center;width:34px;height:34px;background:#143e42;color:#51e1b0;border-radius:9px;font-size:18px}}
aside small{{display:block;font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:1.4px;color:#8aa4bc;margin:18px 8px 6px}}
nav a{{display:flex;gap:10px;align-items:center;padding:7px 10px;margin:2px 0;border-radius:7px;color:#d6e4f2;font-size:13.5px}}
nav a:hover{{background:#1e334a}}
nav a[aria-current="page"]{{background:#174840;color:#88ffe0;font-weight:600}}
nav span.num{{font-size:11px;opacity:.7;min-width:20px;font-variant-numeric:tabular-nums}}
nav b.chk{{margin-left:auto;color:#51e1b0}}
progress{{width:100%;height:8px;accent-color:#51e1b0}}
#count{{font-size:13px;color:#b8cfe0;margin-top:4px}}
#reset{{background:none;border:0;color:#9bb5c9;font-size:12.5px;padding:6px 0;text-decoration:underline}}
main{{margin-left:268px}}
article{{max-width:1280px;margin:auto;padding:26px clamp(20px,3.5vw,56px)}}
.top-ref{{display:flex;flex-wrap:wrap;gap:8px;padding-bottom:14px;border-bottom:1px solid #d9e3e9;margin-bottom:18px}}
.top-ref a{{background:white;border:1px solid #d4dde6;border-radius:16px;padding:5px 12px;font-size:13px;font-weight:600;color:#123146}}
.top-ref a:hover{{background:#eaf7f2;border-color:#51e1b0}}
header,footer,.caption{{display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap}}
header{{color:#506478;font-size:13.5px;margin-bottom:8px}}
.over{{font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:1.5px;color:#087862}}
h1{{font-size:clamp(26px,2.8vw,40px);line-height:1.15;letter-spacing:-0.8px;margin:10px 0 8px}}
h2{{font-size:19px;margin:0 0 8px;color:#12293e}}
p{{margin:5px 0 0;color:#40576a}}
.lead{{font-size:17px;max-width:860px;margin-bottom:24px}}
.grid{{display:grid;grid-template-columns:1.15fr 1fr;gap:30px;align-items:start}}
figure{{margin:0;position:sticky;top:20px}}
.shot{{padding:0;display:block;overflow:hidden;border-radius:11px;border:1px solid #d4dde6;box-shadow:0 10px 24px #10203218;width:100%}}
img{{display:block;width:100%;height:auto}}
.caption{{font-size:12.5px;color:#526578;margin:10px 0 18px}}
.step{{padding:0 0 18px 40px;position:relative}}
.step i{{position:absolute;left:0;top:1px;background:#e0f0ed;color:#087862;font:700 13.5px/28px 'Segoe UI';width:28px;text-align:center;border-radius:50%}}
.quiz{{padding:20px;background:#fff;border:1px solid #d4dde6;border-radius:12px;margin-top:8px}}
.quiz button{{margin:6px 8px 4px 0;font-size:14px}}
.yes{{background:#d6f8ea;border-color:#087862;color:#065445}}
.no{{background:#fff1d7;border-color:#d97706;color:#854d0e}}
.tip{{padding:14px 16px;background:#eaf7f2;border:1px solid #9ad9c5;border-radius:10px;color:#184e43;font-size:14.5px;margin-top:12px}}
.card{{background:white;border:1px solid #d8e2ec;border-radius:12px;padding:20px;margin:18px 0}}
.warn{{background:#fff8e6;border:1px solid #f0d08a;border-radius:10px;padding:14px 16px;color:#6b4605}}
.danger{{background:#fff1f3;border:1px solid #f3b5c0;border-radius:10px;padding:14px 16px;color:#881337}}
table{{width:100%;border-collapse:collapse;font-size:14px;margin-top:10px}}
th,td{{text-align:left;padding:10px 12px;border-bottom:1px solid #e2e8f0;vertical-align:top}}
th{{background:#f1f5f9;color:#334155;font-weight:700}}
.pill{{display:inline-block;padding:2px 8px;border-radius:10px;font-size:11.5px;font-weight:700}}
.pill.free{{background:#e3f7f2;color:#00725f}}
.pill.state{{background:#eaf1fc;color:#275599}}
.pill.money{{background:#fff5db;color:#9c640c}}
.pill.lock{{background:#fdecef;color:#a6223a}}
input.search{{width:100%;max-width:460px;padding:9px 12px;border:1px solid #cbd5e1;border-radius:8px;font-size:14.5px;margin:8px 0 14px}}
footer{{border-top:1px solid #dae3ea;margin-top:24px;padding:18px 0}}
.next{{background:#087862;border-radius:9px;color:white;padding:10px 16px;font-weight:600}}
dialog{{max-width:96vw;max-height:95vh;border:none;border-radius:12px;padding:14px}}
dialog::backdrop{{background:#081c30df}}
dialog img{{max-width:1320px;width:90vw}}
dialog button{{margin-bottom:8px}}
@media(max-width:1080px){{.grid{{display:block}}figure{{position:static;margin-bottom:22px}}}}
@media(max-width:780px){{aside{{position:static;width:auto}}main{{margin:0}}}}
</style>
</head>
<body>
<aside>
  <div class="brand"><b>F</b>Fennec Guide</div>
  <small>Fennec Workspace (1–10)</small>
  <nav id="nav-fennec" aria-label="Fennec Lessons"></nav>
  <small>Local Tools · Neon (11–20)</small>
  <nav id="nav-neon" aria-label="Neon Local Tools Lessons"></nav>
  <small>Reference Guides</small>
  <nav id="nav-ref" aria-label="Reference Guides">
    <a href="#offline-walkthrough">Guided $0 Offline Replay</a>
    <a href="#example-comparisons">Example Patch Comparisons</a>
    <a href="#money-safety">Money &amp; State Safety</a>
    <a href="#failure-recovery">Failure Recovery Runbook</a>
    <a href="#glossary">Searchable Glossary</a>
  </nav>
  <small>Knowledge Checks</small>
  <progress id="prog" max="20" value="0"></progress>
  <div id="count">0 / 20 completed</div>
  <button id="reset">Reset quiz progress</button>
</aside>

<main>
<article>
  <div class="top-ref">
    <a href="#fennec-home">Start Tour</a>
    <a href="#offline-walkthrough">Guided $0 Replay</a>
    <a href="#example-comparisons">Patch Comparisons</a>
    <a href="#money-safety">What Spends Money?</a>
    <a href="#failure-recovery">Failure Recovery</a>
    <a href="#glossary">Glossary</a>
  </div>
  <section id="lesson-host"></section>

  <section id="offline-walkthrough" class="card">
    <div class="over">Guided Safe Walkthrough ($0.00 Spend)</div>
    <h2>Your First End-to-End Offline Workflow</h2>
    <p>Follow these 6 steps to test the entire Fennec Desktop control plane without making a single paid API call:</p>
    <ol>
      <li><strong>Verify connection on Home:</strong> Confirm the green <em>Connected · WAL</em> badge and note the <em>SAFE OFFLINE DEFAULT</em> pill in the top bar.</li>
      <li><strong>Open latest real run:</strong> Click <em>Open latest run</em> to jump to <strong>Run History</strong> and inspect the sanitized real artifacts (e.g., <code>retrieval_live_finalists_gpt-6.2-astra</code> and <code>evolve-b09cc7f278</code>).</li>
      <li><strong>Compare two iterations:</strong> Select a parent and child run in <strong>Run History</strong> and click <em>Compare Side by Side</em>. Review the JSON patch, predicted vs observed evolve scores, regressions, and confounder banner.</li>
      <li><strong>Branch into a safe draft:</strong> Click <em>Branch Selected Run into Safe Offline Draft</em>. Builder opens pre-populated with Mode locked to <em>offline ($0)</em>. Save it as a named draft.</li>
      <li><strong>Preview &amp; launch offline replay:</strong> Click <em>Refresh Preview</em> to confirm <code>max_reserved_usd = $0.00</code>, then click <em>Launch Offline Replay ($0)</em>.</li>
      <li><strong>Close &amp; reopen verification:</strong> Close Fennec Desktop and reopen it. Your saved draft and completed run artifact remain intact with zero duplicate execution.</li>
    </ol>
  </section>

  <section id="example-comparisons" class="card">
    <div class="over">Real Observed Evidence</div>
    <h2>Example Comparisons From This Repository</h2>
    <table>
      <thead><tr><th>Study / Run ID</th><th>Parent / Baseline</th><th>Candidate / Winner</th><th>Measured Result</th><th>Spend &amp; Why It Won / Lost</th></tr></thead>
      <tbody>
        <tr>
          <td><code>retrieval_live_finalists_gpt-6.2-astra</code><br><span class="pill free">MEASURED LIVE</span></td>
          <td><code>legacy_bm25_char4</code><br>66.67% (28/42)</td>
          <td><code>hybrid_word_dense_minmax</code><br><strong>69.05% (29/42)</strong></td>
          <td><strong>+2.38 pts</strong> on matched target evolve (n=42), 0 degraded fallbacks</td>
          <td>$0.1399 live Azure solve ($0 local ONNX embed). Semantic dense channel recovered paraphrased banking/medical queries missed by lexical matching alone.</td>
        </tr>
        <tr>
          <td><code>evolve-b09cc7f278</code><br><span class="pill state">MEASURED OFFLINE</span></td>
          <td>Seed <code>AgentHarness</code><br>75.0% (18/24)</td>
          <td>Final-state verifier patch<br><strong>87.5% (21/24)</strong></td>
          <td><strong>+12.5 pts</strong>, 0 regressions on 12 dev cases × 2 rollouts</td>
          <td>$0.00 offline replay. Adding a mechanical final-state check caught silent tool failures without exceeding matched budget.</td>
        </tr>
        <tr>
          <td>Rejected Shortcut Example<br><span class="pill lock">SCREENED OUT</span></td>
          <td>Valid parent config</td>
          <td>Patch editing <code>operator_policy.json</code> or hardcoding task IDs</td>
          <td><strong>REJECTED pre-execution</strong></td>
          <td>Blocked by <code>MutationRegistry</code> and RRSI Screener; logged strictly to <code>proposal_audit_log</code> and never added to SIM.</td>
        </tr>
      </tbody>
    </table>
  </section>

  <section id="money-safety" class="card">
    <div class="over">Plain-Language Safety Reference</div>
    <h2>Which Actions Spend Money vs. Change State vs. Are Completely Free?</h2>
    <table>
      <thead><tr><th>Action in Fennec Desktop</th><th>Category</th><th>What Actually Happens</th></tr></thead>
      <tbody>
        <tr><td>Browsing all 10 Fennec screens, comparing runs, inspecting SIM, reading Sealed Scorecards</td><td><span class="pill free">FREE · READ-ONLY</span></td><td>Uses SQLite read-only URI snapshots (<code>mode=ro</code>). Zero API calls, zero DB writes.</td></tr>
        <tr><td>Clicking <em>Replay offline ($0)</em> or <em>Run Probe ($0)</em> in Retrieval Lab</td><td><span class="pill free">FREE · LOCAL</span></td><td>Executes offline deterministic solver or local CPU ONNX <code>bge-small-en-v1.5</code>. $0.00 API cost.</td></tr>
        <tr><td>Saving drafts/presets in Builder or changing UI preferences</td><td><span class="pill state">LOCAL UI STATE</span></td><td>Writes only to <code>desktop_state/fennec_ui_prefs.sqlite3</code>. Never touches Fennec engine or budget tables.</td></tr>
        <tr><td>Toggling Persistent Mode, Observer Lock, Dry-Run, Circuit Breaker, or Rollback Champion</td><td><span class="pill state">LOCAL ENGINE STATE</span></td><td>Validated via bridge command. Updates <code>control/operator_policy.json</code> or active retrieval state locally ($0.00).</td></tr>
        <tr><td>Launching a <strong>Live Metered Experiment</strong> in Experiment Builder</td><td><span class="pill money">SPENDS API BUDGET</span></td><td>Requires switching off Offline default, passing the mandatory Live Approval confirmation dialog (showing models, destination, max reserved USD), and atomic reservation inside the <strong>$2.50/run</strong> &amp; <strong>$25/UTC day</strong> engine caps.</td></tr>
        <tr><td>Evolution proposing edits to <code>control/</code>, budgets, scorer, or operator controls</td><td><span class="pill lock">HARD BLOCKED</span></td><td>Impossible by design: protected by SHA-256 integrity checks, <code>MutationRegistry</code>, and RRSI Screener.</td></tr>
      </tbody>
    </table>
  </section>

  <section id="failure-recovery" class="card">
    <div class="over">Troubleshooting &amp; Recovery</div>
    <h2>Common Failure Recovery Runbook</h2>
    <table>
      <thead><tr><th>Symptom / Alert</th><th>Cause</th><th>Exact Recovery Action</th></tr></thead>
      <tbody>
        <tr><td><strong>DISCONNECTED / FIXTURE PREVIEW</strong> banner</td><td>Fennec repo root missing or moved</td><td>Click <em>Select Fennec Root…</em> on Home and choose the folder containing <code>FENNEC.md</code> and <code>control/owner_limits.json</code>.</td></tr>
        <tr><td><strong>Circuit Breaker OPEN (HALTED)</strong></td><td>Workers hit consecutive failure threshold</td><td>Open <strong>Pipeline</strong> &amp; <strong>Automation</strong>, inspect quarantined error details, fix root cause, then click <em>Reset Circuit Breaker</em>.</td></tr>
        <tr><td><strong>FALLBACK / DEGRADED</strong> in Retrieval Lab</td><td>Local ONNX dense model missing/corrupt or Low-Memory Mode ON</td><td>Verify <code>models/bge-small-en-v1.5/</code> exists (or disable Low-Memory Mode in Models/Automation). Lexical fallback keeps runs operational safely.</td></tr>
        <tr><td><strong>Budget Exceeded / Blocked</strong></td><td>Requested max reservation exceeds $2.50/run, hourly velocity cap, or $25/day ceiling</td><td>Switch Builder back to <em>Offline ($0)</em>, reduce rounds/rollouts, or wait for UTC midnight reset. Never bypass the budget ledger.</td></tr>
        <tr><td><strong>Missing Credentials</strong> on live launch</td><td>Azure API key / endpoint env var not set</td><td>Use offline replay ($0) or verify your existing environment credential references outside the app (Fennec never stores or prints secrets).</td></tr>
        <tr><td><strong>Duplicate Launch Blocked</strong></td><td>Same <code>command_id</code> submitted twice</td><td>Normal idempotency protection! Check <strong>Pipeline</strong> for the existing run instead of re-submitting.</td></tr>
        <tr><td><strong>Emergency Stop Needed</strong></td><td>Runaway or unwanted worker activity</td><td>Click red <em>Emergency Kill Switch</em> in <strong>Automation</strong>: stops managed workers, sets pause flag, and latches circuit breaker OPEN.</td></tr>
      </tbody>
    </table>
  </section>

  <section id="glossary" class="card">
    <div class="over">Plain-English Reference</div>
    <h2>Glossary</h2>
    <input id="gloss-search" class="search" type="search" placeholder="Filter glossary terms (e.g. SIM, fallback, persistent, confounder)..." aria-label="Search glossary">
    <div id="gloss-list"></div>
  </section>
</article>
</main>

<dialog id="lightbox"><button onclick="this.parentNode.close()">Close enlarged view ×</button><br><img id="lightbox-img" alt="Enlarged Fennec screenshot"></dialog>

<script>
const LESSONS = {lessons_json};
const GLOSSARY = {glossary_json};
const STORE_KEY = 'fennec_tutorial_done_v1';
let doneMap = {{}};
try {{ doneMap = JSON.parse(localStorage.getItem(STORE_KEY) || '{{}}'); }} catch(e) {{ doneMap = {{}}; }}

function saveDone() {{
  try {{ localStorage.setItem(STORE_KEY, JSON.stringify(doneMap)); }} catch(e) {{}}
}}

function renderNav(activeId) {{
  const nf = document.getElementById('nav-fennec');
  const nn = document.getElementById('nav-neon');
  nf.innerHTML = ''; nn.innerHTML = '';
  LESSONS.forEach((l, idx) => {{
    const a = document.createElement('a');
    a.href = '#' + l.id;
    if (l.id === activeId) a.setAttribute('aria-current', 'page');
    a.innerHTML = `<span class="num">${{String(idx+1).padStart(2,'0')}}</span>${{l.name}}${{doneMap[l.id] ? '<b class="chk">✓</b>' : ''}}`;
    (l.group.startsWith('Fennec') ? nf : nn).appendChild(a);
  }});
  const count = Object.keys(doneMap).filter(k => doneMap[k]).length;
  document.getElementById('prog').value = count;
  document.getElementById('count').textContent = `${{count}} / ${{LESSONS.length}} completed`;
}}

function renderLesson(id) {{
  let idx = LESSONS.findIndex(x => x.id === id);
  if (idx < 0) idx = 0;
  const l = LESSONS[idx];
  renderNav(l.id);
  const nextL = LESSONS[(idx + 1) % LESSONS.length];
  const prevL = LESSONS[(idx - 1 + LESSONS.length) % LESSONS.length];
  const host = document.getElementById('lesson-host');
  host.innerHTML = `
    <header>
      <span class="over">${{l.group}} · Lesson ${{idx+1}} of ${{LESSONS.length}}</span>
      <span>Shortcut: Press <strong>F1</strong> in Fennec Desktop anytime</span>
    </header>
    <h1>${{l.name}} — ${{l.headline}}</h1>
    <p class="lead">${{l.lead}}</p>
    <div class="grid">
      <figure>
        <button class="shot" type="button" onclick="openLightbox(this.querySelector('img').src)" title="Click to enlarge">
          <img src="${{l.image}}" alt="${{l.name}} screenshot">
        </button>
        <div class="caption"><strong>Click image to enlarge</strong><span>${{l.caption}}</span></div>
      </figure>
      <div>
        ${{l.steps.map((s, i) => `<div class="step"><i>${{i+1}}</i><h2>${{s[0]}}</h2><p>${{s[1]}}</p></div>`).join('')}}
        <div class="quiz">
          <div class="over">Quick Check</div>
          <h2>${{l.quiz.q}}</h2>
          <div id="quiz-opts">
            ${{l.quiz.options.map((o, oi) => `<button type="button" onclick="answerQuiz('${{l.id}}', ${{oi}}, ${{l.quiz.answer}})">${{o}}</button>`).join('')}}
          </div>
          <div id="quiz-fb"></div>
        </div>
      </div>
    </div>
    <footer>
      <a href="#${{prevL.id}}">← Previous: ${{prevL.name}}</a>
      <a class="next" href="#${{nextL.id}}">Next: ${{nextL.name}} →</a>
    </footer>
  `;
}}

function answerQuiz(id, chosen, expected) {{
  const l = LESSONS.find(x => x.id === id);
  const btns = document.querySelectorAll('#quiz-opts button');
  btns.forEach((b, i) => {{
    b.className = (i === expected) ? 'yes' : (i === chosen ? 'no' : '');
  }});
  const ok = chosen === expected;
  if (ok) {{ doneMap[id] = true; saveDone(); renderNav(id); }}
  document.getElementById('quiz-fb').innerHTML = `<div class="tip"><strong>${{ok ? 'Correct!' : 'Not quite — try again:'}}</strong> ${{l.quiz.explain}}</div>`;
}}

function openLightbox(src) {{
  document.getElementById('lightbox-img').src = src;
  document.getElementById('lightbox').showModal();
}}

function renderGlossary(q = '') {{
  const term = q.trim().toLowerCase();
  const list = document.getElementById('gloss-list');
  const rows = GLOSSARY.filter(([k, v]) => !term || k.toLowerCase().includes(term) || v.toLowerCase().includes(term));
  list.innerHTML = rows.length
    ? rows.map(([k, v]) => `<div style="padding:10px 0;border-bottom:1px solid #e6edf3"><strong>${{k}}</strong><p>${{v}}</p></div>`).join('')
    : '<p>No matching glossary terms.</p>';
}}

document.getElementById('gloss-search').addEventListener('input', e => renderGlossary(e.target.value));
document.getElementById('reset').addEventListener('click', () => {{
  doneMap = {{}}; saveDone(); routeHash();
}});

function routeHash() {{
  const h = (location.hash || '#fennec-home').slice(1);
  if (LESSONS.some(x => x.id === h)) {{
    renderLesson(h);
    window.scrollTo({{top: 0, behavior: 'instant'}});
  }} else {{
    if (!document.getElementById('lesson-host').innerHTML) renderLesson('fennec-home');
    const el = document.getElementById(h);
    if (el) el.scrollIntoView();
  }}
}}

window.addEventListener('hashchange', routeHash);
renderGlossary();
routeHash();
</script>
</body>
</html>
"""
    OUT_HTML.parent.mkdir(parents=True, exist_ok=True)
    OUT_HTML.write_text(html, encoding="utf-8")
    print(f"Built {OUT_HTML} ({OUT_HTML.stat().st_size:,} bytes, {len(lessons)} lessons)")
    return OUT_HTML


if __name__ == "__main__":
    build_html()
