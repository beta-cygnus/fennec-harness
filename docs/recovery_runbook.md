# Recovery & Operations Runbook

## 1. Emergency Pause / Stop

```powershell
$py = "C:\Users\JHNgo\AppData\Local\Python\pythoncore-3.12-64\python.exe"
$env:PYTHONPATH = "C:\Users\JHNgo\.gemini\antigravity\scratch\fennec-harness\src"
& $py -m fennec_harness.cli pause --reason "operator_halt"
```

- Writes `control/stop_flag.json` atomically (`temp + fsync + os.replace`).
- Every wake cycle and evolution run checks `stop_flag.json` before acquiring work and between jobs.
- If `control/stop_flag.json` is corrupted or invalid JSON, `is_paused()` automatically returns `(True, "corrupted_stop_flag_json")` — the coordinator refuses to run until an operator inspects and repairs it.

## 2. Rollback a Bad Experimental or Stable Harness

```powershell
# Roll back one revision on experimental_head:
& $py -m fennec_harness.cli rollback --pointer experimental_head --reason "regression_detected"

# Or roll back to a specific verified harness hash:
& $py -m fennec_harness.cli rollback --pointer experimental_head --to-hash <harness_hash> --reason "restore_known_good"
```

Lineage updates are append-only in SQLite (`lineage` table), so prior harness configurations and hashes are always preserved and auditable.

## 3. Recovering Interrupted Wakes / Crashed Processes

- **Interrupted Jobs:** On next `resume`, `store.recover_interrupted_jobs()` moves any orphaned `running` jobs back to `pending` while preserving `attempts` count (quarantining jobs that hit `max_attempts`).
- **No Double Billing:** Budget reservations use unique idempotent `reservation_id`s and reconcile actual spend; failed dispatches cancel reservations cleanly.
- **Stale Coordinator Lease:** Leases carry an explicit UTC expiry (`expires_utc`, default 300s). A dead coordinator's lease automatically expires so the next hourly wake can acquire it safely without manual database edits.

## 4. Verifying Exact Reproduction

```powershell
& $py -m fennec_harness.cli reproduce --run-id evolve-a0b019079f
```

Replays the recorded `final_harness_cfg` with identical seed/provider and confirms `exact_match: true`.
