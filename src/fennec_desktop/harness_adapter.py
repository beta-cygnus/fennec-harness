"""Replaceable HarnessAdapter layer communicating with Fennec strictly through the versioned JSON bridge.

- Never writes directly into Fennec's SQLite DB or budget tables from GUI widgets.
- Automatically discovers the Fennec Python interpreter (having numpy/onnxruntime/pytest) separately
  from the lightweight PySide6 GUI interpreter so ML weights NEVER load inside the GUI process!
- When the Fennec checkout is missing or disconnected, returns explicit disconnected states and
  clearly labeled `FIXTURE` demo records without fabricating production metrics.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, Tuple


def discover_fennec_python(explicit: Optional[str] = None) -> str:
    """Locate a Python 3.12+ interpreter capable of importing fennec_harness (with numpy/yaml)."""
    candidates: List[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_py = os.environ.get("FENNEC_PYTHON")
    if env_py:
        candidates.append(Path(env_py))
    local_app = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    candidates.extend(
        [
            local_app / "Python" / "pythoncore-3.12-64" / "python.exe",
            Path(sys.executable),
        ]
    )
    which_py = shutil.which("python.exe") or shutil.which("python")
    if which_py:
        candidates.append(Path(which_py))

    for cand in candidates:
        if cand and cand.is_file() and "WindowsApps" not in str(cand):
            return str(cand)
    return sys.executable


def discover_default_fennec_root() -> Optional[Path]:
    """Auto-detect trusted Fennec repository root cleanly."""
    env_root = os.environ.get("FENNEC_PROJECT_ROOT")
    candidates: List[Path] = []
    if env_root:
        candidates.append(Path(env_root))
    here = Path(__file__).resolve()
    # If running from <repo>/src/fennec_desktop/
    if len(here.parents) >= 3:
        candidates.append(here.parents[2])
    candidates.append(Path.home() / ".gemini" / "antigravity" / "scratch" / "fennec-harness")
    candidates.append(Path.cwd())
    for c in candidates:
        if (c / "FENNEC.md").exists() and (c / "control" / "owner_limits.json").exists() and (c / "config" / "fennec.yaml").exists():
            return c.resolve()
    return None


def offline_fixture_bundle() -> Dict[str, Any]:
    """Explicitly labeled offline fixture records shown ONLY when no Fennec checkout is connected."""
    return {
        "is_fixture": True,
        "health": {
            "bridge_version": "1.0.0-fixture",
            "connected": False,
            "project_root": "(Disconnected — Offline Fixture Mode)",
            "schema_compatible": False,
            "paused": False,
            "active_workers": 0,
            "queued_jobs": 0,
            "quarantined_failures": 0,
            "closing_ui_behavior": "Disconnected fixture preview — select a valid Fennec repository root to enable live reads & offline replay.",
            "budget": {"utc_day": "fixture", "daily_cap_usd": 25.0, "per_run_cap_usd": 2.5, "reserved_open_usd": 0.0, "settled_usd": 0.0, "used_total_usd": 0.0, "remaining_day_usd": 25.0, "day_calls": 0, "recent_reservations": []},
            "hero_summary": {
                "latest_run_id": "fixture-evolve-demo",
                "latest_track": "AgentHarness",
                "active_stage": "Disconnected (Fixture)",
                "elapsed_seconds": 0.0,
                "last_score_pct": 87.5,
                "delta_vs_parent_pts": 12.5,
                "data_origin": "fixture",
                "spend_today_usd": 0.0,
                "remaining_today_usd": 25.0,
                "next_action": "Choose a Fennec repository folder in Home -> Select Fennec Root.",
            },
            "operator_policy": {
                "evolution_editable": False,
                "controls": {"persistent_mode": False, "read_only_observer_mode": True, "dry_run_mode": True, "require_live_approval_gate": True, "low_memory_safe_mode": False, "redact_exports": True, "allow_background_schedule": False},
                "circuit_breaker": {"state": "CLOSED", "consecutive_failures": 0, "last_trip_reason": None},
            },
        },
        "runs": {
            "total": 1,
            "runs": [
                {
                    "run_id": "fixture-evolve-demo",
                    "track": "AgentHarness",
                    "kind": "offline_fixture",
                    "model_id": "offline-replay-v1 (FIXTURE)",
                    "provider": "offline_replay",
                    "dataset": "fixture_evolve (12 tasks)",
                    "config_hash": "fixture00000000",
                    "parent_hash": "fixture-parent",
                    "final_hash": "fixture-child",
                    "seed": 20261214,
                    "sample_count": 24,
                    "seed_score_pct": 75.0,
                    "primary_score_pct": 87.5,
                    "delta_vs_parent_pts": 12.5,
                    "outcome": "fixture_demo",
                    "cost_usd": 0.0,
                    "wall_seconds": 1.2,
                    "data_origin": "fixture",
                    "timestamp_utc": "2026-12-16T00:00:00Z",
                    "artifact_path": "(in-memory fixture)",
                    "immutable": True,
                }
            ],
        },
    }


class HarnessAdapter(Protocol):
    def call(self, action: str, payload: Optional[Dict[str, Any]] = None, timeout: float = 30.0) -> Dict[str, Any]: ...
    def run_cli(self, cli_args: List[str], timeout: float = 120.0) -> Tuple[int, str, str]: ...


class SubprocessBridgeAdapter:
    """Executes versioned Fennec bridge & CLI commands out-of-process using the Fennec interpreter."""

    def __init__(self, project_root: Optional[Path], python_exe: Optional[str] = None) -> None:
        self.project_root = Path(project_root).resolve() if project_root else None
        self.python_exe = discover_fennec_python(python_exe)

    def set_root(self, project_root: Optional[Path]) -> None:
        self.project_root = Path(project_root).resolve() if project_root else None

    def is_configured(self) -> bool:
        return bool(
            self.project_root
            and (self.project_root / "FENNEC.md").exists()
            and (self.project_root / "src" / "fennec_harness" / "cli.py").exists()
        )

    def _env(self) -> Dict[str, str]:
        env = dict(os.environ)
        if self.project_root:
            env["PYTHONPATH"] = str(self.project_root / "src")
        env["PYTHONUTF8"] = "1"
        return env

    def call(self, action: str, payload: Optional[Dict[str, Any]] = None, timeout: float = 45.0) -> Dict[str, Any]:
        if not self.is_configured():
            fx = offline_fixture_bundle()
            if action == "health":
                return fx["health"]
            if action == "runs":
                return fx["runs"]
            return {"connected": False, "is_fixture": True, "error": "Disconnected: select a valid Fennec repository root."}

        assert self.project_root is not None
        cmd = [
            self.python_exe,
            "-m",
            "fennec_harness.cli",
            "--project-root",
            str(self.project_root),
            "bridge",
            action,
            "--stdin",
        ]
        raw_in = json.dumps(payload or {}, ensure_ascii=False)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            proc = subprocess.run(
                cmd,
                input=raw_in,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=str(self.project_root),
                env=self._env(),
                timeout=timeout,
                creationflags=flags,
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "connected": False, "error": f"Bridge call '{action}' timed out after {timeout:.0f}s."}
        except Exception as exc:
            return {"ok": False, "connected": False, "error": f"Bridge execution failed: {type(exc).__name__}: {exc}"}

        if proc.returncode != 0:
            err_txt = (proc.stderr or proc.stdout or "").strip()[-400:]
            return {"ok": False, "connected": False, "error": f"Bridge '{action}' exited {proc.returncode}: {err_txt}"}
        try:
            return json.loads(proc.stdout)
        except Exception as exc:
            return {"ok": False, "connected": False, "error": f"Malformed JSON from bridge '{action}': {exc}"}

    def run_cli(self, cli_args: List[str], timeout: float = 180.0) -> Tuple[int, str, str]:
        if not self.is_configured() or self.project_root is None:
            return 1, "", "Disconnected: select a valid Fennec repository root first."
        cmd = [
            self.python_exe,
            "-m",
            "fennec_harness.cli",
            "--project-root",
            str(self.project_root),
            *cli_args,
        ]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(self.project_root),
            env=self._env(),
            timeout=timeout,
            creationflags=flags,
        )
        return proc.returncode, proc.stdout, proc.stderr
