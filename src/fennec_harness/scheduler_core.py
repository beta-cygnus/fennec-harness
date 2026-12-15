"""Coordinator wake cycle, exclusive lease management, stop-flag checks, backoff, and atomic checkpointing."""

from __future__ import annotations

import json
import random
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from fennec_harness.budget import BudgetManager
from fennec_harness.control import is_paused, utc_now_iso, verify_control_integrity
from fennec_harness.storage import SQLiteStateStore


def bounded_backoff_with_jitter(attempt: int, base_seconds: int = 15, max_seconds: int = 900, retry_after_header: Optional[int] = None) -> int:
    if retry_after_header is not None and retry_after_header > 0:
        return min(max_seconds, int(retry_after_header))
    raw = min(max_seconds, base_seconds * (2 ** max(0, attempt - 1)))
    jitter = random.randint(0, max(1, raw // 4))
    return min(max_seconds, raw + jitter)


def next_utc_top_of_hour() -> str:
    now = datetime.now(timezone.utc)
    nxt = (now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
    return nxt.strftime("%Y-%m-%dT%H:%M:%SZ")


def build_checkpoint(
    project_root: Path,
    store: SQLiteStateStore,
    budget_manager: BudgetManager,
    last_completed_job: Optional[str],
    next_action: str,
    scheduler_status: str = "prepared",
) -> Dict[str, Any]:
    exp_head = store.get_lineage_pointer("experimental_head")
    stable_head = store.get_lineage_pointer("stable_pointer")
    pending = [j["job_id"] for j in store.list_jobs(status="pending")]
    cursors_path = project_root / "research" / "cursors.json"
    cursors = json.loads(cursors_path.read_text(encoding="utf-8")).get("sources", {}) if cursors_path.exists() else {}
    return {
        "schema_version": "1.0.0",
        "checkpoint_id": f"ckpt-{utc_now_iso().replace(':', '').replace('-', '')}-{uuid.uuid4().hex[:6]}",
        "updated_utc": utc_now_iso(),
        "last_completed_job": last_completed_job,
        "current_parent_hash": exp_head["harness_hash"] if exp_head else "uninitialized",
        "stable_pointer_hash": stable_head["harness_hash"] if stable_head else None,
        "pending_queue_ids": pending,
        "source_cursors": {k: v.get("last_successful_cursor_utc") for k, v in cursors.items()},
        "remaining_budget": budget_manager.remaining_summary(),
        "next_action": next_action,
        "next_due_utc": next_utc_top_of_hour(),
        "scheduler_status": scheduler_status,
    }


def run_wake_cycle(
    project_root: Path,
    store: SQLiteStateStore,
    budget_manager: BudgetManager,
    job_handlers: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]],
    work_minutes_limit: int = 50,
    lease_ttl_seconds: int = 300,
    owner_id: Optional[str] = None,
    scheduler_status: str = "prepared",
) -> Dict[str, Any]:
    """Execute one bounded hourly coordinator wake safely without double billing or overlapping leases."""
    wake_owner = owner_id or f"coord-{uuid.uuid4().hex[:8]}"
    t0 = time.perf_counter()
    deadline_seconds = max(5, work_minutes_limit * 60 - 60)

    # 1. Verify project control integrity & stop flag
    integrity = verify_control_integrity(project_root)
    if not integrity["ok"]:
        return {"status": "paused_corrupted_controls", "integrity": integrity}

    paused, pause_reason = is_paused(project_root)
    if paused:
        return {"status": "paused_by_stop_flag", "reason": pause_reason}

    # 2. Acquire exclusive renewable coordinator lease
    if not store.acquire_lease(owner_id=wake_owner, ttl_seconds=lease_ttl_seconds):
        existing = store.get_lease()
        return {"status": "skipped_concurrent_lease_active", "active_lease": existing}

    completed_jobs: List[str] = []
    failed_jobs: List[Dict[str, Any]] = []
    recovered: List[str] = []
    last_completed: Optional[str] = None

    try:
        # 3. Recover interrupted jobs safely without double-billing
        recovered = store.recover_interrupted_jobs()

        # 4. Process queued jobs until queue empty, stop flag toggled, or time limit reached
        while (time.perf_counter() - t0) < deadline_seconds:
            paused_now, pause_reason_now = is_paused(project_root)
            if paused_now:
                break
            store.renew_lease(owner_id=wake_owner, ttl_seconds=lease_ttl_seconds)

            job = store.claim_next_job()
            if not job:
                break

            jtype = job["job_type"]
            handler = job_handlers.get(jtype)
            if handler is None:
                st = store.fail_job(job["job_id"], f"unknown_job_type:{jtype}", backoff_seconds=60)
                failed_jobs.append({"job_id": job["job_id"], "status": st, "error": f"unknown_job_type:{jtype}"})
                continue

            try:
                res = handler(job["payload"])
                store.complete_job(job["job_id"], res)
                completed_jobs.append(job["job_id"])
                last_completed = job["job_id"]
            except Exception as exc:
                backoff = bounded_backoff_with_jitter(job["attempts"])
                st = store.fail_job(job["job_id"], f"{type(exc).__name__}: {exc}", backoff_seconds=backoff)
                failed_jobs.append({"job_id": job["job_id"], "status": st, "error": str(exc)})

        # 5. Atomic checkpoint before releasing lease
        remaining_pending = store.list_jobs(status="pending")
        next_act = f"run_next_queued_job:{remaining_pending[0]['job_id']}" if remaining_pending else "sleep_until_next_utc_hour_or_research_due"
        ckpt = build_checkpoint(
            project_root=project_root,
            store=store,
            budget_manager=budget_manager,
            last_completed_job=last_completed,
            next_action=next_act,
            scheduler_status=scheduler_status,
        )
        store.save_checkpoint(ckpt)
        return {
            "status": "completed_wake",
            "owner_id": wake_owner,
            "recovered_interrupted": recovered,
            "completed_jobs": completed_jobs,
            "failed_jobs": failed_jobs,
            "checkpoint": ckpt,
            "elapsed_seconds": round(time.perf_counter() - t0, 4),
        }
    finally:
        store.release_lease(owner_id=wake_owner)
