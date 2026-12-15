# Continuous Scheduling Deployment Instructions & Status

## Current Scheduler Status (`2026-12-14 UTC`)

| Path | Status | Evidence |
| --- | --- | --- |
| Antigravity Persistent Automation (`builtin: schedule` sidecar) | **`prepared`** | Official sidecar format verified in local Antigravity `automation` skill; template saved at `scheduler/antigravity_sidecar.template.json` and `scheduler/recurring_prompt.md`. **Not yet installed or enabled** (held for separate scheduling request per Section 8). |
| Windows Task Scheduler (Local Host Worker) | **`prepared`** | Zero existing `*fennec*` tasks verified via `Get-ScheduledTask`; registration command documented below. |
| Gemini Scheduled Actions (Workspace) | **`blocked` / research-only** | Verified via Google support docs: supports cloud-scheduled prompts (up to 10 actions) on qualifying Workspace/Pro plans, but lacks local filesystem/git sandbox execution — constrain to literature digests only if ever used. |
| Unattended Persistence Proof | **`prepared` (NOT yet `verified`)** | Manual `resume`, exclusive lease, pause/unpause, and fresh-process checkpoint read-back are tested; actual scheduled trigger, enabled status, and durable post-wake read-back remain unverified until activated. |

> **Honesty rule:** Never claim unattended operation (`verified`) from a manual run. Transitioning `prepared` -> `enabled_unverified` -> `verified` requires: (1) scheduler record created, (2) enabled status confirmed, (3) an actual clock-triggered run observed, (4) durable checkpoint read-back verified, (5) next UTC wake confirmed, and (6) working `pause` command verified during schedule.

## Option A (Preferred): Antigravity Persistent Automation

When ready to activate in a separate scheduling request (or via `/automation`):
1. Review `scheduler/antigravity_sidecar.template.json` and adjust `agent_permissions` (add outbound network / Azure credentials only if authorized).
2. Install to `C:\Users\JHNgo\.gemini\config\sidecars\fennec-harness-hourly\sidecar.json` (removing the `_comment` key).
3. Enable **"Fennec Harness Hourly Research & Eval Wake"** in the Antigravity Automations dashboard (`sidecar://dashboard`) or deploy on an authorized Antigravity Remote Agents cloud environment for 24/7 operation when the local PC sleeps.

## Option B: Windows Task Scheduler (Local API/Offline Worker)

Run in an elevated or user PowerShell session to register an hourly UTC-aligned worker executing `fennec_harness.cli resume`:

```powershell
$action = New-ScheduledTaskAction `
  -Execute "C:\Users\JHNgo\AppData\Local\Python\pythoncore-3.12-64\python.exe" `
  -Argument "-m fennec_harness.cli --project-root C:\Users\JHNgo\.gemini\antigravity\scratch\fennec-harness resume" `
  -WorkingDirectory "C:\Users\JHNgo\.gemini\antigravity\scratch\fennec-harness"

# Align to top of every hour (UTC minute 0 = local minute 0 in whole-hour timezones)
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date -Minute 0 -Second 0).AddHours(1) `
  -RepetitionInterval (New-TimeSpan -Hours 1) `
  -RepetitionDuration (New-TimeSpan -Days 3650)

# Set PYTHONPATH in user env or wrapper script before enabling
Register-ScheduledTask -TaskName "FennecHarnessHourlyWake" -Action $action -Trigger $trigger -Description "Hourly bounded wake for Fennec Harness"
```

To pause at any time without deleting the task:
```powershell
& "C:\Users\JHNgo\AppData\Local\Python\pythoncore-3.12-64\python.exe" -m fennec_harness.cli --project-root "C:\Users\JHNgo\.gemini\antigravity\scratch\fennec-harness" pause --reason "manual_pause"
```
