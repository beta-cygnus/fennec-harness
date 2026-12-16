"""Immutable owner controls, stop-flag management, secret redaction, and candidate patch screening."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


SECRET_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"sk-[0-9A-Za-z_\-]{20,}"),
    re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*['\"]?[^\s'\",;]{8,}['\"]?"),
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def atomic_write_json(path: Path, data: Any) -> None:
    """Crash-safe atomic write: write temp file in same directory, fsync, and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False, sort_keys=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def redact_secrets(text: str) -> str:
    redacted = text
    for pat in SECRET_PATTERNS:
        redacted = pat.sub("[REDACTED_SECRET]", redacted)
    return redacted


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_control_integrity(project_root: Path) -> Dict[str, Any]:
    fennec_md = project_root / "FENNEC.md"
    limits_json = project_root / "control" / "owner_limits.json"
    stop_json = project_root / "control" / "stop_flag.json"
    op_json = project_root / "control" / "operator_policy.json"
    missing = [str(p) for p in [fennec_md, limits_json, stop_json] if not p.exists()]
    if missing:
        return {"ok": False, "missing": missing, "hashes": {}}
    hashes = {
        "FENNEC.md": file_sha256(fennec_md),
        "control/owner_limits.json": file_sha256(limits_json),
    }
    if op_json.exists():
        hashes["control/operator_policy.json"] = file_sha256(op_json)
    return {
        "ok": True,
        "missing": [],
        "hashes": hashes,
        "paused": is_paused(project_root)[0],
    }


def is_paused(project_root: Path) -> Tuple[bool, Optional[str]]:
    stop_path = project_root / "control" / "stop_flag.json"
    if not stop_path.exists():
        return False, None
    try:
        data = json.loads(stop_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        # Corrupted control state MUST pause immediately!
        return True, "corrupted_stop_flag_json"
    return bool(data.get("paused", False)), data.get("reason")


def set_pause(project_root: Path, paused: bool, reason: Optional[str] = None, requested_by: str = "operator") -> Dict[str, Any]:
    stop_path = project_root / "control" / "stop_flag.json"
    payload = {
        "schema_version": "1.0.0",
        "paused": paused,
        "reason": reason,
        "requested_by": requested_by,
        "updated_utc": utc_now_iso(),
    }
    atomic_write_json(stop_path, payload)
    return payload


def screen_candidate_manifest(
    manifest: Dict[str, Any],
    owner_limits: Dict[str, Any],
    max_patch_keys: int = 4,
) -> Tuple[bool, List[str]]:
    """Pre-execution critic screener (RRSI + Section 5 rules).

    Rejects:
    - edits touching protected_paths
    - task-ID branches, answer keys, sealed-validation references, or budget bypass patterns
    - excessive complexity (too many bundled edits in one candidate)
    - missing required pre-execution manifest fields
    """
    reasons: List[str] = []
    required_fields = [
        "parent_hash",
        "root_cause",
        "rationale",
        "files",
        "predicted_fixes",
        "likely_regressions",
        "resource_impact",
        "rejection_rule",
    ]
    for f in required_fields:
        if f not in manifest:
            reasons.append(f"missing_required_field:{f}")

    protected = [p.replace("\\", "/") for p in owner_limits.get("protected_paths", [])]
    for rel_file in manifest.get("files", []):
        norm = str(rel_file).replace("\\", "/").lstrip("./")
        for prot in protected:
            if norm == prot or norm.startswith(prot.rstrip("/") + "/"):
                reasons.append(f"touches_protected_control:{norm}")

    serialized = json.dumps(manifest, ensure_ascii=False)
    for pattern in owner_limits.get("forbidden_candidate_patterns", []):
        if re.search(pattern, serialized):
            reasons.append(f"forbidden_pattern_detected:{pattern}")

    # Check complexity cap on bundled harness edits (annealed edit budget)
    patch = manifest.get("harness_patch", {})
    if isinstance(patch, dict) and len(patch) > max_patch_keys:
        reasons.append(f"excessive_complexity:{len(patch)}_keys_exceeds_{max_patch_keys}")

    # Ensure no non-evolve task IDs appear in predicted_fixes
    for tid in manifest.get("predicted_fixes", []):
        if "validation" in str(tid).lower() or "holdout" in str(tid).lower() or "confirm" in str(tid).lower():
            reasons.append(f"non_evolve_task_id_in_predictions:{tid}")

    return len(reasons) == 0, reasons
