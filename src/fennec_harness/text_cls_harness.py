"""Evolvable public text-classification harness (Yu et al. arXiv:2611.18856v2 Appendix B.4, C.2, F.5.2).

Implements isolated ExampleMemory (strictly from train_memory; never sees held_out labels),
BM25 word + character n-gram hybrid retrieval, class-balanced/contrastive exemplar selection,
query sanitization, per-dataset rubrics, answer-first JSON parsing, and atomic budget accounting.
"""

from __future__ import annotations

import copy
import json
import math
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple

from fennec_harness.budget import BudgetManager
from fennec_harness.config import stable_hash
from fennec_harness.evaluator import percentile
from fennec_harness.protocols import ModelProvider, ModelRequest


# Seed harnesses matching Yu et al. Appendix C.2 (NoMemory & FewShotAll)
SEED_NO_MEMORY: Dict[str, Any] = {
    "harness_name": "NoMemory",
    "retrieval_mode": "none",          # none | first_k | bm25_word | bm25_hybrid_char
    "top_k": 0,
    "min_score_threshold": 0.0,
    "class_balanced_quota": 0,         # 0 = disabled, >=1 max exemplars per class
    "contrastive_ordering": False,
    "strip_boilerplate": False,
    "char_ngram_weight": 0.0,
    "show_valid_labels": "all",        # all | compact
    "answer_first_schema": True,
    "postprocess_fuzzy_match": True,
    "system_instructions": (
        "You are an accurate text classifier. Read the input text and choose the single best label "
        "from the allowed label list. Return strictly valid JSON: {\"label\": \"<exact_label>\"}."
    ),
    "dataset_rubrics": {},
}

SEED_FEW_SHOT_ALL: Dict[str, Any] = {
    **SEED_NO_MEMORY,
    "harness_name": "FewShotAll",
    "retrieval_mode": "first_k",
    "top_k": 6,
}


def _strip_boilerplate(text: str) -> str:
    t = re.sub(r"https?://\S+", " ", text)
    t = re.sub(r"@\w+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _word_tokens(text: str) -> List[str]:
    return re.findall(r"[a-z0-9_]+", text.lower())


def _char_ngrams(text: str, n: int = 4) -> List[str]:
    s = re.sub(r"\s+", " ", text.lower()).strip()
    if len(s) < n:
        return [s] if s else []
    return [s[i : i + n] for i in range(0, min(len(s) - n + 1, 220))]


class BM25ExampleRetriever:
    """Per-dataset BM25 + optional character n-gram retriever over isolated train_memory."""

    def __init__(self, train_examples: List[Dict[str, Any]]) -> None:
        self.by_dataset: Dict[str, List[Dict[str, Any]]] = {}
        for ex in train_examples:
            if ex.get("split") != "train_memory":
                raise PermissionError(f"Isolation violation: non-train_memory example {ex.get('example_id')} passed to ExampleMemory.")
            self.by_dataset.setdefault(ex["dataset"], []).append(ex)

        # Precompute token stats per dataset for fast retrieval
        self._stats: Dict[str, Dict[str, Any]] = {}
        for ds, docs in self.by_dataset.items():
            w_docs = [_word_tokens(d["text"]) for d in docs]
            c_docs = [_char_ngrams(d["text"], 4) for d in docs]
            w_df: Counter[str] = Counter()
            c_df: Counter[str] = Counter()
            for toks in w_docs:
                w_df.update(set(toks))
            for toks in c_docs:
                c_df.update(set(toks))
            self._stats[ds] = {
                "docs": docs,
                "w_tfs": [Counter(t) for t in w_docs],
                "w_lens": [len(t) for t in w_docs],
                "w_avgdl": (sum(len(t) for t in w_docs) / max(1, len(w_docs))),
                "w_df": w_df,
                "c_tfs": [Counter(t) for t in c_docs],
                "c_lens": [len(t) for t in c_docs],
                "c_avgdl": (sum(len(t) for t in c_docs) / max(1, len(c_docs))),
                "c_df": c_df,
                "n": len(docs),
            }

    def _bm25_scores(self, query_tokens: List[str], tfs: List[Counter[str]], lens: List[int], avgdl: float, df: Counter[str], n: int) -> List[float]:
        k1 = 1.5
        b = 0.75
        scores = [0.0] * n
        q_set = set(query_tokens)
        for tok in q_set:
            doc_f = df.get(tok, 0)
            if doc_f == 0:
                continue
            idf = math.log((n - doc_f + 0.5) / (doc_f + 0.5) + 1.0)
            for i in range(n):
                tf = tfs[i].get(tok, 0)
                if tf > 0:
                    denom = tf + k1 * (1.0 - b + b * (lens[i] / max(1.0, avgdl)))
                    scores[i] += idf * ((tf * (k1 + 1.0)) / denom)
        return scores

    def retrieve(self, example: Dict[str, Any], harness_cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
        mode = str(harness_cfg.get("retrieval_mode", "none"))
        top_k = int(harness_cfg.get("top_k", 0))
        if mode == "none" or top_k <= 0:
            return []
        ds = example["dataset"]
        st = self._stats.get(ds)
        if not st or st["n"] == 0:
            return []
        docs = st["docs"]

        if mode == "first_k":
            return docs[:top_k]

        q_text = _strip_boilerplate(example["text"]) if harness_cfg.get("strip_boilerplate") else example["text"]
        w_scores = self._bm25_scores(_word_tokens(q_text), st["w_tfs"], st["w_lens"], st["w_avgdl"], st["w_df"], st["n"])
        if mode == "bm25_hybrid_char":
            c_weight = float(harness_cfg.get("char_ngram_weight", 0.35))
            c_scores = self._bm25_scores(_char_ngrams(q_text, 4), st["c_tfs"], st["c_lens"], st["c_avgdl"], st["c_df"], st["n"])
            combined = [w + c_weight * c for w, c in zip(w_scores, c_scores)]
        else:
            combined = w_scores

        min_score = float(harness_cfg.get("min_score_threshold", 0.0))
        ranked = sorted(
            [(combined[i], i) for i in range(st["n"]) if combined[i] >= min_score],
            key=lambda x: x[0],
            reverse=True,
        )
        if not ranked:
            ranked = sorted([(combined[i], i) for i in range(st["n"])], key=lambda x: x[0], reverse=True)

        quota = int(harness_cfg.get("class_balanced_quota", 0))
        selected: List[Dict[str, Any]] = []
        per_class: Counter[str] = Counter()
        for sc, idx in ranked:
            doc = docs[idx]
            lbl = doc["label"]
            if quota > 0 and per_class[lbl] >= quota:
                continue
            selected.append({**doc, "_score": round(sc, 3)})
            per_class[lbl] += 1
            if len(selected) >= top_k:
                break

        if harness_cfg.get("contrastive_ordering") and len(selected) >= 3:
            # Interleave distinct labels so top-matching classes appear side by side as contrasts
            buckets: Dict[str, List[Dict[str, Any]]] = {}
            for item in selected:
                buckets.setdefault(item["label"], []).append(item)
            interleaved: List[Dict[str, Any]] = []
            while any(buckets.values()):
                for lbl in list(buckets.keys()):
                    if buckets[lbl]:
                        interleaved.append(buckets[lbl].pop(0))
            selected = interleaved

        return selected


def parse_predicted_label(raw_text: str, valid_labels: List[str], fuzzy: bool = True) -> str:
    txt = raw_text.strip()
    # 1. Try JSON extraction first
    cand: Optional[str] = None
    json_match = re.search(r"\{[^{}]*\"label\"\s*:\s*\"([^\"]+)\"[^{}]*\}", txt, re.DOTALL)
    if json_match:
        cand = json_match.group(1).strip()
    else:
        try:
            obj = json.loads(txt)
            if isinstance(obj, dict) and "label" in obj:
                cand = str(obj["label"]).strip()
        except Exception:
            pass
    if cand is None:
        # Take first non-empty line stripped of quotes/markdown
        first_line = next((ln.strip() for ln in txt.splitlines() if ln.strip()), "")
        cand = re.sub(r"^[\-\*\s\"'`]+|[\"'`\.,;:\s]+$", "", first_line)

    if cand in valid_labels:
        return cand
    if not fuzzy:
        return cand

    # Case- and separator-normalized exact lookup on valid_labels
    norm_map = {re.sub(r"[\s_\-]+", "", lbl.lower()): lbl for lbl in valid_labels}
    cand_norm = re.sub(r"[\s_\-]+", "", cand.lower())
    if cand_norm in norm_map:
        return norm_map[cand_norm]
    # Check if exactly one valid label appears in raw output (longest match first)
    lower_txt = txt.lower()
    for lbl in sorted(valid_labels, key=len, reverse=True):
        if lbl.lower() in lower_txt:
            return lbl
    return cand


class TextClsEvaluator:
    """Evaluates a TextClsHarness config on a split with atomic budget enforcement and parallel workers."""

    def __init__(
        self,
        provider: ModelProvider,
        model_id: str,
        budget_manager: BudgetManager,
        retriever: Any,
        max_output_tokens: int = 128,
        reasoning_effort: Optional[str] = "low",
    ) -> None:
        self.provider = provider
        self.model_id = model_id
        self.requested_model_id = model_id
        self.verified_model_id: Optional[str] = None
        self.budget_manager = budget_manager
        self.retriever = retriever
        self.max_output_tokens = max_output_tokens
        self.reasoning_effort = reasoning_effort

    def _build_messages(self, ex: Dict[str, Any], harness_cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
        ds = ex["dataset"]
        sys_parts = [str(harness_cfg.get("system_instructions", SEED_NO_MEMORY["system_instructions"]))]
        rubrics = harness_cfg.get("dataset_rubrics", {})
        if isinstance(rubrics, dict) and ds in rubrics and str(rubrics[ds]).strip():
            sys_parts.append(f"Dataset-specific guidance ({ds}): {rubrics[ds]}")
        if harness_cfg.get("answer_first_schema", True):
            sys_parts.append('Respond ONLY with a single JSON object of the exact form {"label": "<exact_label_from_list>"} and no extra explanation.')

        valid_labels = ex["valid_labels"]
        labels_str = ", ".join(valid_labels)
        user_lines = [f"Dataset: {ds}", f"Allowed labels ({len(valid_labels)}): {labels_str}"]
        if hasattr(self.retriever, "retrieve_with_result"):
            ret_res = self.retriever.retrieve_with_result(ex, harness_cfg)
            if ret_res.rendered.prompt_block:
                user_lines.append(ret_res.rendered.prompt_block)
        else:
            exemplars = self.retriever.retrieve(ex, harness_cfg)
            if exemplars:
                user_lines.append("\nReference labeled examples (from training memory):")
                for i, ref in enumerate(exemplars, 1):
                    snippet = ref["text"].replace("\n", " ")[:280]
                    user_lines.append(f"{i}. Text: {snippet}\n   Label: {ref['label']}")
        is_legacy_ret = not hasattr(self.retriever, "profile_spec") or bool(self.retriever.profile_spec.get("legacy_exact", False))
        q_text = (_strip_boilerplate(ex["text"]) if harness_cfg.get("strip_boilerplate") else ex["text"]) if is_legacy_ret else ex["text"]
        user_lines.append(f"\nClassify the following input text:\n{q_text}")
        return [
            {"role": "system", "content": "\n".join(sys_parts)},
            {"role": "user", "content": "\n".join(user_lines)},
        ]

    def evaluate_example(
        self,
        ex: Dict[str, Any],
        harness_cfg: Dict[str, Any],
        run_id: str,
        worker_id: str,
        seed: int,
    ) -> Dict[str, Any]:
        messages = self._build_messages(ex, harness_cfg)
        req = ModelRequest(
            model_id=self.model_id,
            messages=messages,
            temperature=0.0,
            max_output_tokens=self.max_output_tokens,
            reasoning_effort=self.reasoning_effort,
            structured_schema={"type": "object"} if harness_cfg.get("answer_first_schema", True) else None,
            timeout_seconds=45.0,
            seed=seed,
        )
        max_cost = self.provider.estimate_max_cost_usd(req)
        est_in = 128 + sum(len(str(m.get("content", "")).encode("utf-8")) + 32 for m in messages)
        res_id = self.budget_manager.reserve_max(
            run_id=run_id,
            worker_id=worker_id,
            metered=self.provider.metered,
            max_cost_usd=max_cost,
            max_calls=1,
            max_input_tokens=est_in,
            max_output_tokens=self.max_output_tokens,
        )
        try:
            resp = self.provider.generate(req)
            if resp.model_id and not resp.is_simulated:
                self.verified_model_id = resp.model_id
            self.budget_manager.reconcile(
                reservation_id=res_id,
                actual_usd=resp.usage.cost_usd,
                actual_calls=resp.usage.calls,
                actual_input_tokens=resp.usage.input_tokens,
                actual_output_tokens=resp.usage.output_tokens,
            )
            pred = parse_predicted_label(resp.text, ex["valid_labels"], fuzzy=bool(harness_cfg.get("postprocess_fuzzy_match", True)))
            correct = pred == ex["label"]
            return {
                "example_id": ex["example_id"],
                "dataset": ex["dataset"],
                "true_label": ex["label"],
                "predicted_label": pred,
                "raw_text": resp.text[:200],
                "correct": correct,
                "score": 1.0 if correct else 0.0,
                "input_tokens": resp.usage.input_tokens,
                "output_tokens": resp.usage.output_tokens,
                "cost_usd": resp.usage.cost_usd,
                "wall_seconds": resp.usage.wall_seconds,
                "requested_model_id": self.requested_model_id,
                "verified_model_id": resp.model_id if not resp.is_simulated else None,
                "error": None,
            }
        except Exception as exc:
            if self.provider.metered:
                # An ambiguous transport error is neither a free call nor a classification failure.
                # Preserve any outstanding reservation and stop this study.
                raise
            self.budget_manager.cancel_reservation(res_id)
            return {
                "example_id": ex["example_id"],
                "dataset": ex["dataset"],
                "true_label": ex["label"],
                "predicted_label": "",
                "raw_text": "",
                "correct": False,
                "score": 0.0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
                "wall_seconds": 0.0,
                "error": str(exc)[:240],
            }

    def evaluate_split(
        self,
        examples: List[Dict[str, Any]],
        harness_cfg: Dict[str, Any],
        run_id: str,
        workers: int = 4,
        seed: int = 20261214,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        results: List[Dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futs = {
                pool.submit(self.evaluate_example, ex, harness_cfg, run_id, f"w-{(i % max(1, workers)) + 1}", seed): ex["example_id"]
                for i, ex in enumerate(examples)
            }
            for fut in as_completed(futs):
                results.append(fut.result())
        results.sort(key=lambda r: r["example_id"])
        batch_s = time.perf_counter() - t0

        total = len(results)
        passed = sum(1 for r in results if r["correct"])
        acc = (passed / total) if total else 0.0
        by_ds: Dict[str, List[Dict[str, Any]]] = {}
        for r in results:
            by_ds.setdefault(r["dataset"], []).append(r)

        per_dataset = {
            ds: {
                "passed": sum(1 for x in xs if x["correct"]),
                "total": len(xs),
                "accuracy_pct": round(100.0 * sum(1 for x in xs if x["correct"]) / max(1, len(xs)), 2),
            }
            for ds, xs in sorted(by_ds.items())
        }
        lats = [r["wall_seconds"] for r in results if r["wall_seconds"] > 0]
        total_cost = sum(r["cost_usd"] for r in results)

        return {
            "run_id": run_id,
            "model_id": self.model_id,
            "harness_hash": stable_hash(harness_cfg),
            "total": total,
            "passed": passed,
            "accuracy": round(acc, 4),
            "accuracy_pct": round(100.0 * acc, 2),
            "p50_wall_seconds": round(percentile(lats, 50), 3),
            "p95_wall_seconds": round(percentile(lats, 95), 3),
            "batch_wall_seconds": round(batch_s, 3),
            "input_tokens": sum(r["input_tokens"] for r in results),
            "output_tokens": sum(r["output_tokens"] for r in results),
            "total_cost_usd": round(total_cost, 6),
            "errors_count": sum(1 for r in results if r["error"]),
            "per_dataset": per_dataset,
            "per_example_scores": {r["example_id"]: r["score"] for r in results},
            "results": results,
        }
