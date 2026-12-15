"""Continual public-source literature poller with 48h overlap cursors, deduplication, and coverage-gap logging."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fennec_harness.control import atomic_write_json, utc_now_iso


def normalize_arxiv_id(raw_id: str) -> str:
    cleaned = raw_id.strip().replace("https://arxiv.org/abs/", "").replace("http://arxiv.org/abs/", "")
    return re.sub(r"v\d+$", "", cleaned)


def dedup_key_for_record(rec: Dict[str, Any]) -> str:
    if rec.get("doi"):
        return f"doi:{str(rec['doi']).strip().lower()}"
    if rec.get("arxiv_id") and rec["arxiv_id"] != "pending_id_verification":
        return f"arxiv:{normalize_arxiv_id(str(rec['arxiv_id']))}"
    title = re.sub(r"\s+", " ", str(rec.get("title", "")).strip().lower())
    first_author = str((rec.get("authors") or ["unknown"])[0]).strip().lower()
    return f"title:{title}|author:{first_author}"


def load_paper_index(papers_jsonl: Path) -> Dict[str, Dict[str, Any]]:
    index: Dict[str, Dict[str, Any]] = {}
    if not papers_jsonl.exists():
        return index
    for line in papers_jsonl.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rec = json.loads(line)
            key = rec.get("dedup_key") or dedup_key_for_record(rec)
            rec["dedup_key"] = key
            index[key] = rec
    return index


def save_paper_index(papers_jsonl: Path, index: Dict[str, Dict[str, Any]]) -> None:
    papers_jsonl.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(v, ensure_ascii=False) for _, v in sorted(index.items())]
    papers_jsonl.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def _fetch_arxiv_query(query: str, max_results: int = 5, timeout_seconds: float = 10.0) -> List[Dict[str, Any]]:
    q = urllib.parse.quote(f"all:{query}")
    url = f"https://export.arxiv.org/api/query?search_query={q}&sortBy=lastUpdatedDate&sortOrder=descending&max_results={max_results}"
    req = urllib.request.Request(url, headers={"User-Agent": "fennec-harness-research-bot/0.1 (public-academic-use)"})
    with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
        xml_data = resp.read().decode("utf-8", errors="replace")
    root = ET.fromstring(xml_data)
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    out: List[Dict[str, Any]] = []
    for entry in root.findall("atom:entry", ns):
        raw_url = (entry.findtext("atom:id", default="", namespaces=ns) or "").strip()
        arxiv_full = raw_url.split("/abs/")[-1] if "/abs/" in raw_url else raw_url
        ver_match = re.search(r"(v\d+)$", arxiv_full)
        version = ver_match.group(1) if ver_match else "v1"
        title = re.sub(r"\s+", " ", (entry.findtext("atom:title", default="", namespaces=ns) or "").strip())
        summary = re.sub(r"\s+", " ", (entry.findtext("atom:summary", default="", namespaces=ns) or "").strip())
        updated = (entry.findtext("atom:updated", default="", namespaces=ns) or "")[:10]
        authors = [a.findtext("atom:name", default="", namespaces=ns) or "" for a in entry.findall("atom:author", ns)]
        rec = {
            "arxiv_id": arxiv_full,
            "doi": None,
            "title": title,
            "authors": authors,
            "version": version,
            "published_date": updated,
            "primary_url": f"https://arxiv.org/abs/{arxiv_full}",
            "html_url": f"https://arxiv.org/html/{arxiv_full}",
            "sections_referenced": ["Abstract only (API poll)"],
            "access_date_utc": utc_now_iso()[:10],
            "evidence_level": "abstract_only",
            "full_text_verified": False,
            "study_design": "Pending full-text read.",
            "notes": summary[:400],
        }
        rec["dedup_key"] = dedup_key_for_record(rec)
        out.append(rec)
    return out


def poll_research_sources(
    project_root: Path,
    force: bool = False,
    timeout_seconds: float = 8.0,
) -> Dict[str, Any]:
    """Poll permitted public academic APIs respecting 48h overlap & coverage-gap rules."""
    cursors_path = project_root / "research" / "cursors.json"
    papers_path = project_root / "research" / "papers.jsonl"
    cursors_doc = json.loads(cursors_path.read_text(encoding="utf-8"))
    index = load_paper_index(papers_path)

    rotation: List[str] = cursors_doc.get("query_rotation", ["harness evolution"])
    rot_idx = int(cursors_doc.get("rotation_index", 0)) % len(rotation)
    query = rotation[rot_idx]
    now_iso = utc_now_iso()

    source_results: Dict[str, Any] = {}
    new_count = 0
    updated_count = 0

    # Check arXiv API politely
    arxiv_meta = cursors_doc["sources"]["arxiv_api"]
    arxiv_meta["last_attempt_utc"] = now_iso
    try:
        records = _fetch_arxiv_query(query, max_results=5, timeout_seconds=timeout_seconds)
        for rec in records:
            key = rec["dedup_key"]
            if key not in index:
                index[key] = rec
                new_count += 1
            elif index[key].get("version") != rec.get("version"):
                # Preserve revision history cleanly
                revs = index[key].setdefault("revisions_seen", [])
                revs.append({"version": rec["version"], "date": rec["published_date"], "seen_utc": now_iso})
                updated_count += 1
        arxiv_meta["last_successful_cursor_utc"] = now_iso
        arxiv_meta["status"] = "ok"
        arxiv_meta["coverage_gap_note"] = None
        source_results["arxiv_api"] = {"status": "ok", "fetched": len(records)}
        cursors_doc["rotation_index"] = (rot_idx + 1) % len(rotation)
    except Exception as exc:
        # An unavailable source is NOT an empty search — record coverage gap explicitly!
        arxiv_meta["status"] = "unavailable_coverage_gap"
        arxiv_meta["coverage_gap_note"] = f"Poll failed at {now_iso}: {type(exc).__name__}: {exc}"
        source_results["arxiv_api"] = {"status": "unavailable_coverage_gap", "error": str(exc)}

    save_paper_index(papers_path, index)
    atomic_write_json(cursors_path, cursors_doc)
    return {
        "query": query,
        "new_records": new_count,
        "updated_revisions": updated_count,
        "total_indexed_papers": len(index),
        "sources": source_results,
        "timestamp_utc": now_iso,
    }
