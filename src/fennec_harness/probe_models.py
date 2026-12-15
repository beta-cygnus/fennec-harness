"""Minimal low-cost live endpoint probe for Azure OpenAI / Foundry / Anthropic-on-Azure models."""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from fennec_harness.control import redact_secrets
from fennec_harness.env_loader import load_dotenv_file


def probe_model(root: Path, model_id: str) -> dict:
    load_dotenv_file(root / ".env")
    api_key = os.environ.get("AZURE_OPENAI_API_KEY") or os.environ.get("AZURE_API_KEY") or ""
    endpoint = (os.environ.get("AZURE_OPENAI_ENDPOINT") or "").rstrip("/")
    if not api_key or not endpoint:
        return {"model": model_id, "ok": False, "error": "missing_azure_credentials"}

    base_host = endpoint.split("/openai/")[0].rstrip("/")
    is_claude = model_id.lower().startswith("claude")

    candidates = []
    if is_claude:
        # Try OpenAI-v1 proxy first, then Azure Anthropic Messages route
        candidates.append((
            "openai_v1",
            f"{endpoint}/chat/completions" if endpoint.endswith("/openai/v1") else f"{base_host}/openai/v1/chat/completions",
            {"Content-Type": "application/json", "api-key": api_key},
            {"model": model_id, "messages": [{"role": "user", "content": "Reply with OK"}], "max_tokens": 16},
        ))
        candidates.append((
            "azure_anthropic_messages",
            f"{base_host}/anthropic/v1/messages",
            {"Content-Type": "application/json", "x-api-key": api_key, "anthropic-version": "2023-06-01"},
            {"model": model_id, "messages": [{"role": "user", "content": "Reply with OK"}], "max_tokens": 16},
        ))
    else:
        candidates.append((
            "openai_v1_max_completion_tokens",
            f"{endpoint}/chat/completions" if endpoint.endswith("/openai/v1") else f"{base_host}/openai/v1/chat/completions",
            {"Content-Type": "application/json", "api-key": api_key},
            {"model": model_id, "messages": [{"role": "user", "content": "Reply with OK"}], "max_completion_tokens": 32},
        ))

    errors = []
    for style, url, headers, payload in candidates:
        t0 = time.perf_counter()
        req = urllib.request.Request(url=url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=25.0) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
            elapsed = round(time.perf_counter() - t0, 3)
            return {
                "model": model_id,
                "ok": True,
                "route": style,
                "url_path": "/" + "/".join(url.split("/")[3:]),
                "returned_model": raw.get("model"),
                "usage": raw.get("usage"),
                "latency_s": elapsed,
            }
        except urllib.error.HTTPError as exc:
            body = redact_secrets(exc.read().decode("utf-8", errors="replace"))
            errors.append({"route": style, "http": exc.code, "body": body[:280]})
        except Exception as exc:
            errors.append({"route": style, "error": redact_secrets(str(exc))})
    return {"model": model_id, "ok": False, "attempts": errors}


if __name__ == "__main__":
    root = Path(sys.argv[1])
    models = sys.argv[2:]
    print(json.dumps([probe_model(root, m) for m in models], indent=2, ensure_ascii=False))
