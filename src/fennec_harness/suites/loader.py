"""Benchmark suite loader enforcing deduplication and strict evolve vs sealed-validation isolation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Set, Tuple

from fennec_harness.protocols import TaskCase


class SplitIsolationError(PermissionError):
    """Raised if optimizer attempts to load non-evolve splits or if duplicate IDs cross splits."""


class JsonBenchmarkSuite:
    def __init__(self, suite_path: Path) -> None:
        self.suite_path = Path(suite_path)
        raw = json.loads(self.suite_path.read_text(encoding="utf-8"))
        self.name = str(raw["suite_name"])
        self.revision = str(raw["revision"])
        self.declared_split = str(raw["split"])
        self._raw_tasks = raw["tasks"]

    def load_tasks(self, split: str = "evolve", allow_sealed: bool = False) -> List[TaskCase]:
        if split != "evolve" and not allow_sealed:
            raise SplitIsolationError(
                f"Access denied: split={split!r} is sealed and forbidden outside the independent evaluator."
            )
        if self.declared_split != split:
            raise SplitIsolationError(
                f"Suite {self.name!r} has declared split={self.declared_split!r}, requested {split!r}."
            )
        tasks: List[TaskCase] = []
        seen_ids: Set[str] = set()
        for item in self._raw_tasks:
            tid = str(item["task_id"])
            if tid in seen_ids:
                raise ValueError(f"Duplicate task_id in suite {self.name}: {tid}")
            seen_ids.add(tid)
            if item["split"] != split:
                raise SplitIsolationError(f"Task {tid} split={item['split']!r} mismatches suite split={split!r}.")
            tasks.append(
                TaskCase(
                    task_id=tid,
                    family=str(item["family"]),
                    split=str(item["split"]),
                    title=str(item["title"]),
                    prompt=str(item["prompt"]),
                    verifier_type=str(item["verifier_type"]),
                    expected=dict(item["expected"]),
                    metadata=dict(item.get("metadata", {})),
                )
            )
        return tasks


def verify_split_disjointness(evolve_path: Path, sealed_path: Path) -> Tuple[bool, Dict[str, object]]:
    """Verify zero task_id or title overlap between evolve and sealed validation splits."""
    ev = JsonBenchmarkSuite(evolve_path).load_tasks(split="evolve", allow_sealed=False)
    val = JsonBenchmarkSuite(sealed_path).load_tasks(split="validation_sealed", allow_sealed=True)
    ev_ids = {t.task_id for t in ev}
    val_ids = {t.task_id for t in val}
    ev_titles = {t.title.strip().lower() for t in ev}
    val_titles = {t.title.strip().lower() for t in val}
    id_overlap = sorted(ev_ids & val_ids)
    title_overlap = sorted(ev_titles & val_titles)
    ok = (not id_overlap) and (not title_overlap)
    return ok, {
        "evolve_count": len(ev),
        "validation_sealed_count": len(val),
        "id_overlap": id_overlap,
        "title_overlap": title_overlap,
        "isolated": ok,
    }
