"""Lightweight stdlib HTTP API wrapper for Fennec Harness (CLI, library, and HTTP support)."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, Tuple

from fennec_harness.budget import BudgetManager
from fennec_harness.config import load_effective_config
from fennec_harness.control import is_paused, set_pause, verify_control_integrity
from fennec_harness.storage import SQLiteStateStore


def create_app_server(project_root: Path, host: str = "127.0.0.1", port: int = 8765) -> HTTPServer:
    store = SQLiteStateStore(project_root / "state" / "fennec_state.db", project_root=project_root)

    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return  # Keep stdout clean for structured CLI usage

        def do_GET(self) -> None:
            if self.path == "/health":
                self._send_json(200, {"status": "ok", "integrity": verify_control_integrity(project_root)})
                return
            if self.path == "/status":
                cfg, cfg_hash, _ = load_effective_config(project_root)
                bm = BudgetManager(store, cfg["budgets"])
                paused, reason = is_paused(project_root)
                self._send_json(
                    200,
                    {
                        "config_hash": cfg_hash,
                        "paused": paused,
                        "pause_reason": reason,
                        "experimental_head": store.get_lineage_pointer("experimental_head"),
                        "stable_pointer": store.get_lineage_pointer("stable_pointer"),
                        "budget": bm.remaining_summary(),
                        "latest_checkpoint": store.load_latest_checkpoint(),
                    },
                )
                return
            self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            body = json.loads(raw) if raw.strip() else {}
            if self.path == "/pause":
                res = set_pause(project_root, paused=bool(body.get("paused", True)), reason=body.get("reason", "http_api"))
                self._send_json(200, res)
                return
            self._send_json(404, {"error": "not_found"})

    return HTTPServer((host, port), Handler)
