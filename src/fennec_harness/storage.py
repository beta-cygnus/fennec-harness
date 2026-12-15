"""SQLite WAL durable state store, leases, job queue, checkpoints, SIM archive, and JSONL export."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from fennec_harness.control import atomic_write_json, utc_now_iso
from fennec_harness.protocols import RolloutTrace


SCHEMA_VERSION = 1

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=FULL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_utc TEXT NOT NULL,
    notes TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS leases (
    lease_name TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    acquired_utc TEXT NOT NULL,
    heartbeat_utc TEXT NOT NULL,
    expires_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    job_type TEXT NOT NULL,
    status TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 100,
    payload_json TEXT NOT NULL,
    result_json TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    next_retry_utc TEXT,
    last_error TEXT,
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS checkpoints (
    checkpoint_id TEXT PRIMARY KEY,
    payload_json TEXT NOT NULL,
    created_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS budget_reservations (
    reservation_id TEXT PRIMARY KEY,
    utc_day TEXT NOT NULL,
    run_id TEXT NOT NULL,
    worker_id TEXT NOT NULL,
    status TEXT NOT NULL,
    reserved_usd REAL NOT NULL,
    actual_usd REAL NOT NULL DEFAULT 0.0,
    reserved_calls INTEGER NOT NULL DEFAULT 0,
    actual_calls INTEGER NOT NULL DEFAULT 0,
    reserved_input_tokens INTEGER NOT NULL DEFAULT 0,
    actual_input_tokens INTEGER NOT NULL DEFAULT 0,
    reserved_output_tokens INTEGER NOT NULL DEFAULT 0,
    actual_output_tokens INTEGER NOT NULL DEFAULT 0,
    created_utc TEXT NOT NULL,
    reconciled_utc TEXT
);

CREATE TABLE IF NOT EXISTS rollouts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    family TEXT NOT NULL,
    split TEXT NOT NULL,
    rollout_index INTEGER NOT NULL,
    harness_hash TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    model_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    passed INTEGER NOT NULL,
    score REAL NOT NULL,
    first_attempt_passed INTEGER NOT NULL,
    failure_category TEXT,
    wall_seconds REAL NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    calls INTEGER NOT NULL,
    tool_calls INTEGER NOT NULL,
    retries INTEGER NOT NULL,
    cost_usd REAL NOT NULL,
    is_functional_simulation INTEGER NOT NULL,
    trace_json TEXT NOT NULL,
    timestamp_utc TEXT NOT NULL,
    UNIQUE(run_id, task_id, rollout_index, harness_hash)
);

CREATE TABLE IF NOT EXISTS experiments (
    experiment_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    parent_hash TEXT NOT NULL,
    candidate_hash TEXT,
    decision TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    created_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sim_records (
    problem_id TEXT PRIMARY KEY,
    diagnosis TEXT NOT NULL,
    aliases_json TEXT NOT NULL,
    opened_round INTEGER NOT NULL,
    source_run TEXT NOT NULL,
    updated_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sim_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    problem_id TEXT NOT NULL REFERENCES sim_records(problem_id),
    round INTEGER NOT NULL,
    parent_hash TEXT NOT NULL,
    patch_hash TEXT NOT NULL,
    rationale TEXT NOT NULL,
    predicted_ids_json TEXT NOT NULL,
    fixed_ids_json TEXT NOT NULL,
    missed_ids_json TEXT NOT NULL,
    regressed_ids_json TEXT NOT NULL,
    passed INTEGER NOT NULL,
    total INTEGER NOT NULL,
    domain TEXT NOT NULL,
    benchmark_revision TEXT NOT NULL,
    policy_version TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    cost REAL NOT NULL,
    latency REAL NOT NULL,
    evidence_uri TEXT NOT NULL,
    timestamp_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proposal_audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    manifest_id TEXT UNIQUE NOT NULL,
    round INTEGER NOT NULL,
    parent_hash TEXT NOT NULL,
    patch_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    reasons_json TEXT NOT NULL,
    manifest_json TEXT NOT NULL,
    outcome_json TEXT,
    timestamp_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lineage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pointer_name TEXT NOT NULL,
    harness_hash TEXT NOT NULL,
    harness_config_json TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS telemetry_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    timestamp_utc TEXT NOT NULL
);
"""


def _parse_iso(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


class SQLiteStateStore:
    """Transactional local state store with crash-safe WAL mode and JSONL export."""

    def __init__(self, db_path: Path, project_root: Optional[Path] = None) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.project_root = project_root or self.db_path.parent.parent
        self._init_db()

    @contextlib.contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA busy_timeout=15000;")
            conn.execute("PRAGMA foreign_keys=ON;")
            yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            row = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
            current = row["v"] if row and row["v"] is not None else 0
            if current < SCHEMA_VERSION:
                conn.execute(
                    "INSERT OR REPLACE INTO schema_migrations (version, applied_utc, notes) VALUES (?, ?, ?)",
                    (SCHEMA_VERSION, utc_now_iso(), "Initial Fennec Harness SQLite WAL schema v1"),
                )

    def schema_version(self) -> int:
        with self.connect() as conn:
            row = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
            return int(row["v"]) if row and row["v"] is not None else 0

    # --- Exclusive Renewable Coordinator Lease ---

    def acquire_lease(self, owner_id: str, ttl_seconds: int = 300, lease_name: str = "coordinator") -> bool:
        now = datetime.now(timezone.utc)
        now_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        exp_iso = (now + timedelta(seconds=ttl_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT owner_id, expires_utc FROM leases WHERE lease_name = ?", (lease_name,)).fetchone()
                if row is not None:
                    existing_owner = row["owner_id"]
                    expires_dt = _parse_iso(row["expires_utc"])
                    if existing_owner != owner_id and expires_dt > now:
                        conn.execute("ROLLBACK")
                        return False
                conn.execute(
                    """
                    INSERT INTO leases (lease_name, owner_id, acquired_utc, heartbeat_utc, expires_utc)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(lease_name) DO UPDATE SET
                        owner_id=excluded.owner_id,
                        acquired_utc=CASE WHEN leases.owner_id=excluded.owner_id THEN leases.acquired_utc ELSE excluded.acquired_utc END,
                        heartbeat_utc=excluded.heartbeat_utc,
                        expires_utc=excluded.expires_utc
                    """,
                    (lease_name, owner_id, now_iso, now_iso, exp_iso),
                )
                conn.execute("COMMIT")
                return True
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def renew_lease(self, owner_id: str, ttl_seconds: int = 300, lease_name: str = "coordinator") -> bool:
        now = datetime.now(timezone.utc)
        now_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        exp_iso = (now + timedelta(seconds=ttl_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                cur = conn.execute(
                    "UPDATE leases SET heartbeat_utc = ?, expires_utc = ? WHERE lease_name = ? AND owner_id = ?",
                    (now_iso, exp_iso, lease_name, owner_id),
                )
                conn.execute("COMMIT")
                return cur.rowcount == 1
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def release_lease(self, owner_id: str, lease_name: str = "coordinator") -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM leases WHERE lease_name = ? AND owner_id = ?", (lease_name, owner_id))

    def get_lease(self, lease_name: str = "coordinator") -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM leases WHERE lease_name = ?", (lease_name,)).fetchone()
            return dict(row) if row else None

    # --- Durable Job Queue ---

    def enqueue(
        self,
        job_id: str,
        job_type: str,
        payload: Dict[str, Any],
        priority: int = 100,
        max_attempts: int = 3,
    ) -> bool:
        now_iso = utc_now_iso()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO jobs
                (job_id, job_type, status, priority, payload_json, attempts, max_attempts, created_utc, updated_utc)
                VALUES (?, ?, 'pending', ?, ?, 0, ?, ?, ?)
                """,
                (job_id, job_type, priority, json.dumps(payload, ensure_ascii=False), max_attempts, now_iso, now_iso),
            )
            return cur.rowcount == 1

    def claim_next_job(self) -> Optional[Dict[str, Any]]:
        now_iso = utc_now_iso()
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    """
                    SELECT * FROM jobs
                    WHERE status IN ('pending', 'retry_scheduled')
                      AND (next_retry_utc IS NULL OR next_retry_utc <= ?)
                    ORDER BY priority ASC, created_utc ASC
                    LIMIT 1
                    """,
                    (now_iso,),
                ).fetchone()
                if not row:
                    conn.execute("ROLLBACK")
                    return None
                conn.execute(
                    "UPDATE jobs SET status = 'running', attempts = attempts + 1, updated_utc = ? WHERE job_id = ?",
                    (now_iso, row["job_id"]),
                )
                conn.execute("COMMIT")
                job = dict(row)
                job["payload"] = json.loads(job["payload_json"])
                job["attempts"] += 1
                return job
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def complete_job(self, job_id: str, result: Dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE jobs SET status = 'completed', result_json = ?, updated_utc = ? WHERE job_id = ?",
                (json.dumps(result, ensure_ascii=False), utc_now_iso(), job_id),
            )

    def fail_job(self, job_id: str, error: str, backoff_seconds: int = 30) -> str:
        """Mark failed with bounded backoff, or quarantine once max_attempts reached."""
        now = datetime.now(timezone.utc)
        now_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        with self.connect() as conn:
            row = conn.execute("SELECT attempts, max_attempts FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if not row:
                return "missing"
            if row["attempts"] >= row["max_attempts"]:
                new_status = "quarantined"
                retry_iso = None
            else:
                new_status = "retry_scheduled"
                retry_iso = (now + timedelta(seconds=backoff_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
            conn.execute(
                "UPDATE jobs SET status = ?, last_error = ?, next_retry_utc = ?, updated_utc = ? WHERE job_id = ?",
                (new_status, error, retry_iso, now_iso, job_id),
            )
            return new_status

    def recover_interrupted_jobs(self) -> List[str]:
        """Move orphaned 'running' jobs back to 'pending' without losing attempts count."""
        now_iso = utc_now_iso()
        with self.connect() as conn:
            rows = conn.execute("SELECT job_id FROM jobs WHERE status = 'running'").fetchall()
            recovered = [r["job_id"] for r in rows]
            if recovered:
                conn.execute(
                    "UPDATE jobs SET status = 'pending', last_error = 'recovered_from_interruption', updated_utc = ? WHERE status = 'running'",
                    (now_iso,),
                )
            return recovered

    def list_jobs(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            if status:
                rows = conn.execute("SELECT * FROM jobs WHERE status = ? ORDER BY priority ASC, created_utc ASC", (status,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM jobs ORDER BY priority ASC, created_utc ASC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["payload"] = json.loads(d["payload_json"])
                d["result"] = json.loads(d["result_json"]) if d["result_json"] else None
                out.append(d)
            return out

    # --- Recovery Checkpoints ---

    def save_checkpoint(self, checkpoint: Dict[str, Any]) -> None:
        cid = checkpoint["checkpoint_id"]
        now_iso = checkpoint.get("updated_utc") or utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO checkpoints (checkpoint_id, payload_json, created_utc) VALUES (?, ?, ?)",
                (cid, json.dumps(checkpoint, ensure_ascii=False), now_iso),
            )
        # Also mirror latest checkpoint atomically on disk for easy inspection / crash recovery.
        latest_path = self.db_path.parent / "latest_checkpoint.json"
        atomic_write_json(latest_path, checkpoint)

    def load_latest_checkpoint(self) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM checkpoints ORDER BY created_utc DESC, rowid DESC LIMIT 1"
            ).fetchone()
            if row:
                return json.loads(row["payload_json"])
        latest_path = self.db_path.parent / "latest_checkpoint.json"
        if latest_path.exists():
            return json.loads(latest_path.read_text(encoding="utf-8"))
        return None

    # --- Rollouts & Experiments ---

    def record_rollout(self, trace: RolloutTrace) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO rollouts
                (run_id, task_id, family, split, rollout_index, harness_hash, config_hash,
                 model_id, provider, passed, score, first_attempt_passed, failure_category,
                 wall_seconds, input_tokens, output_tokens, calls, tool_calls, retries,
                 cost_usd, is_functional_simulation, trace_json, timestamp_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trace.run_id,
                    trace.task_id,
                    trace.family,
                    trace.split,
                    trace.rollout_index,
                    trace.harness_hash,
                    trace.config_hash,
                    trace.model_id,
                    trace.provider,
                    1 if trace.passed else 0,
                    trace.score,
                    1 if trace.first_attempt_passed else 0,
                    trace.failure_category,
                    trace.usage.wall_seconds,
                    trace.usage.input_tokens,
                    trace.usage.output_tokens,
                    trace.usage.calls,
                    trace.usage.tool_calls,
                    trace.usage.retries,
                    trace.usage.cost_usd,
                    1 if trace.is_functional_simulation else 0,
                    json.dumps(trace.to_dict(), ensure_ascii=False),
                    trace.timestamp_utc or utc_now_iso(),
                ),
            )

    def record_experiment(
        self,
        experiment_id: str,
        kind: str,
        parent_hash: str,
        candidate_hash: Optional[str],
        decision: str,
        summary: Dict[str, Any],
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO experiments
                (experiment_id, kind, parent_hash, candidate_hash, decision, summary_json, created_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    experiment_id,
                    kind,
                    parent_hash,
                    candidate_hash,
                    decision,
                    json.dumps(summary, ensure_ascii=False),
                    utc_now_iso(),
                ),
            )

    def list_experiments(self) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM experiments ORDER BY created_utc DESC, rowid DESC").fetchall()
            return [
                {**dict(r), "summary": json.loads(r["summary_json"])}
                for r in rows
            ]

    # --- Lineage & Rollback ---

    def set_lineage_pointer(
        self,
        pointer_name: str,
        harness_hash: str,
        harness_config: Dict[str, Any],
        config_hash: str,
        reason: str,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO lineage (pointer_name, harness_hash, harness_config_json, config_hash, reason, created_utc)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    pointer_name,
                    harness_hash,
                    json.dumps(harness_config, ensure_ascii=False),
                    config_hash,
                    reason,
                    utc_now_iso(),
                ),
            )

    def get_lineage_pointer(self, pointer_name: str = "experimental_head") -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM lineage WHERE pointer_name = ? ORDER BY id DESC LIMIT 1",
                (pointer_name,),
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            d["harness_config"] = json.loads(d["harness_config_json"])
            return d

    def get_lineage_history(self, pointer_name: str = "experimental_head") -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM lineage WHERE pointer_name = ? ORDER BY id DESC",
                (pointer_name,),
            ).fetchall()
            return [{**dict(r), "harness_config": json.loads(r["harness_config_json"])} for r in rows]

    def rollback_lineage(self, pointer_name: str = "experimental_head", target_hash: Optional[str] = None, reason: str = "manual_rollback") -> Optional[Dict[str, Any]]:
        history = self.get_lineage_history(pointer_name)
        if len(history) < 2 and target_hash is None:
            return None
        chosen = None
        if target_hash:
            for item in history:
                if item["harness_hash"] == target_hash:
                    chosen = item
                    break
        else:
            current_hash = history[0]["harness_hash"]
            for item in history[1:]:
                if item["harness_hash"] != current_hash:
                    chosen = item
                    break
        if not chosen:
            return None
        self.set_lineage_pointer(
            pointer_name=pointer_name,
            harness_hash=chosen["harness_hash"],
            harness_config=chosen["harness_config"],
            config_hash=chosen["config_hash"],
            reason=f"rollback:{reason}:from_{history[0]['harness_hash'][:12]}_to_{chosen['harness_hash'][:12]}",
        )
        return chosen

    # --- Proposal Audit Log (Separate from SIM!) ---

    def log_proposal_audit(
        self,
        manifest: Dict[str, Any],
        status: str,
        reasons: List[str],
        outcome: Optional[Dict[str, Any]] = None,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO proposal_audit_log
                (manifest_id, round, parent_hash, patch_hash, status, reasons_json, manifest_json, outcome_json, timestamp_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    manifest["manifest_id"],
                    int(manifest.get("round", 0)),
                    manifest.get("parent_hash", ""),
                    manifest.get("patch_hash", ""),
                    status,
                    json.dumps(reasons, ensure_ascii=False),
                    json.dumps(manifest, ensure_ascii=False),
                    json.dumps(outcome, ensure_ascii=False) if outcome is not None else None,
                    utc_now_iso(),
                ),
            )

    def list_proposal_audit(self) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM proposal_audit_log ORDER BY id ASC").fetchall()
            return [
                {
                    **dict(r),
                    "reasons": json.loads(r["reasons_json"]),
                    "manifest": json.loads(r["manifest_json"]),
                    "outcome": json.loads(r["outcome_json"]) if r["outcome_json"] else None,
                }
                for r in rows
            ]

    # --- Telemetry & Portable JSONL Export ---

    def emit(self, event_type: str, payload: Dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO telemetry_events (event_type, payload_json, timestamp_utc) VALUES (?, ?, ?)",
                (event_type, json.dumps(payload, ensure_ascii=False), utc_now_iso()),
            )

    def export_jsonl(self, table: str, output_path: str) -> int:
        allowed_tables = {
            "rollouts",
            "experiments",
            "sim_records",
            "sim_attempts",
            "proposal_audit_log",
            "jobs",
            "checkpoints",
            "lineage",
            "budget_reservations",
            "telemetry_events",
        }
        if table not in allowed_tables:
            raise ValueError(f"Table {table!r} not exportable. Allowed: {sorted(allowed_tables)}")
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            rows = conn.execute(f"SELECT * FROM {table}").fetchall()
        lines = [json.dumps(dict(r), ensure_ascii=False) for r in rows]
        out.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        return len(lines)
