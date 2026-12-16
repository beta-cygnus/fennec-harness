"""Azure OpenAI & Azure AI Foundry provider adapter (reads keys strictly from environment variables)."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, Iterator, List, Optional

from fennec_harness.control import redact_secrets
from fennec_harness.protocols import CapabilitySet, ModelRequest, ModelResponse, ToolCall, UsageMetrics


class AzureOpenAIProvider:
    """Supports Azure OpenAI deployments and Azure AI Foundry model inference endpoints."""

    name = "azure_openai"
    metered = True

    def __init__(self, cfg: Optional[Dict[str, Any]] = None) -> None:
        self.cfg = cfg or {}
        self.api_key_env = str(self.cfg.get("api_key_env", "AZURE_OPENAI_API_KEY"))
        self.endpoint_env = str(self.cfg.get("endpoint_env", "AZURE_OPENAI_ENDPOINT"))
        self.deployment_env = str(self.cfg.get("deployment_env", "AZURE_OPENAI_DEPLOYMENT"))
        self.api_version = str(
            os.environ.get("AZURE_OPENAI_API_VERSION")
            or self.cfg.get("api_version", "2024-10-21")
        )
        self.api_style = str(
            os.environ.get("AZURE_API_STYLE")
            or self.cfg.get("api_style", "auto")
        )  # auto | azure_deployment | foundry_models | openai_v1 | target_uri
        self.default_model = str(
            os.environ.get(self.deployment_env)
            or self.cfg.get("default_model", "azure-deployment")
        )
        self.cost_in_per_1k = self.cfg.get("cost_per_1k_input_usd")
        self.cost_out_per_1k = self.cfg.get("cost_per_1k_output_usd")
        self.metered = bool(self.cfg.get("metered", True))

    def _get_credentials(self) -> tuple[str, str]:
        api_key = (
            os.environ.get(self.api_key_env)
            or os.environ.get("AZURE_API_KEY")
            or os.environ.get("AZURE_AI_FOUNDRY_API_KEY")
        )
        endpoint = (
            os.environ.get(self.endpoint_env)
            or os.environ.get("AZURE_AI_ENDPOINT")
            or str(self.cfg.get("endpoint", ""))
        ).rstrip("/")
        if not api_key:
            raise RuntimeError(
                f"Missing Azure credential: set environment variable {self.api_key_env} "
                "(or AZURE_API_KEY / AZURE_AI_FOUNDRY_API_KEY) in the host secret store."
            )
        if not endpoint:
            raise RuntimeError(
                f"Missing Azure endpoint: set environment variable {self.endpoint_env} "
                "(e.g. https://<resource>.openai.azure.com or https://<resource>.services.ai.azure.com)."
            )
        return api_key, endpoint

    def capabilities(self) -> CapabilitySet:
        c = self.cfg.get("capabilities", {})
        return CapabilitySet(
            structured_output=bool(c.get("structured_output", True)),
            tool_calling=bool(c.get("tool_calling", True)),
            streaming=bool(c.get("streaming", True)),
            parallel_calls=bool(c.get("parallel_calls", True)),
            context_length=int(c.get("context_length", 128000)),
            caching=bool(c.get("caching", True)),
            modalities=tuple(c.get("modalities", ["text", "image"])),
        )

    def estimate_max_cost_usd(self, request: ModelRequest) -> Optional[float]:
        if self.cost_in_per_1k is None or self.cost_out_per_1k is None:
            return None
        est_in = max(1, sum(len(json.dumps(m, ensure_ascii=False)) for m in request.messages) // 3)
        if self.cfg.get("strict_study"):
            est_in = 128 + sum(len(json.dumps(m,ensure_ascii=False).encode("utf-8")) for m in request.messages)
        est_out = max(1, int(request.max_output_tokens))
        return (est_in / 1000.0) * float(self.cost_in_per_1k) + (est_out / 1000.0) * float(self.cost_out_per_1k)

    def _resolve_style(self, endpoint: str) -> str:
        if self.api_style != "auto":
            return self.api_style
        lower = endpoint.lower()
        if "/chat/completions" in lower:
            return "target_uri"
        if lower.endswith("/openai/v1") or "/openai/v1/" in lower:
            return "openai_v1"
        if lower.endswith("/models") or ".services.ai.azure.com" in lower or ".models.ai.azure.com" in lower:
            return "foundry_models"
        return "azure_deployment"

    def _build_url(self, endpoint: str, deployment_or_model: str) -> str:
        ep = endpoint.rstrip("/")
        style = self._resolve_style(ep)
        if style == "target_uri" or "/chat/completions" in ep.lower():
            return ep
        if style == "foundry_models":
            base = ep[:-7] if ep.lower().endswith("/models") else ep
            return f"{base}/models/chat/completions?api-version={self.api_version}"
        if style == "openai_v1":
            base = ep if ep.lower().endswith("/openai/v1") else f"{ep}/openai/v1"
            return f"{base}/chat/completions"
        return f"{ep}/openai/deployments/{deployment_or_model}/chat/completions?api-version={self.api_version}"

    def generate(
        self,
        request: ModelRequest,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> ModelResponse:
        if cancel_check and cancel_check():
            raise RuntimeError("Azure request cancelled before dispatch")
        api_key, endpoint = self._get_credentials()
        deployment = (
            request.model_id
            or os.environ.get(self.deployment_env)
            or self.default_model
        )
        url = self._build_url(endpoint, deployment)
        headers = {
            "Content-Type": "application/json",
            "api-key": api_key,
        }
        style = self._resolve_style(endpoint)
        # Ensure OpenAI-compliant message objects (preserve assistant tool_calls and tool role replies)
        clean_messages: List[Dict[str, Any]] = []
        for m in request.messages:
            msg_obj: Dict[str, Any] = {"role": m.get("role", "user"), "content": m.get("content", "")}
            if m.get("tool_calls"):
                msg_obj["tool_calls"] = m["tool_calls"]
            if m.get("role") == "tool":
                msg_obj["tool_call_id"] = m.get("tool_call_id", "call-0")
                if m.get("name"):
                    msg_obj["name"] = m["name"]
            clean_messages.append(msg_obj)

        is_modern_reasoning = any(
            deployment.lower().startswith(pfx) for pfx in ("gpt-5", "gpt-6", "o1", "o3", "o4")
        )
        payload: Dict[str, Any] = {
            "messages": clean_messages,
        }
        if is_modern_reasoning:
            payload["max_completion_tokens"] = request.max_output_tokens
        else:
            payload["max_tokens"] = request.max_output_tokens
            payload["temperature"] = request.temperature
        if style in {"foundry_models", "openai_v1"} or ("/models/chat/completions" in url.lower()):
            payload["model"] = deployment
        if request.tools:
            payload["tools"] = [{"type": "function", "function": t} for t in request.tools]
        if request.structured_schema:
            payload["response_format"] = {"type": "json_object"}
        if request.reasoning_effort and self.cfg.get("supports_reasoning_effort", False):
            payload["reasoning_effort"] = request.reasoning_effort

        def _post(body_dict: Dict[str, Any]) -> Dict[str, Any]:
            req = urllib.request.Request(
                url=url,
                data=json.dumps(body_dict).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=request.timeout_seconds) as resp:
                return json.loads(resp.read().decode("utf-8"))

        t0 = time.perf_counter()
        try:
            raw = _post(payload)
        except urllib.error.HTTPError as exc:
            err = redact_secrets(exc.read().decode("utf-8", errors="replace"))
            # Handle newer Azure OpenAI models (o-series / gpt-5*) requiring max_completion_tokens or default temperature
            if not self.cfg.get("strict_study") and exc.code == 400 and any(k in err for k in ("max_completion_tokens", "temperature", "reasoning_effort", "response_format")):
                retry_payload = dict(payload)
                if "max_completion_tokens" in err and "max_tokens" in retry_payload:
                    retry_payload["max_completion_tokens"] = retry_payload.pop("max_tokens")
                if "temperature" in err:
                    retry_payload.pop("temperature", None)
                if "reasoning_effort" in err:
                    retry_payload.pop("reasoning_effort", None)
                if "response_format" in err:
                    retry_payload.pop("response_format", None)
                try:
                    raw = _post(retry_payload)
                except urllib.error.HTTPError as exc2:
                    err2 = redact_secrets(exc2.read().decode("utf-8", errors="replace"))
                    raise RuntimeError(f"Azure HTTP {exc2.code}: {err2[:400]}") from exc2
            else:
                raise RuntimeError(f"Azure HTTP {exc.code}: {err[:400]}") from exc
        except Exception as exc:
            raise RuntimeError(f"Azure request failed: {redact_secrets(str(exc))}") from exc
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
        if self.cfg.get("strict_study") and (in_tok <= 0 or "completion_tokens" not in usage_raw):
            raise RuntimeError("Missing Azure usage for study request")
        actual_cost = 0.0
        if self.cost_in_per_1k is not None and self.cost_out_per_1k is not None:
            actual_cost = (in_tok / 1000.0) * float(self.cost_in_per_1k) + (out_tok / 1000.0) * float(self.cost_out_per_1k)

        return ModelResponse(
            model_id=str(raw.get("model") or deployment),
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

    def list_models(self, timeout_seconds: float = 15.0) -> List[str]:
        """Query the Azure OpenAI v1 /models endpoint (or deployments) to discover available model IDs."""
        api_key, endpoint = self._get_credentials()
        ep = endpoint.rstrip("/")
        if ep.lower().endswith("/openai/v1"):
            urls = [f"{ep}/models"]
        else:
            urls = [f"{ep}/openai/v1/models", f"{ep}/openai/deployments?api-version={self.api_version}"]
        last_err: Optional[Exception] = None
        for url in urls:
            req = urllib.request.Request(url=url, headers={"api-key": api_key}, method="GET")
            try:
                with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                    raw = json.loads(resp.read().decode("utf-8"))
                items = raw.get("data", []) if isinstance(raw, dict) else []
                ids = [str(it.get("id") or it.get("model") or "") for it in items if isinstance(it, dict)]
                return sorted([i for i in ids if i])
            except Exception as exc:
                last_err = exc
        raise RuntimeError(f"Azure model discovery failed: {redact_secrets(str(last_err))}")

    def stream(
        self,
        request: ModelRequest,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Iterator[str]:
        resp = self.generate(request, cancel_check=cancel_check)
        if resp.text:
            yield resp.text
