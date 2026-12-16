"""Typed in-process interfaces and immutable data contracts for Fennec's modular retrieval pipeline.

Enforces strict boundaries:
- Scope is enforced BEFORE retrieval via `ScopedCorpusHandle` (train_memory only, single dataset).
- Retrievers return ONLY `(stable_id, source, rank, raw_score, metric_direction, index_version)` —
  no raw text, labels, or diagnostic metadata leak into solver prompts.
- `EmbeddingEncoder` is strictly separated from `VectorIndex`.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Protocol, Sequence, Tuple


FORBIDDEN_SPLITS = frozenset({"evolve", "held_out", "validation_sealed", "confirm", "sim"})


@dataclass(frozen=True)
class ScopedRecord:
    """One authorized training exemplar visible within a dataset-scoped corpus handle."""

    stable_id: str
    dataset: str
    split: str
    text: str
    label: str
    fields: Mapping[str, str] = field(default_factory=dict)

    def content_hash(self) -> str:
        payload = json.dumps(
            {"id": self.stable_id, "dataset": self.dataset, "text": self.text, "label": self.label},
            sort_keys=True,
            ensure_ascii=False,
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:24]


class ScopedCorpusHandle:
    """Dataset- and split-scoped read-only corpus handle enforced BEFORE any retrieval adapter runs.

    Guarantees a retriever adapter can never search across datasets, read evolve/held_out splits,
    or touch optimizer SIM records.
    """

    def __init__(self, dataset: str, records: Sequence[Dict[str, Any]], allowed_split: str = "train_memory") -> None:
        if allowed_split != "train_memory":
            raise PermissionError(f"Scope violation: only 'train_memory' may be indexed for Track A, got {allowed_split!r}.")
        self._dataset = str(dataset)
        self._allowed_split = allowed_split
        self._records: List[ScopedRecord] = []
        self._by_id: Dict[str, ScopedRecord] = {}
        for raw in records:
            if not isinstance(raw, Mapping):
                raise ValueError("ScopedCorpusHandle expects mapping records.")
            # Explicitly block SIM-shaped records from ever entering solver corpus handles
            if "problem_id" in raw or "diagnosis" in raw or "attempts" in raw:
                raise PermissionError("Isolation violation: SIM record cannot enter solver ScopedCorpusHandle.")
            split = str(raw.get("split", ""))
            if split != allowed_split or split.lower() in FORBIDDEN_SPLITS:
                raise PermissionError(
                    f"Isolation violation: non-train_memory record {raw.get('example_id')!r} (split={split!r}) blocked."
                )
            ds = str(raw.get("dataset", ""))
            if ds != self._dataset:
                raise PermissionError(
                    f"Scope violation: record {raw.get('example_id')!r} belongs to dataset {ds!r}, not {self._dataset!r}."
                )
            sid = str(raw["example_id"])
            if sid in self._by_id:
                continue
            rec = ScopedRecord(
                stable_id=sid,
                dataset=ds,
                split=split,
                text=str(raw["text"]),
                label=str(raw["label"]),
            )
            self._records.append(rec)
            self._by_id[sid] = rec

        # Stable snapshot hash across record IDs and content
        h = hashlib.sha256()
        h.update(f"{self._dataset}|{self._allowed_split}|{len(self._records)}|".encode("utf-8"))
        for r in self._records:
            h.update(f"{r.stable_id}:{r.content_hash()}\n".encode("utf-8"))
        self._corpus_hash = h.hexdigest()[:24]

    @property
    def dataset(self) -> str:
        return self._dataset

    @property
    def scope_id(self) -> str:
        return f"{self._dataset}:{self._allowed_split}"

    @property
    def corpus_hash(self) -> str:
        return self._corpus_hash

    def __len__(self) -> int:
        return len(self._records)

    def records(self) -> Tuple[ScopedRecord, ...]:
        return tuple(self._records)

    def get_record(self, stable_id: str) -> Optional[ScopedRecord]:
        return self._by_id.get(stable_id)

    def contains(self, stable_id: str) -> bool:
        return stable_id in self._by_id


@dataclass(frozen=True)
class PreparedQuery:
    """Preserves raw unlabeled input alongside a derived, safe search view."""

    dataset: str
    raw_text: str
    search_text: str
    fields: Mapping[str, str]
    word_tokens: Tuple[str, ...]
    char_len: int
    is_short_query: bool          # True when stripped length < 4 chars
    has_non_ascii: bool
    has_identifiers_or_numbers: bool
    preprocessing_version: str = "prep_v2"


@dataclass(frozen=True)
class RetrievalHit:
    """Minimal contract returned by every RetrieverAdapter. Never includes raw text/labels for prompts."""

    stable_id: str
    source: str                   # e.g., "word_bm25" | "char_ngram" | "dense_vector" | "first_k"
    rank: int                     # 1-based rank within this channel
    raw_score: float
    metric_direction: str         # "higher_is_better" | "lower_is_better"
    index_version: str


@dataclass(frozen=True)
class RouteDecision:
    """Per-query read-only routing decision produced solely from unlabeled query + enabled channels."""

    selected_channels: Tuple[str, ...]
    channel_weights: Mapping[str, float]
    effective_candidate_depth: int
    effective_top_k: int
    abstain_suggested: bool
    signals: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class FusedCandidate:
    """Unified deduplicated candidate after score fusion (and optional reranking)."""

    stable_id: str
    fused_score: float
    rank: int
    channel_scores: Mapping[str, float]
    channel_ranks: Mapping[str, int]
    index_versions: Mapping[str, str]


@dataclass(frozen=True)
class RenderedExamples:
    """Prompt-safe rendered examples block plus token/char accounting."""

    selected_ids: Tuple[str, ...]
    selected_labels: Tuple[str, ...]
    prompt_block: str
    estimated_tokens: int
    truncated_count: int
    abstained: bool


@dataclass
class RetrievalPipelineResult:
    """Full retrieval execution output separating prompt-safe text from internal diagnostics."""

    rendered: RenderedExamples
    fused_candidates: List[FusedCandidate]
    route: RouteDecision
    profile_name: str
    degraded: bool = False
    fallback_reason: Optional[str] = None
    fallback_profile: Optional[str] = None
    stage_timings_ms: Dict[str, float] = field(default_factory=dict)
    index_versions: Dict[str, str] = field(default_factory=dict)


# --- Replaceable Layer Protocols ---


class QueryPreparer(Protocol):
    name: str
    version: str

    def prepare(self, raw_text: str, dataset: str, cfg: Mapping[str, Any]) -> PreparedQuery: ...


class RouteSelector(Protocol):
    name: str

    def select_route(
        self,
        query: PreparedQuery,
        enabled_channels: Sequence[str],
        cfg: Mapping[str, Any],
        corpus_stats: Optional[Mapping[str, Any]] = None,
    ) -> RouteDecision: ...


class RetrieverAdapter(Protocol):
    name: str
    channel: str

    def build(self, corpus: ScopedCorpusHandle, cfg: Mapping[str, Any]) -> Dict[str, Any]: ...

    def search(
        self,
        query: PreparedQuery,
        top_n: int,
        cfg: Mapping[str, Any],
    ) -> List[RetrievalHit]: ...

    def index_version(self) -> str: ...

    def memory_bytes(self) -> int: ...


class EmbeddingEncoder(Protocol):
    name: str
    model_id: str
    model_revision: str
    dimensions: int
    pooling: str
    normalize_embeddings: bool

    def is_available(self) -> Tuple[bool, Optional[str]]: ...

    def encode_documents(self, texts: Sequence[str], batch_size: int = 32) -> Tuple[Any, Dict[str, Any]]: ...

    def encode_query(self, text: str) -> Tuple[Any, Dict[str, Any]]: ...

    def unload(self) -> None: ...


class VectorIndex(Protocol):
    name: str
    metric: str

    def build_or_update(
        self,
        corpus: ScopedCorpusHandle,
        encoder: EmbeddingEncoder,
        preprocessing_version: str,
        batch_size: int = 32,
    ) -> Dict[str, Any]: ...

    def search_vector(self, query_vec: Any, top_n: int) -> List[RetrievalHit]: ...

    def manifest(self) -> Dict[str, Any]: ...

    def memory_bytes(self) -> int: ...


class ScoreFuser(Protocol):
    name: str

    def fuse(
        self,
        hits_by_channel: Mapping[str, Sequence[RetrievalHit]],
        weights: Mapping[str, float],
        cfg: Mapping[str, Any],
    ) -> List[FusedCandidate]: ...


class Reranker(Protocol):
    name: str

    def rerank(
        self,
        query: PreparedQuery,
        candidates: Sequence[FusedCandidate],
        corpus: ScopedCorpusHandle,
        cfg: Mapping[str, Any],
    ) -> List[FusedCandidate]: ...


class ContextSelector(Protocol):
    name: str

    def select(
        self,
        query: PreparedQuery,
        candidates: Sequence[FusedCandidate],
        corpus: ScopedCorpusHandle,
        cfg: Mapping[str, Any],
    ) -> Tuple[List[FusedCandidate], bool]: ...


class ScopedExampleRenderer(Protocol):
    name: str

    def render(
        self,
        selected: Sequence[FusedCandidate],
        corpus: ScopedCorpusHandle,
        cfg: Mapping[str, Any],
        abstained: bool = False,
    ) -> RenderedExamples: ...
