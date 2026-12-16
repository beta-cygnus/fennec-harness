"""Modular, replaceable retrieval architecture for Fennec Harness Track A."""

from fennec_harness.retrieval.contracts import (
    FusedCandidate,
    PreparedQuery,
    RenderedExamples,
    RetrievalHit,
    RetrievalPipelineResult,
    RouteDecision,
    ScopedCorpusHandle,
    ScopedRecord,
)
from fennec_harness.retrieval.dense_encoder import (
    DEFAULT_PINNED_MODEL_ID,
    DEFAULT_PINNED_REVISION,
    DeterministicFixtureEncoder,
    DisabledRemoteAzureEmbeddingAdapter,
    LocalONNXEmbeddingEncoder,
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
from fennec_harness.retrieval.mutation_registry import (
    DEFAULT_MUTATION_REGISTRY,
    MutationRegistry,
    MutationSpec,
    VALID_PHASES,
    VALID_SCOPES,
)
from fennec_harness.retrieval.pipeline import (
    DenseChannelAdapter,
    ModularRetrievalPipeline,
    RETRIEVAL_PROFILES,
)
from fennec_harness.retrieval.preparation import LegacyQueryPreparer, NormalizedQueryPreparer
from fennec_harness.retrieval.selection import (
    LegacyContextSelector,
    OptimizedContextSelector,
    PromptSafeExampleRenderer,
)
from fennec_harness.retrieval.vector_index import ExactNumpyVectorIndex, OptionalApproxVectorIndex

__all__ = [
    "CalibratedWeightedFuser",
    "CharNGramAdapter",
    "DEFAULT_MUTATION_REGISTRY",
    "DEFAULT_PINNED_MODEL_ID",
    "DEFAULT_PINNED_REVISION",
    "DenseChannelAdapter",
    "DeterministicFixtureEncoder",
    "DisabledRemoteAzureEmbeddingAdapter",
    "ExactNumpyVectorIndex",
    "FirstKAdapter",
    "FusedCandidate",
    "IndexIntegrityError",
    "LegacyContextSelector",
    "LegacyQueryPreparer",
    "LegacyRawSumFuser",
    "LexicalOverlapReranker",
    "LocalONNXEmbeddingEncoder",
    "ModularRetrievalPipeline",
    "MutationRegistry",
    "MutationSpec",
    "NormalizedQueryPreparer",
    "OptionalApproxVectorIndex",
    "OptimizedContextSelector",
    "PassThroughReranker",
    "PreparedQuery",
    "PromptSafeExampleRenderer",
    "QueryDependentRouteSelector",
    "RETRIEVAL_PROFILES",
    "ReciprocalRankFuser",
    "RenderedExamples",
    "RetrievalHit",
    "RetrievalPipelineResult",
    "RouteDecision",
    "ScopedCorpusHandle",
    "ScopedRecord",
    "StaticRouteSelector",
    "VALID_PHASES",
    "VALID_SCOPES",
    "VersionedIndexStore",
    "WordBM25Adapter",
]
