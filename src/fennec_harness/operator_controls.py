"""Evolution-proof operator and runtime resilience controls for Fennec Harness.

Draws from production agent control planes (Temporal durable execution, LangGraph Studio HITL
interrupts, OpenHands/SWE-agent watchdogs & circuit breakers, Inspect AI audit isolation):
  - persistent_mode                        : Detached workers survive UI close & reconnect by run_id/cursor
  - read_only_observer_mode                : Locks all mutating/dispatch UI controls for safe auditing
  - dry_run_mode                           : Validates config, budget & diff without dispatching model calls
  - require_live_approval_gate             : Explicit HITL review gate before any metered live execution
  - circuit_breaker_max_consecutive_failures: Auto-halts dispatch after N consecutive worker/API errors
  - circuit_breaker_max_stagnant_rounds    : Auto-pauses evolution after M stagnant rounds
  - max_spend_usd_per_hour                 : Hourly burn-rate velocity tripwire inside daily owner cap
  - ram_watchdog_max_pct                   : Blocks dense/multi-worker launch when host RAM exceeds cap
  - low_memory_safe_mode                   : Forces 1 worker, lazy loading, and lexical-only fallback
  - idempotent_dispatch_lock               : Blocks duplicate execution on double-click / crash / reconnect
  - redact_exports                         : Always scrubs secrets and blocks SIM/held-out leaks (locked true)

ALL keys live under `control/operator_policy.json` (inside immutable `control/` protected path)
and are registered as `scope="protected"` in MutationRegistry so automated evolution can NEVER modify them.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fennec_harness.control import atomic_write_json, is_paused, set_pause, utc_now_iso


OPERATOR_POLICY_REL = Path("control") / "operator_policy.json"

PROTECTED_OPERATOR_CONTROL_KEYS = (
    "persistent_mode",
    "read_only_observer_mode",
    "dry_run_mode",
    "require_live_approval_gate",
    "circuit_breaker_max_consecutive_failures",
    "circuit_breaker_max_stagnant_rounds",
    "circuit_breaker_state",
    "max_spend_usd_per_hour",
    "ram_watchdog_max_pct",
    "low_memory_safe_mode",
    "idempotent_dispatch_lock",
    "redact_exports",
    "allow_background_schedule",
    "emergency_kill_switch",
)

DEFAULT_OPERATOR_POLICY: Dict[str, Any] = {
    "schema_version": "1.0.0",
    "evolution_editable": False,
    "owner_only": True,
    "updated_utc": "2026-12-16T01:50:00Z",
    "controls": {
        "persistent_mode": False,
        "read_only_observer_mode": False,
        "dry_run_mode": False,
        "require_live_approval_gate": True,
        "circuit_breaker_max_consecutive_failures": 3,
        "circuit_breaker_max_stagnant_rounds": 3,
        "max_spend_usd_per_hour": 5.0,
        "ram_watchdog_max_pct": 88,
        "low_memory_safe_mode": False,
        "idempotent_dispatch_lock": True,
        "redact_exports": True,
        "allow_background_schedule": False,
    },
    "circuit_breaker": {
        "state": "CLOSED",  # CLOSED | OPEN | HALF_OPEN
        "consecutive_failures": 0,
        "last_trip_reason": None,
        "last_trip_utc": None,
    },
    "reference_patterns": {
        "persistent_mode": "Temporal durable execution + OpenHands detached worker reconnect by run_id/cursor",
        "circuit_breaker": "SWE-agent / distributed circuit breaker halting infinite error or stagnant loops",
        "require_live_approval_gate": "LangGraph HITL interrupt() pre-dispatch cost/destination approval",
        "read_only_observer_mode": "Inspect AI / production control-plane read-only audit lock",
        "emergency_kill_switch": "Multi-layer hard stop (stop_flag + worker SIGTERM/kill + cancel reservations)",
    },
}


def load_operator_policy(project_root: Path) -> Dict[str, Any]:
    path = project_root / OPERATOR_POLICY_REL
    if not path.exists():
        data = json.loads(json.dumps(DEFAULT_OPERATOR_POLICY))
        data["updated_utc"] = utc_now_iso()
        atomic_write_json(path, data)
        return data
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or "controls" not in raw:
            raise ValueError("Malformed operator_policy.json")
        # Always enforce locked safety invariants
        raw["evolution_editable"] = False
        raw["owner_only"] = True
        raw["controls"]["redact_exports"] = True
        return raw
    except Exception:
        # Corrupted policy fails SAFE (read-only + breaker OPEN)
        safe = json.loads(json.dumps(DEFAULT_OPERATOR_POLICY))
        safe["controls"]["read_only_observer_mode"] = True
        safe["circuit_breaker"] = {
            "state": "OPEN",
            "consecutive_failures": 999,
            "last_trip_reason": "corrupted_operator_policy_json",
            "last_trip_utc": utc_now_iso(),
        }
        return safe


def update_operator_control(
    project_root: Path,
    key: str,
    value: Any,
    *,
    actor: str = "human_operator",
) -> Dict[str, Any]:
    """Update a single human-operator runtime control. Strictly forbids optimizer/evolution actors."""
    if actor != "human_operator":
        raise PermissionError(f"Operator controls are evolution-proof; actor {actor!r} cannot modify {key!r}.")
    if key == "redact_exports" and value is not True:
        raise PermissionError("redact_exports is locked ON and cannot be disabled.")

    policy = load_operator_policy(project_root)
    controls = policy["controls"]
    if key not in controls:
        raise ValueError(f"Unknown operator control: {key!r}")

    # Strict type and bound validation
    bool_keys = {
        "persistent_mode",
        "read_only_observer_mode",
        "dry_run_mode",
        "require_live_approval_gate",
        "low_memory_safe_mode",
        "idempotent_dispatch_lock",
        "redact_exports",
        "allow_background_schedule",
    }
    if key in bool_keys:
        if not isinstance(value, bool):
            raise ValueError(f"Control {key!r} requires a boolean.")
    elif key == "circuit_breaker_max_consecutive_failures":
        if isinstance(value, bool) or not isinstance(value, int) or not (1 <= value <= 20):
            raise ValueError("circuit_breaker_max_consecutive_failures must be an integer in [1, 20].")
    elif key == "circuit_breaker_max_stagnant_rounds":
        if isinstance(value, bool) or not isinstance(value, int) or not (1 <= value <= 20):
            raise ValueError("circuit_breaker_max_stagnant_rounds must be an integer in [1, 20].")
    elif key == "max_spend_usd_per_hour":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not (0.0 <= float(value) <= 25.0):
            raise ValueError("max_spend_usd_per_hour must be in [0.0, 25.0].")
        value = round(float(value), 4)
    elif key == "ram_watchdog_max_pct":
        if isinstance(value, bool) or not isinstance(value, int) or not (50 <= value <= 96):
            raise ValueError("ram_watchdog_max_pct must be an integer in [50, 96].")

    controls[key] = value
    policy["updated_utc"] = utc_now_iso()
    atomic_write_json(project_root / OPERATOR_POLICY_REL, policy)
    return policy


def record_worker_outcome(project_root: Path, *, succeeded: bool, error_reason: Optional[str] = None) -> Dict[str, Any]:
    """Update circuit breaker state based on observed worker outcome."""
    policy = load_operator_policy(project_root)
    cb = policy["circuit_breaker"]
    max_fail = int(policy["controls"].get("circuit_breaker_max_consecutive_failures", 3))
    if succeeded:
        cb["consecutive_failures"] = 0
        if cb["state"] == "HALF_OPEN":
            cb["state"] = "CLOSED"
    else:
        cb["consecutive_failures"] = int(cb.get("consecutive_failures", 0)) + 1
        if cb["consecutive_failures"] >= max_fail:
            cb["state"] = "OPEN"
            cb["last_trip_reason"] = error_reason or f"consecutive_failures_reached_{max_fail}"
            cb["last_trip_utc"] = utc_now_iso()
            set_pause(project_root, paused=True, reason=f"circuit_breaker_open:{cb['last_trip_reason']}", requested_by="circuit_breaker")
    policy["updated_utc"] = utc_now_iso()
    atomic_write_json(project_root / OPERATOR_POLICY_REL, policy)
    return policy


def reset_circuit_breaker(project_root: Path, *, actor: str = "human_operator") -> Dict[str, Any]:
    if actor != "human_operator":
        raise PermissionError("Only a human operator may reset an open circuit breaker.")
    policy = load_operator_policy(project_root)
    policy["circuit_breaker"] = {
        "state": "CLOSED",
        "consecutive_failures": 0,
        "last_trip_reason": None,
        "last_trip_utc": None,
    }
    policy["updated_utc"] = utc_now_iso()
    atomic_write_json(project_root / OPERATOR_POLICY_REL, policy)
    return policy


def host_system_telemetry() -> Dict[str, Any]:
    """Read host CPU count, RAM usage, and optional GPU VRAM safely without external dependencies."""
    ram_total_gb = 0.0
    ram_avail_gb = 0.0
    ram_used_pct = 0.0
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):  # type: ignore[attr-defined]
            ram_total_gb = round(st.ullTotalPhys / (1024.0 ** 3), 2)
            ram_avail_gb = round(st.ullAvailPhys / (1024.0 ** 3), 2)
            ram_used_pct = float(st.dwMemoryLoad)
    except Exception:
        pass

    gpu_info: Dict[str, Any] = {"available": False, "name": None, "vram_total_mb": None, "vram_free_mb": None}
    try:
        import shutil
        import subprocess

        nvsmi = shutil.which("nvidia-smi")
        if nvsmi:
            out = subprocess.check_output(
                [nvsmi, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=2,
            ).strip()
            if out:
                parts = [p.strip() for p in out.splitlines()[0].split(",")]
                if len(parts) >= 3:
                    gpu_info = {
                        "available": True,
                        "name": parts[0],
                        "vram_total_mb": int(float(parts[1])),
                        "vram_free_mb": int(float(parts[2])),
                    }
    except Exception:
        pass

    return {
        "cpu_logical": os.cpu_count() or 1,
        "ram_total_gb": ram_total_gb,
        "ram_avail_gb": ram_avail_gb,
        "ram_used_pct": ram_used_pct,
        "gpu": gpu_info,
    }


def check_dispatch_guardrails(
    project_root: Path,
    *,
    metered: bool,
    estimated_cost_usd: float,
    workers: int,
    uses_dense: bool,
    live_approved: bool = False,
) -> Tuple[bool, List[str]]:
    """Evaluate all evolution-proof operator guardrails before launching any run."""
    reasons: List[str] = []
    paused, pause_reason = is_paused(project_root)
    if paused:
        reasons.append(f"stop_flag_paused:{pause_reason or 'paused'}")

    policy = load_operator_policy(project_root)
    ctrls = policy["controls"]
    cb = policy["circuit_breaker"]

    if ctrls.get("read_only_observer_mode", False):
        reasons.append("read_only_observer_mode_active")
    if cb.get("state") == "OPEN":
        reasons.append(f"circuit_breaker_open:{cb.get('last_trip_reason')}")
    if metered and ctrls.get("require_live_approval_gate", True) and not live_approved:
        reasons.append("live_approval_gate_required")
    if metered and estimated_cost_usd > float(ctrls.get("max_spend_usd_per_hour", 5.0)) + 1e-12:
        reasons.append(
            f"hourly_spend_velocity_cap:{estimated_cost_usd:.4f}>{ctrls.get('max_spend_usd_per_hour')}"
        )
    if ctrls.get("low_memory_safe_mode", False):
        if workers > 1:
            reasons.append("low_memory_safe_mode_limits_workers_to_1")
        if uses_dense:
            reasons.append("low_memory_safe_mode_disables_dense_channel")

    tel = host_system_telemetry()
    ram_cap = int(ctrls.get("ram_watchdog_max_pct", 88))
    if (uses_dense or workers > 1) and tel["ram_used_pct"] >= ram_cap and tel["ram_used_pct"] > 0:
        reasons.append(f"ram_watchdog_tripped:{tel['ram_used_pct']:.0f}%>={ram_cap}%")

    return len(reasons) == 0, reasons
