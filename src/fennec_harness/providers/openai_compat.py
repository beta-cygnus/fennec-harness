"""OpenAI-compatible HTTP provider adapter (supports OpenAI API, Ollama, vLLM, LM Studio, OpenRouter)."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, Iterator, List, Optional

from fennec_harness.control import redact_secrets
from fennec_harness.protocols import CapabilitySet, ModelRequest, ModelResponse, ToolCall, UsageMetrics


class OpenAICompatProvider:
    name = "openai_compat"
    metered = True

    def __init__(self, cfg: Optional[Dict[str, Any]] = None) -> None:
        self.cfg = cfg or {}
        self.api_base = str(self.cfg.get("api_base", "http://127.0.0.1:11434/v1")).rstrip("/")
        self.api_key_env = str(self.cfg.get("api_key_env", "OPENAI_API_KEY"))
        self.default_model = str(self.cfg.get("default_model", "local-default"))
        self.cost_in_per_1k = self.cfg.get("cost_per_1k_input_usd", 0.0)
        self.cost_out_per_1k = self.cfg.get("cost_per_1k_output_usd", 0.0)
        self.metered = bool(self.cfg.get("metered", False if "127.0.0.1" in self.api_base or "localhost" in self.api_base else True))

    def capabilities(self) -> CapabilitySet:
        c = self.cfg.get("capabilities", {})
        return CapabilitySet(
            structured_output=bool(c.get("structured_output", True)),
            tool_calling=bool(c.get("tool_calling", True)),
            streaming=bool(c.get("streaming", True)),
            parallel_calls=bool(c.get("parallel_calls", True)),
            context_length=int(c.get("context_length", 128000)),
            caching=bool(c.get("caching", False)),
            modalities=tuple(c.get("modalities", ["text"])),
        )

    def estimate_max_cost_usd(self, request: ModelRequest) -> Optional[float]:
        if self.cost_in_per_1k is None or self.cost_out_per_1k is None:
            return None
        est_in = max(1, sum(len(str(m.get("content", ""))) for m in request.messages) // 3)
        return (est_in / 1000.0) * float(self.cost_in_per_1k) + (request.max_output_tokens / 1000.0) * float(self.cost_out_per_1k)

    def generate(
        self,
        request: ModelRequest,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> ModelResponse:
        if cancel_check and cancel_check():
            raise RuntimeError("OpenAI-compatible request cancelled before dispatch")
        api_key = os.environ.get(self.api_key_env, "")
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        payload: Dict[str, Any] = {
            "model": request.model_id or self.default_model,
            "messages": request.messages,
            "temperature": request.temperature,
            "max_tokens": request.max_output_tokens,
        }
        if request.tools:
            payload["tools"] = [{"type": "function", "function": t} for t in request.tools]
        if request.structured_schema:
            payload["response_format"] = {"type": "json_object"}

        req = urllib.request.Request(
            url=f"{self.api_base}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=request.timeout_seconds) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err = redact_secrets(exc.read().decode("utf-8", errors="replace"))
            raise RuntimeError(f"OpenAI-compat HTTP {exc.code}: {err[:400]}") from exc
        except Exception as exc:
            raise RuntimeError(f"OpenAI-compat request failed: {redact_secrets(str(exc))}") from exc
        elapsed = time.perf_counter() - t0

        choice = (raw.get("choices") or [{}])[0]
        msg = choice.get("message", {})
        text = str(msg.get("content") or "")
        tool_calls: List[ToolCall] = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function", {})
            raw_args = fn.get("arguments", "{}")
            args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            tool_calls.append(ToolCall(name=fn.get("name", ""), arguments=args, call_id=tc.get("id", "")))

        usage_raw = raw.get("usage", {})
        in_tok = int(usage_raw.get("prompt_tokens", 0))
        out_tok = int(usage_raw.get("completion_tokens", 0))
        actual_cost = (in_tok / 1000.0) * float(self.cost_in_per_1k or 0.0) + (out_tok / 1000.0) * float(self.cost_out_per_1k or 0.0)

        return ModelResponse(
            model_id=payload["model"],
            text=text,
            tool_calls=tool_calls,
            finish_reason=str(choice.get("finish_reason", "stop")),
            usage=UsageMetrics(
                input_tokens=in_tok,
                output_tokens=out_tok,
                calls=1,
                wall_seconds=elapsed,
                cost_usd=actual_cost,
            ),
            raw_provider=self.name,
            is_simulated=False,
        )

    def stream(
        self,
        request: ModelRequest,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Iterator[str]:
        resp = self.generate(request, cancel_check=cancel_check)
        if resp.text:
            yield resp.text
