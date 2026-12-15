"""Real Google Gemini API adapter (supports gemini-4-neon, tool calling, structured output, streaming, timeouts)."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, Iterator, List, Optional

from fennec_harness.control import redact_secrets
from fennec_harness.protocols import CapabilitySet, ModelRequest, ModelResponse, ToolCall, UsageMetrics


class GeminiProvider:
    name = "gemini"
    metered = True

    def __init__(self, cfg: Optional[Dict[str, Any]] = None) -> None:
        self.cfg = cfg or {}
        self.api_base = str(self.cfg.get("api_base", "https://generativelanguage.googleapis.com/v1beta")).rstrip("/")
        self.api_key_env = str(self.cfg.get("api_key_env", "GEMINI_API_KEY"))
        self.default_model = str(self.cfg.get("default_model", "gemini-4-neon"))
        self.cost_in_per_1k = self.cfg.get("cost_per_1k_input_usd")
        self.cost_out_per_1k = self.cfg.get("cost_per_1k_output_usd")
        self.metered = bool(self.cfg.get("metered", True))

    def _get_api_key(self) -> str:
        key = os.environ.get(self.api_key_env) or os.environ.get("GOOGLE_API_KEY")
        if not key:
            raise RuntimeError(
                f"Missing API credential: set environment variable {self.api_key_env} "
                "(or GOOGLE_API_KEY) in the host secret store."
            )
        return key

    def capabilities(self) -> CapabilitySet:
        c = self.cfg.get("capabilities", {})
        return CapabilitySet(
            structured_output=bool(c.get("structured_output", True)),
            tool_calling=bool(c.get("tool_calling", True)),
            streaming=bool(c.get("streaming", True)),
            parallel_calls=bool(c.get("parallel_calls", True)),
            context_length=int(c.get("context_length", 1000000)),
            caching=bool(c.get("caching", True)),
            modalities=tuple(c.get("modalities", ["text", "image", "audio", "video"])),
        )

    def estimate_max_cost_usd(self, request: ModelRequest) -> Optional[float]:
        if self.cost_in_per_1k is None or self.cost_out_per_1k is None:
            return None
        est_in_tokens = max(1, sum(len(str(m.get("content", ""))) for m in request.messages) // 3)
        est_out_tokens = max(1, int(request.max_output_tokens))
        return (est_in_tokens / 1000.0) * float(self.cost_in_per_1k) + (est_out_tokens / 1000.0) * float(self.cost_out_per_1k)

    def _build_payload(self, request: ModelRequest) -> Dict[str, Any]:
        system_parts: List[Dict[str, str]] = []
        contents: List[Dict[str, Any]] = []
        for msg in request.messages:
            role = msg.get("role", "user")
            content = str(msg.get("content", ""))
            if role == "system":
                system_parts.append({"text": content})
            else:
                g_role = "model" if role == "assistant" else "user"
                contents.append({"role": g_role, "parts": [{"text": content}]})

        gen_cfg: Dict[str, Any] = {
            "temperature": request.temperature,
            "maxOutputTokens": request.max_output_tokens,
        }
        if request.structured_schema:
            gen_cfg["responseMimeType"] = "application/json"
            gen_cfg["responseSchema"] = request.structured_schema

        payload: Dict[str, Any] = {"contents": contents, "generationConfig": gen_cfg}
        if system_parts:
            payload["systemInstruction"] = {"parts": system_parts}
        if request.tools:
            payload["tools"] = [{"functionDeclarations": request.tools}]
        return payload

    def generate(
        self,
        request: ModelRequest,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> ModelResponse:
        if cancel_check and cancel_check():
            raise RuntimeError("Gemini request cancelled before dispatch")
        api_key = self._get_api_key()
        model_id = request.model_id or self.default_model
        url = f"{self.api_base}/models/{model_id}:generateContent"
        body = json.dumps(self._build_payload(request)).encode("utf-8")
        req = urllib.request.Request(
            url=url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            },
            method="POST",
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=request.timeout_seconds) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = redact_secrets(exc.read().decode("utf-8", errors="replace"))
            raise RuntimeError(f"Gemini HTTP {exc.code}: {err_body[:400]}") from exc
        except Exception as exc:
            raise RuntimeError(f"Gemini request failed: {redact_secrets(str(exc))}") from exc
        elapsed = time.perf_counter() - t0

        text_parts: List[str] = []
        tool_calls: List[ToolCall] = []
        finish_reason = "stop"
        candidates = raw.get("candidates", [])
        if candidates:
            cand = candidates[0]
            finish_reason = str(cand.get("finishReason", "STOP")).lower()
            for idx, part in enumerate(cand.get("content", {}).get("parts", [])):
                if "text" in part:
                    text_parts.append(part["text"])
                if "functionCall" in part:
                    fc = part["functionCall"]
                    tool_calls.append(
                        ToolCall(
                            name=fc.get("name", ""),
                            arguments=dict(fc.get("args", {})),
                            call_id=f"gemini-fc-{idx}",
                        )
                    )

        usage_meta = raw.get("usageMetadata", {})
        in_tok = int(usage_meta.get("promptTokenCount", 0))
        out_tok = int(usage_meta.get("candidatesTokenCount", 0))
        actual_cost = 0.0
        if self.cost_in_per_1k is not None and self.cost_out_per_1k is not None:
            actual_cost = (in_tok / 1000.0) * float(self.cost_in_per_1k) + (out_tok / 1000.0) * float(self.cost_out_per_1k)

        return ModelResponse(
            model_id=model_id,
            text="\n".join(text_parts),
            tool_calls=tool_calls,
            finish_reason=finish_reason,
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
        if cancel_check and cancel_check():
            raise RuntimeError("Gemini stream cancelled before dispatch")
        api_key = self._get_api_key()
        model_id = request.model_id or self.default_model
        url = f"{self.api_base}/models/{model_id}:streamGenerateContent?alt=sse"
        body = json.dumps(self._build_payload(request)).encode("utf-8")
        req = urllib.request.Request(
            url=url,
            data=body,
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=request.timeout_seconds) as resp:
            for raw_line in resp:
                if cancel_check and cancel_check():
                    raise RuntimeError("Gemini stream cancelled")
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                chunk = json.loads(line[5:].strip())
                for cand in chunk.get("candidates", []):
                    for part in cand.get("content", {}).get("parts", []):
                        if "text" in part:
                            yield part["text"]
