"""Transient, optimizer-only views over SIM. No solver corpus, vector store or disk cache."""

from collections import Counter
from copy import deepcopy
from math import log1p
from pathlib import Path

import numpy as np

from .retrieval.dense_encoder import LocalONNXEmbeddingEncoder
from .retrieval.preparation import normalized_word_tokens

STRATEGIES = ("full", "bm25", "dense", "hybrid", "rerank", "hierarchical")


def local_encoder():
    return LocalONNXEmbeddingEncoder(
        Path(__file__).resolve().parents[2] / "models" / "bge-small-en-v1.5",
        max_cpu_threads=2,
    )


def _document(record):
    # No file paths, hashes, labels or IDs in the embedding input. Include recent rationale first.
    return " ".join([
        record["diagnosis"], *record.get("aliases", []),
        *(a.get("rationale", "") for a in reversed(record.get("attempts", []))),
    ])


def _bm25(docs, query):
    """Direct BM25 over this snapshot only. Avoid mixing records into a solver-visible index."""
    terms = set(normalized_word_tokens(query))
    bags = [Counter(normalized_word_tokens(text)) for text in docs]
    df = Counter(t for bag in bags for t in bag)
    avg = sum(bag.total() for bag in bags) / len(bags) or 1
    scores = []
    for bag in bags:
        norm = 1.5 * (.25 + .75 * bag.total() / avg)
        scores.append(sum(
            log1p((len(bags) - df[t] + .5) / (df[t] + .5)) * bag[t] * 2.5 / (bag[t] + norm)
            for t in sorted(terms.intersection(bag))
        ))
    return scores


def _dense(docs, query, encoder):
    vectors, _ = encoder.encode_documents(docs, batch_size=8)
    q, _ = encoder.encode_query(query)
    q = q.reshape(-1)
    if not np.isfinite(vectors).all() or not np.isfinite(q).all():
        raise ValueError("Non-finite SIM embeddings")
    return (vectors @ q) / np.maximum(np.linalg.norm(vectors, axis=1) * np.linalg.norm(q), 1e-12)


def _scope(record, model, domain):
    # Prefer a single attempt matching both properties over two unrelated partial matches.
    return max((
        2 * int(bool(domain) and a.get("domain") == domain)
        + int(bool(model) and a.get("policy_version") == model)
        for a in record.get("attempts", [])
    ), default=0)


def select_view(records, query, strategy, k, model, domain, encoder=None):
    """Return complete histories for selected problems. Full ignores k and preserves order.

    Hybrid uses reciprocal rank fusion. Rerank adds a small provenance bonus to the
    hybrid shortlist. Hierarchical interleaves same-domain and cross-domain evidence
    from that shortlist. None of these heuristics edits or truncates stored attempts.
    """
    if strategy not in STRATEGIES:
        raise ValueError(f"Unknown SIM strategy {strategy!r}")
    records = list(records)
    if strategy == "full":
        return deepcopy(records)
    if not records or k <= 0 or not query.strip():
        return []
    docs = [_document(r) for r in records]
    indices = range(len(docs))

    def rank(scores):
        return sorted(indices, key=lambda i: (-scores[i], records[i].get("problem_id", ""), i))

    if strategy != "dense":
        lexical = _bm25(docs, query)
        matches = [i for i in rank(lexical) if lexical[i] > 0]
        if strategy == "bm25":
            return [deepcopy(records[i]) for i in matches[:k]]
    dense_scores = _dense(docs, query, encoder if encoder is not None else local_encoder())
    semantic = rank(dense_scores)
    if strategy == "dense":
        return [deepcopy(records[i]) for i in semantic[:k]]

    scores = [0.0] * len(records)
    for channel, raw in ((matches, lexical), (semantic, dense_scores)):
        # Equal raw scores share rank. Stable ID tie breaks must not become relevance signals.
        previous = None
        for n, i in enumerate(channel, 1):
            if raw[i] != previous:
                position = n
                previous = raw[i]
            scores[i] += 1 / (10 + position)
    shortlist = rank(scores)[:4 * k]
    if strategy == "rerank":
        shortlist.sort(key=lambda i: -(scores[i] * (1 + .05 * _scope(records[i], model, domain))))
    elif strategy == "hierarchical":
        buckets = [[], [], [], []]
        for i in shortlist:
            buckets[_scope(records[i], model, domain)].append(i)
        shortlist = [bucket[n] for n in range(k) for bucket in reversed(buckets) if n < len(bucket)]
    return [deepcopy(records[i]) for i in shortlist[:k]]
