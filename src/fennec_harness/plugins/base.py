"""Atomized plugin interface inspired by PluginRSI (arXiv:2609.32423)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

from fennec_harness.protocols import ToolResult


@dataclass
class PluginSpec:
    plugin_id: str
    version: str
    description: str
    applies_to_families: List[str] = field(default_factory=lambda: ["*"])
    config_schema: Dict[str, Any] = field(default_factory=dict)


class HarnessPlugin:
    spec: PluginSpec

    def on_tool_result(
        self,
        tool_result: ToolResult,
        expected_output_schema: Dict[str, Any],
        harness_cfg: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Inspect a tool result and return optional annotations/feedback flags."""
        return {}


class OutputSchemaGuardPlugin(HarnessPlugin):
    spec = PluginSpec(
        plugin_id="output_schema_guard",
        version="1.0.0",
        description="Validates tool outputs against their JSON schema and emits structured repair feedback when malformed.",
    )

    def on_tool_result(
        self,
        tool_result: ToolResult,
        expected_output_schema: Dict[str, Any],
        harness_cfg: Dict[str, Any],
    ) -> Dict[str, Any]:
        if not harness_cfg.get("validate_tool_output_schema", False):
            return {}
        if tool_result.malformed or not isinstance(tool_result.output, dict):
            return {
                "schema_rejected": True,
                "feedback": (
                    f"Tool `{tool_result.name}` returned malformed output violating schema "
                    f"(required={expected_output_schema.get('required', [])}). Re-invoke with strict_json=true."
                ),
            }
        for req_key in expected_output_schema.get("required", []):
            if req_key not in tool_result.output:
                return {
                    "schema_rejected": True,
                    "feedback": f"Tool `{tool_result.name}` output missing required key `{req_key}`.",
                }
        return {"schema_rejected": False}


class TimeoutFallbackPlugin(HarnessPlugin):
    spec = PluginSpec(
        plugin_id="timeout_fallback_guard",
        version="1.0.0",
        description="Intercepts tool timeouts and instructs the solver to run a bounded scoped fallback instead of aborting.",
    )

    def on_tool_result(
        self,
        tool_result: ToolResult,
        expected_output_schema: Dict[str, Any],
        harness_cfg: Dict[str, Any],
    ) -> Dict[str, Any]:
        if not harness_cfg.get("handle_timeout_gracefully", False):
            return {}
        if tool_result.timed_out:
            return {
                "timeout_fallback_hint": True,
                "feedback": f"Tool `{tool_result.name}` timed out. Retry with scoped_fallback=true within remaining budget.",
            }
        return {"timeout_fallback_hint": False}
