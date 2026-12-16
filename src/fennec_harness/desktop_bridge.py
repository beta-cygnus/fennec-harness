"""Thin versioned JSON bridge between Fennec Harness engine and desktop / external UI clients.

Design invariants:
- The Fennec harness engine, SQLite WAL store, BudgetManager, MutationRegistry, and immutable
  control/ files remain the single source of truth.
- Dashboard reads use read-only SQLite URI connections (`mode=ro`) and never mutate engine state.
- All mutations route through validated, idempotent commands (`command_id` dedup ledger) guarded by
  `control/owner_limits.json` and evolution-proof `control/operator_policy.json`.
- Secrets are always redacted; sealed held-out examples/labels/traces are never exposed to builder,
  optimizer, SIM, or search; sealed final scorecards appear only in a human-only read-only view.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from fennec_harness.budget import BudgetManager, utc_day_str
from fennec_harness.config import ConfigValidationError, deep_merge, load_effective_config, load_owner_limits, stable_hash
from fennec_harness.control import atomic_write_json, is_paused, redact_secrets, set_pause, utc_now_iso, verify_control_integrity
from fennec_harness.env_loader import load_dotenv_file
from fennec_harness.operator_controls import (
    check_dispatch_guardrails,
    host_system_telemetry,
    load_operator_policy,
    record_worker_outcome,
    reset_circuit_breaker,
    update_operator_control,
)
from fennec_harness.retrieval import (
    DEFAULT_MUTATION_REGISTRY,
    DEFAULT_PINNED_MODEL_ID,
    DEFAULT_PINNED_REVISION,
    ExactNumpyVectorIndex,
    LocalONNXEmbeddingEncoder,
    ModularRetrievalPipeline,
    RETRIEVAL_PROFILES,
    VersionedIndexStore,
)
from fennec_harness.retrieval.benchmark import load_public_evolve_and_train
from fennec_harness.storage import SCHEMA_VERSION, SQLiteStateStore

BRIDGE_VERSION = "1.0.0"


def _connect_ro(db_path: Path) -> Optional[sqlite3.Connection]:
    if not db_path.exists():
        return None
    quoted = urllib.parse.quote(str(db_path.resolve()).replace("\\", "/"), safe="/:")
    conn = sqlite3.connect(f"file:{quoted}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def _pid_alive(pid: int) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes

            SYNCHRONIZE = 0x00100000
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            handle = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong()
                if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return exit_code.value == 259  # STILL_ACTIVE
                return False
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _kill_pid(pid: int) -> bool:
    if not _pid_alive(pid):
        return False
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return True
        os.kill(pid, 15)
        return True
    except Exception:
        return False


def _sanitize_obj(obj: Any) -> Any:
    if isinstance(obj, str):
        return redact_secrets(obj)
    if isinstance(obj, list):
        return [_sanitize_obj(x) for x in obj]
    if isinstance(obj, dict):
        out: Dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if any(tok in kl for tok in ("api_key", "secret", "password", "auth_token")) and isinstance(v, str) and v not in ("SET", "UNSET", ""):
                out[k] = "[REDACTED_SECRET]"
            else:
                out[k] = _sanitize_obj(v)
        return out
    return obj


class FennecHarnessBridge:
    """Versioned, read-safe & idempotent bridge operating on a trusted Fennec repository root."""

    def __init__(self, project_root: Path) -> None:
        self.root = Path(project_root).resolve()
        self.active_runs_dir = self.root / "state" / "active_runs"
        self.commands_ledger_path = self.root / "state" / "desktop_commands.json"

    def _is_valid_root(self) -> Tuple[bool, List[str]]:
        missing = [
            rel
            for rel in ("FENNEC.md", "control/owner_limits.json", "config/fennec.yaml", "src/fennec_harness/cli.py")
            if not (self.root / rel).exists()
        ]
        return len(missing) == 0, missing

    def _list_active_run_records(self) -> List[Dict[str, Any]]:
        if not self.active_runs_dir.exists():
            return []
        records: List[Dict[str, Any]] = []
        for p in sorted(self.active_runs_dir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
            try:
                rec = json.loads(p.read_text(encoding="utf-8"))
                pid = int(rec.get("pid") or 0)
                if rec.get("status") == "running" and pid > 0 and not _pid_alive(pid):
                    # Reconcile completed/crashed detached worker status without mutating budget ledger
                    rc_path = self.active_runs_dir / f"{rec['run_id']}.exitcode"
                    if rc_path.exists():
                        code = int(rc_path.read_text(encoding="utf-8").strip() or "1")
                        rec["status"] = "completed" if code == 0 else "failed"
                        rec["exit_code"] = code
                    else:
                        rec["status"] = "interrupted_or_exited"
                    rec["ended_utc"] = rec.get("ended_utc") or utc_now_iso()
                    atomic_write_json(p, rec)
                records.append(rec)
            except Exception:
                continue
        return records

    def _read_budget_breakdown(self) -> Dict[str, Any]:
        cfg, _, _ = load_effective_config(self.root)
        daily_cap = float(cfg["budgets"]["new_spend_usd_per_utc_day"])
        run_cap = round(daily_cap * float(cfg["budgets"]["max_fraction_of_daily_spend_per_run"]), 4)
        day = utc_day_str()
        conn = _connect_ro(self.root / "state" / "fennec_state.db")
        reserved_usd = 0.0
        settled_usd = 0.0
        day_calls = 0
        recent_rows: List[Dict[str, Any]] = []
        if conn is not None:
            try:
                r = conn.execute(
                    """
                    SELECT
                        COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_usd ELSE 0.0 END), 0.0) AS open_res,
                        COALESCE(SUM(CASE WHEN status='reconciled' THEN actual_usd ELSE 0.0 END), 0.0) AS settled,
                        COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_calls ELSE actual_calls END), 0) AS calls
                    FROM budget_reservations
                    WHERE utc_day = ? AND status != 'cancelled'
                    """,
                    (day,),
                ).fetchone()
                if r:
                    reserved_usd = round(float(r["open_res"]), 6)
                    settled_usd = round(float(r["settled"]), 6)
                    day_calls = int(r["calls"])
                rows = conn.execute(
                    """
                    SELECT reservation_id, utc_day, run_id, worker_id, status, reserved_usd, actual_usd,
                           actual_calls, actual_input_tokens, actual_output_tokens, created_utc, reconciled_utc
                    FROM budget_reservations
                    ORDER BY rowid DESC LIMIT 40
                    """
                ).fetchall()
                recent_rows = [dict(x) for x in rows]
            finally:
                conn.close()

        used_total = round(reserved_usd + settled_usd, 6)
        return {
            "utc_day": day,
            "daily_cap_usd": daily_cap,
            "per_run_cap_usd": run_cap,
            "reserved_open_usd": reserved_usd,
            "settled_usd": settled_usd,
            "used_total_usd": used_total,
            "remaining_day_usd": round(max(0.0, daily_cap - used_total), 6),
            "day_calls": day_calls,
            "recent_reservations": recent_rows,
        }

    # --- 1. Home & Connection / Health ---

    def health_and_capabilities(self) -> Dict[str, Any]:
        valid, missing = self._is_valid_root()
        if not valid:
            return {
                "bridge_version": BRIDGE_VERSION,
                "connected": False,
                "project_root": str(self.root),
                "missing_required_files": missing,
                "timestamp_utc": utc_now_iso(),
            }

        load_dotenv_file(self.root / ".env")
        cfg, cfg_hash, notes = load_effective_config(self.root)
        integrity = verify_control_integrity(self.root)
        paused, pause_reason = is_paused(self.root)
        op_policy = load_operator_policy(self.root)
        budget = self._read_budget_breakdown()
        active_runs = self._list_active_run_records()
        running_runs = [r for r in active_runs if r.get("status") == "running"]

        db_path = self.root / "state" / "fennec_state.db"
        db_schema_ver = None
        queued_jobs = 0
        failed_jobs = 0
        lease = None
        lineage_head = None
        latest_ckpt = None
        conn = _connect_ro(db_path)
        if conn is not None:
            try:
                vrow = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
                db_schema_ver = int(vrow["v"]) if vrow and vrow["v"] is not None else 0
                queued_jobs = int(conn.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('pending','retry_scheduled')").fetchone()[0])
                failed_jobs = int(conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'quarantined'").fetchone()[0])
                lrow = conn.execute("SELECT * FROM leases WHERE lease_name = 'coordinator'").fetchone()
                lease = dict(lrow) if lrow else None
                hrow = conn.execute("SELECT * FROM lineage WHERE pointer_name = 'experimental_head' ORDER BY id DESC LIMIT 1").fetchone()
                if hrow:
                    lineage_head = {**dict(hrow), "harness_config": json.loads(hrow["harness_config_json"])}
            finally:
                conn.close()

        ckpt_file = self.root / "state" / "latest_checkpoint.json"
        if ckpt_file.exists():
            try:
                latest_ckpt = json.loads(ckpt_file.read_text(encoding="utf-8"))
            except Exception:
                latest_ckpt = None

        runs = self.list_runs(limit=10)["runs"]
        latest_run = runs[0] if runs else None

        provider_readiness = {
            "offline_replay": {"ready": True, "metered": False, "note": "Built-in deterministic zero-spend replay"},
            "azure_openai": {
                "ready": bool(os.environ.get("AZURE_OPENAI_API_KEY") and os.environ.get("AZURE_OPENAI_ENDPOINT")),
                "metered": True,
                "note": "Credentials detected via environment/.env (values hidden)" if os.environ.get("AZURE_OPENAI_API_KEY") else "AZURE_OPENAI_API_KEY/ENDPOINT not set",
            },
            "gemini": {
                "ready": bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")),
                "metered": True,
                "note": "Key detected" if (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")) else "GEMINI_API_KEY unset",
            },
            "local_onnx_dense": {
                "ready": LocalONNXEmbeddingEncoder(self.root / "models" / "bge-small-en-v1.5").is_available()[0],
                "metered": False,
                "note": "BAAI/bge-small-en-v1.5 local ONNX CPU encoder",
            },
        }

        persistent = bool(op_policy["controls"].get("persistent_mode", False))
        return _sanitize_obj(
            {
                "bridge_version": BRIDGE_VERSION,
                "connected": True,
                "timestamp_utc": utc_now_iso(),
                "project_root": str(self.root),
                "interpreter": sys.executable,
                "python_version": platform.python_version(),
                "schema_compatible": db_schema_ver == SCHEMA_VERSION,
                "db_schema_version": db_schema_ver,
                "expected_schema_version": SCHEMA_VERSION,
                "config_hash": cfg_hash,
                "migration_notes": notes,
                "control_integrity": integrity,
                "paused": paused,
                "pause_reason": pause_reason,
                "lease": lease,
                "active_workers": len(running_runs),
                "running_runs": running_runs,
                "queued_jobs": queued_jobs,
                "quarantined_failures": failed_jobs,
                "budget": budget,
                "provider_readiness": provider_readiness,
                "operator_policy": op_policy,
                "closing_ui_behavior": (
                    "Persistent Mode ON: active detached runs continue safely after closing the UI and reconnect on reopen."
                    if persistent
                    else "Persistent Mode OFF: closing the UI stops managed child runs after confirmation. Historical artifacts remain saved."
                ),
                "available_commands": [
                    "doctor", "run", "benchmark", "evolve", "profile", "research",
                    "status", "pause", "resume", "rollback", "export", "reproduce",
                    "retrieval build|query|benchmark|swap|disable|rollback", "bridge",
                ],
                "artifact_paths": {
                    "runs_dir": str(self.root / "experiments" / "runs"),
                    "scorecards_dir": str(self.root / "experiments" / "scorecards"),
                    "state_db": str(db_path),
                    "retrieval_indexes": str(self.root / "state" / "retrieval_indexes"),
                    "config_file": str(self.root / "config" / "fennec.yaml"),
                },
                "latest_checkpoint": latest_ckpt,
                "experimental_head": lineage_head,
                "hero_summary": {
                    "latest_run_id": latest_run["run_id"] if latest_run else None,
                    "latest_track": latest_run["track"] if latest_run else "None",
                    "active_stage": running_runs[0].get("stage", "Running worker") if running_runs else ("Paused" if paused else "Idle / Ready"),
                    "elapsed_seconds": running_runs[0].get("elapsed_seconds") if running_runs else (latest_run.get("wall_seconds") if latest_run else None),
                    "last_score_pct": latest_run.get("primary_score_pct") if latest_run else None,
                    "delta_vs_parent_pts": latest_run.get("delta_vs_parent_pts") if latest_run else None,
                    "data_origin": latest_run.get("data_origin") if latest_run else "missing",
                    "spend_today_usd": budget["used_total_usd"],
                    "remaining_today_usd": budget["remaining_day_usd"],
                    "next_action": (latest_ckpt or {}).get("next_action", "Open latest run or launch a safe offline replay"),
                },
            }
        )

    # --- 2. Run History & Comparison ---

    def _summarize_run_file(self, path: Path) -> Optional[Dict[str, Any]]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None
        name = path.name
        mtime_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(path.stat().st_mtime))

        # Case A: Dev Tool-Use AgentHarness evolution run (`evolve-*.json`)
        if "seed_summary" in data and "final_summary" in data:
            seed_s = data["seed_summary"]
            fin_s = data["final_summary"]
            seed_pct = round(float(seed_s.get("verified_success_rate", 0.0)) * 100.0, 2)
            fin_pct = round(float(fin_s.get("verified_success_rate", 0.0)) * 100.0, 2)
            is_sim = bool(data.get("is_functional_simulation", False))
            rounds = data.get("rounds", [])
            accepted_rounds = sum(1 for r in rounds if r.get("decision") == "accept")
            return {
                "run_id": data.get("run_id", path.stem),
                "track": "AgentHarness",
                "kind": "dev_evolution",
                "model_id": data.get("model_id", "unknown"),
                "provider": data.get("provider", "unknown"),
                "dataset": "evolve_v1 (16 tasks)",
                "config_hash": str(data.get("config_hash", ""))[:16],
                "parent_hash": str(data.get("seed_harness_hash", ""))[:16],
                "final_hash": str(data.get("final_harness_hash", ""))[:16],
                "seed": data.get("seed", 20261214),
                "sample_count": int(fin_s.get("total_rollouts", 0)),
                "primary_metric": "verified_success_rate",
                "seed_score_pct": seed_pct,
                "primary_score_pct": fin_pct,
                "delta_vs_parent_pts": round(fin_pct - seed_pct, 2),
                "outcome": "improved" if fin_pct > seed_pct else ("retained_parent" if fin_pct == seed_pct else "regressed"),
                "cost_usd": round(float(fin_s.get("total_cost_usd", 0.0)) + float(seed_s.get("total_cost_usd", 0.0)), 6),
                "wall_seconds": round(float(fin_s.get("batch_wall_seconds", 0.0)), 2),
                "rounds_count": len(rounds),
                "accepted_rounds": accepted_rounds,
                "data_origin": "simulated" if is_sim else "measured_live",
                "timestamp_utc": data.get("timestamp_utc") or mtime_iso,
                "artifact_path": str(path),
                "immutable": True,
            }

        # Case B: Track A complete 4-arm study (`track_a_*_complete.json`)
        if "source_rsi" in data and "target_arms" in data and data.get("target_arms"):
            arms = data["target_arms"]
            fs = arms.get("full_sim") or next(iter(arms.values()))
            before = float(fs.get("held_out_before_pct", 0.0))
            after = float(fs.get("held_out_after_pct", 0.0))
            return {
                "run_id": data.get("study_id", path.stem),
                "track": "TextClsHarness",
                "kind": "track_a_4arm_study",
                "model_id": data.get("policy_model", "unknown"),
                "optimizer_model": data.get("optimizer_model", "unknown"),
                "provider": "azure_openai",
                "dataset": "public_text_cls (same 7 datasets)" if data.get("transfer") == "cross_model" else "public_text_cls (3 src -> 7 target)",
                "source_policy_model": data.get("source_policy_model", data.get("policy_model")),
                "retrieval_profile": data.get("retrieval_profile", "NoMemory"),
                "selector_mode": data.get("selector_mode", "deterministic"),
                "config_hash": str(data.get("study_id", ""))[:16],
                "parent_hash": str(data["source_rsi"].get("final_harness_hash", ""))[:16],
                "final_hash": str(fs.get("final_harness_hash", ""))[:16],
                "seed": data.get("seed", 20261214),
                "sample_count": int(data.get("target_counts", {}).get("held_out", 0)),
                "primary_metric": "target_full_sim_held_out_pct",
                "seed_score_pct": before,
                "primary_score_pct": after,
                "delta_vs_parent_pts": round(after - before, 2),
                "outcome": "improved" if after > before else "retained_parent",
                "cost_usd": round(float(data.get("total_study_cost_usd", 0.0)), 6),
                "wall_seconds": None,
                "rounds_count": int(data.get("rounds", 0)),
                "accepted_rounds": None,
                "data_origin": "measured_live",
                "timestamp_utc": data.get("timestamp_utc") or mtime_iso,
                "artifact_path": str(path),
                "immutable": True,
            }

        # Case C: Live Retrieval Finalists (`retrieval_live_finalists_*.json`)
        if "finalists" in data and "promoted_champion_id" in data:
            champ_id = data["promoted_champion_id"]
            champ = data["finalists"].get(champ_id, {})
            base = data["finalists"].get("legacy_bm25_char4", {})
            c_acc = float(champ.get("micro_accuracy_pct", 0.0))
            b_acc = float(base.get("micro_accuracy_pct", 0.0))
            return {
                "run_id": path.stem,
                "track": "TextClsHarness",
                "kind": "retrieval_live_finalists",
                "model_id": data.get("policy_model_verified") or data.get("policy_model_requested", "unknown"),
                "optimizer_model": (data.get("optimizer_verification") or {}).get("verified_model_id", "gpt-6.2-sol"),
                "provider": "azure_openai",
                "dataset": data.get("split", "target/evolve"),
                "config_hash": str(data.get("config_hash", ""))[:16],
                "parent_hash": "legacy_bm25_char4",
                "final_hash": champ_id,
                "seed": 20261214,
                "sample_count": int(champ.get("total", 42)),
                "primary_metric": "target_evolve_accuracy_pct",
                "seed_score_pct": b_acc,
                "primary_score_pct": c_acc,
                "delta_vs_parent_pts": round(c_acc - b_acc, 2),
                "outcome": "promoted_local_experimental" if champ_id != "legacy_bm25_char4" else "retained_legacy",
                "cost_usd": round(float(data.get("total_live_cost_usd", 0.0)), 6),
                "wall_seconds": None,
                "rounds_count": len(data.get("finalists", {})),
                "accepted_rounds": 1 if champ_id != "legacy_bm25_char4" else 0,
                "data_origin": "measured_live",
                "timestamp_utc": data.get("timestamp_utc") or mtime_iso,
                "artifact_path": str(path),
                "immutable": True,
            }

        # Case D: Offline Retrieval Benchmarks (Phase 1 / Phase 2)
        if "frozen_lexical_champion_id" in data or "best_phase2_candidate_id" in data:
            is_p2 = "best_phase2_candidate_id" in data
            win_id = data["best_phase2_candidate_id"] if is_p2 else data["frozen_lexical_champion_id"]
            full_map = data.get("full_evolve_results", {})
            win_r = full_map.get(win_id, {})
            base_r = full_map.get("legacy_bm25_char4", {})
            w_acc = float(win_r.get("macro_knn_acc_pct", 0.0))
            b_acc = float(base_r.get("macro_knn_acc_pct", 0.0))
            return {
                "run_id": path.stem,
                "track": "TextClsHarness",
                "kind": "retrieval_phase2_offline" if is_p2 else "retrieval_phase1_offline",
                "model_id": (data.get("dense_model") or {}).get("model_id", "local-lexical-bm25"),
                "provider": "local_onnx" if is_p2 else "local_cpu",
                "dataset": "public_text_cls/evolve (10 datasets, n=78)",
                "config_hash": win_id[:16],
                "parent_hash": "legacy_bm25_char4",
                "final_hash": win_id,
                "seed": 20261214,
                "sample_count": int(win_r.get("n_examples", 78)),
                "primary_metric": "evolve_macro_knn_acc_pct",
                "seed_score_pct": b_acc,
                "primary_score_pct": w_acc,
                "delta_vs_parent_pts": round(w_acc - b_acc, 2),
                "outcome": "offline_screened",
                "cost_usd": 0.0,
                "wall_seconds": round(float(win_r.get("build_ms", 0.0)) / 1000.0, 3),
                "rounds_count": len(full_map),
                "accepted_rounds": 1,
                "data_origin": "measured_offline",
                "timestamp_utc": data.get("timestamp_utc") or mtime_iso,
                "artifact_path": str(path),
                "immutable": True,
            }
        return None

    def list_runs(
        self,
        *,
        track: Optional[str] = None,
        model: Optional[str] = None,
        outcome: Optional[str] = None,
        query: Optional[str] = None,
        offset: int = 0,
        limit: int = 50,
    ) -> Dict[str, Any]:
        runs_dir = self.root / "experiments" / "runs"
        items: List[Dict[str, Any]] = []
        if runs_dir.exists():
            for p in runs_dir.glob("*.json"):
                if p.name.endswith("_partial.json") or p.name == "latest_amdahl_profile.json":
                    continue
                summ = self._summarize_run_file(p)
                if summ:
                    items.append(summ)
        items.sort(key=lambda r: str(r.get("timestamp_utc", "")), reverse=True)

        filtered = []
        q = (query or "").strip().lower()
        for r in items:
            if track and track != "All" and r["track"] != track:
                continue
            if model and model != "All" and model.lower() not in str(r["model_id"]).lower():
                continue
            if outcome and outcome != "All" and r["outcome"] != outcome:
                continue
            if q and q not in json.dumps(r, ensure_ascii=False).lower():
                continue
            filtered.append(r)

        total = len(filtered)
        page = filtered[offset : offset + limit]
        return {"total": total, "offset": offset, "limit": limit, "runs": page}

    def get_run_detail(self, run_id: str) -> Dict[str, Any]:
        runs_dir = self.root / "experiments" / "runs"
        target: Optional[Path] = None
        if runs_dir.exists():
            exact = runs_dir / f"{run_id}.json"
            if exact.exists():
                target = exact
            else:
                for p in runs_dir.glob("*.json"):
                    summ = self._summarize_run_file(p)
                    if summ and summ["run_id"] == run_id:
                        target = p
                        break
        if target is None or not target.exists():
            return {"found": False, "run_id": run_id, "error": f"Run artifact not found for {run_id!r}"}

        raw = json.loads(target.read_text(encoding="utf-8"))
        summ = self._summarize_run_file(target) or {}
        # Strip any accidental raw held-out example traces from general detail view
        if isinstance(raw, dict):
            raw.pop("held_out_examples", None)
        return _sanitize_obj({"found": True, "summary": summ, "detail": raw, "artifact_path": str(target), "immutable": True})

    def compare_runs(self, run_id_a: str, run_id_b: str) -> Dict[str, Any]:
        a = self.get_run_detail(run_id_a)
        b = self.get_run_detail(run_id_b)
        if not a.get("found") or not b.get("found"):
            return {"ok": False, "error": "One or both runs could not be found."}
        sa, sb = a["summary"], b["summary"]
        confounders: List[str] = []
        if sa.get("track") != sb.get("track"):
            confounders.append(f"Different tracks: {sa.get('track')} vs {sb.get('track')}")
        if sa.get("model_id") != sb.get("model_id"):
            confounders.append(f"Different policy models: {sa.get('model_id')} vs {sb.get('model_id')}")
        if sa.get("provider") != sb.get("provider"):
            confounders.append(f"Different providers: {sa.get('provider')} vs {sb.get('provider')}")
        if sa.get("dataset") != sb.get("dataset"):
            confounders.append(f"Different datasets/splits: {sa.get('dataset')} vs {sb.get('dataset')}")
        if sa.get("seed") != sb.get("seed"):
            confounders.append(f"Different seeds: {sa.get('seed')} vs {sb.get('seed')}")
        if sa.get("data_origin") != sb.get("data_origin"):
            confounders.append(f"Mixed origin (simulation vs live): {sa.get('data_origin')} vs {sb.get('data_origin')}")

        cfg_a = a["detail"].get("final_harness_cfg") or a["detail"].get("frozen_lexical_spec") or {}
        cfg_b = b["detail"].get("final_harness_cfg") or b["detail"].get("frozen_lexical_spec") or {}
        all_keys = sorted(set(cfg_a.keys()) | set(cfg_b.keys()))
        config_diff = {
            k: {"parent_a": cfg_a.get(k), "child_b": cfg_b.get(k)}
            for k in all_keys
            if cfg_a.get(k) != cfg_b.get(k)
        }

        return _sanitize_obj(
            {
                "ok": True,
                "run_a": sa,
                "run_b": sb,
                "score_delta_pts": round(float(sb.get("primary_score_pct", 0.0)) - float(sa.get("primary_score_pct", 0.0)), 2),
                "cost_delta_usd": round(float(sb.get("cost_usd", 0.0)) - float(sa.get("cost_usd", 0.0)), 6),
                "confounders": confounders,
                "config_diff": config_diff,
                "rounds_a": a["detail"].get("rounds", []),
                "rounds_b": b["detail"].get("rounds", []),
            }
        )

    # --- 3. Live Pipeline & Event Tail ---

    def get_live_pipeline_state(self, *, track: str = "AgentHarness", event_cursor: int = 0) -> Dict[str, Any]:
        paused, pause_reason = is_paused(self.root)
        op_policy = load_operator_policy(self.root)
        cb = op_policy["circuit_breaker"]
        active_runs = self._list_active_run_records()
        running = [r for r in active_runs if r.get("status") == "running"]

        events: List[Dict[str, Any]] = []
        last_cursor = event_cursor
        conn = _connect_ro(self.root / "state" / "fennec_state.db")
        if conn is not None:
            try:
                rows = conn.execute(
                    "SELECT id, event_type, payload_json, timestamp_utc FROM telemetry_events WHERE id > ? ORDER BY id DESC LIMIT 80",
                    (int(event_cursor),),
                ).fetchall()
                for r in reversed(rows):
                    last_cursor = max(last_cursor, int(r["id"]))
                    events.append(
                        {
                            "id": int(r["id"]),
                            "event_type": r["event_type"],
                            "payload": _sanitize_obj(json.loads(r["payload_json"])),
                            "timestamp_utc": r["timestamp_utc"],
                        }
                    )
            finally:
                conn.close()

        # Describe real architectural stages accurately for each track
        if track == "TextClsHarness":
            stages = [
                {"id": "coordinator", "name": "Outer Coordinator", "owner": "Gemini 4 Neon (Host Session)", "state": "ready", "reason": "Controls experiment series, checkpoints, and scorecards."},
                {"id": "optimizer", "name": "Inner Optimizer (1 call/round)", "owner": "Azure GPT-6.2 Sol (gpt-6.2-sol-2026-11-17)", "state": "ready", "reason": "Reads evolve failures + assigned SIM view only."},
                {"id": "screener", "name": "4-Scope Registry & RRSI Screener", "owner": "mutation_registry.py + llm_sim_optimizer.py", "state": "enforced", "reason": "Blocks unknown keys, scope escalation, max_keys > 4, protected controls, and held-out leakage."},
                {"id": "budget", "name": "Atomic Budget Reserve", "owner": "BudgetManager (SQLite WAL)", "state": "blocked" if paused or cb["state"] == "OPEN" else "enforced", "reason": pause_reason or cb.get("last_trip_reason") or "Reserves max USD/calls/tokens before dispatch; caps $2.50/run, $25/day."},
                {"id": "retrieval_worker", "name": "Modular Retrieval & Frozen Policy", "owner": "ScopedCorpusHandle + Word/Char/Local ONNX Dense -> gpt-6.2-astra", "state": "running" if running else "idle", "reason": "Retrieves strictly from train_memory; zero diagnostic metadata in prompts."},
                {"id": "evolve_score", "name": "Evolve Mechanical Scoring", "owner": "TextClsEvaluator (parse_predicted_label)", "state": "idle", "reason": "Exact label verification on evolve split; sealed held_out stays isolated."},
                {"id": "select", "name": "Paired Candidate Selection", "owner": "run_text_cls_rsi_stage", "state": "idle", "reason": "Requires strictly positive evolve gain; retains parent when weak."},
                {"id": "sim_update", "name": "SIM & Audit Log Update", "owner": "SelfImprovementMemory (per-arm isolated SQLite WAL)", "state": "idle", "reason": "Appends chosen attempt chronologically; rejected edits go to separate proposal_audit_log."},
            ]
        else:
            stages = [
                {"id": "coordinator", "name": "Outer Coordinator", "owner": "Gemini 4 Neon (Host Session)", "state": "ready", "reason": "Manages queue, leases, checkpoints, and rollback."},
                {"id": "optimizer", "name": "Diagnostic Proposer", "owner": "DiagnosticProposer (rsi.py)", "state": "ready", "reason": "Groups evolve rollout failures by root cause and reads full SIM."},
                {"id": "screener", "name": "RRSI Pre-Execution Screener", "owner": "screen_candidate_manifest (control.py)", "state": "enforced", "reason": "Rejects protected paths, task-ID shortcuts, sealed references, and >4 keys."},
                {"id": "budget", "name": "Atomic Budget Reserve", "owner": "BudgetManager (SQLite WAL)", "state": "blocked" if paused or cb["state"] == "OPEN" else "enforced", "reason": pause_reason or cb.get("last_trip_reason") or "Reserves worst-case charge before every solver call."},
                {"id": "worker", "name": "AgentHarness Worker Sandbox", "owner": "AgentHarness + IsolatedTaskMemory (offline_replay / gpt-5.4-mini)", "state": "running" if running else "idle", "reason": "Disposable temp workspace, allowed_tools allowlist, zero SIM access."},
                {"id": "evolve_score", "name": "Deterministic Mechanical Verifier", "owner": "evaluator.py (unit tests / SQL / citations / final state)", "state": "idle", "reason": "Scores evolve tasks and computes clustered 95% paired bootstrap CI."},
                {"id": "select", "name": "Paired Selection Gate", "owner": "evaluate_selection_gate (evaluator.py)", "state": "idle", "reason": "Accepts candidate only on paired gain without regressions; else retains parent."},
                {"id": "sim_update", "name": "SIM & Lineage Pointer Update", "owner": "SelfImprovementMemory + SQLiteStateStore", "state": "idle", "reason": "Updates experimental_head atomically; stable_pointer stays behind independent gate."},
            ]

        return _sanitize_obj(
            {
                "track": track,
                "paused": paused,
                "pause_reason": pause_reason,
                "circuit_breaker": cb,
                "persistent_mode": bool(op_policy["controls"].get("persistent_mode", False)),
                "active_runs": active_runs[:15],
                "stages": stages,
                "events": events,
                "event_cursor": last_cursor,
                "supported_actions": {
                    "pause": True,
                    "resume": True,
                    "cancel_active_run": len(running) > 0,
                    "retry_last_offline": True,
                    "emergency_stop": True,
                },
                "in_flight_explanation": (
                    "Pause sets control/stop_flag.json so no new round or queued job starts; an in-flight model call finishes and reconciles its budget reservation cleanly. "
                    "Cancel terminates the active worker process immediately and cancels unspent reservations."
                ),
            }
        )

    # --- 4. SIM Explorer & Separate Proposal Audit Log ---

    def get_sim_explorer(self) -> Dict[str, Any]:
        problems: List[Dict[str, Any]] = []
        audit_rows: List[Dict[str, Any]] = []

        def _read_db_sim(db_path: Path, source_label: str) -> None:
            conn = _connect_ro(db_path)
            if conn is None:
                return
            try:
                recs = conn.execute("SELECT * FROM sim_records ORDER BY opened_round ASC, problem_id ASC").fetchall()
                for r in recs:
                    atts = conn.execute(
                        "SELECT * FROM sim_attempts WHERE problem_id = ? ORDER BY id ASC",
                        (r["problem_id"],),
                    ).fetchall()
                    problems.append(
                        {
                            "source_store": source_label,
                            "problem_id": r["problem_id"],
                            "diagnosis": r["diagnosis"],
                            "aliases": json.loads(r["aliases_json"]),
                            "opened_round": int(r["opened_round"]),
                            "source_run": r["source_run"],
                            "updated_utc": r["updated_utc"],
                            "attempts": [
                                {
                                    "round": int(a["round"]),
                                    "parent_hash": a["parent_hash"],
                                    "patch_hash": a["patch_hash"],
                                    "rationale": a["rationale"],
                                    "predicted_ids": json.loads(a["predicted_ids_json"]),
                                    "fixed_ids": json.loads(a["fixed_ids_json"]),
                                    "missed_ids": json.loads(a["missed_ids_json"]),
                                    "regressed_ids": json.loads(a["regressed_ids_json"]),
                                    "passed": int(a["passed"]),
                                    "total": int(a["total"]),
                                    "domain": a["domain"],
                                    "benchmark_revision": a["benchmark_revision"],
                                    "policy_version": a["policy_version"],
                                    "config_hash": a["config_hash"],
                                    "cost": float(a["cost"]),
                                    "latency": float(a["latency"]),
                                    "evidence_uri": a["evidence_uri"],
                                    "timestamp_utc": a["timestamp_utc"],
                                }
                                for a in atts
                            ],
                        }
                    )
                audits = conn.execute("SELECT * FROM proposal_audit_log ORDER BY id DESC LIMIT 120").fetchall()
                for a in audits:
                    audit_rows.append(
                        {
                            "source_store": source_label,
                            "manifest_id": a["manifest_id"],
                            "round": int(a["round"]),
                            "parent_hash": a["parent_hash"],
                            "patch_hash": a["patch_hash"],
                            "status": a["status"],
                            "reasons": json.loads(a["reasons_json"]),
                            "manifest": json.loads(a["manifest_json"]),
                            "outcome": json.loads(a["outcome_json"]) if a["outcome_json"] else None,
                            "timestamp_utc": a["timestamp_utc"],
                        }
                    )
            finally:
                conn.close()

        _read_db_sim(self.root / "state" / "fennec_state.db", "AgentHarness (state/fennec_state.db)")
        arm_dir = self.root / "state" / "track_a_arms"
        if arm_dir.exists():
            for dbp in sorted(arm_dir.glob("*.db")):
                _read_db_sim(dbp, f"Track A Arm ({dbp.stem})")

        # Also read archived Track A JSONL if arm DBs were cleaned or moved
        if not any("Track A" in p["source_store"] for p in problems):
            for jp in sorted((self.root / "experiments").glob("track_a_*sim*.jsonl")):
                for line in jp.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    try:
                        rec = json.loads(line)
                        problems.append({"source_store": f"Archive ({jp.name})", **rec})
                    except Exception:
                        pass

        return _sanitize_obj(
            {
                "problem_count": len(problems),
                "audit_count": len(audit_rows),
                "problems": problems,
                "proposal_audit_log": audit_rows,
                "isolation_guarantees": {
                    "solver_cannot_access_sim": True,
                    "neon_local_notes_isolated": True,
                    "held_out_blocked_from_sim": True,
                    "rejected_proposals_kept_separate": True,
                },
            }
        )

    # --- 5. Retrieval Lab ---

    def get_retrieval_status(self) -> Dict[str, Any]:
        cfg, _, _ = load_effective_config(self.root)
        ret_cfg = cfg.get("retrieval", {})
        idx_store = VersionedIndexStore(self.root / str(ret_cfg.get("index_store_dir", "state/retrieval_indexes")))
        dense_cfg = ret_cfg.get("local_dense_encoder", {})
        enc = LocalONNXEmbeddingEncoder(
            model_dir=self.root / "models" / "bge-small-en-v1.5",
            model_id=str(dense_cfg.get("model_id", DEFAULT_PINNED_MODEL_ID)),
            model_revision=str(dense_cfg.get("model_revision", DEFAULT_PINNED_REVISION)),
        )
        dense_ok, dense_reason = enc.is_available()

        p1_path = self.root / "experiments" / "runs" / "lexical_phase1_benchmark.json"
        p2_path = self.root / "experiments" / "runs" / "phase2_dense_hybrid_benchmark.json"
        live_path = self.root / "experiments" / "runs" / "retrieval_live_finalists_gpt-6.2-astra.json"
        p1 = json.loads(p1_path.read_text(encoding="utf-8")) if p1_path.exists() else None
        p2 = json.loads(p2_path.read_text(encoding="utf-8")) if p2_path.exists() else None
        live = json.loads(live_path.read_text(encoding="utf-8")) if live_path.exists() else None

        datasets: List[str] = []
        pub_man = self.root / "benchmarks" / "public_text_cls" / "manifest.json"
        if pub_man.exists():
            datasets = sorted(json.loads(pub_man.read_text(encoding="utf-8")).get("datasets", {}).keys())

        return _sanitize_obj(
            {
                "configured_active_profile": ret_cfg.get("active_profile", "legacy_bm25_char4"),
                "fallback_profile": ret_cfg.get("fallback_profile", "lexical_optimized"),
                "champion_state": idx_store.load_champion_state(),
                "disk_bytes": idx_store.total_disk_bytes(),
                "available_profiles": sorted(RETRIEVAL_PROFILES.keys()),
                "channels": {
                    "word_bm25": {"installed": True, "status": "available", "detail": "Compact postings BM25 + genuine multi-field BM25F (qnli_source, scitail)"},
                    "char_ngram": {"installed": True, "status": "available", "detail": "Legacy char-4 parity + tunable 3/4/5-grams with TF caps & DF pruning"},
                    "dense_vector": {
                        "installed": dense_ok,
                        "status": "available" if dense_ok else "unavailable",
                        "detail": f"Local CPU ONNX {dense_cfg.get('model_id')}@{str(dense_cfg.get('model_revision',''))[:12]} -> ExactNumpyVectorIndex",
                        "unavailable_reason": dense_reason,
                    },
                    "remote_embeddings": {
                        "installed": False,
                        "status": "disabled_by_policy",
                        "detail": "Remote Azure embeddings remain strictly disabled by default.",
                    },
                    "cross_encoder_reranker": {
                        "installed": False,
                        "status": "planned_unavailable",
                        "detail": "Not installed; PassThrough and lightweight LexicalOverlapReranker are available.",
                    },
                },
                "datasets": datasets,
                "phase1_summary": {
                    "legacy_parity_counts": p1.get("legacy_parity_counts"),
                    "frozen_champion": p1.get("frozen_lexical_champion_id"),
                    "full_evolve_results": p1.get("full_evolve_results"),
                } if p1 else None,
                "phase2_summary": {
                    "dense_model": p2.get("dense_model"),
                    "best_candidate": p2.get("best_phase2_candidate_id"),
                    "full_evolve_results": p2.get("full_evolve_results"),
                    "amdahl_concurrency": p2.get("amdahl_concurrency"),
                } if p2 else None,
                "live_finalists_summary": {
                    "promoted_champion_id": live.get("promoted_champion_id"),
                    "finalists": live.get("finalists"),
                    "contrasts_vs_legacy": live.get("contrasts_vs_legacy"),
                } if live else None,
                "isolation_note": "Track A train_memory retrieval, optimizer SIM, and AgentHarness TaskMemory are strictly isolated.",
            }
        )

    def run_retrieval_probe(
        self,
        *,
        dataset: str,
        query_text: str,
        profile_name: str = "hybrid_word_dense",
        top_k: int = 4,
        simulate_missing_dense: bool = False,
    ) -> Dict[str, Any]:
        if profile_name not in RETRIEVAL_PROFILES:
            return {"ok": False, "error": f"Unknown retrieval profile: {profile_name!r}"}
        train, _ = load_public_evolve_and_train(self.root)
        cfg, _, _ = load_effective_config(self.root)
        ret_cfg = cfg.get("retrieval", {})
        idx_store = VersionedIndexStore(self.root / str(ret_cfg.get("index_store_dir", "state/retrieval_indexes")))
        dense_cfg = ret_cfg.get("local_dense_encoder", {})
        model_dir = (self.root / "models" / "_nonexistent_fallback_test") if simulate_missing_dense else (self.root / "models" / "bge-small-en-v1.5")
        enc = LocalONNXEmbeddingEncoder(
            model_dir=model_dir,
            model_id=str(dense_cfg.get("model_id", DEFAULT_PINNED_MODEL_ID)),
            model_revision=str(dense_cfg.get("model_revision", DEFAULT_PINNED_REVISION)),
            max_cpu_threads=int(ret_cfg.get("resource_limits", {}).get("max_cpu_threads", 4)),
        )
        metric = str(dense_cfg.get("similarity_metric", "cosine"))
        pipe = ModularRetrievalPipeline(
            train,
            profile_name=profile_name,
            fallback_profile_name=str(ret_cfg.get("fallback_profile", "lexical_optimized")),
            index_store=idx_store,
            encoder=enc,
            vector_index_factory=lambda _c: ExactNumpyVectorIndex(idx_store, metric=metric),
            low_memory_mode=bool(load_operator_policy(self.root)["controls"].get("low_memory_safe_mode", False)),
        )
        t0 = time.perf_counter()
        res = pipe.retrieve_with_result({"example_id": "ui-probe", "dataset": dataset, "text": query_text}, {"top_k": int(top_k)})
        total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        mem = pipe.memory_summary()
        pipe.unload_heavy_resources()

        candidates_out = [
            {
                "rank": c.rank,
                "stable_id": c.stable_id,
                "fused_score": round(c.fused_score, 4),
                "channel_scores": {k: round(float(v), 4) for k, v in c.channel_scores.items()},
                "channel_ranks": dict(c.channel_ranks),
            }
            for c in res.fused_candidates[:12]
        ]
        return _sanitize_obj(
            {
                "ok": True,
                "dataset": dataset,
                "requested_profile": profile_name,
                "degraded_fallback": res.degraded,
                "fallback_profile": res.fallback_profile,
                "fallback_reason": res.fallback_reason,
                "selected_ids": list(res.rendered.selected_ids),
                "selected_labels": list(res.rendered.selected_labels),
                "estimated_tokens": res.rendered.estimated_tokens,
                "abstained": res.rendered.abstained,
                "total_ms": total_ms,
                "stage_timings_ms": res.stage_timings_ms,
                "route": {
                    "selected_channels": list(res.route.selected_channels),
                    "channel_weights": dict(res.route.channel_weights),
                    "signals": dict(res.route.signals),
                },
                "index_versions": res.index_versions,
                "memory_summary": mem,
                "candidates": candidates_out,
                "prompt_block": res.rendered.prompt_block,
            }
        )

    # --- 6. Evaluation & Human-Only Sealed Scorecards ---

    def get_evaluation_summary(self) -> Dict[str, Any]:
        track_a_path = max((self.root / "experiments" / "runs").glob("track_a_*_complete.json"),
                           key=lambda p: p.stat().st_mtime_ns, default=None)
        live_ret_path = self.root / "experiments" / "runs" / "retrieval_live_finalists_gpt-6.2-astra.json"
        track_a = json.loads(track_a_path.read_text(encoding="utf-8")) if track_a_path and track_a_path.is_file() else None
        live_ret = json.loads(live_ret_path.read_text(encoding="utf-8")) if live_ret_path.exists() else None

        # Strip per-example raw outputs from sealed data; return aggregate human-only scorecard summary ONLY
        arms_summary: Dict[str, Any] = {}
        if track_a:
            for k, v in track_a.get("target_arms", {}).items():
                arms_summary[k] = {
                    "sim_mode": v.get("sim_mode"),
                    "held_out_before_pct": v.get("held_out_before_pct"),
                    "held_out_after_pct": v.get("held_out_after_pct"),
                    "held_out_gain_pts": v.get("held_out_gain_pts"),
                    "held_out_paired_ci95": v.get("held_out_paired_ci95"),
                    "source_retention_after_pct": v.get("source_retention_after_pct"),
                    "stage_cost_usd": v.get("total_stage_cost_usd"),
                    "per_dataset_after": v.get("held_out_after_per_dataset"),
                }

        sealed_scorecards: List[Dict[str, Any]] = []
        sc_dir = self.root / "experiments" / "scorecards"
        if sc_dir.exists():
            for md in sorted(sc_dir.glob("*.md")):
                text = md.read_text(encoding="utf-8")
                is_sealed = "held-out" in text.lower() or "held_out" in text.lower() or "track_a" in md.name.lower()
                sealed_scorecards.append(
                    {
                        "name": md.name,
                        "path": str(md),
                        "contains_sealed_results": is_sealed,
                        "human_only_read_only": True,
                        "markdown": text,
                    }
                )

        return _sanitize_obj(
            {
                "fixed_retrieval_crsi_study": {
                    "study_id": track_a.get("study_id"),
                    "policy_model": track_a.get("policy_model"),
                    "optimizer_model": track_a.get("optimizer_model"),
                    "total_cost_usd": track_a.get("total_study_cost_usd"),
                    "arms": arms_summary,
                    "paired_comparisons": track_a.get("paired_comparisons"),
                    "note": "Pilot 1 ran with fixed baseline retrieval. Evolvable retrieval studies are reported separately.",
                } if track_a else None,
                "retrieval_isolation_study": {
                    "policy_model_verified": live_ret.get("policy_model_verified"),
                    "optimizer_verification": live_ret.get("optimizer_verification"),
                    "promoted_champion_id": live_ret.get("promoted_champion_id"),
                    "finalists": live_ret.get("finalists"),
                    "contrasts_vs_legacy": live_ret.get("contrasts_vs_legacy"),
                    "total_cost_usd": live_ret.get("total_live_cost_usd"),
                    "note": "Evaluated on evolve split only (held_out sealed and untouched); prompts & rubrics frozen.",
                } if live_ret else None,
                "sealed_scorecards_human_only": sealed_scorecards,
                "isolation_notice": (
                    "Sealed held-out examples, labels, and traces are inaccessible to the Experiment Builder, "
                    "Optimizer, SIM, and Search. Sealed scorecards are strictly human-only read-only views."
                ),
            }
        )

    # --- 7. Models, Budgets & Resources ---

    def get_models_budgets_resources(self) -> Dict[str, Any]:
        load_dotenv_file(self.root / ".env")
        cfg, cfg_hash, _ = load_effective_config(self.root)
        op_policy = load_operator_policy(self.root)
        mig_path = self.root / "state" / "optimizer_migration_checkpoint.json"
        mig = json.loads(mig_path.read_text(encoding="utf-8")) if mig_path.exists() else {}

        roles_out: Dict[str, Any] = {}
        for rname, rcfg in cfg.get("roles", {}).items():
            if not isinstance(rcfg, dict):
                continue
            req = rcfg.get("requested_model_id", rcfg.get("model_id"))
            ver = rcfg.get("verified_model_id")
            vstat = str(rcfg.get("verification_status", "unverified"))
            owned = str(rcfg.get("owned_by", "fennec_config"))
            handoff_needed = owned == "host_session" and (ver != req or vstat.startswith("pending"))
            roles_out[rname] = {
                "role": rname,
                "owned_by": owned,
                "provider": rcfg.get("provider", "host_session" if owned == "host_session" else "unknown"),
                "requested_model_id": req,
                "verified_model_id": ver,
                "verification_status": vstat,
                "handoff_required": handoff_needed,
                "max_calls_per_round": rcfg.get("max_calls_per_round"),
                "frozen_weights": rname in {"task_solver", "track_a_policy"},
            }

        return _sanitize_obj(
            {
                "config_hash": cfg_hash,
                "roles": roles_out,
                "migration_checkpoint": mig,
                "api_budget_ledger": self._read_budget_breakdown(),
                "manual_subscription_note": (
                    "Manual subscription quota snapshots (Claude/Codex/Antigravity) live separately in the Local tools (Neon) workspace "
                    "and are never mixed into Fennec's SQLite API spending ledger."
                ),
                "host_resources": host_system_telemetry(),
                "resource_limits": {
                    "max_parallel_workers": cfg["budgets"]["max_parallel_workers"],
                    "max_wall_seconds_per_run": cfg["budgets"]["max_wall_seconds_per_run"],
                    "max_wall_seconds_per_task": cfg["budgets"]["max_wall_seconds_per_task"],
                    "retrieval_limits": cfg.get("retrieval", {}).get("resource_limits", {}),
                    "low_memory_safe_mode": bool(op_policy["controls"].get("low_memory_safe_mode", False)),
                },
            }
        )

    # --- 8. Automation, Operator Controls & Recovery ---

    def get_automation_and_controls(self) -> Dict[str, Any]:
        cfg, _, _ = load_effective_config(self.root)
        paused, pause_reason = is_paused(self.root)
        op_policy = load_operator_policy(self.root)
        ckpt_path = self.root / "state" / "latest_checkpoint.json"
        ckpt = json.loads(ckpt_path.read_text(encoding="utf-8")) if ckpt_path.exists() else None
        active_runs = self._list_active_run_records()

        jobs: List[Dict[str, Any]] = []
        conn = _connect_ro(self.root / "state" / "fennec_state.db")
        if conn is not None:
            try:
                rows = conn.execute("SELECT job_id, job_type, status, attempts, max_attempts, last_error, updated_utc FROM jobs ORDER BY updated_utc DESC LIMIT 40").fetchall()
                jobs = [dict(r) for r in rows]
            finally:
                conn.close()

        return _sanitize_obj(
            {
                "scheduler_authoritative_owner": "Fennec CLI / OS Task Scheduler (Neon local timers stay separate and never invoke Fennec metered runs)",
                "scheduler_status": "prepared_disabled_by_default",
                "recurring_runs_enabled": bool(op_policy["controls"].get("allow_background_schedule", False)),
                "startup_services_enabled": False,
                "schedule_config": cfg.get("schedule", {}),
                "paused": paused,
                "pause_reason": pause_reason,
                "operator_policy": op_policy,
                "latest_checkpoint": ckpt,
                "active_runs": active_runs[:15],
                "recent_jobs": jobs,
                "budget": self._read_budget_breakdown(),
            }
        )

    # --- 9. Preview & Idempotent Launch ---

    def preview_experiment(self, spec: Mapping[str, Any]) -> Dict[str, Any]:
        cfg, cfg_hash, _ = load_effective_config(self.root)
        owner = load_owner_limits(self.root)
        track = str(spec.get("track", "AgentHarness"))
        mode = str(spec.get("mode", "")).strip().lower()
        provider = str(spec.get("provider", "azure_openai" if mode == "live" else "offline_replay"))
        model_id = str(spec.get("model_id", "gpt-6.2-astra" if provider != "offline_replay" else "offline-replay-v1"))
        rounds = max(1, min(10, int(spec.get("rounds", 2))))
        proposals = max(1, min(5, int(spec.get("proposals", spec.get("proposals_per_round", 2)))))
        rollouts = max(1, min(5, int(spec.get("rollouts", spec.get("rollouts_per_task", 1)))))
        workers = max(1, min(int(owner["operating_limits"]["max_parallel_workers"]), int(spec.get("workers", 1))))
        seed = int(spec.get("seed", 20261214))
        sim_mode = str(spec.get("sim_mode", "full"))
        retrieval_profile = str(spec.get("retrieval_profile", "hybrid_word_dense"))
        patch_overrides = dict(spec.get("patch_overrides") or {})

        metered = (mode == "live") or (provider != "offline_replay")
        uses_dense = track == "TextClsHarness" and "dense_vector" in RETRIEVAL_PROFILES.get(retrieval_profile, {}).get("enabled_channels", [])
        errors: List[str] = []
        if (mode == "offline" and provider != "offline_replay") or (mode == "live" and provider == "offline_replay"):
            errors.append("mode_provider_mismatch")
        if track not in {"AgentHarness", "TextClsHarness"}:
            errors.append("unknown_track")

        # Estimate calls & worst-case cost conservatively
        if track == "AgentHarness":
            n_tasks = 16
            est_calls = n_tasks * rollouts * (1 + rounds * proposals) * 3
            est_cost = 0.0 if not metered else round(est_calls * 0.0012, 4)
            cmd = [
                sys.executable, "-m", "fennec_harness.cli",
                "--project-root", str(self.root),
                "--preset", "offline" if not metered else "balanced",
                "evolve",
                "--rounds", str(rounds),
                "--proposals", str(proposals),
                "--rollouts", str(rollouts),
                "--workers", str(workers),
                "--sim-mode", sim_mode,
                "--provider", provider,
                "--model", model_id,
            ]
        else:
            from fennec_harness.run_track_a import MODEL_PRICING, study_calls, study_seed, SIM_STRATEGIES
            source_model = str(spec.get("source_policy_model") or "")
            effort = spec.get("reasoning_effort", "low")
            if effort not in ("low", "medium", "high"):
                errors.append("invalid_reasoning_effort")
            use_selector = spec.get("llm_selector") is True
            strategy = str(spec.get("sim_strategy") or "")
            if strategy and strategy not in SIM_STRATEGIES:
                errors.append("unknown_sim_strategy")
            uses_dense = uses_dense or strategy in SIM_STRATEGIES[1:]
            cases = int(spec.get("cases_per_dataset", 1))
            if cases not in range(7):
                errors.append("invalid_cases_per_dataset")
            if retrieval_profile not in RETRIEVAL_PROFILES:
                errors.append("unknown_retrieval_profile")
            if metered:
                if provider != "azure_openai":
                    errors.append("track_a_requires_azure_openai")
                if any(m not in MODEL_PRICING for m in (model_id, source_model or model_id, spec.get("optimizer_model", "gpt-6.2-sol"))):
                    errors.append("unknown_deployment_or_missing_pricing")
                if source_model == model_id:
                    errors.append("choose_distinct_policy_models")
                try:
                    study_seed(retrieval_profile, patch_overrides)
                except (ValueError, TypeError) as exc:
                    errors.append(str(exc))
            n = cases or 6
            est_calls = study_calls((7 if source_model else 3) * n, 7 * n, rounds, proposals, use_selector, strategy) if metered else 0
            if est_calls > int(owner["conservative_resource_caps"]["max_calls_per_run"]):
                errors.append("study_exceeds_call_cap_reduce_cases_rounds_or_proposals")
            est_cost = 0.0 if not metered else round(est_calls * 0.0055, 4)
            cmd = [
                sys.executable, "-m", "fennec_harness.cli",
                "--project-root", str(self.root),
                "retrieval", "benchmark", "--phase", "phase2" if uses_dense else "phase1",
            ] if not metered else [
                sys.executable, "-m", "fennec_harness.run_track_a",
                "--project-root", str(self.root),
                "--policy-model", model_id,
                "--optimizer-model", str(spec.get("optimizer_model", "gpt-6.2-sol")),
                "--rounds", str(rounds),
                "--proposals", str(proposals),
                "--workers", str(workers),
                "--cases-per-dataset", str(cases),
                "--seed", str(seed),
                *(["--reasoning-effort", effort] if MODEL_PRICING.get(model_id, {}).get("supports_reasoning_effort") else []),
                "--retrieval-profile", retrieval_profile,
                "--patch-json", json.dumps(patch_overrides, sort_keys=True, separators=(",", ":")),
                *(["--source-policy-model", source_model] if source_model else []),
                *(["--sim-strategy", strategy] if strategy else []),
                *(["--llm-selector"] if use_selector else []),
                *(["--live-approved"] if spec.get("live_approved") is True else []),
            ]

        if patch_overrides:
            ok_p, p_reasons = DEFAULT_MUTATION_REGISTRY.validate_patch(
                patch_overrides,
                allowed_scope="per_iteration",
                experimental_phase="hybrid" if uses_dense else "lexical_only",
            )
            if not ok_p:
                errors.extend(p_reasons)

        budget = self._read_budget_breakdown()
        if metered and est_cost > budget["per_run_cap_usd"]:
            errors.append(f"estimated_cost_${est_cost:.4f}_exceeds_per_run_cap_${budget['per_run_cap_usd']:.2f}")
        if metered and est_cost > budget["remaining_day_usd"]:
            errors.append(f"estimated_cost_${est_cost:.4f}_exceeds_daily_remaining_${budget['remaining_day_usd']:.4f}")

        ok_guard, guard_reasons = check_dispatch_guardrails(
            self.root,
            metered=metered,
            estimated_cost_usd=est_cost,
            workers=workers,
            uses_dense=uses_dense,
            live_approved=bool(spec.get("live_approved", False)),
        )
        if metered:
            load_dotenv_file(self.root / ".env")
            if provider == "azure_openai" and not (os.environ.get("AZURE_OPENAI_API_KEY") and (os.environ.get("AZURE_OPENAI_ENDPOINT") or os.environ.get("AZURE_OPENAI_BASE_URL"))):
                ok_guard = False
                guard_reasons.append("missing_provider_credentials:azure_openai")
            elif provider == "openai_compatible" and not os.environ.get("OPENAI_API_KEY"):
                ok_guard = False
                guard_reasons.append("missing_provider_credentials:openai_compatible")
            elif provider == "gemini" and not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
                ok_guard = False
                guard_reasons.append("missing_provider_credentials:gemini")

        # Compute parent diff against current harness_defaults
        parent_cfg = cfg["harness_defaults"] if track == "AgentHarness" else RETRIEVAL_PROFILES.get(retrieval_profile, {}).get("defaults", {})
        if track == "TextClsHarness" and metered and retrieval_profile in RETRIEVAL_PROFILES:
            parent_cfg = study_seed(retrieval_profile, {})
        effective_cfg = deep_merge(parent_cfg, patch_overrides)
        parent_diff = {
            k: {"parent": parent_cfg.get(k), "candidate": effective_cfg.get(k)}
            for k in sorted(set(parent_cfg.keys()) | set(effective_cfg.keys()))
            if parent_cfg.get(k) != effective_cfg.get(k)
        }

        return _sanitize_obj(
            {
                "valid": len(errors) == 0,
                "validation_errors": errors,
                "guardrails_passed": ok_guard,
                "guardrail_blocks": guard_reasons,
                "track": track,
                "provider": provider,
                "model_id": model_id,
                "metered": metered,
                "data_destination": "Local PC only (zero network, $0)" if not metered else f"Authorized Azure endpoint ({provider})",
                "estimated_calls": est_calls,
                "estimated_cost_usd": est_cost,
                "max_reserved_cost_usd": est_cost,  # Legacy API name. Calls reserve individually.
                "budget_remaining_day_usd": budget["remaining_day_usd"],
                "per_run_cap_usd": budget["per_run_cap_usd"],
                "stop_conditions": [
                    f"Max rounds = {rounds}",
                    f"Per-run USD cap <= ${budget['per_run_cap_usd']:.2f}",
                    f"Daily USD cap <= ${budget['daily_cap_usd']:.2f}",
                    "Circuit breaker trips on consecutive failures",
                    "Immediate halt if control/stop_flag.json is paused",
                ],
                "parent_diff": parent_diff,
                "effective_config": effective_cfg,
                "config_hash": cfg_hash,
                "command": cmd,
            }
        )

    def _load_commands_ledger(self) -> Dict[str, Any]:
        if not self.commands_ledger_path.exists():
            return {"commands": {}}
        try:
            return json.loads(self.commands_ledger_path.read_text(encoding="utf-8"))
        except Exception:
            return {"commands": {}}

    def launch_experiment(
        self,
        spec: Mapping[str, Any],
        *,
        command_id: Optional[str] = None,
        wait_for_completion: bool = False,
    ) -> Dict[str, Any]:
        """Idempotently launch a validated experiment run (attached or persistent detached worker)."""
        cid = command_id or f"cmd-{uuid.uuid4().hex[:12]}"
        op_policy = load_operator_policy(self.root)

        # 1. Idempotency lock: prevent duplicate dispatch on double-click / crash / reconnect
        ledger = self._load_commands_ledger()
        if op_policy["controls"].get("idempotent_dispatch_lock", True) and cid in ledger.get("commands", {}):
            prev = ledger["commands"][cid]
            return _sanitize_obj({"launched": False, "duplicate_blocked": True, "command_id": cid, "existing": prev})

        prev_check = self.preview_experiment(spec)
        if not prev_check["valid"]:
            return _sanitize_obj({"launched": False, "error": "validation_failed", "reasons": prev_check["validation_errors"] + prev_check["guardrail_blocks"]})
        if not prev_check["guardrails_passed"]:
            return _sanitize_obj({"launched": False, "error": "guardrails_blocked", "reasons": prev_check["guardrail_blocks"]})

        # 2. Dry-run shadow preview mode: validates everything without spawning or mutating
        if op_policy["controls"].get("dry_run_mode", False):
            return _sanitize_obj({"launched": False, "dry_run_preview": True, "command_id": cid, "preview": prev_check})

        run_id = f"ui-run-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{uuid.uuid4().hex[:6]}"
        self.active_runs_dir.mkdir(parents=True, exist_ok=True)
        log_path = self.active_runs_dir / f"{run_id}.log"
        rc_path = self.active_runs_dir / f"{run_id}.exitcode"
        meta_path = self.active_runs_dir / f"{run_id}.json"

        persistent = bool(op_policy["controls"].get("persistent_mode", False))
        cmd = prev_check["command"]
        env = dict(os.environ)
        env["PYTHONPATH"] = str(self.root / "src")
        env["PYTHONUTF8"] = "1"

        # Wrap execution via tiny inline bootstrap so exitcode is atomically written even when detached!
        wrapper_code = (
            "import subprocess, sys, pathlib; "
            f"p = subprocess.run({cmd!r}); "
            f"pathlib.Path({str(rc_path)!r}).write_text(str(p.returncode), encoding='utf-8'); "
            "sys.exit(p.returncode)"
        )
        spawn_args = [sys.executable, "-u", "-c", wrapper_code]
        creationflags = 0
        if os.name == "nt":
            if persistent:
                creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW
            else:
                creationflags = subprocess.CREATE_NO_WINDOW

        log_fh = log_path.open("w", encoding="utf-8")
        try:
            proc = subprocess.Popen(
                spawn_args,
                cwd=str(self.root),
                env=env,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                creationflags=creationflags,
                close_fds=(os.name != "nt"),
            )
        finally:
            log_fh.close()

        rec = {
            "run_id": run_id,
            "command_id": cid,
            "pid": proc.pid,
            "track": prev_check["track"],
            "provider": prev_check["provider"],
            "model_id": prev_check["model_id"],
            "metered": prev_check["metered"],
            "persistent_mode": persistent,
            "status": "running",
            "stage": "Executing worker",
            "started_utc": utc_now_iso(),
            "log_path": str(log_path),
            "command": cmd,
        }
        atomic_write_json(meta_path, rec)

        # Record command_id in idempotency ledger
        ledger.setdefault("commands", {})[cid] = {"run_id": run_id, "created_utc": utc_now_iso()}
        # Cap ledger size cleanly to last 200 entries
        if len(ledger["commands"]) > 200:
            for old_k in list(ledger["commands"].keys())[:-200]:
                ledger["commands"].pop(old_k, None)
        atomic_write_json(self.commands_ledger_path, ledger)

        # Emit telemetry event into engine SQLite store
        try:
            store = SQLiteStateStore(self.root / "state" / "fennec_state.db", project_root=self.root)
            store.emit("desktop_run_launched", {"run_id": run_id, "command_id": cid, "track": prev_check["track"], "metered": prev_check["metered"], "persistent_mode": persistent})
        except Exception:
            pass

        if wait_for_completion:
            rc = proc.wait(timeout=180)
            rec["status"] = "completed" if rc == 0 else "failed"
            rec["exit_code"] = rc
            rec["ended_utc"] = utc_now_iso()
            atomic_write_json(meta_path, rec)
            record_worker_outcome(self.root, succeeded=(rc == 0), error_reason=None if rc == 0 else f"exit_code_{rc}")

        return _sanitize_obj({"launched": True, "duplicate_blocked": False, "run": rec})

    def cancel_run(self, run_id: str) -> Dict[str, Any]:
        meta_path = self.active_runs_dir / f"{run_id}.json"
        if not meta_path.exists():
            return {"ok": False, "error": f"Active run {run_id!r} not found"}
        rec = json.loads(meta_path.read_text(encoding="utf-8"))
        killed = _kill_pid(int(rec.get("pid") or 0))
        rec["status"] = "cancelled"
        rec["ended_utc"] = utc_now_iso()
        atomic_write_json(meta_path, rec)
        return {"ok": True, "run_id": run_id, "process_terminated": killed}

    def emergency_stop_all(self, reason: str = "operator_emergency_kill_switch") -> Dict[str, Any]:
        pause_res = set_pause(self.root, paused=True, reason=reason, requested_by="emergency_kill_switch")
        # Also latch circuit breaker OPEN so nothing restarts until human operator explicitly resets it
        pol = load_operator_policy(self.root)
        pol["circuit_breaker"] = {
            "state": "OPEN",
            "consecutive_failures": int(pol["controls"].get("circuit_breaker_max_consecutive_failures", 3)),
            "last_trip_reason": reason,
            "last_trip_utc": utc_now_iso(),
        }
        pol["updated_utc"] = utc_now_iso()
        atomic_write_json(self.root / "control" / "operator_policy.json", pol)
        killed: List[str] = []
        for rec in self._list_active_run_records():
            if rec.get("status") == "running":
                _kill_pid(int(rec.get("pid") or 0))
                rec["status"] = "killed_emergency_stop"
                rec["ended_utc"] = utc_now_iso()
                atomic_write_json(self.active_runs_dir / f"{rec['run_id']}.json", rec)
                killed.append(rec["run_id"])
        try:
            store = SQLiteStateStore(self.root / "state" / "fennec_state.db", project_root=self.root)
            store.emit("emergency_stop_all", {"reason": reason, "terminated_runs": killed})
        except Exception:
            pass
        return {"ok": True, "pause": pause_res, "terminated_runs": killed, "operator_policy": pol}

    def set_operator_control_cmd(self, key: str, value: Any) -> Dict[str, Any]:
        try:
            pol = update_operator_control(self.root, key, value, actor="human_operator")
            return {"ok": True, "operator_policy": pol}
        except (PermissionError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}

    def reset_breaker_cmd(self) -> Dict[str, Any]:
        pol = reset_circuit_breaker(self.root, actor="human_operator")
        return {"ok": True, "operator_policy": pol}


def dispatch_bridge_action(project_root: Path, action: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Single JSON-in / JSON-out dispatcher for CLI bridge invocations."""
    b = FennecHarnessBridge(project_root)
    p = payload or {}
    if action == "health":
        return b.health_and_capabilities()
    if action == "runs":
        return b.list_runs(
            track=p.get("track"),
            model=p.get("model"),
            outcome=p.get("outcome"),
            query=p.get("query"),
            offset=int(p.get("offset", 0)),
            limit=int(p.get("limit", 50)),
        )
    if action == "run_detail":
        return b.get_run_detail(str(p["run_id"]))
    if action == "compare":
        return b.compare_runs(str(p["run_id_a"]), str(p["run_id_b"]))
    if action == "pipeline":
        return b.get_live_pipeline_state(track=str(p.get("track", "AgentHarness")), event_cursor=int(p.get("event_cursor", 0)))
    if action == "sim":
        return b.get_sim_explorer()
    if action == "retrieval_status":
        return b.get_retrieval_status()
    if action == "retrieval_probe":
        return b.run_retrieval_probe(
            dataset=str(p["dataset"]),
            query_text=str(p["query_text"]),
            profile_name=str(p.get("profile_name", "hybrid_word_dense")),
            top_k=int(p.get("top_k", 4)),
            simulate_missing_dense=bool(p.get("simulate_missing_dense", False)),
        )
    if action == "evaluation":
        return b.get_evaluation_summary()
    if action == "models_budgets":
        return b.get_models_budgets_resources()
    if action == "mutation_registry":
        return DEFAULT_MUTATION_REGISTRY.to_schema_document()
    if action == "automation":
        return b.get_automation_and_controls()
    if action == "preview":
        return b.preview_experiment(p)
    if action == "launch":
        spec_obj = p.get("spec") if isinstance(p.get("spec"), dict) else p
        return b.launch_experiment(
            spec_obj,
            command_id=p.get("command_id"),
            wait_for_completion=bool(p.get("wait", p.get("wait_for_completion", False))),
        )
    if action == "cancel":
        return b.cancel_run(str(p["run_id"]))
    if action == "pause":
        return {"ok": True, "pause": set_pause(project_root, paused=bool(p.get("paused", True)), reason=str(p.get("reason", "desktop_operator")))}
    if action == "emergency_stop":
        return b.emergency_stop_all(reason=str(p.get("reason", "desktop_emergency_stop")))
    if action == "set_control":
        return b.set_operator_control_cmd(str(p["key"]), p["value"])
    if action == "reset_breaker":
        return b.reset_breaker_cmd()
    raise ValueError(f"Unknown bridge action: {action!r}")
