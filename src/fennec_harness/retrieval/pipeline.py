"""Config-driven ModularRetrievalPipeline with replaceable layers, lazy per-channel builds,
automatic logged fallback, Amdahl stage profiling, and strict legacy parity.
"""

from __future__ import annotations

import copy
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from fennec_harness.retrieval.contracts import (
    ContextSelector,
    EmbeddingEncoder,
    FusedCandidate,
    QueryPreparer,
    RenderedExamples,
    Reranker,
    RetrievalHit,
    RetrievalPipelineResult,
    RetrieverAdapter,
    RouteDecision,
    RouteSelector,
    ScopedCorpusHandle,
    ScopedExampleRenderer,
    ScoreFuser,
    VectorIndex,
)
from fennec_harness.retrieval.fusion import (
    CalibratedWeightedFuser,
    LegacyRawSumFuser,
    LexicalOverlapReranker,
    PassThroughReranker,
    QueryDependentRouteSelector,
    ReciprocalRankFuser,
    StaticRouteSelector,
)
from fennec_harness.retrieval.index_store import IndexIntegrityError, VersionedIndexStore
from fennec_harness.retrieval.lexical import CharNGramAdapter, FirstKAdapter, WordBM25Adapter
from fennec_harness.retrieval.preparation import LegacyQueryPreparer, NormalizedQueryPreparer
from fennec_harness.retrieval.selection import (
    LegacyContextSelector,
    OptimizedContextSelector,
    PromptSafeExampleRenderer,
)


class DenseChannelAdapter:
    """Bridges an independent `EmbeddingEncoder` + `VectorIndex` into the `RetrieverAdapter` protocol."""

    name = "dense_vector"
    channel = "dense_vector"

    def __init__(
        self,
        encoder: EmbeddingEncoder,
        vector_index: VectorIndex,
        preprocessing_version: str = "norm_v2",
        batch_size: int = 32,
        max_ram_mb: int = 2048,
    ) -> None:
        self.encoder = encoder
        self.vector_index = vector_index
        self.preprocessing_version = preprocessing_version
        self.batch_size = batch_size
        self.max_ram_mb = max_ram_mb
        self._manifest: Dict[str, Any] = {}
        self._version: str = "unbuilt"

    def build(self, corpus: ScopedCorpusHandle, cfg: Mapping[str, Any]) -> Dict[str, Any]:
        avail, reason = self.encoder.is_available()
        if not avail:
            raise RuntimeError(f"dense_encoder_unavailable:{reason}")
        self._manifest = self.vector_index.build_or_update(
            corpus=corpus,
            encoder=self.encoder,
            preprocessing_version=self.preprocessing_version,
            batch_size=self.batch_size,
        )
        self._version = str(self._manifest.get("generation_id", "dense_v1"))
        return self._manifest

    def search(self, query: Any, top_n: int, cfg: Mapping[str, Any]) -> List[RetrievalHit]:
        avail, reason = self.encoder.is_available()
        if not avail:
            raise RuntimeError(f"dense_encoder_unavailable:{reason}")
        q_vec, _ = self.encoder.encode_query(query.search_text)
        return self.vector_index.search_vector(q_vec, top_n=top_n)

    def index_version(self) -> str:
        return self._version

    def memory_bytes(self) -> int:
        return self.vector_index.memory_bytes()


# Built-in versioned retrieval profile registry
RETRIEVAL_PROFILES: Dict[str, Dict[str, Any]] = {
    "legacy_bm25_char4": {
        "profile_version": "1.0.0",
        "legacy_exact": True,
        "enabled_channels": ["word_bm25", "char_ngram"],
        "query_preparer": "legacy_query_preparer",
        "route_selector": "static_route_selector",
        "fuser": "legacy_raw_sum",
        "reranker": "passthrough",
        "selector": "legacy_selector",
        "renderer": "prompt_safe_example_renderer",
        "defaults": {
            "retrieval_mode": "bm25_hybrid_char",
            "top_k": 4,
            "candidate_depth": 1000,  # legacy scores all training docs before top_k
            "fusion_weight_word": 1.0,
            "fusion_weight_char": 0.35,
            "char_ngram_weight": 0.35,
            "min_score_threshold": 0.0,
            "class_balanced_quota": 0,
            "contrastive_ordering": False,
            "strip_boilerplate": False,
            "per_example_max_chars": 280,
            "_legacy_exact_rendering": True,
        },
    },
    "lexical_word_only": {
        "profile_version": "1.1.0",
        "legacy_exact": False,
        "enabled_channels": ["word_bm25"],
        "query_preparer": "normalized_query_preparer",
        "route_selector": "static_route_selector",
        "fuser": "calibrated_minmax",
        "reranker": "passthrough",
        "selector": "optimized_selector",
        "renderer": "prompt_safe_example_renderer",
        "defaults": {
            "tokenizer_name": "unicode_word_norm",
            "indexed_fields": "genuine_multifield_bm25f",
            "bm25_k1": 0.9,
            "bm25_b": 0.50,
            "bm25f_primary_weight": 1.6,
            "bm25f_secondary_weight": 1.0,
            "top_k": 4,
            "candidate_depth": 24,
            "fusion_weight_word": 1.0,
            "dedup_jaccard_cutoff": 1.0,
            "mmr_lambda": 1.0,
            "max_example_tokens": 512,
            "per_example_max_chars": 280,
        },
    },
    "lexical_char_only": {
        "profile_version": "1.1.0",
        "legacy_exact": False,
        "enabled_channels": ["char_ngram"],
        "query_preparer": "normalized_query_preparer",
        "route_selector": "static_route_selector",
        "fuser": "calibrated_minmax",
        "reranker": "passthrough",
        "selector": "optimized_selector",
        "renderer": "prompt_safe_example_renderer",
        "defaults": {
            "char_ngram_sizes": [5],
            "char_tf_cap": 4,
            "char_max_df_ratio": 0.85,
            "bm25_k1": 1.2,
            "bm25_b": 0.65,
            "top_k": 4,
            "candidate_depth": 24,
            "fusion_weight_char": 1.0,
            "dedup_jaccard_cutoff": 1.0,
            "mmr_lambda": 1.0,
            "max_example_tokens": 512,
            "per_example_max_chars": 280,
        },
    },
    "lexical_optimized": {
        # Frozen Phase 1 lexical champion (validated on evolve_tune + untouched evolve_confirm)
        "profile_version": "1.1.0-phase1-frozen",
        "legacy_exact": False,
        "enabled_channels": ["char_ngram"],
        "query_preparer": "normalized_query_preparer",
        "route_selector": "static_route_selector",
        "fuser": "calibrated_minmax",
        "reranker": "passthrough",
        "selector": "optimized_selector",
        "renderer": "prompt_safe_example_renderer",
        "defaults": {
            "char_ngram_sizes": [5],
            "char_tf_cap": 4,
            "char_max_df_ratio": 0.85,
            "bm25_k1": 1.2,
            "bm25_b": 0.65,
            "fusion_weight_char": 1.0,
            "top_k": 4,
            "candidate_depth": 24,
            "dedup_jaccard_cutoff": 1.0,
            "mmr_lambda": 1.0,
            "class_balanced_quota": 0,
            "contrastive_ordering": False,
            "max_example_tokens": 512,
            "per_example_max_chars": 280,
            "strip_boilerplate": False,
        },
    },
    "dense_only": {
        "profile_version": "1.0.0",
        "legacy_exact": False,
        "enabled_channels": ["dense_vector"],
        "query_preparer": "normalized_query_preparer",
        "route_selector": "static_route_selector",
        "fuser": "calibrated_minmax",
        "reranker": "passthrough",
        "selector": "optimized_selector",
        "renderer": "prompt_safe_example_renderer",
        "defaults": {
            "fusion_weight_dense": 1.0,
            "top_k": 4,
            "candidate_depth": 24,
            "dedup_jaccard_cutoff": 0.85,
            "mmr_lambda": 0.85,
            "class_balanced_quota": 2,
            "contrastive_ordering": True,
            "max_example_tokens": 512,
            "per_example_max_chars": 280,
            "strip_boilerplate": True,
        },
    },
    "hybrid_word_dense": {
        "profile_version": "1.1.0-phase2",
        "legacy_exact": False,
        "enabled_channels": ["word_bm25", "dense_vector"],
        "query_preparer": "normalized_query_preparer",
        "route_selector": "static_route_selector",
        "fuser": "calibrated_minmax",
        "reranker": "passthrough",
        "selector": "optimized_selector",
        "renderer": "prompt_safe_example_renderer",
        "defaults": {
            "tokenizer_name": "unicode_word_norm",
            "indexed_fields": "genuine_multifield_bm25f",
            "bm25_k1": 0.9,
            "bm25_b": 0.50,
            "bm25f_primary_weight": 1.6,
            "bm25f_secondary_weight": 1.0,
            "fusion_algorithm": "calibrated_minmax",
            "fusion_weight_word": 0.45,
            "fusion_weight_dense": 1.0,
            "query_dependent_routing": False,
            "top_k": 4,
            "candidate_depth": 24,
            "dedup_jaccard_cutoff": 1.0,
            "mmr_lambda": 1.0,
            "class_balanced_quota": 0,
            "contrastive_ordering": False,
            "max_example_tokens": 512,
            "per_example_max_chars": 280,
            "strip_boilerplate": False,
        },
    },
    "hybrid_char_dense": {
        "profile_version": "1.1.0-phase2",
        "legacy_exact": False,
        "enabled_channels": ["char_ngram", "dense_vector"],
        "query_preparer": "normalized_query_preparer",
        "route_selector": "static_route_selector",
        "fuser": "calibrated_minmax",
        "reranker": "passthrough",
        "selector": "optimized_selector",
        "renderer": "prompt_safe_example_renderer",
        "defaults": {
            "char_ngram_sizes": [5],
            "char_tf_cap": 4,
            "char_max_df_ratio": 0.85,
            "bm25_k1": 1.2,
            "bm25_b": 0.65,
            "fusion_algorithm": "calibrated_minmax",
            "fusion_weight_char": 0.45,
            "fusion_weight_dense": 1.0,
            "query_dependent_routing": False,
            "top_k": 4,
            "candidate_depth": 24,
            "dedup_jaccard_cutoff": 1.0,
            "mmr_lambda": 1.0,
            "class_balanced_quota": 0,
            "contrastive_ordering": False,
            "max_example_tokens": 512,
            "per_example_max_chars": 280,
            "strip_boilerplate": False,
        },
    },
    "hybrid_all": {
        "profile_version": "1.1.0-phase2",
        "legacy_exact": False,
        "enabled_channels": ["word_bm25", "char_ngram", "dense_vector"],
        "query_preparer": "normalized_query_preparer",
        "route_selector": "static_route_selector",
        "fuser": "calibrated_minmax",
        "reranker": "passthrough",
        "selector": "optimized_selector",
        "renderer": "prompt_safe_example_renderer",
        "defaults": {
            "tokenizer_name": "unicode_word_norm",
            "indexed_fields": "genuine_multifield_bm25f",
            "bm25_k1": 0.9,
            "bm25_b": 0.50,
            "bm25f_primary_weight": 1.6,
            "bm25f_secondary_weight": 1.0,
            "char_ngram_sizes": [5],
            "char_tf_cap": 4,
            "char_max_df_ratio": 0.85,
            "fusion_algorithm": "calibrated_minmax",
            "fusion_weight_word": 0.35,
            "fusion_weight_char": 0.45,
            "fusion_weight_dense": 1.0,
            "query_dependent_routing": False,
            "top_k": 4,
            "candidate_depth": 24,
            "dedup_jaccard_cutoff": 0.85,
            "mmr_lambda": 0.90,
            "class_balanced_quota": 2,
            "contrastive_ordering": True,
            "max_example_tokens": 512,
            "per_example_max_chars": 280,
            "strip_boilerplate": False,
        },
    },
}


# Approved pluggable component factories (interchangeable via config or constructor injection)
QUERY_PREPARER_REGISTRY: Dict[str, Callable[[], QueryPreparer]] = {
    "legacy_query_preparer": LegacyQueryPreparer,
    "normalized_query_preparer": NormalizedQueryPreparer,
}

ROUTE_SELECTOR_REGISTRY: Dict[str, Callable[[], RouteSelector]] = {
    "static_route_selector": StaticRouteSelector,
    "query_dependent_route_selector": QueryDependentRouteSelector,
}

FUSER_REGISTRY: Dict[str, Callable[[Optional[Mapping[str, int]]], ScoreFuser]] = {
    "legacy_raw_sum": lambda doc_order=None: LegacyRawSumFuser(doc_order),
    "rrf": lambda _=None: ReciprocalRankFuser(),
    "calibrated_minmax": lambda _=None: CalibratedWeightedFuser("minmax"),
    "calibrated_zscore": lambda _=None: CalibratedWeightedFuser("zscore"),
}

RERANKER_REGISTRY: Dict[str, Callable[[], Reranker]] = {
    "passthrough": PassThroughReranker,
    "lexical_overlap_reranker": LexicalOverlapReranker,
}

SELECTOR_REGISTRY: Dict[str, Callable[[], ContextSelector]] = {
    "legacy_selector": LegacyContextSelector,
    "optimized_selector": OptimizedContextSelector,
}

RENDERER_REGISTRY: Dict[str, Callable[[], ScopedExampleRenderer]] = {
    "prompt_safe_example_renderer": PromptSafeExampleRenderer,
}


def _current_process_ram_mb() -> float:
    """Measure current process Working Set RSS in MB on Windows/POSIX with zero mandatory dependencies."""
    try:
        import ctypes
        from ctypes import wintypes

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        k32_mem = getattr(kernel32, "K32GetProcessMemoryInfo", None)
        if k32_mem is None:
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            k32_mem = psapi.GetProcessMemoryInfo
        k32_mem.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
        k32_mem.restype = wintypes.BOOL

        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        handle = kernel32.GetCurrentProcess()
        if k32_mem(handle, ctypes.byref(counters), counters.cb):
            return counters.WorkingSetSize / (1024.0 * 1024.0)
    except Exception:
        pass
    try:
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return usage / 1024.0
    except Exception:
        return 0.0


class ModularRetrievalPipeline:
    """Replaceable, scoped retrieval pipeline for Track A's TextClsHarness.

    - Enforces per-dataset `train_memory`-only `ScopedCorpusHandle` BEFORE retrieval.
    - Builds ONLY enabled channels lazily (never builds unused n-gram or dense indexes).
    - Allows independent swapping of encoder, vector_index_factory, fuser, reranker, selector,
      query_preparer, and route_selector without touching solver, optimizer, or budget layers.
    - Falls back automatically to `fallback_profile` on missing weights, timeout, damaged index,
      or RAM pressure, logging the reason and marking `result.degraded = True`.
    """

    def __init__(
        self,
        train_examples: Sequence[Dict[str, Any]],
        *,
        profile_name: str = "legacy_bm25_char4",
        profile_overrides: Optional[Mapping[str, Any]] = None,
        fallback_profile_name: str = "legacy_bm25_char4",
        index_store: Optional[VersionedIndexStore] = None,
        encoder: Optional[EmbeddingEncoder] = None,
        vector_index_factory: Optional[Callable[[ScopedCorpusHandle], VectorIndex]] = None,
        query_preparer: Optional[QueryPreparer] = None,
        route_selector: Optional[RouteSelector] = None,
        fuser: Optional[ScoreFuser] = None,
        reranker: Optional[Reranker] = None,
        selector: Optional[ContextSelector] = None,
        renderer: Optional[ScopedExampleRenderer] = None,
        resource_limits: Optional[Mapping[str, Any]] = None,
        low_memory_mode: bool = False,
    ) -> None:
        if profile_name not in RETRIEVAL_PROFILES:
            raise ValueError(f"Unknown retrieval profile: {profile_name!r}")
        if fallback_profile_name not in RETRIEVAL_PROFILES:
            raise ValueError(f"Unknown fallback retrieval profile: {fallback_profile_name!r}")

        self.profile_name = profile_name
        self.profile_spec = copy.deepcopy(RETRIEVAL_PROFILES[profile_name])
        if profile_overrides:
            for k, v in profile_overrides.items():
                if k == "defaults" and isinstance(v, Mapping):
                    self.profile_spec["defaults"].update(v)
                else:
                    self.profile_spec[k] = copy.deepcopy(v)

        self.fallback_profile_name = fallback_profile_name
        self.index_store = index_store
        self.encoder = encoder
        self.vector_index_factory = vector_index_factory
        self.low_memory_mode = low_memory_mode
        self.resource_limits = {
            "max_process_ram_mb": 2048,
            "embed_batch_size": 32,
            "max_query_timeout_seconds": 5.0,
            "enable_concurrent_channels": False,
            **dict(resource_limits or {}),
        }

        # Partition training examples into strictly isolated per-dataset ScopedCorpusHandles BEFORE retrieval
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for ex in train_examples:
            if "problem_id" in ex or "diagnosis" in ex or "attempts" in ex:
                raise PermissionError("Isolation violation: SIM record cannot be passed to solver retriever.")
            if ex.get("split") != "train_memory":
                raise PermissionError(
                    f"Isolation violation: non-train_memory example {ex.get('example_id')!r} passed to retriever."
                )
            grouped.setdefault(str(ex["dataset"]), []).append(ex)

        self._corpora: Dict[str, ScopedCorpusHandle] = {
            ds: ScopedCorpusHandle(ds, recs, allowed_split="train_memory") for ds, recs in grouped.items()
        }
        self._doc_order_by_ds: Dict[str, Dict[str, int]] = {
            ds: {r.stable_id: i for i, r in enumerate(corpus.records())}
            for ds, corpus in self._corpora.items()
        }

        # Instantiate replaceable components (injected instances win over profile defaults)
        self.query_preparer: QueryPreparer = query_preparer or QUERY_PREPARER_REGISTRY[self.profile_spec["query_preparer"]]()
        self.route_selector: RouteSelector = route_selector or ROUTE_SELECTOR_REGISTRY[self.profile_spec["route_selector"]]()
        self._custom_fuser: Optional[ScoreFuser] = fuser
        self.reranker: Reranker = reranker or RERANKER_REGISTRY[self.profile_spec["reranker"]]()
        self.selector: ContextSelector = selector or SELECTOR_REGISTRY[self.profile_spec["selector"]]()
        self.renderer: ScopedExampleRenderer = renderer or RENDERER_REGISTRY[self.profile_spec["renderer"]]()

        # Lazy per-dataset channel adapters: dataset -> channel -> adapter
        self._adapters: Dict[str, Dict[str, RetrieverAdapter]] = {}
        self._build_reports: Dict[str, Dict[str, Dict[str, Any]]] = {}
        self._fallback_pipeline: Optional[ModularRetrievalPipeline] = None
        self.fallback_events: List[Dict[str, Any]] = []
        self._raw_train_examples = list(train_examples)

    def datasets(self) -> List[str]:
        return sorted(self._corpora.keys())

    def get_corpus(self, dataset: str) -> Optional[ScopedCorpusHandle]:
        return self._corpora.get(dataset)

    def _effective_cfg(self, harness_cfg: Mapping[str, Any]) -> Dict[str, Any]:
        merged = copy.deepcopy(self.profile_spec.get("defaults", {}))
        for k, v in harness_cfg.items():
            if v is not None:
                merged[k] = v
        # Keep legacy char_ngram_weight synchronized ONLY for legacy_exact profiles or explicit positive weights
        # so SEED_NO_MEMORY's default char_ngram_weight=0.0 never zeroes out modular char_ngram profiles.
        if "char_ngram_weight" in harness_cfg and "fusion_weight_char" not in harness_cfg:
            if self.profile_spec.get("legacy_exact") or float(harness_cfg["char_ngram_weight"]) > 0.0:
                merged["fusion_weight_char"] = float(harness_cfg["char_ngram_weight"])
        return merged

    def _resolve_fuser(self, dataset: str, eff_cfg: Mapping[str, Any]) -> ScoreFuser:
        if self._custom_fuser is not None:
            return self._custom_fuser
        fname = str(eff_cfg.get("fusion_algorithm", self.profile_spec["fuser"]))
        if fname not in FUSER_REGISTRY:
            raise ValueError(f"Unknown fusion algorithm: {fname!r}")
        return FUSER_REGISTRY[fname](self._doc_order_by_ds.get(dataset))

    def _ensure_channel(self, dataset: str, channel: str, eff_cfg: Mapping[str, Any]) -> RetrieverAdapter:
        ds_map = self._adapters.setdefault(dataset, {})
        if channel in ds_map:
            return ds_map[channel]

        corpus = self._corpora[dataset]
        legacy_exact = bool(self.profile_spec.get("legacy_exact", False))
        adapter: RetrieverAdapter
        if channel == "first_k":
            adapter = FirstKAdapter()
        elif channel == "word_bm25":
            adapter = WordBM25Adapter(legacy_mode=legacy_exact)
        elif channel == "char_ngram":
            adapter = CharNGramAdapter(legacy_mode=legacy_exact)
        elif channel == "dense_vector":
            if self.low_memory_mode:
                raise MemoryError("low_memory_mode_enabled:dense_channel_disabled")
            ram_mb = _current_process_ram_mb()
            if ram_mb > float(self.resource_limits.get("max_process_ram_mb", 2048)):
                raise MemoryError(f"ram_pressure:{ram_mb:.1f}MB>{self.resource_limits['max_process_ram_mb']}MB")
            if self.encoder is None or self.vector_index_factory is None:
                raise RuntimeError("dense_adapter_not_configured")
            v_index = self.vector_index_factory(corpus)
            adapter = DenseChannelAdapter(
                encoder=self.encoder,
                vector_index=v_index,
                preprocessing_version=self.query_preparer.version,
                batch_size=int(self.resource_limits.get("embed_batch_size", 32)),
                max_ram_mb=int(self.resource_limits.get("max_process_ram_mb", 2048)),
            )
        else:
            raise ValueError(f"Unsupported retrieval channel: {channel!r}")

        rep = adapter.build(corpus, eff_cfg)
        ds_map[channel] = adapter
        self._build_reports.setdefault(dataset, {})[channel] = rep
        return adapter

    def build_indexes(self, dataset: Optional[str] = None, harness_cfg: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        """Explicitly build ONLY enabled channels for one or all datasets and return timing/RAM telemetry."""
        eff_cfg = self._effective_cfg(harness_cfg or {})
        enabled = list(self.profile_spec.get("enabled_channels", []))
        target_datasets = [dataset] if dataset else self.datasets()
        reports: Dict[str, Any] = {}
        total_bytes = 0
        t0 = time.perf_counter()
        for ds in target_datasets:
            if ds not in self._corpora:
                continue
            reports[ds] = {}
            for ch in enabled:
                adapter = self._ensure_channel(ds, ch, eff_cfg)
                reports[ds][ch] = self._build_reports[ds][ch]
                total_bytes += adapter.memory_bytes()
        return {
            "profile_name": self.profile_name,
            "enabled_channels": enabled,
            "total_build_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            "total_memory_bytes": total_bytes,
            "process_ram_mb": round(_current_process_ram_mb(), 2),
            "datasets": reports,
        }

    def _get_fallback_pipeline(self) -> "ModularRetrievalPipeline":
        if self._fallback_pipeline is None:
            self._fallback_pipeline = ModularRetrievalPipeline(
                self._raw_train_examples,
                profile_name=self.fallback_profile_name,
                fallback_profile_name="legacy_bm25_char4",
                resource_limits=self.resource_limits,
                low_memory_mode=True,
            )
        return self._fallback_pipeline

    def _run_channels(
        self,
        dataset: str,
        channels: Sequence[str],
        prepared: Any,
        depth: int,
        eff_cfg: Mapping[str, Any],
    ) -> Tuple[Dict[str, List[RetrievalHit]], Dict[str, str]]:
        timeout_s = float(self.resource_limits.get("max_query_timeout_seconds", 5.0))
        concurrent = bool(self.resource_limits.get("enable_concurrent_channels", False)) and len(channels) > 1
        hits_by_channel: Dict[str, List[RetrievalHit]] = {}
        versions: Dict[str, str] = {}

        if not concurrent:
            for ch in channels:
                t_start = time.perf_counter()
                adapter = self._ensure_channel(dataset, ch, eff_cfg)
                hits = adapter.search(prepared, top_n=depth, cfg=eff_cfg)
                if (time.perf_counter() - t_start) > timeout_s:
                    raise TimeoutError(f"channel_timeout:{ch}>{timeout_s}s")
                hits_by_channel[ch] = hits
                versions[ch] = adapter.index_version()
            return hits_by_channel, versions

        # Concurrent multi-channel query execution (bounded worker count)
        adapters = {ch: self._ensure_channel(dataset, ch, eff_cfg) for ch in channels}
        with ThreadPoolExecutor(max_workers=min(3, len(channels))) as pool:
            futs = {pool.submit(adapters[ch].search, prepared, depth, eff_cfg): ch for ch in channels}
            for fut, ch in futs.items():
                try:
                    hits_by_channel[ch] = fut.result(timeout=timeout_s)
                    versions[ch] = adapters[ch].index_version()
                except FuturesTimeoutError as exc:
                    raise TimeoutError(f"channel_timeout:{ch}>{timeout_s}s") from exc
        return hits_by_channel, versions

    def retrieve_with_result(
        self,
        example: Mapping[str, Any],
        harness_cfg: Mapping[str, Any],
    ) -> RetrievalPipelineResult:
        """Execute full modular retrieval returning prompt-safe rendered output + isolated diagnostics."""
        timings: Dict[str, float] = {}
        eff_cfg = self._effective_cfg(harness_cfg)
        dataset = str(example["dataset"])
        raw_text = str(example["text"])

        # Handle explicit mode == "none" or top_k <= 0 cleanly
        mode = str(harness_cfg.get("retrieval_mode", eff_cfg.get("retrieval_mode", "modular")))
        top_k = int(eff_cfg.get("top_k", 0))
        corpus = self._corpora.get(dataset)
        if mode == "none" or top_k <= 0 or corpus is None or len(corpus) == 0:
            empty_route = RouteDecision((), {}, 0, 0, True, {"mode": "none_or_empty"})
            empty_render = RenderedExamples((), (), "", 0, 0, True)
            return RetrievalPipelineResult(
                rendered=empty_render,
                fused_candidates=[],
                route=empty_route,
                profile_name=self.profile_name,
            )

        # Preserve exact `first_k` / `bm25_word` mode behavior under legacy_exact profile
        enabled_channels = list(self.profile_spec.get("enabled_channels", ["word_bm25"]))
        if self.profile_spec.get("legacy_exact"):
            if mode == "first_k":
                enabled_channels = ["first_k"]
            elif mode == "bm25_word":
                enabled_channels = ["word_bm25"]
            elif mode == "bm25_hybrid_char":
                enabled_channels = ["word_bm25", "char_ngram"]

        try:
            # 1. Query preparation (raw preserved; derived search view cleaned)
            t0 = time.perf_counter()
            prepared = self.query_preparer.prepare(raw_text, dataset, eff_cfg)
            timings["prep_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)

            # 2. Optional corpus vocabulary statistics for query-dependent routing (word channel if enabled)
            c_stats: Optional[Dict[str, Any]] = None
            if "word_bm25" in enabled_channels and eff_cfg.get("query_dependent_routing", False):
                w_ad = self._ensure_channel(dataset, "word_bm25", eff_cfg)
                if isinstance(w_ad, WordBM25Adapter):
                    c_stats = w_ad.corpus_stats(prepared.word_tokens)

            # 3. Route selection (per-query read-only)
            t0 = time.perf_counter()
            route = self.route_selector.select_route(prepared, enabled_channels, eff_cfg, corpus_stats=c_stats)
            timings["route_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)

            if route.abstain_suggested or not route.selected_channels:
                empty_render = RenderedExamples((), (), "", 0, 0, True)
                return RetrievalPipelineResult(
                    rendered=empty_render,
                    fused_candidates=[],
                    route=route,
                    profile_name=self.profile_name,
                    stage_timings_ms=timings,
                )

            # 4. Channel search (candidate depth)
            t0 = time.perf_counter()
            depth = len(corpus) if self.profile_spec.get("legacy_exact") else min(len(corpus), route.effective_candidate_depth)
            hits_by_channel, index_versions = self._run_channels(
                dataset, route.selected_channels, prepared, depth, eff_cfg
            )
            timings["channels_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)

            # 5. Score fusion
            t0 = time.perf_counter()
            fuser = self._resolve_fuser(dataset, eff_cfg)
            fused = fuser.fuse(hits_by_channel, route.channel_weights, eff_cfg)
            timings["fusion_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)

            # 6. Optional reranking
            t0 = time.perf_counter()
            reranked = self.reranker.rerank(prepared, fused, corpus, eff_cfg)
            timings["rerank_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)

            # 7. Context selection (adaptive K, abstention, dedup, MMR, class balance, contrastive)
            t0 = time.perf_counter()
            selected, abstained = self.selector.select(prepared, reranked, corpus, eff_cfg)
            timings["select_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)

            # 8. Prompt-safe scoped rendering (strictly zero diagnostic metadata!)
            t0 = time.perf_counter()
            rendered = self.renderer.render(selected, corpus, eff_cfg, abstained=abstained)
            timings["render_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)

            return RetrievalPipelineResult(
                rendered=rendered,
                fused_candidates=reranked[: min(len(reranked), max(10, top_k * 3))],
                route=route,
                profile_name=self.profile_name,
                degraded=False,
                fallback_reason=None,
                fallback_profile=None,
                stage_timings_ms=timings,
                index_versions=index_versions,
            )
        except (RuntimeError, MemoryError, TimeoutError, IndexIntegrityError, OSError) as exc:
            # Automatic logged fallback to validated lexical profile; STRICTLY mark degraded=True!
            if self.profile_name == self.fallback_profile_name:
                raise
            reason = f"{type(exc).__name__}:{exc}"
            self.fallback_events.append(
                {
                    "dataset": dataset,
                    "example_id": example.get("example_id"),
                    "requested_profile": self.profile_name,
                    "fallback_profile": self.fallback_profile_name,
                    "reason": reason,
                }
            )
            fb_res = self._get_fallback_pipeline().retrieve_with_result(example, harness_cfg)
            fb_res.degraded = True
            fb_res.fallback_reason = reason
            fb_res.fallback_profile = self.fallback_profile_name
            fb_res.profile_name = self.profile_name
            return fb_res

    def retrieve(self, example: Mapping[str, Any], harness_cfg: Mapping[str, Any]) -> List[Dict[str, Any]]:
        """Backward-compatible drop-in method returning clean authorized train_memory records."""
        res = self.retrieve_with_result(example, harness_cfg)
        corpus = self._corpora.get(str(example["dataset"]))
        if corpus is None:
            return []
        out: List[Dict[str, Any]] = []
        for sid in res.rendered.selected_ids:
            rec = corpus.get_record(sid)
            if rec is not None:
                out.append(
                    {
                        "example_id": rec.stable_id,
                        "dataset": rec.dataset,
                        "split": rec.split,
                        "text": rec.text,
                        "label": rec.label,
                    }
                )
        return out

    def memory_summary(self) -> Dict[str, Any]:
        by_ds: Dict[str, Dict[str, int]] = {}
        total = 0
        for ds, ch_map in self._adapters.items():
            by_ds[ds] = {}
            for ch, ad in ch_map.items():
                b = ad.memory_bytes()
                by_ds[ds][ch] = b
                total += b
        return {
            "profile_name": self.profile_name,
            "total_index_bytes": total,
            "process_ram_mb": round(_current_process_ram_mb(), 2),
            "by_dataset": by_ds,
        }

    def unload_heavy_resources(self) -> None:
        if self.encoder is not None:
            self.encoder.unload()
