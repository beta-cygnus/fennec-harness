"""Configuration loading, validation, preset merging, owner cap enforcement, and hashing."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


class ConfigValidationError(ValueError):
    """Raised when configuration fails schema or owner-limit validation."""


def _load_yaml_or_json(path: Path) -> Dict[str, Any]:
    raw = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ConfigValidationError(f"Expected JSON object in {path}")
        return data
    try:
        import yaml  # type: ignore
        data = yaml.safe_load(raw)
        if not isinstance(data, dict):
            raise ConfigValidationError(f"Expected YAML mapping in {path}")
        return data
    except ImportError as exc:
        # Pure-stdlib JSON fallback if a JSON-compatible YAML is provided without PyYAML.
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
        raise ConfigValidationError(
            "PyYAML is not installed and config file is not valid JSON. "
            "Install optional extra `PyYAML` or supply a JSON config file."
        ) from exc


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    result = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = deep_merge(result[k], v)
        else:
            result[k] = copy.deepcopy(v)
    return result


def stable_hash(obj: Any) -> str:
    encoded = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def load_owner_limits(project_root: Path) -> Dict[str, Any]:
    limits_path = project_root / "control" / "owner_limits.json"
    if not limits_path.exists():
        raise ConfigValidationError(f"Missing immutable owner limits file: {limits_path}")
    return json.loads(limits_path.read_text(encoding="utf-8"))


def validate_config_against_owner_limits(
    cfg: Dict[str, Any],
    owner_limits: Dict[str, Any],
) -> List[str]:
    """Validate required sections, types, enums, and owner upper caps. Returns migration notes."""
    notes: List[str] = []
    required_top = [
        "schema_version",
        "config_version",
        "project",
        "roles",
        "budgets",
        "schedule",
        "experiment",
        "harness_defaults",
        "task_family_overrides",
        "providers",
    ]
    for key in required_top:
        if key not in cfg:
            raise ConfigValidationError(f"Missing required config section: {key}")

    if cfg["schema_version"] != "1.0.0":
        raise ConfigValidationError(
            f"Unsupported config schema_version={cfg['schema_version']!r}; expected '1.0.0'"
        )

    priority = cfg["project"].get("priority")
    if priority not in {"balanced", "quality", "cost", "latency"}:
        raise ConfigValidationError(f"Invalid project.priority: {priority!r}")

    op = owner_limits["operating_limits"]
    caps = owner_limits["conservative_resource_caps"]
    budgets = cfg["budgets"]

    # Hard owner limits cannot be exceeded by config or per-run overrides.
    if float(budgets.get("new_spend_usd_per_utc_day", 0.0)) > float(op["new_spend_usd_per_utc_day"]):
        raise ConfigValidationError(
            f"Config new_spend_usd_per_utc_day ({budgets['new_spend_usd_per_utc_day']}) "
            f"exceeds owner limit ({op['new_spend_usd_per_utc_day']}). Owner approval required."
        )
    if float(budgets.get("max_fraction_of_daily_spend_per_run", 0.1)) > float(op["max_fraction_of_daily_spend_per_run"]):
        raise ConfigValidationError(
            "Config max_fraction_of_daily_spend_per_run exceeds owner limit."
        )
    if int(budgets.get("max_parallel_workers", 1)) > int(op["max_parallel_workers"]):
        raise ConfigValidationError(
            f"Config max_parallel_workers ({budgets['max_parallel_workers']}) exceeds owner cap ({op['max_parallel_workers']})."
        )
    if int(budgets.get("max_delegation_depth", 0)) > int(op["max_delegation_depth"]):
        raise ConfigValidationError(
            f"Config max_delegation_depth ({budgets['max_delegation_depth']}) exceeds owner cap ({op['max_delegation_depth']})."
        )
    if cfg["project"].get("release_mode") != op["release_mode"] and not caps.get("allow_external_release", False):
        raise ConfigValidationError(
            f"Config release_mode ({cfg['project'].get('release_mode')}) violates owner release_mode ({op['release_mode']})."
        )

    # Clamp soft resource caps conservatively to owner limits if needed
    for cap_key in [
        "max_wall_seconds_per_run",
        "max_wall_seconds_per_task",
        "max_calls_per_run",
        "max_calls_per_task",
        "max_input_tokens_per_run",
        "max_output_tokens_per_run",
        "max_storage_mb",
    ]:
        if cap_key in budgets and cap_key in caps:
            if budgets[cap_key] > caps[cap_key]:
                raise ConfigValidationError(
                    f"Config budgets.{cap_key} ({budgets[cap_key]}) exceeds owner cap ({caps[cap_key]})."
                )
        elif cap_key in caps:
            budgets[cap_key] = caps[cap_key]
            notes.append(f"Defaulted budgets.{cap_key} from owner conservative cap ({caps[cap_key]}).")

    return notes


def load_effective_config(
    project_root: Path,
    config_path: Optional[Path] = None,
    preset: Optional[str] = None,
    run_overrides: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], str, List[str]]:
    """Load, merge preset & per-run overrides, validate against owner limits, and return (cfg, config_hash, notes)."""
    cfg_file = config_path or (project_root / "config" / "fennec.yaml")
    raw_cfg = _load_yaml_or_json(cfg_file)
    owner_limits = load_owner_limits(project_root)

    effective = copy.deepcopy(raw_cfg)
    migration_notes: List[str] = []

    if preset:
        presets = raw_cfg.get("presets", {})
        if preset not in presets:
            raise ConfigValidationError(f"Unknown preset {preset!r}. Available: {sorted(presets.keys())}")
        preset_block = {k: v for k, v in presets[preset].items() if k != "description"}
        effective = deep_merge(effective, preset_block)
        migration_notes.append(f"Applied preset '{preset}'.")

    if run_overrides:
        effective = deep_merge(effective, run_overrides)
        migration_notes.append("Applied per-run overrides.")

    migration_notes.extend(validate_config_against_owner_limits(effective, owner_limits))
    effective["_resolved_preset"] = preset or "default"
    cfg_hash = stable_hash({k: v for k, v in effective.items() if not k.startswith("_")})
    effective["_config_hash"] = cfg_hash
    return effective, cfg_hash, migration_notes
