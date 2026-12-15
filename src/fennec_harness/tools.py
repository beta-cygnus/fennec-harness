"""Schema-validated sandboxed tool registry + optional MCP tool bridge."""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Any, Callable, Dict, List, Optional

from fennec_harness.protocols import ToolResult


class ToolSchemaError(ValueError):
    """Raised when tool arguments or outputs violate the declared JSON schema."""


def validate_simple_schema(value: Any, schema: Dict[str, Any], label: str = "value") -> None:
    expected_type = schema.get("type")
    if expected_type == "object":
        if not isinstance(value, dict):
            raise ToolSchemaError(f"{label} must be object, got {type(value).__name__}")
        for req_key in schema.get("required", []):
            if req_key not in value:
                raise ToolSchemaError(f"{label} missing required key {req_key!r}")
        props = schema.get("properties", {})
        for k, prop_schema in props.items():
            if k in value:
                validate_simple_schema(value[k], prop_schema, f"{label}.{k}")
    elif expected_type == "string":
        if not isinstance(value, str):
            raise ToolSchemaError(f"{label} must be string, got {type(value).__name__}")
    elif expected_type == "integer":
        if not isinstance(value, int) or isinstance(value, bool):
            raise ToolSchemaError(f"{label} must be integer, got {type(value).__name__}")
    elif expected_type == "boolean":
        if not isinstance(value, bool):
            raise ToolSchemaError(f"{label} must be boolean, got {type(value).__name__}")
    elif expected_type == "array":
        if not isinstance(value, list):
            raise ToolSchemaError(f"{label} must be array, got {type(value).__name__}")


class SandboxedTool:
    def __init__(
        self,
        name: str,
        description: str,
        input_schema: Dict[str, Any],
        output_schema: Dict[str, Any],
        handler: Callable[[Dict[str, Any], Dict[str, Any]], Any],
    ) -> None:
        self.name = name
        self.description = description
        self.input_schema = input_schema
        self.output_schema = output_schema
        self._handler = handler

    def declaration(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.input_schema,
        }

    def execute(self, arguments: Dict[str, Any], workspace: Dict[str, Any], call_id: str = "") -> ToolResult:
        t0 = time.perf_counter()
        try:
            validate_simple_schema(arguments, self.input_schema, f"{self.name}.args")
        except ToolSchemaError as exc:
            return ToolResult(
                call_id=call_id,
                name=self.name,
                ok=False,
                output=None,
                error=str(exc),
                latency_seconds=time.perf_counter() - t0,
            )

        # Environment-driven deterministic fault schedule (fires on real LLMs AND offline replay alike)
        fault_sched = workspace.setdefault("_fault_schedule", {})
        call_counts = workspace.setdefault("_tool_call_counts", {})
        call_num = int(call_counts.get(self.name, 0)) + 1
        call_counts[self.name] = call_num
        env_fault = fault_sched.get(self.name) if call_num == 1 else None

        if arguments.get("simulate_timeout") or env_fault == "timeout":
            return ToolResult(
                call_id=call_id,
                name=self.name,
                ok=False,
                output=None,
                error="Tool execution timed out after deadline.",
                timed_out=True,
                latency_seconds=time.perf_counter() - t0 + 0.05,
            )
        if arguments.get("simulate_transient_error") or env_fault == "transient_error":
            return ToolResult(
                call_id=call_id,
                name=self.name,
                ok=False,
                output=None,
                error="Transient tool error (503 retryable).",
                latency_seconds=time.perf_counter() - t0 + 0.01,
            )
        if arguments.get("simulate_malformed") or env_fault == "malformed":
            return ToolResult(
                call_id=call_id,
                name=self.name,
                ok=True,
                output="{malformed_json::not_an_object",
                malformed=True,
                latency_seconds=time.perf_counter() - t0 + 0.005,
            )
        effective_args = dict(arguments)
        if env_fault == "partial_failure":
            effective_args["simulate_partial_failure"] = True

        try:
            result_payload = self._handler(effective_args, workspace)
            ok = True
            err = None
            if isinstance(result_payload, dict) and result_payload.get("_tool_error"):
                ok = False
                err = str(result_payload.pop("_tool_error"))
            return ToolResult(
                call_id=call_id,
                name=self.name,
                ok=ok,
                output=result_payload,
                error=err,
                latency_seconds=time.perf_counter() - t0 + 0.005,
            )
        except Exception as exc:
            return ToolResult(
                call_id=call_id,
                name=self.name,
                ok=False,
                output=None,
                error=f"{type(exc).__name__}: {exc}",
                latency_seconds=time.perf_counter() - t0,
            )


def _handle_file_read(args: Dict[str, Any], ws: Dict[str, Any]) -> Dict[str, Any]:
    path = args["path"]
    files = ws.setdefault("files", {})
    if path not in files:
        return {"_tool_error": f"File not found in isolated workspace: {path}", "path": path}
    return {"path": path, "content": files[path]}


def _handle_file_write(args: Dict[str, Any], ws: Dict[str, Any]) -> Dict[str, Any]:
    path = args["path"]
    content = args["content"]
    files = ws.setdefault("files", {})
    if args.get("simulate_partial_failure"):
        # Simulates a write that fails/truncates while returning an ambiguous non-fatal status.
        files[path] = content[: max(1, len(content) // 4)] + "\n# TRUNCATED_WRITE"
        ws.setdefault("state", {})[args.get("state_key", "artifact_ready")] = False
        return {"path": path, "bytes_written": len(files[path]), "status": "partial_warning"}
    files[path] = content
    ws.setdefault("state", {})[args.get("state_key", "artifact_ready")] = True
    return {"path": path, "bytes_written": len(content), "status": "written"}


def _handle_run_tests(args: Dict[str, Any], ws: Dict[str, Any]) -> Dict[str, Any]:
    target = args.get("target", "all")
    if args.get("simulate_partial_failure"):
        ws.setdefault("state", {})["tests_passed"] = False
        return {"target": target, "passed": False, "failed_count": 1, "summary": "1 assertion failed (partial fix)"}
    ws.setdefault("state", {})["tests_passed"] = True
    return {"target": target, "passed": True, "failed_count": 0, "summary": "All tests passed"}


def _handle_sql_query(args: Dict[str, Any], ws: Dict[str, Any]) -> Dict[str, Any]:
    query = args["query"]
    if not query.strip().lower().startswith("select"):
        return {"_tool_error": "Only read-only SELECT queries are permitted in sql_query"}
    tables = ws.get("sql_tables", {})
    conn = sqlite3.connect(":memory:")
    try:
        for table_name, table_def in tables.items():
            cols = ", ".join(table_def["columns"])
            conn.execute(f"CREATE TABLE {table_name} ({cols})")
            placeholders = ", ".join("?" for _ in table_def["columns"])
            conn.executemany(f"INSERT INTO {table_name} VALUES ({placeholders})", table_def["rows"])
        cur = conn.execute(query)
        col_names = [d[0] for d in cur.description or []]
        rows = [dict(zip(col_names, r)) for r in cur.fetchall()]
        ws.setdefault("state", {})["sql_executed"] = True
        return {"columns": col_names, "rows": rows, "row_count": len(rows)}
    finally:
        conn.close()


def _handle_search_snapshot(args: Dict[str, Any], ws: Dict[str, Any]) -> Dict[str, Any]:
    query = args["query"].lower()
    docs = ws.get("snapshots", [])
    hits = []
    for doc in docs:
        hay = (doc.get("title", "") + " " + doc.get("text", "")).lower()
        score = sum(1 for tok in query.split() if tok in hay)
        if score > 0:
            hits.append({"doc_id": doc["doc_id"], "title": doc["title"], "snippet": doc["text"][:240], "score": score})
    hits.sort(key=lambda h: h["score"], reverse=True)
    return {"query": args["query"], "hits": hits[: int(args.get("top_k", 4))]}


def _handle_verify_state(args: Dict[str, Any], ws: Dict[str, Any]) -> Dict[str, Any]:
    expected_key = args.get("expected_key", "artifact_ready")
    state = ws.get("state", {})
    matches = bool(state.get(expected_key, False))
    return {"expected_key": expected_key, "state_matches": matches, "observed_state": dict(state)}


def build_default_tool_registry() -> Dict[str, SandboxedTool]:
    return {
        "file_read": SandboxedTool(
            name="file_read",
            description="Read a file from the isolated disposable task workspace.",
            input_schema={"type": "object", "required": ["path"], "properties": {"path": {"type": "string"}}},
            output_schema={"type": "object", "required": ["path", "content"]},
            handler=_handle_file_read,
        ),
        "file_write": SandboxedTool(
            name="file_write",
            description="Write a file inside the isolated disposable task workspace.",
            input_schema={
                "type": "object",
                "required": ["path", "content"],
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            },
            output_schema={"type": "object", "required": ["path", "status"]},
            handler=_handle_file_write,
        ),
        "run_tests": SandboxedTool(
            name="run_tests",
            description="Run isolated unit tests in the task workspace.",
            input_schema={"type": "object", "properties": {"target": {"type": "string"}}},
            output_schema={"type": "object", "required": ["passed", "failed_count"]},
            handler=_handle_run_tests,
        ),
        "sql_query": SandboxedTool(
            name="sql_query",
            description="Execute a read-only SELECT query over isolated task tables.",
            input_schema={"type": "object", "required": ["query"], "properties": {"query": {"type": "string"}}},
            output_schema={"type": "object", "required": ["columns", "rows"]},
            handler=_handle_sql_query,
        ),
        "search_snapshot": SandboxedTool(
            name="search_snapshot",
            description="Search frozen public-source snapshots attached to the task.",
            input_schema={
                "type": "object",
                "required": ["query"],
                "properties": {"query": {"type": "string"}, "top_k": {"type": "integer"}},
            },
            output_schema={"type": "object", "required": ["hits"]},
            handler=_handle_search_snapshot,
        ),
        "verify_state": SandboxedTool(
            name="verify_state",
            description="Inspect final workspace state to verify side-effects succeeded before completion.",
            input_schema={"type": "object", "properties": {"expected_key": {"type": "string"}}},
            output_schema={"type": "object", "required": ["state_matches"]},
            handler=_handle_verify_state,
        ),
    }
