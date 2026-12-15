"""Download and freeze pinned public text-classification benchmarks from Yu et al. (arXiv:2611.18856v2 Table 4).

Downloads single Parquet files directly from HuggingFace Hub (polite rate-limit spacing, cached locally,
zero datasets-server 429 spam) and samples uniformly at random across the ENTIRE dataset split using
`pyarrow.parquet` — matching Yu et al. Appendix B.2 with zero label-sorting bias.

Creates strictly disjoint splits:
- `train_memory`: labeled exemplars visible to task solver memory (FewShotAll / BM25 retriever)
- `evolve`: optimization split visible ONLY to proposer/selector/SIM
- `held_out`: sealed evaluation split NEVER visible to optimizer or task memory
"""

from __future__ import annotations

import hashlib
import json
import random
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pyarrow.parquet as pq


# Direct HuggingFace Parquet specs matching Yu et al. Table 4 (Appendix B.1)
DATASET_SPECS: Dict[str, Dict[str, Any]] = {
    # --- SOURCE SUITE (3 diverse domain datasets) ---
    "symptom2disease": {
        "role": "source",
        "hf_repo": "gretelai/symptom_to_diagnosis",
        "hf_config": "default",
        "hf_split": "train",
        "text_col": "input_text",
        "label_col": "output_text",
        "label_names": None,
        "description": "Gretel Symptom-to-Diagnosis (22 medical diagnosis classes; Yu et al. Table 4 source).",
    },
    "ledgar_legal": {
        "role": "source",
        "hf_repo": "coastalcph/lex_glue",
        "hf_config": "ledgar",
        "hf_split": "validation",
        "text_col": "text",
        "label_col": "label",
        "label_names": None,
        "description": "LexGLUE LEDGAR legal contract provision classification (100 classes; public English legal counterpart to LawBench).",
    },
    "qnli_source": {
        "role": "source",
        "hf_repo": "SetFit/qnli",
        "hf_config": "default",
        "hf_split": "validation",
        "text_col": "text1",
        "label_col": "label_text",
        "label_names": None,
        "description": "Public QNLI entailment classification source dataset.",
    },
    # --- TARGET SUITE (Yu et al. Table 4 target datasets) ---
    "ag_news": {
        "role": "target",
        "hf_repo": "fancyzhx/ag_news",
        "hf_config": "default",
        "hf_split": "test",
        "text_col": "text",
        "label_col": "label",
        "label_names": ["World", "Sports", "Business", "Sci/Tech"],
        "description": "AG News 4-class news topic classification (Yu et al. Table 4 target).",
    },
    "go_emotions": {
        "role": "target",
        "hf_repo": "google-research-datasets/go_emotions",
        "hf_config": "simplified",
        "hf_split": "test",
        "text_col": "text",
        "label_col": "labels",
        "label_names": [
            "admiration", "amusement", "anger", "annoyance", "approval", "caring", "confusion",
            "curiosity", "desire", "disappointment", "disapproval", "disgust", "embarrassment",
            "excitement", "fear", "gratitude", "grief", "joy", "love", "nervousness", "optimism",
            "pride", "realization", "relief", "remorse", "sadness", "surprise", "neutral",
        ],
        "description": "GoEmotions 28-class fine-grained emotion classification (single-label subset; Yu et al. Table 4 target).",
    },
    "banking77": {
        "role": "target",
        "hf_repo": "PolyAI/banking77",
        "hf_config": "default",
        "hf_split": "test",
        "text_col": "text",
        "label_col": "label",
        "label_names": None,
        "description": "Banking77 77-class customer banking intent classification (Yu et al. Table 4 target).",
    },
    "financial_phrasebank": {
        "role": "target",
        "hf_repo": "FinanceInc/auditor_sentiment",
        "hf_config": "default",
        "hf_split": "test",
        "text_col": "sentence",
        "label_col": "label",
        "label_names": ["negative", "neutral", "positive"],
        "description": "Financial sentiment 3-class classification (Financial PhraseBank mirror; Yu et al. Table 4 target).",
    },
    "tweeteval_hate": {
        "role": "target",
        "hf_repo": "cardiffnlp/tweet_eval",
        "hf_config": "hate",
        "hf_split": "test",
        "text_col": "text",
        "label_col": "label",
        "label_names": ["non-hate", "hate"],
        "description": "TweetEval-Hate binary hate-speech classification (Yu et al. Table 4 target).",
    },
    "scitail": {
        "role": "target",
        "hf_repo": "allenai/scitail",
        "hf_config": "snli_format",
        "hf_split": "test",
        "text_col": "sentence1",
        "label_col": "gold_label",
        "label_names": None,
        "description": "SciTail scientific textual entailment (Yu et al. Table 4 target).",
    },
    "amazon5": {
        "role": "target",
        "hf_repo": "SetFit/amazon_reviews_multi_en",
        "hf_config": "default",
        "hf_split": "test",
        "text_col": "text",
        "label_col": "label",
        "label_names": ["1_star", "2_star", "3_star", "4_star", "5_star"],
        "description": "Amazon Reviews Multi EN 5-star classification (Yu et al. Table 4 Amazon5 target).",
    },
}


def _http_get_bytes(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "fennec-harness-benchmark-fetch/0.1 (academic-repro)"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 2:
                retry_after = int(exc.headers.get("Retry-After", "5") or "5")
                time.sleep(min(20, retry_after))
                continue
            raise
    raise RuntimeError(f"Failed GET {url}")


def _resolve_parquet_urls(hf_repo: str, hf_config: str, hf_split: str) -> List[str]:
    api_url = f"https://huggingface.co/api/datasets/{hf_repo}/parquet/{hf_config}/{hf_split}"
    try:
        raw = json.loads(_http_get_bytes(api_url, timeout=20.0).decode("utf-8"))
        if isinstance(raw, list) and raw:
            return [str(u) for u in raw[:1]]
    except Exception:
        pass
    # Fallback canonical HF auto-converted parquet path
    return [f"https://huggingface.co/datasets/{hf_repo}/resolve/refs%2Fconvert%2Fparquet/{hf_config}/{hf_split}/0000.parquet"]


def _extract_label_names_from_schema(table: Any, label_col: str) -> Optional[List[str]]:
    meta = table.schema.metadata or {}
    hf_raw = meta.get(b"huggingface")
    if not hf_raw:
        return None
    try:
        hf_meta = json.loads(hf_raw.decode("utf-8"))
        feat = hf_meta.get("info", {}).get("features", {}).get(label_col, {})
        if isinstance(feat, dict):
            if "names" in feat:
                return list(feat["names"])
            inner = feat.get("feature", {})
            if isinstance(inner, dict) and "names" in inner:
                return list(inner["names"])
    except Exception:
        return None
    return None


def _normalize_record(ds_name: str, row: Dict[str, Any], spec: Dict[str, Any], label_names: Optional[List[str]]) -> Optional[Tuple[str, str]]:
    text_col = spec["text_col"]
    label_col = spec["label_col"]
    if ds_name == "scitail":
        text = f"Premise: {str(row.get('sentence1', '')).strip()}\nHypothesis: {str(row.get('sentence2', '')).strip()}"
    elif text_col == "text1" and "text2" in row:
        text = f"Question: {str(row.get('text1', '')).strip()}\nSentence: {str(row.get('text2', '')).strip()}"
    else:
        text = str(row.get(text_col, "")).strip()
    if not text:
        return None

    raw_lbl = row.get(label_col)
    if raw_lbl is None:
        return None
    if isinstance(raw_lbl, list):
        if len(raw_lbl) != 1:
            return None
        raw_lbl = raw_lbl[0]
    if isinstance(raw_lbl, int) and label_names and 0 <= raw_lbl < len(label_names):
        label = str(label_names[raw_lbl])
    else:
        label = str(raw_lbl).strip()
    if not label:
        return None
    return text[:1000], label


def build_frozen_suites(out_dir: Path, seed: int = 20261214) -> Dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = out_dir / "_parquet_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    manifest: Dict[str, Any] = {"schema_version": "1.0.0", "seed": seed, "datasets": {}}

    source_splits: Dict[str, List[Dict[str, Any]]] = {"train_memory": [], "evolve": [], "held_out": []}
    target_splits: Dict[str, List[Dict[str, Any]]] = {"train_memory": [], "evolve": [], "held_out": []}

    # Disjoint counts per dataset (rich train_memory pool + balanced evolve/held_out)
    source_alloc = {"train_memory": 120, "evolve": 12, "held_out": 12}
    target_alloc = {"train_memory": 100, "evolve": 6, "held_out": 6}

    for ds_name, spec in DATASET_SPECS.items():
        cache_file = cache_dir / f"{ds_name}.parquet"
        try:
            if not cache_file.exists() or cache_file.stat().st_size == 0:
                urls = _resolve_parquet_urls(spec["hf_repo"], spec["hf_config"], spec["hf_split"])
                data = _http_get_bytes(urls[0], timeout=30.0)
                cache_file.write_bytes(data)
                time.sleep(0.35)
            table = pq.read_table(cache_file)
            schema_labels = _extract_label_names_from_schema(table, spec["label_col"])
            label_names = spec.get("label_names") or schema_labels
            rows = table.to_pylist()
        except Exception as exc:
            manifest["datasets"][ds_name] = {"status": "unavailable", "error": f"{type(exc).__name__}: {exc}"}
            continue

        # Normalize & deduplicate over the ENTIRE split
        seen_text = set()
        unique_items: List[Dict[str, Any]] = []
        for idx, r in enumerate(rows):
            norm = _normalize_record(ds_name, r, spec, label_names)
            if norm is None:
                continue
            txt, lbl = norm
            key = " ".join(txt.lower().split())
            if key not in seen_text:
                seen_text.add(key)
                unique_items.append({"row_idx": idx, "text": txt, "label": lbl})

        observed_labels = sorted({it["label"] for it in unique_items})
        if len(unique_items) < 40 or len(observed_labels) < 2:
            manifest["datasets"][ds_name] = {"status": "degenerate", "rows": len(unique_items), "observed_classes": len(observed_labels)}
            continue

        all_labels = sorted(set(label_names) if label_names else set(observed_labels))
        rng.shuffle(unique_items)
        alloc = source_alloc if spec["role"] == "source" else target_alloc
        need = alloc["train_memory"] + alloc["evolve"] + alloc["held_out"]
        if len(unique_items) < need:
            n_ev = max(6, len(unique_items) // 6)
            n_ho = n_ev
            n_tr = len(unique_items) - n_ev - n_ho
        else:
            n_tr, n_ev, n_ho = alloc["train_memory"], alloc["evolve"], alloc["held_out"]

        dest = source_splits if spec["role"] == "source" else target_splits
        ev_chunk = unique_items[n_tr : n_tr + n_ev]
        ho_chunk = unique_items[n_tr + n_ev : n_tr + n_ev + n_ho]

        for split_name, chunk in [
            ("train_memory", unique_items[:n_tr]),
            ("evolve", ev_chunk),
            ("held_out", ho_chunk),
        ]:
            for idx, it in enumerate(chunk):
                dest[split_name].append(
                    {
                        "example_id": f"{spec['role']}-{ds_name}-{split_name[:3]}-{idx:03d}",
                        "dataset": ds_name,
                        "role": spec["role"],
                        "split": split_name,
                        "text": it["text"],
                        "label": it["label"],
                        "valid_labels": all_labels,
                        "source_row_idx": it["row_idx"],
                        "hf_repo": spec["hf_repo"],
                    }
                )

        manifest["datasets"][ds_name] = {
            "status": "ok",
            "role": spec["role"],
            "hf_repo": spec["hf_repo"],
            "hf_config": spec["hf_config"],
            "hf_split": spec["hf_split"],
            "full_split_rows": len(rows),
            "num_classes_total": len(all_labels),
            "num_classes_in_evolve": len({it["label"] for it in ev_chunk}),
            "num_classes_in_held_out": len({it["label"] for it in ho_chunk}),
            "counts": {"train_memory": n_tr, "evolve": n_ev, "held_out": n_ho},
        }

    for suite_label, bucket in [("source", source_splits), ("target", target_splits)]:
        suite_dir = out_dir / suite_label
        suite_dir.mkdir(parents=True, exist_ok=True)
        for sp_name, rows in bucket.items():
            p = suite_dir / f"{sp_name}.json"
            payload = json.dumps({"suite": f"public_text_cls_{suite_label}", "split": sp_name, "count": len(rows), "examples": rows}, indent=2, ensure_ascii=False)
            p.write_text(payload + "\n", encoding="utf-8")
            manifest[f"{suite_label}_{sp_name}_sha256"] = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
            manifest[f"{suite_label}_{sp_name}_count"] = len(rows)

    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    import sys
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("benchmarks/public_text_cls")
    print(json.dumps(build_frozen_suites(out), indent=2, ensure_ascii=False))
