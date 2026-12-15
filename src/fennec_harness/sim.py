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

    def export_archive(self, output_path: Path) -> int:
        records = self.load_all(mode="full")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(r, ensure_ascii=False) for r in records]
        output_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        return len(records)
