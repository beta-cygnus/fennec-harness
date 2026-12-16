"""Lexical retriever adapters:
- `FirstKAdapter` (FewShotAll baseline)
- `WordBM25Adapter` (exact legacy BM25 parity + tunable BM25 / genuine multi-field BM25F with compact postings)
- `CharNGramAdapter` (exact legacy char-4 parity + configurable 3/4/5/mixed n-grams, TF caps, max-DF pruning,
  explicit <4-char handling, compact postings, and memory telemetry)
"""

from __future__ import annotations

import array
import hashlib
import json
import math
import re
import sys
import time
from collections import Counter
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from fennec_harness.retrieval.contracts import PreparedQuery, RetrievalHit, ScopedCorpusHandle
from fennec_harness.retrieval.preparation import (
    extract_genuine_fields,
    legacy_word_tokens,
    normalized_word_tokens,
)


def _legacy_char4(text: str) -> List[str]:
    s = re.sub(r"\s+", " ", text.lower()).strip()
    if len(s) < 4:
        return [s] if s else []
    return [s[i : i + 4] for i in range(0, min(len(s) - 4 + 1, 220))]


def extract_char_ngrams(
    text: str,
    ngram_sizes: Sequence[int] = (4,),
    max_chars: int = 800,
    tf_cap: int = 0,
) -> Counter[str]:
    """Extract character n-grams across one or more n values with explicit <4-char handling and TF caps."""
    s = re.sub(r"\s+", " ", (text or "").casefold()).strip()
    if not s:
        return Counter()
    s = s[:max_chars]
    counts: Counter[str] = Counter()

    # Explicit <4-character query/document handling: emit bounded short-token signature
    if len(s) < min(ngram_sizes):
        counts[f"__SHORT_{s}"] = 1
        if len(s) >= 2:
            for i in range(len(s) - 1):
                counts[f"2:{s[i:i+2]}"] += 1
        return counts

    padded = f" {s} "
    multi = len(ngram_sizes) > 1
    for n in ngram_sizes:
        if len(padded) < n:
            counts[f"__SHORT_{s}"] = 1
            continue
        prefix = f"{n}:" if multi else ""
        limit = len(padded) - n + 1
        for i in range(limit):
            gram = padded[i : i + n]
            if not gram.strip():
                continue
            key = f"{prefix}{gram}"
            if tf_cap > 0 and counts[key] >= tf_cap:
                continue
            counts[key] += 1
    return counts


class FirstKAdapter:
    """Deterministic `first_k` exemplar retriever preserving Yu et al. FewShotAll baseline."""

    name = "first_k"
    channel = "first_k"

    def __init__(self) -> None:
        self._ids: List[str] = []
        self._version: str = "unbuilt"

    def build(self, corpus: ScopedCorpusHandle, cfg: Mapping[str, Any]) -> Dict[str, Any]:
        t0 = time.perf_counter()
        self._ids = [r.stable_id for r in corpus.records()]
        self._version = f"firstk:{corpus.corpus_hash[:12]}"
        return {
            "channel": self.channel,
            "index_version": self._version,
            "doc_count": len(self._ids),
            "build_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            "memory_bytes": self.memory_bytes(),
        }

    def search(self, query: PreparedQuery, top_n: int, cfg: Mapping[str, Any]) -> List[RetrievalHit]:
        hits: List[RetrievalHit] = []
        for rank, sid in enumerate(self._ids[: max(0, top_n)], 1):
            hits.append(
                RetrievalHit(
                    stable_id=sid,
                    source=self.channel,
                    rank=rank,
                    raw_score=float(max(1, len(self._ids) - rank + 1)),
                    metric_direction="higher_is_better",
                    index_version=self._version,
                )
            )
        return hits

    def index_version(self) -> str:
        return self._version

    def memory_bytes(self) -> int:
        return sum(sys.getsizeof(s) for s in self._ids) + sys.getsizeof(self._ids)


class WordBM25Adapter:
    """Compact inverted-index Word BM25 / genuine multi-field BM25F retriever.

    Supports:
      - `legacy_mode=True`: exact parity with original `BM25ExampleRetriever` (k1=1.5, b=0.75, legacy tokenizer).
      - `legacy_mode=False`: query-time tunable `bm25_k1`, `bm25_b`, and genuine solver-visible multi-field BM25F
        on `qnli_source` (question/sentence) and `scitail` (premise/hypothesis), falling back cleanly to plain
        BM25 on single-field datasets without fabricating fields.
    """

    name = "word_bm25"
    channel = "word_bm25"

    def __init__(self, legacy_mode: bool = False) -> None:
        self.legacy_mode = legacy_mode
        self._doc_ids: List[str] = []
        self._n: int = 0
        self._multifield: bool = False
        self._field_names: Tuple[str, ...] = ("body",)
        # Compact postings per field: field -> term -> (array('I', doc_indices), array('H', tfs))
        self._postings: Dict[str, Dict[str, Tuple[array.array, array.array]]] = {}
        self._doc_lens: Dict[str, array.array] = {}
        self._avgdl: Dict[str, float] = {}
        self._df: Counter[str] = Counter()
        self._version: str = "unbuilt"
        self._build_ms: float = 0.0

    def _tokenize(self, text: str, tokenizer_name: str) -> List[str]:
        if self.legacy_mode or tokenizer_name == "legacy_alnum":
            return legacy_word_tokens(text)
        return normalized_word_tokens(text)

    def build(self, corpus: ScopedCorpusHandle, cfg: Mapping[str, Any]) -> Dict[str, Any]:
        t0 = time.perf_counter()
        recs = corpus.records()
        self._doc_ids = [r.stable_id for r in recs]
        self._n = len(recs)
        tok_name = "legacy_alnum" if self.legacy_mode else str(cfg.get("tokenizer_name", "unicode_word_norm"))
        indexed_fields_mode = "single_text" if self.legacy_mode else str(cfg.get("indexed_fields", "single_text"))

        # Determine if this dataset genuinely has structured solver-visible fields
        per_doc_fields: List[Dict[str, str]] = []
        observed_field_names: List[str] = []
        for r in recs:
            fmap = extract_genuine_fields(r.text, corpus.dataset) if indexed_fields_mode == "genuine_multifield_bm25f" else {"body": r.text}
            per_doc_fields.append(fmap)
            for fn in fmap:
                if fn not in observed_field_names:
                    observed_field_names.append(fn)

        # Activate BM25F only when real multi-field records are genuinely present (never fabricate fields!)
        if len(observed_field_names) >= 2 and "body" not in observed_field_names:
            self._multifield = True
            self._field_names = tuple(observed_field_names[:2])
        else:
            self._multifield = False
            self._field_names = ("body",)

        self._postings = {fn: {} for fn in self._field_names}
        self._doc_lens = {fn: array.array("I", [0] * self._n) for fn in self._field_names}
        self._df = Counter()

        tmp_postings: Dict[str, Dict[str, Tuple[List[int], List[int]]]] = {fn: {} for fn in self._field_names}
        for idx, (rec, fmap) in enumerate(zip(recs, per_doc_fields)):
            doc_unique_terms: set[str] = set()
            for fn in self._field_names:
                ftext = fmap.get(fn, rec.text if fn == "body" else "")
                toks = self._tokenize(ftext, tok_name)
                self._doc_lens[fn][idx] = len(toks)
                tfs = Counter(toks)
                doc_unique_terms.update(tfs.keys())
                fp = tmp_postings[fn]
                for term, tf in tfs.items():
                    entry = fp.get(term)
                    capped_tf = min(65535, tf)
                    if entry is None:
                        fp[term] = ([idx], [capped_tf])
                    else:
                        entry[0].append(idx)
                        entry[1].append(capped_tf)
            self._df.update(doc_unique_terms)

        for fn in self._field_names:
            total_len = sum(self._doc_lens[fn])
            self._avgdl[fn] = total_len / max(1, self._n)
            self._postings[fn] = {
                term: (array.array("I", d_idxs), array.array("H", d_tfs))
                for term, (d_idxs, d_tfs) in tmp_postings[fn].items()
            }

        sig = hashlib.sha256(
            json.dumps(
                {
                    "corpus": corpus.corpus_hash,
                    "legacy": self.legacy_mode,
                    "tokenizer": tok_name,
                    "fields": list(self._field_names),
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()[:12]
        self._version = f"word_bm25:{'legacy' if self.legacy_mode else ('bm25f' if self._multifield else 'v2')}:{sig}"
        self._build_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return {
            "channel": self.channel,
            "index_version": self._version,
            "doc_count": self._n,
            "vocab_size": len(self._df),
            "multifield_bm25f": self._multifield,
            "fields": list(self._field_names),
            "build_ms": self._build_ms,
            "memory_bytes": self.memory_bytes(),
        }

    def corpus_stats(self, query_tokens: Sequence[str]) -> Dict[str, Any]:
        q_unique = set(query_tokens)
        if not q_unique or self._n == 0:
            return {"vocab_size": len(self._df), "n_docs": self._n, "matched_ratio": 0.0, "rare_term_ratio": 0.0}
        matched = 0
        rare = 0
        rare_cutoff = max(2, int(self._n * 0.10))
        for tok in q_unique:
            df = self._df.get(tok, 0)
            if df > 0:
                matched += 1
                if df <= rare_cutoff:
                    rare += 1
        return {
            "vocab_size": len(self._df),
            "n_docs": self._n,
            "matched_ratio": matched / len(q_unique),
            "rare_term_ratio": rare / len(q_unique),
        }

    def search(self, query: PreparedQuery, top_n: int, cfg: Mapping[str, Any]) -> List[RetrievalHit]:
        if self._n == 0 or top_n <= 0:
            return []
        k1 = 1.5 if self.legacy_mode else float(cfg.get("bm25_k1", 1.5))
        b = 0.75 if self.legacy_mode else float(cfg.get("bm25_b", 0.75))
        tok_name = "legacy_alnum" if self.legacy_mode else str(cfg.get("tokenizer_name", "unicode_word_norm"))

        scores = [0.0] * self._n
        if not self._multifield:
            q_toks = set(legacy_word_tokens(query.search_text) if self.legacy_mode else self._tokenize(query.search_text, tok_name))
            postings = self._postings["body"]
            dl = self._doc_lens["body"]
            avgdl = max(1.0, self._avgdl["body"])
            for tok in q_toks:
                df = self._df.get(tok, 0)
                if df == 0:
                    continue
                posting = postings.get(tok)
                if posting is None:
                    continue
                idf = math.log((self._n - df + 0.5) / (df + 0.5) + 1.0)
                doc_idxs, tfs = posting
                for d_i, tf in zip(doc_idxs, tfs):
                    denom = tf + k1 * (1.0 - b + b * (dl[d_i] / avgdl))
                    scores[d_i] += idf * ((tf * (k1 + 1.0)) / denom)
        else:
            # Genuine BM25F over solver-visible structured fields (Question/Sentence or Premise/Hypothesis)
            w1 = float(cfg.get("bm25f_primary_weight", 1.0))
            w2 = float(cfg.get("bm25f_secondary_weight", 1.0))
            field_weights = {self._field_names[0]: w1, self._field_names[1]: w2}
            # Collect query tokens per field (or fall back to full search_text if query lacked headers)
            q_field_terms: Dict[str, set[str]] = {}
            all_q_terms: set[str] = set()
            for fn in self._field_names:
                q_part = query.fields.get(fn, query.search_text)
                qset = set(self._tokenize(q_part, tok_name))
                q_field_terms[fn] = qset
                all_q_terms.update(qset)

            for tok in all_q_terms:
                df = self._df.get(tok, 0)
                if df == 0:
                    continue
                idf = math.log((self._n - df + 0.5) / (df + 0.5) + 1.0)
                # Accumulate weighted pseudo-TF across fields for BM25F saturation
                pseudo_tf: Dict[int, float] = {}
                for fn in self._field_names:
                    if tok not in q_field_terms[fn]:
                        continue
                    posting = self._postings[fn].get(tok)
                    if posting is None:
                        continue
                    fw = field_weights[fn]
                    dl = self._doc_lens[fn]
                    avgdl = max(1.0, self._avgdl[fn])
                    doc_idxs, tfs = posting
                    for d_i, tf in zip(doc_idxs, tfs):
                        norm_tf = (fw * tf) / (1.0 - b + b * (dl[d_i] / avgdl))
                        pseudo_tf[d_i] = pseudo_tf.get(d_i, 0.0) + norm_tf
                for d_i, ptf in pseudo_tf.items():
                    scores[d_i] += idf * ((ptf * (k1 + 1.0)) / (k1 + ptf))

        if self.legacy_mode:
            # Preserve exact legacy ordering (descending score, then ascending doc index for ties)
            ranked = sorted(range(self._n), key=lambda i: (-scores[i], i))[:top_n]
        else:
            # Deterministic ordering: descending score, then lexicographical stable_id
            ranked = sorted(range(self._n), key=lambda i: (-scores[i], self._doc_ids[i]))[:top_n]

        return [
            RetrievalHit(
                stable_id=self._doc_ids[idx],
                source=self.channel,
                rank=r,
                raw_score=scores[idx],
                metric_direction="higher_is_better",
                index_version=self._version,
            )
            for r, idx in enumerate(ranked, 1)
        ]

    def index_version(self) -> str:
        return self._version

    def memory_bytes(self) -> int:
        total = sys.getsizeof(self._doc_ids) + sum(sys.getsizeof(s) for s in self._doc_ids)
        for fn in self._field_names:
            dl = self._doc_lens.get(fn)
            if dl is not None:
                total += dl.buffer_info()[1] * dl.itemsize
            for term, (d_idxs, tfs) in self._postings.get(fn, {}).items():
                total += sys.getsizeof(term) + d_idxs.buffer_info()[1] * d_idxs.itemsize + tfs.buffer_info()[1] * tfs.itemsize
        return total


class CharNGramAdapter:
    """Compact postings character n-gram BM25 retriever.

    Supports:
      - `legacy_mode=True`: exact parity with original char 4-gram retriever (220-window clip, k1=1.5, b=0.75).
      - `legacy_mode=False`: configurable 3-, 4-, 5-, or mixed 3/4/5-grams, TF caps, common-gram DF pruning,
        explicit <4-char query handling, query-time tunable k1/b, compact postings, and memory telemetry.
    """

    name = "char_ngram"
    channel = "char_ngram"

    def __init__(self, legacy_mode: bool = False) -> None:
        self.legacy_mode = legacy_mode
        self._doc_ids: List[str] = []
        self._n: int = 0
        self._ngram_sizes: Tuple[int, ...] = (4,)
        self._tf_cap: int = 0
        self._max_df_ratio: float = 1.0
        self._postings: Dict[str, Tuple[array.array, array.array]] = {}
        self._doc_lens: array.array = array.array("I")
        self._avgdl: float = 1.0
        self._df: Counter[str] = Counter()
        self._pruned_grams: int = 0
        self._version: str = "unbuilt"
        self._build_ms: float = 0.0

    def build(self, corpus: ScopedCorpusHandle, cfg: Mapping[str, Any]) -> Dict[str, Any]:
        t0 = time.perf_counter()
        recs = corpus.records()
        self._doc_ids = [r.stable_id for r in recs]
        self._n = len(recs)

        if self.legacy_mode:
            self._ngram_sizes = (4,)
            self._tf_cap = 0
            self._max_df_ratio = 1.0
        else:
            raw_sizes = cfg.get("char_ngram_sizes", [4])
            self._ngram_sizes = tuple(sorted({int(x) for x in raw_sizes if int(x) in {3, 4, 5}})) or (4,)
            self._tf_cap = int(cfg.get("char_tf_cap", 0))
            self._max_df_ratio = float(cfg.get("char_max_df_ratio", 1.0))

        raw_tfs: List[Counter[str]] = []
        raw_df: Counter[str] = Counter()
        for r in recs:
            if self.legacy_mode:
                c = Counter(_legacy_char4(r.text))
            else:
                c = extract_char_ngrams(r.text, self._ngram_sizes, max_chars=800, tf_cap=self._tf_cap)
            raw_tfs.append(c)
            raw_df.update(c.keys())

        # Common-gram pruning (only when max_df_ratio < 1.0 and not legacy)
        max_df_abs = max(1, int(math.floor(self._n * self._max_df_ratio))) if (not self.legacy_mode and self._max_df_ratio < 1.0) else self._n
        allowed_grams = {g for g, df in raw_df.items() if df <= max_df_abs}
        self._pruned_grams = len(raw_df) - len(allowed_grams)

        self._df = Counter({g: df for g, df in raw_df.items() if g in allowed_grams})
        self._doc_lens = array.array("I", [0] * self._n)
        tmp_postings: Dict[str, Tuple[List[int], List[int]]] = {}

        for idx, tf_map in enumerate(raw_tfs):
            kept_len = 0
            for gram, tf in tf_map.items():
                if gram not in allowed_grams:
                    continue
                kept_len += tf
                capped = min(65535, tf)
                entry = tmp_postings.get(gram)
                if entry is None:
                    tmp_postings[gram] = ([idx], [capped])
                else:
                    entry[0].append(idx)
                    entry[1].append(capped)
            self._doc_lens[idx] = kept_len

        self._avgdl = sum(self._doc_lens) / max(1, self._n)
        self._postings = {
            gram: (array.array("I", d_idxs), array.array("H", d_tfs))
            for gram, (d_idxs, d_tfs) in tmp_postings.items()
        }

        sig = hashlib.sha256(
            json.dumps(
                {
                    "corpus": corpus.corpus_hash,
                    "legacy": self.legacy_mode,
                    "sizes": list(self._ngram_sizes),
                    "tf_cap": self._tf_cap,
                    "max_df": self._max_df_ratio,
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()[:12]
        self._version = f"char_ngram:{'legacy4' if self.legacy_mode else ','.join(map(str, self._ngram_sizes))}:{sig}"
        self._build_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return {
            "channel": self.channel,
            "index_version": self._version,
            "doc_count": self._n,
            "ngram_sizes": list(self._ngram_sizes),
            "vocab_size": len(self._df),
            "pruned_common_grams": self._pruned_grams,
            "build_ms": self._build_ms,
            "memory_bytes": self.memory_bytes(),
        }

    def search(self, query: PreparedQuery, top_n: int, cfg: Mapping[str, Any]) -> List[RetrievalHit]:
        if self._n == 0 or top_n <= 0:
            return []
        k1 = 1.5 if self.legacy_mode else float(cfg.get("bm25_k1", 1.5))
        b = 0.75 if self.legacy_mode else float(cfg.get("bm25_b", 0.75))

        if self.legacy_mode:
            q_grams = set(_legacy_char4(query.search_text))
        else:
            q_grams = set(extract_char_ngrams(query.search_text, self._ngram_sizes, max_chars=800, tf_cap=self._tf_cap).keys())

        scores = [0.0] * self._n
        avgdl = max(1.0, self._avgdl)
        dl = self._doc_lens
        for gram in q_grams:
            df = self._df.get(gram, 0)
            if df == 0:
                continue
            posting = self._postings.get(gram)
            if posting is None:
                continue
            idf = math.log((self._n - df + 0.5) / (df + 0.5) + 1.0)
            doc_idxs, tfs = posting
            for d_i, tf in zip(doc_idxs, tfs):
                denom = tf + k1 * (1.0 - b + b * (dl[d_i] / avgdl))
                scores[d_i] += idf * ((tf * (k1 + 1.0)) / denom)

        if self.legacy_mode:
            ranked = sorted(range(self._n), key=lambda i: (-scores[i], i))[:top_n]
        else:
            ranked = sorted(range(self._n), key=lambda i: (-scores[i], self._doc_ids[i]))[:top_n]

        return [
            RetrievalHit(
                stable_id=self._doc_ids[idx],
                source=self.channel,
                rank=r,
                raw_score=scores[idx],
                metric_direction="higher_is_better",
                index_version=self._version,
            )
            for r, idx in enumerate(ranked, 1)
        ]

    def index_version(self) -> str:
        return self._version

    def memory_bytes(self) -> int:
        total = sys.getsizeof(self._doc_ids) + sum(sys.getsizeof(s) for s in self._doc_ids)
        total += self._doc_lens.buffer_info()[1] * self._doc_lens.itemsize
        for gram, (d_idxs, tfs) in self._postings.items():
            total += sys.getsizeof(gram) + d_idxs.buffer_info()[1] * d_idxs.itemsize + tfs.buffer_info()[1] * tfs.itemsize
        return total
