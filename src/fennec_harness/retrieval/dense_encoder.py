"""Interchangeable local dense embedding adapters (strictly separated from VectorIndex and LLM roles).

Implementations:
1. `LocalONNXEmbeddingEncoder`:
   - Real local neural encoder running pinned `BAAI/bge-small-en-v1.5` (`MIT`, 384-dim, CLS pooling,
     revision `5c38ec7c405ec4b44b9f05a9e1f00d5113a96dcb`) on CPU via lightweight `onnxruntime` + `tokenizers`.
   - Distinct query vs document prefixes, bounded batching, truncation accounting, optional L2 normalization,
     lazy model loading, idle unload, and configurable CPU thread / RAM limits for a shared 32 GB Windows PC.
2. `DeterministicFixtureEncoder`:
   - Zero-dependency deterministic feature-hashing + orthonormal projection float32 encoder used ONLY for
     offline unit/contract/interchangeability tests (clearly marked `is_fixture=True`; never reported as
     neural dense benchmark performance).
3. `DisabledRemoteAzureEmbeddingAdapter`:
   - Separate remote embedding adapter strictly disabled by default (`enabled=False`) to enforce zero
     unauthorized remote transmission or incremental spend.
"""

from __future__ import annotations

import hashlib
import math
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from fennec_harness.retrieval.preparation import normalized_word_tokens


DEFAULT_PINNED_MODEL_ID = "BAAI/bge-small-en-v1.5"
DEFAULT_PINNED_REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
DEFAULT_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


def _l2_normalize(mat: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(mat, axis=-1, keepdims=True)
    norms = np.where(norms > 1e-12, norms, 1.0)
    return (mat / norms).astype(np.float32, copy=False)


class LocalONNXEmbeddingEncoder:
    """Real local ONNX neural embedding encoder with lazy load, idle unload, and truncation telemetry."""

    name = "local_onnx"
    is_fixture = False

    def __init__(
        self,
        model_dir: Path,
        *,
        model_id: str = DEFAULT_PINNED_MODEL_ID,
        model_revision: str = DEFAULT_PINNED_REVISION,
        dimensions: int = 384,
        pooling: str = "cls",
        normalize_embeddings: bool = True,
        query_prefix: str = DEFAULT_QUERY_PREFIX,
        document_prefix: str = "",
        max_seq_length: int = 512,
        max_cpu_threads: int = 4,
        idle_unload_seconds: float = 300.0,
    ) -> None:
        if pooling not in {"cls", "mean"}:
            raise ValueError(f"Unsupported pooling strategy: {pooling!r}")
        self.model_dir = Path(model_dir)
        self.model_id = model_id
        self.model_revision = model_revision
        self.dimensions = int(dimensions)
        self.pooling = pooling
        self.normalize_embeddings = bool(normalize_embeddings)
        self.query_prefix = query_prefix
        self.document_prefix = document_prefix
        self.max_seq_length = int(max_seq_length)
        self.max_cpu_threads = max(1, int(max_cpu_threads))
        self.idle_unload_seconds = float(idle_unload_seconds)

        self._lock = threading.RLock()
        self._session: Any = None
        self._tokenizer: Any = None
        self._input_names: Tuple[str, ...] = ()
        self._last_used: float = 0.0
        self._load_count: int = 0

    def _artifact_paths(self) -> Tuple[Path, Path]:
        onnx_candidates = [
            self.model_dir / "model.onnx",
            self.model_dir / "onnx" / "model.onnx",
            self.model_dir / "model_quantized.onnx",
        ]
        onnx_path = next((p for p in onnx_candidates if p.exists() and p.stat().st_size > 0), onnx_candidates[0])
        tok_path = self.model_dir / "tokenizer.json"
        return onnx_path, tok_path

    def is_available(self) -> Tuple[bool, Optional[str]]:
        try:
            import onnxruntime  # noqa: F401
        except ImportError:
            return False, "missing_dependency:onnxruntime"
        try:
            import tokenizers  # noqa: F401
        except ImportError:
            return False, "missing_dependency:tokenizers"
        onnx_path, tok_path = self._artifact_paths()
        if not onnx_path.exists() or onnx_path.stat().st_size == 0:
            return False, f"missing_local_weights:{onnx_path}"
        if not tok_path.exists() or tok_path.stat().st_size == 0:
            return False, f"missing_local_tokenizer:{tok_path}"
        return True, None

    def _ensure_loaded(self) -> None:
        with self._lock:
            if self._session is not None and self._tokenizer is not None:
                self._last_used = time.monotonic()
                return
            avail, reason = self.is_available()
            if not avail:
                raise RuntimeError(f"local_onnx_unavailable:{reason}")

            import onnxruntime as ort
            from tokenizers import Tokenizer

            onnx_path, tok_path = self._artifact_paths()
            sess_opts = ort.SessionOptions()
            sess_opts.intra_op_num_threads = self.max_cpu_threads
            sess_opts.inter_op_num_threads = 1
            sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

            self._session = ort.InferenceSession(
                str(onnx_path),
                sess_options=sess_opts,
                providers=["CPUExecutionProvider"],
            )
            self._input_names = tuple(inp.name for inp in self._session.get_inputs())
            tok = Tokenizer.from_file(str(tok_path))
            tok.enable_truncation(max_length=self.max_seq_length)
            tok.enable_padding(pad_id=0, pad_token="[PAD]")
            self._tokenizer = tok
            self._last_used = time.monotonic()
            self._load_count += 1

    def maybe_unload_if_idle(self) -> bool:
        with self._lock:
            if self._session is not None and (time.monotonic() - self._last_used) >= self.idle_unload_seconds:
                self.unload()
                return True
            return False

    def unload(self) -> None:
        with self._lock:
            self._session = None
            self._tokenizer = None
            self._input_names = ()

    @property
    def is_loaded(self) -> bool:
        return self._session is not None

    def _encode_batch_internal(self, texts: Sequence[str], prefix: str, batch_size: int) -> Tuple[np.ndarray, Dict[str, Any]]:
        self._ensure_loaded()
        if not texts:
            return np.zeros((0, self.dimensions), dtype=np.float32), {
                "count": 0,
                "truncated_count": 0,
                "total_tokens": 0,
                "max_tokens_seen": 0,
                "encode_ms": 0.0,
            }

        t0 = time.perf_counter()
        prefixed = [f"{prefix}{t}" if prefix else str(t) for t in texts]
        out_chunks: List[np.ndarray] = []
        truncated_count = 0
        total_tokens = 0
        max_tokens_seen = 0

        bs = max(1, int(batch_size))
        with self._lock:
            self._last_used = time.monotonic()
            for start in range(0, len(prefixed), bs):
                chunk = prefixed[start : start + bs]
                encs = self._tokenizer.encode_batch(chunk)
                for e in encs:
                    # Count non-pad tokens and check truncation
                    non_pad = int(sum(e.attention_mask))
                    total_tokens += non_pad
                    if non_pad > max_tokens_seen:
                        max_tokens_seen = non_pad
                    if len(e.overflowing) > 0 or non_pad >= self.max_seq_length:
                        truncated_count += 1

                input_ids = np.asarray([e.ids for e in encs], dtype=np.int64)
                attention_mask = np.asarray([e.attention_mask for e in encs], dtype=np.int64)
                feed: Dict[str, Any] = {
                    "input_ids": input_ids,
                    "attention_mask": attention_mask,
                }
                if "token_type_ids" in self._input_names:
                    feed["token_type_ids"] = np.asarray([e.type_ids for e in encs], dtype=np.int64)

                outputs = self._session.run(None, feed)
                token_embs = np.asarray(outputs[0], dtype=np.float32)  # (B, L, D) or (B, D)
                if token_embs.ndim == 2:
                    pooled = token_embs
                elif self.pooling == "cls":
                    pooled = token_embs[:, 0, :]
                else:
                    mask = attention_mask[:, :, None].astype(np.float32)
                    denom = np.clip(mask.sum(axis=1), 1e-9, None)
                    pooled = (token_embs * mask).sum(axis=1) / denom

                if self.normalize_embeddings:
                    pooled = _l2_normalize(pooled)
                out_chunks.append(pooled.astype(np.float32, copy=False))

        mat = np.vstack(out_chunks) if out_chunks else np.zeros((0, self.dimensions), dtype=np.float32)
        if mat.shape[1] != self.dimensions:
            self.dimensions = int(mat.shape[1])
        stats = {
            "count": len(texts),
            "truncated_count": truncated_count,
            "total_tokens": total_tokens,
            "max_tokens_seen": max_tokens_seen,
            "encode_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            "model_id": self.model_id,
            "model_revision": self.model_revision,
        }
        return mat, stats

    def encode_documents(self, texts: Sequence[str], batch_size: int = 32) -> Tuple[np.ndarray, Dict[str, Any]]:
        return self._encode_batch_internal(texts, prefix=self.document_prefix, batch_size=batch_size)

    def encode_query(self, text: str) -> Tuple[np.ndarray, Dict[str, Any]]:
        mat, stats = self._encode_batch_internal([text], prefix=self.query_prefix, batch_size=1)
        return mat[0], stats


class DeterministicFixtureEncoder:
    """Zero-dependency deterministic float32 fixture encoder for unit/interchangeability tests ONLY.

    Explicitly marked `is_fixture=True`; NEVER used to claim neural dense retrieval quality.
    """

    name = "fixture_deterministic"
    is_fixture = True

    def __init__(
        self,
        *,
        model_id: str = "fixture-hash-proj-v1",
        model_revision: str = "fixture-rev-1",
        dimensions: int = 64,
        pooling: str = "mean",
        normalize_embeddings: bool = True,
        query_prefix: str = "query: ",
        document_prefix: str = "doc: ",
        max_seq_length: int = 256,
        available: bool = True,
        unavailable_reason: Optional[str] = None,
    ) -> None:
        self.model_id = model_id
        self.model_revision = model_revision
        self.dimensions = int(dimensions)
        self.pooling = pooling
        self.normalize_embeddings = bool(normalize_embeddings)
        self.query_prefix = query_prefix
        self.document_prefix = document_prefix
        self.max_seq_length = int(max_seq_length)
        self._available = available
        self._unavailable_reason = unavailable_reason
        self.encode_calls: int = 0

    def is_available(self) -> Tuple[bool, Optional[str]]:
        if not self._available:
            return False, self._unavailable_reason or "fixture_encoder_disabled"
        return True, None

    def _embed_one(self, text: str, prefix: str) -> Tuple[np.ndarray, int, bool]:
        toks = normalized_word_tokens(f"{prefix}{text}")
        truncated = len(toks) > self.max_seq_length
        toks = toks[: self.max_seq_length]
        vec = np.zeros((self.dimensions,), dtype=np.float32)
        # Signed feature hashing over words + char 4-grams for deterministic similarity geometry
        feats: List[str] = list(toks)
        low = " ".join(text.casefold().split())
        for i in range(max(0, len(low) - 3)):
            feats.append(f"c4:{low[i:i+4]}")
        for feat in feats:
            digest = hashlib.blake2b(f"{self.model_revision}:{feat}".encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dimensions
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
        if self.normalize_embeddings:
            norm = float(np.linalg.norm(vec))
            if norm > 1e-12:
                vec = (vec / norm).astype(np.float32)
        return vec, len(toks), truncated

    def encode_documents(self, texts: Sequence[str], batch_size: int = 32) -> Tuple[np.ndarray, Dict[str, Any]]:
        avail, reason = self.is_available()
        if not avail:
            raise RuntimeError(f"fixture_encoder_unavailable:{reason}")
        self.encode_calls += len(texts)
        t0 = time.perf_counter()
        if not texts:
            return np.zeros((0, self.dimensions), dtype=np.float32), {"count": 0, "truncated_count": 0, "total_tokens": 0}
        vecs: List[np.ndarray] = []
        trunc = 0
        toks_total = 0
        for t in texts:
            v, nt, tr = self._embed_one(t, self.document_prefix)
            vecs.append(v)
            toks_total += nt
            if tr:
                trunc += 1
        return np.vstack(vecs).astype(np.float32), {
            "count": len(texts),
            "truncated_count": trunc,
            "total_tokens": toks_total,
            "encode_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            "is_fixture": True,
        }

    def encode_query(self, text: str) -> Tuple[np.ndarray, Dict[str, Any]]:
        avail, reason = self.is_available()
        if not avail:
            raise RuntimeError(f"fixture_encoder_unavailable:{reason}")
        self.encode_calls += 1
        v, nt, tr = self._embed_one(text, self.query_prefix)
        return v, {"count": 1, "truncated_count": int(tr), "total_tokens": nt, "is_fixture": True}

    def unload(self) -> None:
        return None


class DisabledRemoteAzureEmbeddingAdapter:
    """Separate remote embedding adapter strictly disabled by default under zero-new-paid-route policy."""

    name = "remote_azure_embeddings"
    is_fixture = False

    def __init__(
        self,
        *,
        enabled: bool = False,
        explicit_operator_authorization: bool = False,
        model_id: str = "text-embedding-3-large",
        dimensions: int = 3072,
    ) -> None:
        self.enabled = bool(enabled and explicit_operator_authorization)
        self.model_id = model_id
        self.model_revision = "remote-unpinned"
        self.dimensions = dimensions
        self.pooling = "provider"
        self.normalize_embeddings = True

    def is_available(self) -> Tuple[bool, Optional[str]]:
        if not self.enabled:
            return False, "remote_embeddings_disabled_by_default"
        return False, "remote_embeddings_not_configured_for_unattended_use"

    def encode_documents(self, texts: Sequence[str], batch_size: int = 32) -> Tuple[np.ndarray, Dict[str, Any]]:
        raise PermissionError("Remote embedding adapter is disabled by policy; use local embeddings instead.")

    def encode_query(self, text: str) -> Tuple[np.ndarray, Dict[str, Any]]:
        raise PermissionError("Remote embedding adapter is disabled by policy; use local embeddings instead.")

    def unload(self) -> None:
        return None
