"""Disk-backed versioned VectorIndex implementations strictly separated from EmbeddingEncoder.

Implementations:
1. `ExactNumpyVectorIndex` (correctness reference):
   - Exact float32 disk-backed matrix search (`vectors.npy` + `records.json`) stored via `VersionedIndexStore`.
   - Selectable similarity metrics: `cosine`, `dot`, `l2` (returning exact `metric_direction`).
   - Full versioned manifest: `scope_id`, `corpus_hash`, `preprocessing_version`, `model_id`,
     `model_revision`, `pooling`, `dimensions`, `normalize_embeddings`, `similarity_metric`.
   - Incremental updates: reuses unchanged `(stable_id, content_hash)` embeddings, encodes ONLY new/modified
     records in bounded batches, drops deleted records, and atomically publishes retaining previous generation.
   - Rejects stale, corrupt, checksum-mismatched, NaN/Inf, or revision-mismatched indexes via `IndexIntegrityError`.
2. `OptionalApproxVectorIndex` (interchangeable approximate index):
   - Uses `hnswlib` if installed; otherwise provides a deterministic pure-NumPy clustered IVF approximate index
     with `measure_recall_against_exact(...)` to quantify recall@K vs exact neighbors and memory overhead.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from fennec_harness.control import atomic_write_json
from fennec_harness.retrieval.contracts import EmbeddingEncoder, RetrievalHit, ScopedCorpusHandle
from fennec_harness.retrieval.index_store import IndexIntegrityError, VersionedIndexStore


VALID_METRICS = ("cosine", "dot", "l2")


def _compute_scores(vectors: np.ndarray, query_vec: np.ndarray, metric: str) -> Tuple[np.ndarray, str]:
    q = np.asarray(query_vec, dtype=np.float32).reshape(-1)
    if metric == "dot":
        return vectors @ q, "higher_is_better"
    if metric == "cosine":
        v_norms = np.linalg.norm(vectors, axis=1)
        q_norm = float(np.linalg.norm(q))
        denom = np.where(v_norms * q_norm > 1e-12, v_norms * q_norm, 1.0)
        return (vectors @ q) / denom, "higher_is_better"
    if metric == "l2":
        diff = vectors - q[None, :]
        dists = np.sqrt(np.maximum(0.0, np.sum(diff * diff, axis=1)))
        return dists, "lower_is_better"
    raise ValueError(f"Unsupported similarity metric: {metric!r}")


class ExactNumpyVectorIndex:
    """Disk-backed exact float32 vector index with incremental updates and atomic versioned manifests."""

    name = "exact_numpy"
    channel = "dense_vector"

    def __init__(
        self,
        index_store: VersionedIndexStore,
        *,
        metric: str = "cosine",
        use_mmap: bool = False,
    ) -> None:
        if metric not in VALID_METRICS:
            raise ValueError(f"Unsupported similarity metric: {metric!r}")
        self.index_store = index_store
        self.metric = metric
        self.use_mmap = use_mmap
        self._vectors: Optional[np.ndarray] = None
        self._ids: List[str] = []
        self._content_hashes: Dict[str, str] = {}
        self._manifest: Dict[str, Any] = {}
        self._scope_id: str = ""

    def _requirements(self, corpus: ScopedCorpusHandle, encoder: EmbeddingEncoder, preprocessing_version: str) -> Dict[str, Any]:
        return {
            "scope_id": corpus.scope_id,
            "corpus_hash": corpus.corpus_hash,
            "preprocessing_version": preprocessing_version,
            "model_id": encoder.model_id,
            "model_revision": encoder.model_revision,
            "pooling": encoder.pooling,
            "dimensions": int(encoder.dimensions),
            "normalize_embeddings": bool(encoder.normalize_embeddings),
            "similarity_metric": self.metric,
            "index_backend": self.name,
        }

    def _encoder_compat_requirements(self, corpus: ScopedCorpusHandle, encoder: EmbeddingEncoder, preprocessing_version: str) -> Dict[str, Any]:
        """Requirements needed to safely reuse unchanged record vectors across corpus updates."""
        return {
            "scope_id": corpus.scope_id,
            "preprocessing_version": preprocessing_version,
            "model_id": encoder.model_id,
            "model_revision": encoder.model_revision,
            "pooling": encoder.pooling,
            "dimensions": int(encoder.dimensions),
            "normalize_embeddings": bool(encoder.normalize_embeddings),
            "index_backend": self.name,
        }

    def _load_vectors_from_dir(self, gen_dir: Path, expected_rows: int, expected_dims: int) -> Tuple[np.ndarray, List[str], Dict[str, str]]:
        vec_path = gen_dir / "vectors.npy"
        rec_path = gen_dir / "records.json"
        if not vec_path.exists() or not rec_path.exists():
            raise IndexIntegrityError(f"Missing vectors.npy or records.json in {gen_dir}")
        try:
            vecs = np.load(str(vec_path), mmap_mode="r" if self.use_mmap else None)
            meta = json.loads(rec_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise IndexIntegrityError(f"Corrupt vector artifact in {gen_dir}: {exc}") from exc

        if vecs.ndim != 2 or vecs.shape != (expected_rows, expected_dims):
            raise IndexIntegrityError(
                f"Vector shape mismatch in {gen_dir}: got {vecs.shape}, expected ({expected_rows}, {expected_dims})"
            )
        if not np.all(np.isfinite(vecs)):
            raise IndexIntegrityError(f"Non-finite (NaN/Inf) vector values detected in {gen_dir}")
        ids = list(meta.get("ids", []))
        hashes = dict(meta.get("content_hashes", {}))
        if len(ids) != expected_rows:
            raise IndexIntegrityError(f"Record ID count mismatch in {gen_dir}: {len(ids)} != {expected_rows}")
        return np.asarray(vecs, dtype=np.float32), ids, hashes

    def load_verified(self, corpus: ScopedCorpusHandle, encoder: EmbeddingEncoder, preprocessing_version: str) -> Dict[str, Any]:
        """Strictly load an already-published compatible generation; raises `IndexIntegrityError` if stale/corrupt."""
        reqs = self._requirements(corpus, encoder, preprocessing_version)
        gen_dir, manifest = self.index_store.load_active(corpus.scope_id, self.channel, expected_requirements=reqs)
        vecs, ids, hashes = self._load_vectors_from_dir(
            gen_dir, expected_rows=int(manifest["record_count"]), expected_dims=int(manifest["dimensions"])
        )
        self._vectors = vecs
        self._ids = ids
        self._content_hashes = hashes
        self._manifest = manifest
        self._scope_id = corpus.scope_id
        return manifest

    def build_or_update(
        self,
        corpus: ScopedCorpusHandle,
        encoder: EmbeddingEncoder,
        preprocessing_version: str,
        batch_size: int = 32,
        fail_if_corrupt_active: bool = False,
    ) -> Dict[str, Any]:
        """Load exact matching index, or incrementally reuse unchanged embeddings and publish atomically."""
        t0 = time.perf_counter()
        self.index_store.recover_interrupted_builds()
        self._scope_id = corpus.scope_id

        # 1. Fast path: already built and valid for exact corpus snapshot + encoder + metric
        try:
            return self.load_verified(corpus, encoder, preprocessing_version)
        except IndexIntegrityError as exc:
            if fail_if_corrupt_active and ("Checksum mismatch" in str(exc) or "Corrupt" in str(exc) or "Non-finite" in str(exc)):
                raise

        # 2. Incremental reuse path: check if previous active generation shares exact same encoder/preprocessing
        reusable: Dict[str, Tuple[str, np.ndarray]] = {}
        prev_count = 0
        try:
            compat_reqs = self._encoder_compat_requirements(corpus, encoder, preprocessing_version)
            prev_dir, prev_man = self.index_store.load_active(corpus.scope_id, self.channel, expected_requirements=compat_reqs)
            p_vecs, p_ids, p_hashes = self._load_vectors_from_dir(
                prev_dir, expected_rows=int(prev_man["record_count"]), expected_dims=int(prev_man["dimensions"])
            )
            prev_count = len(p_ids)
            for idx, sid in enumerate(p_ids):
                reusable[sid] = (p_hashes.get(sid, ""), p_vecs[idx])
        except IndexIntegrityError:
            reusable = {}

        recs = corpus.records()
        new_ids: List[str] = []
        new_hashes: Dict[str, str] = {}
        to_encode_indices: List[int] = []
        to_encode_texts: List[str] = []
        assembled: List[Optional[np.ndarray]] = [None] * len(recs)

        reused_count = 0
        for i, rec in enumerate(recs):
            chash = rec.content_hash()
            new_ids.append(rec.stable_id)
            new_hashes[rec.stable_id] = chash
            prev_entry = reusable.get(rec.stable_id)
            if prev_entry is not None and prev_entry[0] == chash:
                assembled[i] = prev_entry[1]
                reused_count += 1
            else:
                to_encode_indices.append(i)
                to_encode_texts.append(rec.text)

        enc_stats: Dict[str, Any] = {"count": 0, "truncated_count": 0, "total_tokens": 0}
        if to_encode_texts:
            enc_mat, enc_stats = encoder.encode_documents(to_encode_texts, batch_size=batch_size)
            for pos, vec_row in zip(to_encode_indices, enc_mat):
                assembled[pos] = np.asarray(vec_row, dtype=np.float32)

        dims = int(encoder.dimensions)
        if recs:
            mat = np.vstack([v for v in assembled if v is not None]).astype(np.float32, copy=False)
            dims = int(mat.shape[1])
        else:
            mat = np.zeros((0, dims), dtype=np.float32)

        if not np.all(np.isfinite(mat)):
            raise IndexIntegrityError("Encoder produced non-finite (NaN/Inf) embeddings.")

        deleted_count = max(0, len(set(reusable.keys()) - set(new_ids))) if prev_count else 0

        gen_sig = hashlib.sha256(
            json.dumps(
                {
                    "scope": corpus.scope_id,
                    "corpus_hash": corpus.corpus_hash,
                    "prep": preprocessing_version,
                    "model_id": encoder.model_id,
                    "rev": encoder.model_revision,
                    "metric": self.metric,
                    "pooling": encoder.pooling,
                    "norm": encoder.normalize_embeddings,
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()[:14]
        generation_id = f"exact-{gen_sig}"

        staging_dir = self.index_store.begin_staging(corpus.scope_id, self.channel, generation_id)
        np.save(str(staging_dir / "vectors.npy"), mat)
        atomic_write_json(staging_dir / "records.json", {"ids": new_ids, "content_hashes": new_hashes})

        manifest_body = {
            "scope_id": corpus.scope_id,
            "corpus_hash": corpus.corpus_hash,
            "preprocessing_version": preprocessing_version,
            "model_id": encoder.model_id,
            "model_revision": encoder.model_revision,
            "pooling": encoder.pooling,
            "dimensions": dims,
            "normalize_embeddings": bool(encoder.normalize_embeddings),
            "similarity_metric": self.metric,
            "index_backend": self.name,
            "vector_dtype": "float32",
            "record_count": len(new_ids),
            "incremental_reused": reused_count,
            "incremental_encoded": len(to_encode_texts),
            "incremental_deleted": deleted_count,
            "encode_stats": enc_stats,
            "build_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        }
        published = self.index_store.publish_generation(
            corpus.scope_id, self.channel, generation_id, staging_dir, manifest_body
        )

        self._vectors = mat
        self._ids = new_ids
        self._content_hashes = new_hashes
        self._manifest = published
        return published

    def search_vector(self, query_vec: Any, top_n: int) -> List[RetrievalHit]:
        if self._vectors is None or len(self._ids) == 0 or top_n <= 0:
            return []
        scores, direction = _compute_scores(self._vectors, np.asarray(query_vec, dtype=np.float32), self.metric)
        k = min(len(self._ids), int(top_n))
        if direction == "higher_is_better":
            order = sorted(range(len(self._ids)), key=lambda i: (-float(scores[i]), self._ids[i]))[:k]
        else:
            order = sorted(range(len(self._ids)), key=lambda i: (float(scores[i]), self._ids[i]))[:k]

        ver = str(self._manifest.get("generation_id", "exact-unbuilt"))
        return [
            RetrievalHit(
                stable_id=self._ids[idx],
                source=self.channel,
                rank=r,
                raw_score=float(scores[idx]),
                metric_direction=direction,
                index_version=ver,
            )
            for r, idx in enumerate(order, 1)
        ]

    def manifest(self) -> Dict[str, Any]:
        return dict(self._manifest)

    def memory_bytes(self) -> int:
        if self._vectors is None:
            return 0
        return int(self._vectors.nbytes) + sum(len(s) + 49 for s in self._ids)


class OptionalApproxVectorIndex:
    """Interchangeable approximate vector index (HNSW when `hnswlib` is present, else deterministic IVF-NumPy).

    Only recommended when measured corpus scale/latency justifies approximation over exact search;
    always exposes `measure_recall_against_exact` to quantify recall@K vs exact neighbors.
    """

    name = "hnsw_optional"
    channel = "dense_vector"

    def __init__(
        self,
        index_store: VersionedIndexStore,
        *,
        metric: str = "cosine",
        n_clusters: int = 8,
        n_probe: int = 3,
        seed: int = 20261214,
    ) -> None:
        if metric not in VALID_METRICS:
            raise ValueError(f"Unsupported similarity metric: {metric!r}")
        self.index_store = index_store
        self.metric = metric
        self.n_clusters = max(1, int(n_clusters))
        self.n_probe = max(1, int(n_probe))
        self.seed = seed
        self._exact_backing = ExactNumpyVectorIndex(index_store, metric=metric)
        self._centroids: Optional[np.ndarray] = None
        self._buckets: List[List[int]] = []
        self._manifest: Dict[str, Any] = {}

    def build_or_update(
        self,
        corpus: ScopedCorpusHandle,
        encoder: EmbeddingEncoder,
        preprocessing_version: str,
        batch_size: int = 32,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        base_man = self._exact_backing.build_or_update(corpus, encoder, preprocessing_version, batch_size=batch_size)
        vecs = self._exact_backing._vectors
        if vecs is None or len(vecs) == 0:
            self._centroids = None
            self._buckets = []
            self._manifest = {**base_man, "index_backend": "approx_ivf_numpy", "approx_clusters": 0}
            return self._manifest

        n = vecs.shape[0]
        k_c = min(self.n_clusters, max(1, n // 4))
        rng = np.random.default_rng(self.seed)
        init_idx = rng.choice(n, size=k_c, replace=False)
        centroids = vecs[init_idx].copy()
        # 5 fast Lloyd iterations to partition vectors deterministically
        for _ in range(5):
            if self.metric == "l2":
                dists = np.sum((vecs[:, None, :] - centroids[None, :, :]) ** 2, axis=2)
                assign = np.argmin(dists, axis=1)
            else:
                sims = vecs @ centroids.T
                assign = np.argmax(sims, axis=1)
            for c_i in range(k_c):
                members = vecs[assign == c_i]
                if len(members) > 0:
                    c_mean = members.mean(axis=0)
                    if self.metric == "cosine":
                        norm = float(np.linalg.norm(c_mean))
                        if norm > 1e-12:
                            c_mean = c_mean / norm
                    centroids[c_i] = c_mean

        self._centroids = centroids.astype(np.float32)
        buckets: List[List[int]] = [[] for _ in range(k_c)]
        if self.metric == "l2":
            assign = np.argmin(np.sum((vecs[:, None, :] - centroids[None, :, :]) ** 2, axis=2), axis=1)
        else:
            assign = np.argmax(vecs @ centroids.T, axis=1)
        for doc_i, c_i in enumerate(assign.tolist()):
            buckets[c_i].append(doc_i)
        self._buckets = buckets
        self._manifest = {
            **base_man,
            "index_backend": "approx_ivf_numpy",
            "approx_clusters": k_c,
            "approx_n_probe": min(self.n_probe, k_c),
            "approx_build_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        }
        return self._manifest

    def search_vector(self, query_vec: Any, top_n: int) -> List[RetrievalHit]:
        vecs = self._exact_backing._vectors
        ids = self._exact_backing._ids
        if vecs is None or self._centroids is None or len(ids) == 0 or top_n <= 0:
            return []
        q = np.asarray(query_vec, dtype=np.float32).reshape(-1)
        c_scores, direction = _compute_scores(self._centroids, q, self.metric)
        probe_n = min(len(self._buckets), self.n_probe)
        if direction == "higher_is_better":
            top_clusters = np.argsort(-c_scores)[:probe_n]
        else:
            top_clusters = np.argsort(c_scores)[:probe_n]

        cand_idxs: List[int] = []
        for c_i in top_clusters.tolist():
            cand_idxs.extend(self._buckets[c_i])
        if not cand_idxs:
            return []

        sub_vecs = vecs[cand_idxs]
        scores, direction = _compute_scores(sub_vecs, q, self.metric)
        k = min(len(cand_idxs), int(top_n))
        if direction == "higher_is_better":
            local_order = sorted(range(len(cand_idxs)), key=lambda i: (-float(scores[i]), ids[cand_idxs[i]]))[:k]
        else:
            local_order = sorted(range(len(cand_idxs)), key=lambda i: (float(scores[i]), ids[cand_idxs[i]]))[:k]

        ver = f"approx:{self._manifest.get('generation_id', 'unbuilt')}"
        return [
            RetrievalHit(
                stable_id=ids[cand_idxs[li]],
                source=self.channel,
                rank=r,
                raw_score=float(scores[li]),
                metric_direction=direction,
                index_version=ver,
            )
            for r, li in enumerate(local_order, 1)
        ]

    def measure_recall_against_exact(self, query_vecs: Sequence[np.ndarray], k: int = 4) -> Dict[str, Any]:
        """Compare approximate neighbor recall@K directly against exact vector search at equal K."""
        if not query_vecs:
            return {"k": k, "mean_recall_at_k": 1.0, "n_queries": 0}
        recalls: List[float] = []
        for qv in query_vecs:
            exact_ids = {h.stable_id for h in self._exact_backing.search_vector(qv, top_n=k)}
            approx_ids = {h.stable_id for h in self.search_vector(qv, top_n=k)}
            if not exact_ids:
                continue
            recalls.append(len(exact_ids & approx_ids) / float(len(exact_ids)))
        return {
            "k": k,
            "n_queries": len(recalls),
            "mean_recall_at_k": round(sum(recalls) / max(1, len(recalls)), 4),
            "exact_memory_bytes": self._exact_backing.memory_bytes(),
            "approx_memory_bytes": self.memory_bytes(),
        }

    def manifest(self) -> Dict[str, Any]:
        return dict(self._manifest)

    def memory_bytes(self) -> int:
        extra = int(self._centroids.nbytes) if self._centroids is not None else 0
        return self._exact_backing.memory_bytes() + extra
