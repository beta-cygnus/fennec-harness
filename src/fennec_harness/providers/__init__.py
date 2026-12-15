"""Provider registry (kept outside core harness logic for portability)."""

from __future__ import annotations

from typing import Any, Callable, Dict

from fennec_harness.protocols import ModelProvider
from fennec_harness.providers.azure_openai import AzureOpenAIProvider
from fennec_harness.providers.gemini import GeminiProvider
from fennec_harness.providers.offline_replay import OfflineReplayProvider
from fennec_harness.providers.openai_compat import OpenAICompatProvider

ProviderFactory = Callable[[Dict[str, Any]], ModelProvider]

_REGISTRY: Dict[str, ProviderFactory] = {
    "offline_replay": lambda cfg: OfflineReplayProvider(cfg),
    "gemini": lambda cfg: GeminiProvider(cfg),
    "azure_openai": lambda cfg: AzureOpenAIProvider(cfg),
    "openai_compat": lambda cfg: OpenAICompatProvider(cfg),
}


def register_provider(name: str, factory: ProviderFactory) -> None:
    _REGISTRY[name] = factory


def build_provider(name: str, providers_cfg: Dict[str, Any]) -> ModelProvider:
    if name not in _REGISTRY:
        raise ValueError(f"Unknown provider {name!r}. Registered: {sorted(_REGISTRY.keys())}")
    cfg = providers_cfg.get(name, {})
    return _REGISTRY[name](cfg)


def list_providers() -> list[str]:
    return sorted(_REGISTRY.keys())
