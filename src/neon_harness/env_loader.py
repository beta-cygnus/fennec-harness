"""Minimal zero-dependency .env loader (never overwrites existing environment variables, never logs values)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import List


def load_dotenv_file(env_path: Path) -> List[str]:
    """Load KEY=VALUE pairs from a local .env file into os.environ via setdefault.

    Returns the list of variable NAMES loaded (never values).
    """
    if not env_path.exists():
        return []
    loaded_names: List[str] = []
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if not key:
            continue
        if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
            val = val[1:-1]
        if val == "":
            continue
        if key not in os.environ:
            os.environ[key] = val
            loaded_names.append(key)
    return loaded_names
