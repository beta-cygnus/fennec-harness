"""Self-Improvement Memory (SIM) anchored to Yu et al., arXiv:2611.18856v2 Section 3 & Appendix D.

Only the optimizer (proposer and selector) reads SIM. The task solver never sees SIM.
Identical root-cause diagnoses merge deterministically without dropping failed/legacy history.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from fennec_harness.control import utc_now_iso
from fennec_harness.storage import SQLiteStateStore


def normalize_diagnosis(text: str) -> str:
    return " ".join(text.strip().lower().split())


def make_problem_id(diagnosis: str) -> str:
    digest = hashlib.sha256(normalize_diagnosis(diagnosis).encode("utf-8")).hexdigest()[:12]
    return f"sim-prob-{digest}"


class SelfImprovementMemory:
    """Durable SIM store with Appendix D.1 deterministic root-cause merging & ablation views."""

    def __init__(self, store: SQLiteStateStore, archive_jsonl_path: Optional[Path] = None) -> None:
        self.store = store
        self.archive_jsonl_path = archive_jsonl_path

    def append_attempt(
        self,
        diagnosis: str,
        attempt: Dict[str, Any],
        opened_round: int,
        source_run: str,
        aliases: Optional[List[str]] = None,
    ) -> str:
        """Merge into existing root-cause entry if diagnosis matches deterministically, else open new entry."""
        norm_diag = normalize_diagnosis(diagnosis)
        now_iso = utc_now_iso()

        # Verify required Section 5 minimum attempt fields
        required = [
            "round", "parent_hash", "patch_hash", "rationale",
            "predicted_ids", "fixed_ids", "missed_ids", "regressed_ids",
            "passed", "total", "domain", "benchmark_revision",
            "policy_version", "config_hash", "cost", "latency",
            "evidence_uri", "timestamp_utc",
        ]
        missing = [k for k in required if k not in attempt]
        if missing:
            raise ValueError(f"SIM attempt missing required fields: {missing}")

        # Guard against non-evolve leakage into SIM
        for id_list_key in ("predicted_ids", "fixed_ids", "missed_ids", "regressed_ids"):
            for tid in attempt[id_list_key]:
                if "sealed" in str(tid).lower() or "holdout" in str(tid).lower():
                    raise PermissionError(f"Isolation violation: non-evolve task ID {tid!r} blocked from SIM.")

        with self.store.connect() as conn:
            rows = conn.execute("SELECT problem_id, diagnosis, aliases_json FROM sim_records").fetchall()
            matched_id: Optional[str] = None
            existing_aliases: List[str] = []
            for r in rows:
                cand_aliases = json.loads(r["aliases_json"])
                norm_set = {normalize_diagnosis(r["diagnosis"])} | {normalize_diagnosis(a) for a in cand_aliases}
                if norm_diag in norm_set:
                    matched_id = r["problem_id"]
                    existing_aliases = cand_aliases
                    break

            if matched_id is None:
                matched_id = make_problem_id(diagnosis)
                merged_aliases = sorted(set(aliases or []))
                conn.execute(
                    """
                    INSERT INTO sim_records (problem_id, diagnosis, aliases_json, opened_round, source_run, updated_utc)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (matched_id, diagnosis.strip(), json.dumps(merged_aliases, ensure_ascii=False), opened_round, source_run, now_iso),
                )
            else:
                merged_aliases = sorted(set(existing_aliases) | set(aliases or []))
                if diagnosis.strip() != "" and normalize_diagnosis(diagnosis) != normalize_diagnosis(
                    conn.execute("SELECT diagnosis FROM sim_records WHERE problem_id = ?", (matched_id,)).fetchone()["diagnosis"]
                ):
                    if diagnosis.strip() not in merged_aliases:
                        merged_aliases.append(diagnosis.strip())
                conn.execute(
                    "UPDATE sim_records SET aliases_json = ?, updated_utc = ? WHERE problem_id = ?",
                    (json.dumps(merged_aliases, ensure_ascii=False), now_iso, matched_id),
                )

            conn.execute(
                """
                INSERT INTO sim_attempts
                (problem_id, round, parent_hash, patch_hash, rationale,
                 predicted_ids_json, fixed_ids_json, missed_ids_json, regressed_ids_json,
                 passed, total, domain, benchmark_revision, policy_version, config_hash,
                 cost, latency, evidence_uri, timestamp_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    matched_id,
                    int(attempt["round"]),
                    str(attempt["parent_hash"]),
                    str(attempt["patch_hash"]),
                    str(attempt["rationale"]),
                    json.dumps(attempt["predicted_ids"], ensure_ascii=False),
                    json.dumps(attempt["fixed_ids"], ensure_ascii=False),
                    json.dumps(attempt["missed_ids"], ensure_ascii=False),
                    json.dumps(attempt["regressed_ids"], ensure_ascii=False),
                    int(attempt["passed"]),
                    int(attempt["total"]),
                    str(attempt["domain"]),
                    str(attempt["benchmark_revision"]),
                    str(attempt["policy_version"]),
                    str(attempt["config_hash"]),
                    float(attempt["cost"]),
                    float(attempt["latency"]),
                    str(attempt["evidence_uri"]),
                    str(attempt["timestamp_utc"]),
                ),
            )

        if self.archive_jsonl_path is not None:
            self.export_archive(self.archive_jsonl_path)
        return matched_id

    def load_all(
        self,
        mode: str = "full",
        source_run_filter: Optional[str] = None,
        max_records_if_compressed: int = 25,
    ) -> List[Dict[str, Any]]:
        """Read SIM under the assigned experimental arm:
        - 'none': empty list (Cold Start / Harness-Only arms)
        - 'diagnoses_only': root causes & aliases only (strips rationales & attempt outcomes)
        - 'full': complete Yu et al. reference view (all entries and ordered attempts)
        - 'compressed_variant': separately labeled truncated view keeping full archive intact
        """
        if mode == "none":
            return []

        with self.store.connect() as conn:
            if source_run_filter:
                recs = conn.execute(
                    "SELECT * FROM sim_records WHERE source_run = ? ORDER BY opened_round ASC, problem_id ASC",
                    (source_run_filter,),
                ).fetchall()
            else:
                recs = conn.execute("SELECT * FROM sim_records ORDER BY opened_round ASC, problem_id ASC").fetchall()

            results: List[Dict[str, Any]] = []
            for r in recs:
                entry: Dict[str, Any] = {
                    "problem_id": r["problem_id"],
                    "diagnosis": r["diagnosis"],
                    "aliases": json.loads(r["aliases_json"]),
                    "opened_round": int(r["opened_round"]),
                    "source_run": r["source_run"],
                }
                if mode == "diagnoses_only":
                    entry["attempts"] = []
                else:
                    att_rows = conn.execute(
                        "SELECT * FROM sim_attempts WHERE problem_id = ? ORDER BY id ASC",
                        (r["problem_id"],),
                    ).fetchall()
                    attempts = [
                        {
                            "round": int(a["round"]),
                            "parent_hash": a["parent_hash"],
                            "patch_hash": a["patch_hash"],
                            "rationale": a["rationale"],
                            "predicted_ids": json.loads(a["predicted_ids_json"]),
                            "fixed_ids": json.loads(a["fixed_ids_json"]),
                            "missed_ids": json.loads(a["missed_ids_json"]),
                            "regressed_ids": json.loads(a["regressed_ids_json"]),
                            "passed": int(a["passed"]),
                            "total": int(a["total"]),
                            "domain": a["domain"],
                            "benchmark_revision": a["benchmark_revision"],
                            "policy_version": a["policy_version"],
                            "config_hash": a["config_hash"],
                            "cost": float(a["cost"]),
                            "latency": float(a["latency"]),
                            "evidence_uri": a["evidence_uri"],
                            "timestamp_utc": a["timestamp_utc"],
                        }
                        for a in att_rows
                    ]
                    if mode == "compressed_variant":
                        entry["attempts"] = attempts[-3:]
                        entry["compression_variant"] = "last_3_attempts_per_problem"
                    else:
                        entry["attempts"] = attempts
                results.append(entry)

            if mode == "compressed_variant" and len(results) > max_records_if_compressed:
                results = results[-max_records_if_compressed:]
            return results

    def retrieve_for_optimizer(
        self,
        *,
        query_text: str,
        current_domain: str = "",
        current_policy_model: str = "",
        enabled: bool = False,
        top_k_problems: int = 5,
        max_attempts_per_problem: int = 4,
        min_failure_allocation: int = 1,
        weak_win_penalty: float = 0.25,
    ) -> List[Dict[str, Any]]:
        """Optional optimizer-only retrieved-SIM arm (strictly disabled by default; never alters Full SIM).

        Algorithm:
        1. Searches root-cause problem groups first combining lexical relevance, domain/model transfer
           compatibility, confidence/efficiency gain, and weak-win penalty.
        2. Expands relevant attempts in chronological order preserving original rationale, predictions vs
           observed outcomes, regressions, and raw evidence URIs.
        3. Guarantees an explicit allocation (`min_failure_allocation`) for informative failed/missed/regressed
           attempts so the optimizer remembers dead ends.
        """
        if not enabled:
            raise PermissionError("retrieved_sim is disabled by default; set sim_retrieval_experiment.enabled=true for this separate arm.")

        all_recs = self.load_all(mode="full")
        if not all_recs:
            return []

        import re

        def _toks(s: str) -> set[str]:
            return set(re.findall(r"[a-z0-9_]+", (s or "").lower()))

        q_toks = _toks(query_text)
        scored_groups: List[tuple[float, str, Dict[str, Any]]] = []

        for rec in all_recs:
            group_text = " ".join(
                [rec["diagnosis"], *rec.get("aliases", []), *(a.get("rationale", "") for a in rec.get("attempts", []))]
            )
            g_toks = _toks(group_text)
            lex_rel = (len(q_toks & g_toks) / float(max(1, len(q_toks)))) if q_toks else 0.5

            attempts = list(rec.get("attempts", []))
            if not attempts:
                scored_groups.append((lex_rel, rec["problem_id"], {**rec, "sim_view_mode": "retrieved_sim"}))
                continue

            # Evaluate transfer compatibility, confidence/efficiency, and repeated weak-win penalty
            best_eff = 0.0
            compat_bonus = 0.0
            weak_win_count = 0
            for a in attempts:
                n_fix = len(a.get("fixed_ids", []))
                n_reg = len(a.get("regressed_ids", []))
                n_miss = len(a.get("missed_ids", []))
                total = max(1, int(a.get("total", 1)))
                net_gain = (n_fix - n_reg) / float(total)
                cost_denom = 1.0 + float(a.get("cost", 0.0)) * 2.0 + float(a.get("latency", 0.0)) * 0.02
                eff = net_gain / cost_denom
                if eff > best_eff:
                    best_eff = eff
                if current_domain and a.get("domain") == current_domain:
                    compat_bonus = max(compat_bonus, 0.25)
                if current_policy_model and a.get("policy_version") == current_policy_model:
                    compat_bonus = max(compat_bonus, 0.15)
                # Weakly supported win: tiny net fix (<=1) with misses or regressions
                if n_fix <= 1 and (n_miss > 0 or n_reg > 0):
                    weak_win_count += 1

            penalty = weak_win_penalty * max(0, weak_win_count - 1)
            group_score = lex_rel + compat_bonus + max(0.0, best_eff) - penalty

            # Expand attempts in chronological order with explicit allocation for useful failures
            useful_failures = [
                a for a in attempts if len(a.get("regressed_ids", [])) > 0 or len(a.get("missed_ids", [])) > 0 or len(a.get("fixed_ids", [])) == 0
            ]
            successes = [a for a in attempts if a not in useful_failures]

            chosen: List[Dict[str, Any]] = []
            # 1. Reserve explicit failure slots first
            fail_quota = min(len(useful_failures), max(0, int(min_failure_allocation)), max_attempts_per_problem)
            if fail_quota > 0:
                chosen.extend(useful_failures[-fail_quota:])
            # 2. Fill remaining slots with highest net-gain/recent attempts preserving original objects
            rem = max(0, max_attempts_per_problem - len(chosen))
            if rem > 0:
                ranked_succ = sorted(
                    successes,
                    key=lambda a: (len(a.get("fixed_ids", [])) - len(a.get("regressed_ids", [])), a.get("round", 0)),
                    reverse=True,
                )
                for a in ranked_succ:
                    if len(chosen) >= max_attempts_per_problem:
                        break
                    if a not in chosen:
                        chosen.append(a)
                for a in useful_failures:
                    if len(chosen) >= max_attempts_per_problem:
                        break
                    if a not in chosen:
                        chosen.append(a)

            # Preserve chronological order & raw provenance links
            order_map = {id(a): idx for idx, a in enumerate(attempts)}
            chosen.sort(key=lambda a: order_map[id(a)])
            enriched_attempts = [
                {
                    **a,
                    "cross_model_transfer": bool(current_policy_model and a.get("policy_version") != current_policy_model),
                    "cross_domain_transfer": bool(current_domain and a.get("domain") != current_domain),
                }
                for a in chosen
            ]
            scored_groups.append(
                (
                    group_score,
                    rec["problem_id"],
                    {
                        **rec,
                        "attempts": enriched_attempts,
                        "sim_view_mode": "retrieved_sim",
                        "retrieval_score": round(group_score, 4),
                        "retained_failure_attempts": sum(1 for a in chosen if a in useful_failures),
                    },
                )
            )

        scored_groups.sort(key=lambda x: (-x[0], x[1]))
        return [item for _, _, item in scored_groups[: max(1, int(top_k_problems))]]

    def export_archive(self, output_path: Path) -> int:
        records = self.load_all(mode="full")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(r, ensure_ascii=False) for r in records]
        output_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        return len(records)
