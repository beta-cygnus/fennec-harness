"""Query and document preparation preserving raw inputs while creating safe, normalized search views.

Handles:
- Stripping repeated prompt wrappers safely on derived search view ONLY (never mutating raw input).
- Safe Unicode NFC normalization and whitespace cleanup.
- Preserving meaningful case cues, numbers, punctuation/formulas/identifiers (`$12.50`, `C++`, `e=mc^2`, `ID_42`).
- Explicit handling of empty and <4-character queries.
- Genuine solver-visible multi-field extraction ONLY for datasets with real structured fields:
  `qnli_source` (`Question:` / `Sentence:`) and `scitail` (`Premise:` / `Hypothesis:`).
  Never fabricates fields for single-field datasets!
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Mapping, Tuple

from fennec_harness.retrieval.contracts import PreparedQuery


PROMPT_WRAPPER_PATTERNS = (
    re.compile(r"(?i)^\s*classify\s+the\s+following\s+(?:input\s+)?text\s*:\s*"),
    re.compile(r"(?i)^\s*input\s+text\s*:\s*"),
    re.compile(r"(?i)^\s*dataset\s*:\s*[a-z0-9_\-]+\s*\n"),
)

# Datasets whose raw solver-visible text genuinely contains labeled two-part fields
MULTIFIELD_PARSERS: Dict[str, Tuple[str, str, re.Pattern[str]]] = {
    "qnli_source": (
        "question",
        "sentence",
        re.compile(r"^\s*Question:\s*(.*?)\s*\n\s*Sentence:\s*(.*)\s*$", re.DOTALL),
    ),
    "scitail": (
        "premise",
        "hypothesis",
        re.compile(r"^\s*Premise:\s*(.*?)\s*\n\s*Hypothesis:\s*(.*)\s*$", re.DOTALL),
    ),
}


def strip_legacy_boilerplate(text: str) -> str:
    """Exact legacy `_strip_boilerplate` behavior preserved for parity verification."""
    t = re.sub(r"https?://\S+", " ", text)
    t = re.sub(r"@\w+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def legacy_word_tokens(text: str) -> List[str]:
    """Exact legacy `_word_tokens` behavior preserved for parity verification."""
    return re.findall(r"[a-z0-9_]+", text.lower())


def normalized_word_tokens(text: str) -> List[str]:
    """Unicode-aware word + identifier/number/formula-preserving tokenizer.

    Preserves alphanumeric Unicode words, numbers/currency/percentages (`12.5%`, `$40`),
    technical symbols (`c++`, `v2.1`, `snake_case`, `kebab-case`), and chemical/math pairs,
    while case-folding standard words safely.
    """
    if not text:
        return []
    nfc = unicodedata.normalize("NFC", text)
    # Match technical/numeric/identifier tokens OR Unicode word sequences
    raw_tokens = re.findall(
        r"(?:[$€£¥]?\d+(?:[.,:/\-]\d+)*%?|[A-Za-z0-9_]+(?:[+#.\-/][A-Za-z0-9_+]+)*|[^\W_]+)",
        nfc,
        flags=re.UNICODE,
    )
    out: List[str] = []
    for tok in raw_tokens:
        low = tok.casefold()
        if not low:
            continue
        out.append(low)
        # Preserve case-distinct acronyms/identifiers (e.g., "US" vs "us", "IT" vs "it") as secondary exact cue
        if len(tok) >= 2 and tok.isupper() and any(ch.isalpha() for ch in tok):
            out.append(f"__CASE_{tok}")
    return out


def extract_genuine_fields(text: str, dataset: str) -> Dict[str, str]:
    """Extract genuine solver-visible fields for structured datasets; return {'body': text} for single-field data."""
    spec = MULTIFIELD_PARSERS.get(dataset)
    if spec is None:
        return {"body": text}
    f1, f2, pat = spec
    m = pat.match(text)
    if not m:
        return {"body": text}
    p1 = m.group(1).strip()
    p2 = m.group(2).strip()
    if not p1 and not p2:
        return {"body": text}
    return {f1: p1, f2: p2}


def clean_search_view(raw_text: str, strip_boilerplate: bool = False) -> str:
    """Create derived search view without mutating raw input."""
    t = unicodedata.normalize("NFC", raw_text or "")
    # Remove repeated prompt wrappers safely
    changed = True
    while changed:
        changed = False
        for pat in PROMPT_WRAPPER_PATTERNS:
            new_t = pat.sub("", t, count=1)
            if new_t != t:
                t = new_t
                changed = True
    if strip_boilerplate:
        t = re.sub(r"https?://\S+", " ", t)
        t = re.sub(r"@\w+", " ", t)
        t = re.sub(r"\[NAME\]", " ", t)
    # Collapse horizontal spaces and excessive blank lines while preserving newline structure for multi-field parsing
    lines = [re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in t.splitlines()]
    lines = [ln for ln in lines if ln]
    return "\n".join(lines).strip()


class LegacyQueryPreparer:
    """Exact legacy query preparation matching original `BM25ExampleRetriever` verbatim."""

    name = "legacy_query_preparer"
    version = "legacy_v1"

    def prepare(self, raw_text: str, dataset: str, cfg: Mapping[str, Any]) -> PreparedQuery:
        search_text = strip_legacy_boilerplate(raw_text) if cfg.get("strip_boilerplate") else raw_text
        toks = tuple(legacy_word_tokens(search_text))
        stripped = re.sub(r"\s+", " ", search_text).strip()
        return PreparedQuery(
            dataset=dataset,
            raw_text=raw_text,
            search_text=search_text,
            fields={"body": search_text},
            word_tokens=toks,
            char_len=len(stripped),
            is_short_query=len(stripped) < 4,
            has_non_ascii=any(ord(c) > 127 for c in stripped),
            has_identifiers_or_numbers=bool(re.search(r"\d|[A-Z]{2,}|[=_+\-*/]", stripped)),
            preprocessing_version=self.version,
        )


class NormalizedQueryPreparer:
    """Improved query preparer with Unicode/wrapper cleanup, <4-char awareness, and genuine multi-field extraction."""

    name = "normalized_query_preparer"
    version = "norm_v2"

    def prepare(self, raw_text: str, dataset: str, cfg: Mapping[str, Any]) -> PreparedQuery:
        search_text = clean_search_view(raw_text, strip_boilerplate=bool(cfg.get("strip_boilerplate", False)))
        use_multifield = str(cfg.get("indexed_fields", "single_text")) == "genuine_multifield_bm25f"
        fields = extract_genuine_fields(search_text, dataset) if use_multifield else {"body": search_text}
        tok_name = str(cfg.get("tokenizer_name", "unicode_word_norm"))
        toks = tuple(legacy_word_tokens(search_text) if tok_name == "legacy_alnum" else normalized_word_tokens(search_text))
        compact = re.sub(r"\s+", " ", search_text).strip()
        return PreparedQuery(
            dataset=dataset,
            raw_text=raw_text,
            search_text=search_text,
            fields=fields,
            word_tokens=toks,
            char_len=len(compact),
            is_short_query=len(compact) < 4,
            has_non_ascii=any(ord(c) > 127 for c in compact),
            has_identifiers_or_numbers=bool(re.search(r"\d|[A-Z]{2,}|[$€£¥=+\-*/_]", compact)),
            preprocessing_version=f"{self.version}:{tok_name}:{cfg.get('indexed_fields', 'single_text')}",
        )
