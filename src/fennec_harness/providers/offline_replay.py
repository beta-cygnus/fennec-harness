"""Deterministic offline replay and functional-test provider (zero cost, zero network).

All outputs from this provider set `is_simulated=True` so downstream reports and scorecards
explicitly label results as functional checks only.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

from fennec_harness.protocols import CapabilitySet, ModelRequest, ModelResponse, ToolCall, UsageMetrics


class OfflineReplayProvider:
    name = "offline_replay"
    metered = False

    def __init__(self, cfg: Optional[Dict[str, Any]] = None) -> None:
        self.cfg = cfg or {}
        self.replay_map: Dict[str, Dict[str, Any]] = {}
        replay_file = self.cfg.get("replay_file")
        if replay_file and Path(replay_file).exists():
            for line in Path(replay_file).read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rec = json.loads(line)
                    if "request_key" in rec:
                        self.replay_map[rec["request_key"]] = rec

    def capabilities(self) -> CapabilitySet:
        c = self.cfg.get("capabilities", {})
        return CapabilitySet(
            structured_output=bool(c.get("structured_output", True)),
            tool_calling=bool(c.get("tool_calling", True)),
            streaming=bool(c.get("streaming", True)),
            parallel_calls=bool(c.get("parallel_calls", True)),
            context_length=int(c.get("context_length", 1000000)),
            caching=bool(c.get("caching", False)),
            modalities=tuple(c.get("modalities", ["text"])),
        )

    def estimate_max_cost_usd(self, request: ModelRequest) -> Optional[float]:
        return 0.0

    def _request_key(self, request: ModelRequest) -> str:
        payload = {"model_id": request.model_id, "messages": request.messages, "seed": request.seed}
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:24]

    def generate(
        self,
        request: ModelRequest,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> ModelResponse:
        if cancel_check and cancel_check():
            raise RuntimeError("Generation cancelled before execution")

        t0 = time.perf_counter()
        rkey = self._request_key(request)
        if rkey in self.replay_map:
            rec = self.replay_map[rkey]
            tcalls = [ToolCall(**tc) for tc in rec.get("tool_calls", [])]
            usage = UsageMetrics(**rec.get("usage", {"input_tokens": 120, "output_tokens": 60, "calls": 1}))
            usage.wall_seconds = max(usage.wall_seconds, time.perf_counter() - t0)
            return ModelResponse(
                model_id=request.model_id,
                text=rec.get("text", ""),
                tool_calls=tcalls,
                finish_reason=rec.get("finish_reason", "stop"),
                usage=usage,
                raw_provider=self.name,
                is_simulated=True,
            )

        meta = request.metadata or {}
        step = int(meta.get("step", 0))
        behavior = meta.get("sim_behavior", {})
        harness_flags = meta.get("harness_flags", {})
        tool_history: List[Dict[str, Any]] = meta.get("tool_history", [])
        context_chars = int(meta.get("context_chars", 4000))
        prompt_template = str(harness_flags.get("prompt_template", "standard_v1"))

        # Simulate realistic token footprint from actual message sizes
        input_chars = sum(len(str(m.get("content", ""))) for m in request.messages)
        input_tokens = max(64, input_chars // 4)
        mode = behavior.get("mode", "clean_success")
        target_answer = str(behavior.get("correct_output", "OK"))
        wrong_answer = str(behavior.get("wrong_output", "INCOMPLETE"))
        tool_name = str(behavior.get("tool", "file_read"))
        tool_args = dict(behavior.get("tool_args", {}))

        # Check if context truncation starves long-context tasks
        min_context = int(behavior.get("min_context_chars", 0))
        context_starved = min_context > 0 and context_chars < min_context

        tool_calls: List[ToolCall] = []
        text = ""

        if context_starved:
            text = f"ERROR_CONTEXT_TRUNCATED: {wrong_answer}"
        elif mode == "clean_success":
            if step == 0 and behavior.get("tool"):
                tool_calls.append(ToolCall(name=tool_name, arguments=tool_args, call_id=f"call-{step}"))
            else:
                text = target_answer
        elif mode == "premature_success_after_failed_tool":
            # Known failure mode from Section 2.4:
            # Step 0 calls a mutating/test tool that fails silently or partially.
            # Without verify_final_state, the baseline solver prematurely declares success!
            # Plain retry alone only retries if tool returned ok=False and still skips final-state verification
            # on silent-partial failure modes unless verify_final_state is enabled.
            if step == 0:
                args = dict(tool_args)
                args["simulate_partial_failure"] = True
                tool_calls.append(ToolCall(name=tool_name, arguments=args, call_id="call-0"))
            else:
                last = tool_history[-1] if tool_history else {}
                state_verified = any(
                    h.get("name") == "verify_state" and h.get("ok") and h.get("output", {}).get("state_matches")
                    for h in tool_history
                )
                repair_done = any(
                    h.get("name") == tool_name and h.get("ok") and not h.get("arguments", {}).get("simulate_partial_failure")
                    for h in tool_history
                )
                if state_verified and repair_done:
                    text = target_answer
                elif last.get("name") == "verify_state" and not last.get("output", {}).get("state_matches"):
                    # Final-state check caught the broken/incomplete state -> execute targeted repair!
                    repair_args = dict(tool_args)
                    repair_args["simulate_partial_failure"] = False
                    repair_args["repair"] = True
                    tool_calls.append(ToolCall(name=tool_name, arguments=repair_args, call_id=f"call-{step}"))
                elif repair_done and harness_flags.get("verify_final_state"):
                    tool_calls.append(
                        ToolCall(
                            name="verify_state",
                            arguments={"expected_key": behavior.get("expected_state_key", "artifact_ready")},
                            call_id=f"call-{step}",
                        )
                    )
                elif harness_flags.get("verify_final_state") and not any(h.get("name") == "verify_state" for h in tool_history):
                    tool_calls.append(
                        ToolCall(
                            name="verify_state",
                            arguments={"expected_key": behavior.get("expected_state_key", "artifact_ready")},
                            call_id=f"call-{step}",
                        )
                    )
                else:
                    # Without final-state verification, prematurely declares success despite broken state!
                    text = f"DONE (unverified): {wrong_answer}"
        elif mode == "malformed_tool_result":
            # Tool returns malformed JSON / schema violation on first call.
            if step == 0:
                args = dict(tool_args)
                args["simulate_malformed"] = True
                tool_calls.append(ToolCall(name=tool_name, arguments=args, call_id="call-0"))
            else:
                recovered = any(h.get("ok") and not h.get("malformed") for h in tool_history)
                schema_feedback = any(h.get("schema_rejected") for h in tool_history)
                if recovered:
                    text = target_answer
                elif schema_feedback:
                    # Schema guard rejected malformed payload and gave structured feedback -> call cleanly.
                    clean_args = dict(tool_args)
                    clean_args["simulate_malformed"] = False
                    clean_args["strict_json"] = True
                    tool_calls.append(ToolCall(name=tool_name, arguments=clean_args, call_id=f"call-{step}"))
                else:
                    # Without schema validation, solver propagates corrupted tool payload.
                    text = f"CORRUPTED_PARSE: {wrong_answer}"
        elif mode == "timeout_recovery":
            # First call simulates tool timeout; graceful timeout handler allows scoped fallback.
            if step == 0:
                args = dict(tool_args)
                args["simulate_timeout"] = True
                tool_calls.append(ToolCall(name=tool_name, arguments=args, call_id="call-0"))
            else:
                recovered = any(h.get("ok") and not h.get("timed_out") for h in tool_history)
                timeout_handled = any(h.get("timeout_fallback_hint") for h in tool_history)
                if recovered:
                    text = target_answer
                elif timeout_handled:
                    scoped_args = dict(tool_args)
                    scoped_args["simulate_timeout"] = False
                    scoped_args["scoped_fallback"] = True
                    tool_calls.append(ToolCall(name=tool_name, arguments=scoped_args, call_id=f"call-{step}"))
                else:
                    text = f"TIMEOUT_ABORT: {wrong_answer}"
        elif mode == "citation_and_abstention_strict":
            # Requires grounded citation prompt template.
            if step == 0 and behavior.get("tool"):
                tool_calls.append(ToolCall(name=tool_name, arguments=tool_args, call_id="call-0"))
            else:
                if prompt_template == "grounded_citation_v2":
                    text = target_answer
                else:
                    text = wrong_answer
        elif mode == "retry_sensitive_transient":
            # Transient error fixed by plain retry OR final-state verification.
            if step == 0:
                args = dict(tool_args)
                args["simulate_transient_error"] = True
                tool_calls.append(ToolCall(name=tool_name, arguments=args, call_id="call-0"))
            else:
                if any(h.get("ok") for h in tool_history):
                    text = target_answer
                elif harness_flags.get("verify_final_state"):
                    clean_args = dict(tool_args)
                    clean_args["simulate_transient_error"] = False
                    tool_calls.append(ToolCall(name=tool_name, arguments=clean_args, call_id=f"call-{step}"))
                else:
                    text = wrong_answer
        else:
            text = target_answer

        # Deterministic simulated wall latency (small real sleep disabled by default for fast tests,
        # recorded via deterministic model latency budget so Amdahl/p95 timings are realistic & reproducible)
        sim_ms = float(behavior.get("simulated_step_ms", 18.0))
        if self.cfg.get("sleep_simulated_latency", False):
            time.sleep(sim_ms / 1000.0)
        elapsed = (time.perf_counter() - t0) + (sim_ms / 1000.0)
        output_tokens = max(24, (len(text) + len(str(tool_calls))) // 4)

        return ModelResponse(
            model_id=request.model_id,
            text=text,
            tool_calls=tool_calls,
            finish_reason="tool_calls" if tool_calls else "stop",
            usage=UsageMetrics(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                calls=1,
                wall_seconds=elapsed,
                cost_usd=0.0,
            ),
            raw_provider=self.name,
            is_simulated=True,
        )

    def stream(
        self,
        request: ModelRequest,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Iterator[str]:
        resp = self.generate(request, cancel_check=cancel_check)
        text = resp.text or json.dumps([tc.__dict__ for tc in resp.tool_calls])
        chunk_size = 16
        for i in range(0, len(text), chunk_size):
            if cancel_check and cancel_check():
                raise RuntimeError("Stream cancelled")
            yield text[i : i + chunk_size]
