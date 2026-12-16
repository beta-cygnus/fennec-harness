"""Separate UI-only preferences, experiment drafts, and named presets store.

Strictly isolated from Fennec's engine SQLite database (`state/fennec_state.db`) and Neon's state:
UI widgets NEVER write directly into live learning, SIM, lineage, or budget ledger tables.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


class UIPrefsStore:
    """Crash-safe SQLite store strictly for desktop UI preferences, drafts, and named builder presets."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(
            """
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS ui_prefs (
                k TEXT PRIMARY KEY,
                v TEXT NOT NULL,
                updated_ts REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS builder_drafts (
                draft_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                is_preset INTEGER NOT NULL DEFAULT 0,
                spec_json TEXT NOT NULL,
                updated_ts REAL NOT NULL
            );
            """
        )
        self._conn.commit()

    def get(self, key: str, default: Any = None) -> Any:
        row = self._conn.execute("SELECT v FROM ui_prefs WHERE k = ?", (key,)).fetchone()
        if not row:
            return default
        try:
            return json.loads(row["v"])
        except Exception:
            return default

    def set(self, key: str, value: Any) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO ui_prefs (k, v, updated_ts) VALUES (?, ?, ?)",
            (key, json.dumps(value, ensure_ascii=False), time.time()),
        )
        self._conn.commit()

    def save_draft(self, draft_id: str, name: str, spec: Dict[str, Any], *, is_preset: bool = False) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO builder_drafts (draft_id, name, is_preset, spec_json, updated_ts) VALUES (?, ?, ?, ?, ?)",
            (draft_id, name.strip() or draft_id, 1 if is_preset else 0, json.dumps(spec, ensure_ascii=False), time.time()),
        )
        self._conn.commit()

    def list_drafts(self, *, only_presets: Optional[bool] = None) -> List[Dict[str, Any]]:
        if only_presets is None:
            rows = self._conn.execute("SELECT * FROM builder_drafts ORDER BY updated_ts DESC").fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM builder_drafts WHERE is_preset = ? ORDER BY updated_ts DESC",
                (1 if only_presets else 0,),
            ).fetchall()
        out = []
        for r in rows:
            out.append(
                {
                    "draft_id": r["draft_id"],
                    "name": r["name"],
                    "is_preset": bool(r["is_preset"]),
                    "spec": json.loads(r["spec_json"]),
                    "updated_ts": float(r["updated_ts"]),
                }
            )
        return out

    def get_draft(self, draft_id: str) -> Optional[Dict[str, Any]]:
        r = self._conn.execute("SELECT * FROM builder_drafts WHERE draft_id = ?", (draft_id,)).fetchone()
        if not r:
            return None
        return {
            "draft_id": r["draft_id"],
            "name": r["name"],
            "is_preset": bool(r["is_preset"]),
            "spec": json.loads(r["spec_json"]),
            "updated_ts": float(r["updated_ts"]),
        }

    def delete_draft(self, draft_id: str) -> None:
        self._conn.execute("DELETE FROM builder_drafts WHERE draft_id = ?", (draft_id,))
        self._conn.commit()

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass
