# Extension & Plugin Guide

Inspired by **PluginRSI (`arXiv:2609.32423`)**, Fennec Harness keeps providers, benchmark suites, and behavior guards outside the core runtime loop so they can be evolved, audited, and transferred independently.

See working, test-verified code in [`examples/extensions_demo.py`](../examples/extensions_demo.py).

## 1. Adding a Custom Model Provider

Implement `ModelProvider` (`capabilities`, `estimate_max_cost_usd`, `generate`, `stream`) and register it via `register_provider`:

```python
from fennec_harness.providers import register_provider
from examples.extensions_demo import EchoCustomProvider

register_provider("example_echo", lambda cfg: EchoCustomProvider(cfg))
```

Requirements for safe registration:
- Set `metered = True` if calls incur cost; return a conservative worst-case USD float in `estimate_max_cost_usd` (or `None` to force `BudgetManager` to block the call until bounded).
- Read credentials only from environment variables / host secret store and pass error text through `redact_secrets`.

## 2. Adding a Custom Atomized Plugin

Subclass `HarnessPlugin` (`src/fennec_harness/plugins/base.py`), attach a `PluginSpec`, and implement `on_tool_result(...)`. Built-in examples:
- `OutputSchemaGuardPlugin` (`validate_tool_output_schema: true`)
- `TimeoutFallbackPlugin` (`handle_timeout_gracefully: true`)
- `LatencyWarningPlugin` (`examples/extensions_demo.py`)

## 3. Adding a Custom Benchmark Suite

Implement `BenchmarkSuite` (`name`, `revision`, `load_tasks(split)`) or author a JSON suite following `schemas/task_case.schema.json`. Always deduplicate task IDs and titles against `benchmarks/validation_sealed/tasks.json` and run `doctor` to confirm `split_isolation.isolated == true`.
