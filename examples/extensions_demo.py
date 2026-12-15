"""Working examples: custom ModelProvider, custom BenchmarkSuite, and custom Plugin."""

from __future__ import annotations

from typing import Any, Callable, Dict, Iterator, List, Optional

from fennec_harness.plugins import HarnessPlugin, PluginSpec
from fennec_harness.protocols import CapabilitySet, ModelRequest, ModelResponse, TaskCase, ToolResult, UsageMetrics
from fennec_harness.providers import register_provider


class EchoCustomProvider:
    """Example third-party provider registered outside core harness code."""

    name = "example_echo"
    metered = False

    def __init__(self, cfg: Optional[Dict[str, Any]] = None) -> None:
        self.cfg = cfg or {}

    def capabilities(self) -> CapabilitySet:
        return CapabilitySet(structured_output=False, tool_calling=False, streaming=True, parallel_calls=False)

    def estimate_max_cost_usd(self, request: ModelRequest) -> Optional[float]:
        return 0.0

    def generate(self, request: ModelRequest, cancel_check: Optional[Callable[[], bool]] = None) -> ModelResponse:
        last_user = request.messages[-1]["content"] if request.messages else ""
        return ModelResponse(
            model_id=request.model_id,
            text=f"ECHO_OK: {last_user[:80]}",
            usage=UsageMetrics(input_tokens=20, output_tokens=10, calls=1, wall_seconds=0.001, cost_usd=0.0),
            raw_provider=self.name,
            is_simulated=True,
        )

    def stream(self, request: ModelRequest, cancel_check: Optional[Callable[[], bool]] = None) -> Iterator[str]:
        yield self.generate(request, cancel_check).text


class CustomMiniSuite:
    """Example custom BenchmarkSuite implementation."""

    name = "example_mini_suite"
    revision = "1.0.0"

    def load_tasks(self, split: str = "evolve") -> List[TaskCase]:
        return [
            TaskCase(
                task_id="example-01",
                family="coding_debugging",
                split=split,
                title="Echo health check",
                prompt="Return ECHO_OK",
                verifier_type="exact_substring",
                expected={"must_contain": ["ECHO_OK"]},
            )
        ]


class LatencyWarningPlugin(HarnessPlugin):
    """Example PluginRSI-style atomized plugin flagging slow tool invocations."""

    spec = PluginSpec(
        plugin_id="latency_warning_plugin",
        version="1.0.0",
        description="Flags any tool execution exceeding latency_warn_seconds.",
    )

    def on_tool_result(
        self,
        tool_result: ToolResult,
        expected_output_schema: Dict[str, Any],
        harness_cfg: Dict[str, Any],
    ) -> Dict[str, Any]:
        threshold = float(harness_cfg.get("latency_warn_seconds", 0.5))
        return {"slow_tool_warning": tool_result.latency_seconds > threshold}


def register_example_extensions() -> None:
    register_provider("example_echo", lambda cfg: EchoCustomProvider(cfg))
